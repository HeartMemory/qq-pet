# 主循环：收事件、过滤、路由

import logging
from typing import cast

from .config import ConfigLoader, Settings
from .gateway import ChatType, Gateway
from .media_forward import MediaForward

log = logging.getLogger(__name__)


class Channel:
    def __init__(self, gateway: Gateway, settings: Settings) -> None:
        # 存网关、配置加载器和分享处理器
        self.gateway = gateway
        self._loader = ConfigLoader(settings.env, settings)
        self.media = MediaForward(gateway, settings)
        self._log_level = settings.general.log_level

    @property
    def settings(self) -> Settings:
        # 当前生效的配置，热重载后自动跟着变
        return self._loader.settings

    def _apply_settings(self) -> None:
        # 有新配置就推给分享处理器，并按需改日志级别
        new = self._loader.maybe_reload()
        if new is None:
            return
        self.media.settings = new
        if new.general.log_level != self._log_level:
            logging.getLogger().setLevel(new.general.log_level.upper())
            self._log_level = new.general.log_level
        log.info(
            "配置已热重载：角色卡 %s | 群 %d 个 | 私聊 %d 人",
            new.general.character,
            len(new.group.allowed),
            len(new.private.allowed),
        )

    async def run(self) -> None:
        # 主循环：一条事件一个异常边界，坏消息不打死循环
        async for event in self.gateway.events():
            try:
                self._apply_settings()
                await self._handle(event)
            except Exception:
                log.exception("处理事件失败，已跳过")

    async def _handle(self, event: dict) -> None:
        # 四道闸：只收 message → 私聊/群 → 取 chat_id → 白名单
        if event.get("post_type") != "message":
            return

        message_type = event.get("message_type")
        if message_type not in ("private", "group"):
            return
        chat = cast(ChatType, message_type)

        chat_id = self._chat_id(event, chat)
        if chat_id is None:
            return

        if not self._is_allowed(chat, chat_id):
            log.info("忽略非白名单的 %s：%s", chat, chat_id)
            return

        segs = event.get("message") or []
        if not segs:
            return

        log.info("收到 %s %s：%s", chat, chat_id, self._text_of(segs)[:60])
        await self.media.handle(chat, chat_id, event.get("message_id"), segs)

    def _chat_id(self, event: dict, message_type: ChatType) -> int | None:
        # 私聊取 user_id，群聊取 group_id，不是整数直接丢
        raw = event.get("user_id") if message_type == "private" else event.get("group_id")
        return raw if isinstance(raw, int) else None

    def _is_allowed(self, message_type: ChatType, chat_id: int) -> bool:
        # 私聊：主人只看 allow_owner，其他人看 enabled + 名单；群聊看群白名单
        if message_type == "private":
            if self.settings.private.allow_owner and chat_id == self.settings.env.owner_uin:
                return True
            return self.settings.private.enabled and chat_id in self.settings.private.allowed
        return self.settings.group.enabled and chat_id in self.settings.group.allowed

    @staticmethod
    def _text_of(segs: list[dict]) -> str:
        # 把文本段里的文字拼起来，别段忽略
        parts: list[str] = []
        for seg in segs:
            if seg.get("type") != "text":
                continue
            data = seg.get("data") or {}
            parts.append(data.get("text") or "")
        return "".join(parts)