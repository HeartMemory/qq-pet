# 主循环：收事件、过滤、路由

import logging
from typing import cast

from .config import Settings
from .gateway import ChatType, Gateway
from .media_forward import MediaForward

log = logging.getLogger(__name__)


class Channel:
    def __init__(self, gateway: Gateway, settings: Settings) -> None:
        self.gateway = gateway
        self.settings = settings
        self.media = MediaForward(gateway, settings)

    async def run(self) -> None:
        async for event in self.gateway.events():
            try:
                await self._handle(event)
            except Exception:
                log.exception("处理事件失败，已跳过")

    async def _handle(self, event: dict) -> None:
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
        raw = event.get("user_id") if message_type == "private" else event.get("group_id")
        return raw if isinstance(raw, int) else None

    def _is_allowed(self, message_type: ChatType, chat_id: int) -> bool:
        if message_type == "private":
            if self.settings.private.allow_owner and chat_id == self.settings.env.owner_uin:
                return True
            return self.settings.private.enabled and chat_id in self.settings.private.allowed
        return self.settings.group.enabled and chat_id in self.settings.group.allowed

    @staticmethod
    def _text_of(segs: list[dict]) -> str:
        parts: list[str] = []
        for seg in segs:
            if seg.get("type") != "text":
                continue
            data = seg.get("data") or {}
            parts.append(data.get("text") or "")
        return "".join(parts)
