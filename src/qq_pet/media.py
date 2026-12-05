# 本文件完全由ai生成
"""图片搬运层：把消息段里的图片变成模型能吃的 data URL。

只做两件事 —— 取字节、编码成 data URL。不碰 websocket、不碰模型。
所有失败都返回 None，由调用方决定降级方式（降级是策略，不是搬运层的职责）；
失败原因只在这里记一条 warning，供排障用。
"""

import base64
import logging
import urllib.request

log = logging.getLogger(__name__)

# QQ 的图片 CDN 对空 User-Agent 常直接 403，且报错不会提示这一点
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

# 上限两道：单图字节（防内存与模型输入超限）、下载超时（防挂住）
MAX_IMAGE_BYTES = 4 * 1024 * 1024
DOWNLOAD_TIMEOUT_S = 5

_MIME_BY_SUFFIX = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

_BASE64_PREFIX = "base64://"


def fetch_bytes(source: str) -> bytes | None:
    """按来源取图片字节，失败返回 None。

    source 支持两种形态：
      - ``base64://<数据>``：消息段直接内联的数据，直接解码
      - ``http(s)://...``：下载（QQ 的 CDN 链接通常带时效，过期会 403）

    其它形态（本地文件名 / file_id）暂不支持，返回 None。
    """
    if source.startswith(_BASE64_PREFIX):
        try:
            return base64.b64decode(source[len(_BASE64_PREFIX) :])
        except ValueError as exc:  # binascii.Error 是其子类
            log.warning("图片 base64 解码失败：%s", exc)
            return None

    if not source.startswith(("http://", "https://")):
        log.warning("暂不支持的图片来源：%s", source[:40])
        return None

    try:
        request = urllib.request.Request(source, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT_S) as response:
            raw = response.read(MAX_IMAGE_BYTES + 1)
    except Exception as exc:  # 网络失败一律降级：一张图不该带走整条连接
        log.warning("取图失败：%s", exc)
        return None

    if len(raw) > MAX_IMAGE_BYTES:
        log.warning("图片超过上限（%s > %s 字节），已丢弃", len(raw), MAX_IMAGE_BYTES)
        return None
    return raw


def to_data_url(raw: bytes, source: str) -> str:
    """字节 → ``data:<mime>;base64,<数据>``。

    mime 从 source 的后缀推断；推不出时用 image/png。
    注意要先切掉 query string：QQ 的链接形如 ``x.jpg?term=2``，不切就永远匹配不到后缀。
    """
    path = source.split("?", 1)[0].lower()
    mime = "image/png"
    for suffix, candidate in _MIME_BY_SUFFIX.items():
        if path.endswith(suffix):
            mime = candidate
            break
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
