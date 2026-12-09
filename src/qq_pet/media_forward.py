# 分享主链路：去重 → 排队 → 话术 → 解析下载 → 组装 → 发送

import asyncio
import logging
import random
import time

from . import forward
from .config import Settings
from .gateway import ChatType, Gateway
from .links import Link, find
from .media_parse import (
    KIND_AUDIO,
    KIND_IMAGES,
    KIND_VIDEO,
    REASON_UNSUPPORTED,
    prepare,
)

log = logging.getLogger(__name__)

MAX_LINKS_PER_MESSAGE = 2
MAX_QUEUE = 3
SEND_TIMEOUT_S = 180
DEDUPE_PRUNE_AT = 200

DEFAULT_PARSING = ("等我先找找看",)
DEFAULT_QUEUED = ("排队呢，马上就好",)
DEFAULT_DUPLICATE = ("这个我刚才发过啦",)
DEFAULT_UNSUPPORTED = ("这个链接我拆不开，只支持视频 / 图集 / 图文 / 音乐",)
DEFAULT_FAILED = ("这次没弄成，等会儿再试吧",)


class MediaForward:
    def __init__(self, gateway: Gateway, settings: Settings) -> None:
        # 建串行锁、在跑计数、任务集合和去重表
        self.gateway = gateway
        self.settings = settings
        self._lock = asyncio.Lock()
        self._running = 0
        self._tasks: set[asyncio.Task] = set()
        self._sent: dict[str, float] = {}

    def _key(self, message_type: ChatType, chat_id: int, url: str) -> str:
        # 去重键带上会话，私聊和群互不影响
        return f"{message_type}:{chat_id}:{url}"

    def _is_duplicate(self, key: str) -> bool:
        # 查去重表，过期了顺手删掉
        expires = self._sent.get(key)
        if expires is None:
            return False
        if expires < time.monotonic():
            self._sent.pop(key, None)
            return False
        return True

    def _remember(self, key: str) -> None:
        # 只记发送成功的；窗口为 0 就等于不去重
        window = self.settings.media_forward.dedupe_seconds
        if window <= 0:
            return
        if len(self._sent) >= DEDUPE_PRUNE_AT:
            now = time.monotonic()
            for old_key in [k for k, v in self._sent.items() if v < now]:
                self._sent.pop(old_key, None)
        self._sent[key] = time.monotonic() + window

    def _should_forward(self, kind: str) -> bool:
        # 打包开关按内容类型分开：视频 / 图集 / 纯文字 / 音乐各一项，没有全局开关
        config = self.settings.media_forward
        if kind == KIND_VIDEO:
            return config.video.forward
        if kind == KIND_IMAGES:
            return config.images.forward
        if kind == KIND_AUDIO:
            return config.audio.forward
        return config.text.forward

    def _wording(self, name: str, fallback: tuple[str, ...]) -> str:
        # 角色卡里有就从卡里抽一句，没有就用内置默认池
        pool = self.settings.role.wording.get(name) or fallback
        return random.choice(pool)

    async def _say(
        self,
        message_type: ChatType,
        chat_id: int,
        text: str,
        message_id: object = None,
    ) -> None:
        # 发提示：按配置决定要不要引用原消息
        segments: list[dict] = []
        if self.settings.media_forward.quote and message_id:
            segments.append({"type": "reply", "data": {"id": str(message_id)}})
        segments.append({"type": "text", "data": {"text": text}})
        try:
            await self.gateway.send_msg(message_type, chat_id, segments)
        except Exception:
            log.exception("发送提示失败：%s", text)

    async def handle(
        self,
        message_type: ChatType,
        chat_id: int,
        message_id: object,
        segs: list[dict],
    ) -> bool:
        # 一条消息最多取前两个链接：去重 → 排队 → 提示 → 起任务
        config = self.settings.media_forward
        if not config.enabled:
            return False

        links = find(segs)
        if not links:
            return False

        for link in links[:MAX_LINKS_PER_MESSAGE]:
            key = self._key(message_type, chat_id, link.url)

            if self._is_duplicate(key):
                await self._say(
                    message_type,
                    chat_id,
                    self._wording("video_duplicate", DEFAULT_DUPLICATE),
                    message_id,
                )
                continue

            if self._running >= MAX_QUEUE:
                log.info("队列已满，丢弃链接：%s", link.url)
                continue

            queued = self._running > 0
            self._running += 1

            if config.notify_while_parsing:
                if queued:
                    await self._say(
                        message_type,
                        chat_id,
                        self._wording("video_queued", DEFAULT_QUEUED),
                        message_id,
                    )
                else:
                    await self._say(
                        message_type,
                        chat_id,
                        self._wording("video_parsing", DEFAULT_PARSING),
                        message_id,
                    )

            task = asyncio.create_task(self._process(link, message_type, chat_id, message_id, key))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

        return True

    async def _process(
        self,
        link: Link,
        message_type: ChatType,
        chat_id: int,
        message_id: object,
        key: str,
    ) -> None:
        # 串行解析 → 组装 → 发送 → 无论成败都清临时目录
        job = None
        try:
            async with self._lock:
                job, reason = await prepare(link, self.settings.media_forward)

            if job is None:
                if reason == REASON_UNSUPPORTED:
                    await self._say(
                        message_type,
                        chat_id,
                        self._wording("video_parse_failed", DEFAULT_UNSUPPORTED),
                        message_id,
                    )
                else:
                    await self._say(
                        message_type,
                        chat_id,
                        self._wording("video_failed", DEFAULT_FAILED),
                        message_id,
                    )
                return

            nodes = await forward.build_nodes(
                job,
                self.settings.media_forward,
                pet_uin=self.settings.env.pet_uin,
                nickname=self.settings.role.name,
            )

            if not nodes:
                log.warning("没有可发送的内容：%s", link.url)
                return

            forwarding = self._should_forward(job.kind)
            if forwarding:
                resp = await self.gateway.send_forward_msg(
                    message_type, chat_id, nodes, timeout=SEND_TIMEOUT_S
                )
                if resp.get("retcode") != 0:
                    log.warning(
                        "发送失败（只说统一失败话术）：%s | retcode=%s | %s",
                        link.url,
                        resp.get("retcode"),
                        resp.get("wording"),
                    )
                    await self._say(
                        message_type,
                        chat_id,
                        self._wording("video_failed", DEFAULT_FAILED),
                        message_id,
                    )
                    return
            else:
                for node in nodes:
                    resp = await self.gateway.send_msg(
                        message_type,
                        chat_id,
                        node["data"]["content"],
                        timeout=SEND_TIMEOUT_S,
                    )
                    if resp.get("retcode") != 0:
                        log.warning(
                            "分条发送失败（只说统一失败话术）：%s | retcode=%s | %s",
                            link.url,
                            resp.get("retcode"),
                            resp.get("wording"),
                        )
                        await self._say(
                            message_type,
                            chat_id,
                            self._wording("video_failed", DEFAULT_FAILED),
                            message_id,
                        )
                        return

            self._remember(key)
            log.info(
                "已发出：%s | kind=%s | %d 个节点 | %s",
                link.url,
                job.kind,
                len(nodes),
                "合并转发" if forwarding else "分条发送",
            )
        except Exception:
            log.exception("处理链接失败：%s", link.url)
            await self._say(
                message_type,
                chat_id,
                self._wording("video_failed", DEFAULT_FAILED),
                message_id,
            )
        finally:
            self._running -= 1
            if job is not None:
                await asyncio.to_thread(job.cleanup)
