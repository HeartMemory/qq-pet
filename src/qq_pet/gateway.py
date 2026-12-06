# 网关传输

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Literal

from dotenv import load_dotenv
from websockets.asyncio.client import ClientConnection, connect

log = logging.getLogger(__name__)

URI = "ws://127.0.0.1:3001/"
CONNECT_TIMEOUT_S = 10
WAITER_TIMEOUT_S = 20
_EVENT_END = dict()  # 用于标记事件队列结束
FORWARD_NODES_KEY = "messages"  # SnowLuma 用 messages，NapCat 用 message
SEND_ACTION = {"private": "send_private_msg", "group": "send_group_msg"}
SEND_FORWARD_ACTION = {
    "private": "send_private_forward_msg",
    "group": "send_group_forward_msg",
}
CHAT_ID_KEY = {"private": "user_id", "group": "group_id"}

ChatType = Literal["private", "group"]


class Gateway:
    def __init__(self, ws_url: str = URI) -> None:
        # 读 token，建事件队列、回执表和读线程占位
        load_dotenv()

        self.token = os.environ.get("PET_WS_TOKEN")
        if not self.token:
            raise SystemExit("PET_WS_TOKEN 没有配置，请在 .env 中设置")

        self.ws_url = ws_url

        self.ws: ClientConnection | None = None
        self._events: asyncio.Queue[dict] = asyncio.Queue()
        self.pending: dict[int, asyncio.Future] = {}
        self.echo = 0
        self.reader: asyncio.Task | None = None

    async def connect(self):
        # 连网关，然后起读循环
        self.ws = await connect(
            self.ws_url,
            additional_headers={"Authorization": f"Bearer {self.token}"},
            proxy=None,
            open_timeout=CONNECT_TIMEOUT_S,
        )
        self.reader = asyncio.create_task(self._read_loop())

    async def events(self) -> AsyncIterator[dict]:
        # 从队列里取事件，拿到结束标记就停
        while True:
            event = await self._events.get()
            if event is _EVENT_END:
                break
            yield event

    async def call(
        self, action: str, params: dict | None = None, timeout: float = WAITER_TIMEOUT_S
    ) -> dict:
        # 发一个动作并等回执：先登记 echo，再 send
        if self.ws is None:
            raise ConnectionError("WebSocket 连接未建立")
        self.echo += 1
        echo = self.echo
        obj = {"action": action, "echo": echo}
        if params is not None:
            obj["params"] = params
        future = asyncio.get_running_loop().create_future()
        self.pending[echo] = future
        await self.ws.send(json.dumps(obj))
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            raise TimeoutError(f"等待回执超时：action={action}") from None
        finally:
            self.pending.pop(echo, None)

    async def send_msg(
        self,
        message_type: ChatType,
        chat_id: int,
        message: list[dict],
        timeout: float = WAITER_TIMEOUT_S,
    ) -> dict:
        # 发普通消息，私聊群聊只差一个参数
        return await self.call(
            SEND_ACTION[message_type],
            {CHAT_ID_KEY[message_type]: chat_id, "message": message},
            timeout,
        )

    async def send_forward_msg(
        self,
        message_type: ChatType,
        chat_id: int,
        nodes: list[dict],
        timeout: float = WAITER_TIMEOUT_S,
    ) -> dict:
        # 发合并转发，节点键名走常量
        return await self.call(
            SEND_FORWARD_ACTION[message_type],
            {CHAT_ID_KEY[message_type]: chat_id, FORWARD_NODES_KEY: nodes},
            timeout,
        )

    async def close(self) -> None:
        # 先停读循环，再关连接
        reader = self.reader
        self.reader = None
        if reader is not None:
            reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await reader
        if self.ws is not None:
            await self.ws.close()
            self.ws = None

    def _dispatch(self, raw: str | bytes) -> None:
        # 分帧：有 echo 当回执，没有就进事件队列
        try:
            obj = json.loads(raw)
        except ValueError:
            return
        echo = obj.get("echo")
        if echo is None:
            self._events.put_nowait(obj)
            return
        future = self.pending.pop(echo, None)
        if future is None:
            log.debug("过期回执：echo=%s", echo)
            return
        if not future.done():
            future.set_result(obj)

    async def _read_loop(self) -> None:
        # 一直读，异常只记日志，退出时叫醒所有等回执的人
        try:
            if self.ws is None:
                log.error("WebSocket 连接未建立，无法读取消息")
                return
            async for raw in self.ws:
                self._dispatch(raw)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("WebSocket 读取循环异常")
        finally:
            self._events.put_nowait(_EVENT_END)
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("WebSocket 连接关闭"))
            self.pending.clear()
