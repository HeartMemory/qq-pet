# 链接抽取：从消息段里找出 B 站 / 抖音的视频链接

import html
import json
import logging
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

PLATFORM_HOSTS = {
    "bilibili": ("bilibili.com", "b23.tv", "bili2233.cn", "bilibili.tv"),
    "douyin": ("douyin.com", "iesdouyin.com"),
}

URL_PATTERN = re.compile(r"""https?://[^\s<>"']+""")
XML_URL_PATTERN = re.compile(r'url="([^"]+)"')
TRAILING_CHARS = "。，、；：！？）】》」』" + ".,!?:;)]}>"


@dataclass(frozen=True)
class Link:
    url: str
    platform: str


def _platform_of(url: str) -> str | None:
    # 按域名判平台，挡 notbilibili.com 这类伪造后缀
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return None
    if not host:
        return None
    host = host.lower()
    for platform, suffixes in PLATFORM_HOSTS.items():
        for suffix in suffixes:
            if host == suffix or host.endswith("." + suffix):
                return platform
    return None


def _trim(url: str) -> str:
    # 去掉尾部的中英标点
    return url.strip().rstrip(TRAILING_CHARS)


def _from_text(text: str) -> list[str]:
    # 从纯文本里抠链接
    return [_trim(found) for found in URL_PATTERN.findall(text)]


def _from_json(payload: str) -> list[str]:
    # 卡片 json 递归找所有 http 字符串，不认死某个键名
    try:
        data = json.loads(payload)
    except ValueError:
        log.warning("卡片 json 解析失败，已跳过")
        return []

    found: list[str] = []

    def walk(node: object) -> None:
        # 递归走 dict / list，碰到字符串就判是不是链接
        if isinstance(node, str):
            if node.startswith(("http://", "https://")):
                found.append(node)
        elif isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return found


def _from_xml(payload: str) -> list[str]:
    # 卡片 xml 只抽 url 属性，并还原 &amp; 这类转义
    return [html.unescape(found) for found in XML_URL_PATTERN.findall(payload)]


def find(segs: list[dict]) -> list[Link]:
    # 文本 / json / xml 三种段都扫一遍，按原文去重后只留目标平台
    candidates: list[str] = []

    for seg in segs:
        seg_type = seg.get("type")
        data = seg.get("data") or {}
        if seg_type == "text":
            candidates.extend(_from_text(data.get("text") or ""))
        elif seg_type == "json":
            candidates.extend(_from_json(data.get("data") or ""))
        elif seg_type == "xml":
            candidates.extend(_from_xml(data.get("data") or ""))

    found: list[Link] = []
    seen: set[str] = set()
    for candidate in candidates:
        url = _trim(candidate)
        if not url or url in seen:
            continue
        platform = _platform_of(url)
        if platform is None:
            continue
        seen.add(url)
        found.append(Link(url=url, platform=platform))
    return found
