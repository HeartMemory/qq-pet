# 合并转发节点组装：文字卡 / 封面 / 图片 / 视频 / 语音

import asyncio
import logging
from pathlib import Path

from .config import MediaForwardConfig
from .media import fetch_bytes
from .media_parse import KIND_AUDIO, KIND_IMAGES, KIND_TEXT, KIND_VIDEO, MediaJob

log = logging.getLogger(__name__)

COVER_FILE = "cover.jpg"
MAX_TEXT_NODE_CHARS = 20_000


def format_duration(seconds: float | None) -> str:
    # 秒数转 m:ss，超过一小时转 h:mm:ss
    if not seconds or seconds <= 0:
        return ""
    total = int(round(seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def build_card(job: MediaJob, config: MediaForwardConfig) -> str:
    # 文字卡三行：标题 / 时长 / 原链接，缺的直接省略
    lines: list[str] = []
    if job.title:
        lines.append(job.title)
    if config.show_duration:
        duration = format_duration(job.duration_s)
        if duration:
            lines.append(f"时长 {duration}")
    if config.show_link:
        lines.append(job.link.url)
    return "\n".join(lines)


def _node(content: list[dict], nickname: str, pet_uin: int) -> dict:
    # 一个 node 的外壳，发送者固定是 AI 号
    return {
        "type": "node",
        "data": {"user_id": pet_uin, "nickname": nickname, "content": content},
    }


def _text_node(text: str, nickname: str, pet_uin: int) -> dict:
    # 纯文本节点
    return _node([{"type": "text", "data": {"text": text}}], nickname, pet_uin)


def _image_node(path: Path, summary: str, nickname: str, pet_uin: int) -> dict:
    # 图片节点，file 一律给绝对路径
    segment = {"type": "image", "data": {"file": str(path), "summary": summary}}
    return _node([segment], nickname, pet_uin)


def _fetch_cover(job: MediaJob) -> Path | None:
    # 同步下载封面到任务目录，由调用方丢进线程池跑，别堵事件循环
    if not job.cover_url or job.work_dir is None:
        return None
    raw = fetch_bytes(job.cover_url)
    if not raw:
        log.warning("封面取不到：%s", job.cover_url)
        return None
    path = job.work_dir / COVER_FILE
    try:
        path.write_bytes(raw)
    except OSError as exc:
        log.warning("封面写入失败：%s", exc)
        return None
    return path


def _chunks(text: str, size: int) -> list[str]:
    # 长文按固定字数切片
    return [text[index : index + size] for index in range(0, len(text), size)]


async def build_nodes(
    job: MediaJob,
    config: MediaForwardConfig,
    *,
    pet_uin: int,
    nickname: str,
) -> list[dict]:
    # 按内容类型组 1~N 个节点：文字卡 + 封面 + 每图一个 / 视频独占 / 语音独占
    nodes: list[dict] = []

    card = build_card(job, config) if config.show_card else ""
    if card:
        nodes.append(_text_node(card, nickname, pet_uin))

    if job.kind == KIND_TEXT:
        if config.text.include:
            for chunk in _chunks(job.text, MAX_TEXT_NODE_CHARS):
                nodes.append(_text_node(chunk, nickname, pet_uin))
        return nodes

    if job.kind == KIND_VIDEO:
        if config.video.cover:
            cover = await asyncio.to_thread(_fetch_cover, job)
            if cover is not None:
                nodes.append(_image_node(cover, "[封面]", nickname, pet_uin))
        if config.video.include and job.video_path is not None:
            segment = {"type": "video", "data": {"file": str(job.video_path)}}
            nodes.append(_node([segment], nickname, pet_uin))
        return nodes

    if job.kind == KIND_AUDIO:
        if config.audio.include and job.audio_path is not None:
            segment = {"type": "record", "data": {"file": str(job.audio_path)}}
            nodes.append(_node([segment], nickname, pet_uin))
        return nodes

    if job.kind == KIND_IMAGES and config.images.include:
        for index, path in enumerate(job.image_paths, start=1):
            nodes.append(_image_node(path, f"[图片 {index}]", nickname, pet_uin))

    return nodes
