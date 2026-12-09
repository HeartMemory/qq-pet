# 宠物线入口

import asyncio
import contextlib
import logging
import shutil
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .channel import Channel
from .config import REPO_ROOT, Settings, load_settings
from .gateway import Gateway

log = logging.getLogger(__name__)

LOG_DIR = REPO_ROOT / "logs"
LOG_FILE = LOG_DIR / "qq-pet.log"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
ORPHAN_AGE_S = 3600


def _setup_logging(level: str) -> None:
    # 控制台 + 文件双写，顺手压掉会泄露 token 和签名直链的第三方日志
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(LOG_FORMAT)

    console = logging.StreamHandler()
    console.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        LOG_FILE, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(level.upper())
    for handler in list(root.handlers):
        root.removeHandler(handler)
    root.addHandler(console)
    root.addHandler(file_handler)

    for noisy in ("websockets", "asyncio", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _clean_orphans(download_dir: str) -> None:
    # 清掉超过一小时的残留临时目录
    base = Path(download_dir)
    if not base.is_absolute():
        base = REPO_ROOT / base
    if not base.is_dir():
        return
    now = time.time()
    removed = 0
    for child in base.iterdir():
        try:
            if child.is_dir() and now - child.stat().st_mtime > ORPHAN_AGE_S:
                shutil.rmtree(child, ignore_errors=True)
                removed += 1
        except OSError:
            continue
    if removed:
        log.info("清理了 %d 个残留的临时目录", removed)


async def _startup_banner(gateway: Gateway, settings: Settings) -> None:
    # 连上网关后打一行启动摘要：昵称、号、两个白名单规模
    nickname = settings.role.name
    try:
        resp = await gateway.call("get_login_info")
        data = resp.get("data") or {}
        if resp.get("retcode") == 0 and data.get("nickname"):
            nickname = str(data["nickname"])
    except Exception:
        log.warning("取登录信息失败，按配置里的角色名继续")

    if settings.group.enabled:
        group_note = f"群白名单 {len(settings.group.allowed)} 个"
    else:
        group_note = "群聊已关闭"

    if settings.private.enabled:
        private_note = f"私聊白名单 {len(settings.private.allowed)} 人（主人另计）"
        if not settings.private.allow_owner:
            private_note = f"私聊白名单 {len(settings.private.allowed)} 人（主人不放行）"
    elif settings.private.allow_owner:
        private_note = "私聊仅主人可用"
    else:
        private_note = "私聊已关闭"

    log.info(
        "启动完成：%s（%s）| %s | %s | Ctrl+C 退出",
        nickname,
        settings.env.pet_uin,
        group_note,
        private_note,
    )


async def _serve(settings: Settings) -> None:
    # 清孤儿 → 连网关 → 打横幅 → 跑主循环 → 收尾关连接
    _clean_orphans(settings.media_forward.download_dir)

    gateway = Gateway(settings.env.gateway_ws_url)
    try:
        await gateway.connect()
    except OSError as exc:
        log.error("连不上网关 %s（%s）", settings.env.gateway_ws_url, exc)
        log.error("确认 SnowLuma 已启动，且该端口在监听；地址可在 .env 的 GATEWAY_WS_URL 修改")
        raise SystemExit(1) from None

    await _startup_banner(gateway, settings)

    try:
        await Channel(gateway, settings).run()
        log.warning("网关连接已断开，进程退出")
    finally:
        await gateway.close()


def main() -> None:
    # 读配置 → 配日志 → 跑事件循环
    settings = load_settings()
    _setup_logging(settings.general.log_level)
    with contextlib.suppress(KeyboardInterrupt, asyncio.CancelledError):
        asyncio.run(_serve(settings))
