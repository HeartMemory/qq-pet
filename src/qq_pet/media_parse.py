# 分享链接解析与下载：parsehub 干活，超时和临时目录走配置

import asyncio
import logging
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from parsehub import InvalidUrlError, ParseHub, UnknownPlatform, UnsupportedError
from parsehub.types import AniRef, ImageRef, LivePhotoRef, MusicRef, VideoRef

from .config import REPO_ROOT, MediaForwardConfig
from .links import Link

log = logging.getLogger(__name__)

MILLISECONDS_THRESHOLD = 86_400
MIN_MEDIA_BYTES = 10 * 1024
REASON_UNSUPPORTED = "unsupported"  # 链接类型不支持（直播间 / 番剧 / 主页等），用户换一条就能解决
REASON_FAILED = "failed"  # 我们这边的问题（超时 / 解析库出错 / 取不到内容），用户做什么都没用

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".flv", ".webm", ".mkv"}
AUDIO_SUFFIXES = {".m4a", ".mp3", ".wav", ".flac", ".aac", ".ogg", ".amr", ".silk"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}

KIND_VIDEO = "video"
KIND_AUDIO = "audio"
KIND_IMAGES = "images"
KIND_TEXT = "text"


@dataclass
class MediaJob:
    link: Link
    title: str
    text: str
    kind: str
    duration_s: float | None = None
    cover_url: str | None = None
    video_path: Path | None = None
    audio_path: Path | None = None
    image_paths: list[Path] = field(default_factory=list)
    work_dir: Path | None = None

    def cleanup(self) -> None:
        # 删掉这次任务的临时目录；没设过就什么都不删（默认值曾是 Path()，等于清空当前目录）
        if self.work_dir is None:
            return
        shutil.rmtree(self.work_dir, ignore_errors=True)


def _items(media: object) -> list[object]:
    # media 可能是单个也可能是列表，统一成列表
    if media is None:
        return []
    return list(media) if isinstance(media, (list, tuple)) else [media]


def _collect_paths(media: object) -> list[Path]:
    # 从 media 里把落盘路径都取出来
    paths: list[Path] = []
    for item in _items(media):
        path = getattr(item, "path", None)
        if path:
            paths.append(Path(path))
    return paths


def _first_thumb(media: object) -> str | None:
    # 取第一个封面地址
    for item in _items(media):
        thumb = getattr(item, "thumb_url", None)
        if thumb:
            return thumb
    return None


def _first_duration(media: object) -> object:
    # 取第一个时长，单位先不管
    for item in _items(media):
        duration = getattr(item, "duration", None)
        if duration:
            return duration
    return None


def _to_seconds(platform: str | None, duration: object) -> float | None:
    # 时长归一：抖音给毫秒，B 站给秒，数值过大再兜一次
    try:
        value = float(duration)  # type: ignore[arg-type]
    except TypeError, ValueError:
        return None
    if value <= 0:
        return None
    if (platform == "douyin" and value >= 1000) or value > MILLISECONDS_THRESHOLD:
        return value / 1000
    return value


def _usable(path: Path) -> bool:
    # 小于 10 KB 当假文件，别拿它当视频发出去
    try:
        return path.is_file() and path.stat().st_size >= MIN_MEDIA_BYTES
    except OSError:
        return False


def _split_by_suffix(paths: list[Path]) -> tuple[list[Path], list[Path], list[Path]]:
    # 按后缀把文件分成视频 / 音频 / 图片三堆
    videos: list[Path] = []
    audios: list[Path] = []
    images: list[Path] = []
    for path in paths:
        if not _usable(path):
            continue
        suffix = path.suffix.lower()
        if suffix in VIDEO_SUFFIXES:
            videos.append(path)
        elif suffix in AUDIO_SUFFIXES:
            audios.append(path)
        elif suffix in IMAGE_SUFFIXES:
            images.append(path)
    return videos, audios, images


def _kind_of(
    result_media: object,
    videos: list[Path],
    audios: list[Path],
    images: list[Path],
) -> str | None:
    # 先按引用类型判，类型不在预期里再按文件后缀兜底
    refs = _items(result_media)
    if any(isinstance(ref, VideoRef) for ref in refs) and videos:
        return KIND_VIDEO
    if any(isinstance(ref, MusicRef) for ref in refs) and audios:
        return KIND_AUDIO
    if any(isinstance(ref, (ImageRef, LivePhotoRef, AniRef)) for ref in refs) and images:
        return KIND_IMAGES
    if videos:
        return KIND_VIDEO
    if audios:
        return KIND_AUDIO
    if images:
        return KIND_IMAGES
    return None


def _make_work_dir(config: MediaForwardConfig) -> Path:
    # 每条任务一个独立目录，转成绝对路径给网关用
    base_dir = Path(config.download_dir)
    if not base_dir.is_absolute():
        base_dir = REPO_ROOT / base_dir
    work_dir = (base_dir / uuid.uuid4().hex).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    return work_dir


async def prepare(
    link: Link,
    config: MediaForwardConfig,
    *,
    proxy: str | None = None,
    download: bool = True,
) -> tuple[MediaJob | None, str]:
    # 解析 + 下载，任何一步失败都删目录并返回 (None, 原因)，从不抛
    work_dir = _make_work_dir(config)

    try:
        result = await asyncio.wait_for(
            ParseHub().parse(link.url, proxy=proxy), timeout=config.parse_timeout_seconds
        )
    except (InvalidUrlError, UnknownPlatform, UnsupportedError) as exc:
        # 这三类都是「这条链接本身不行」，用户换一条就能解决
        log.info("不支持的链接：%s | %s: %s", link.url, type(exc).__name__, exc)
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, REASON_UNSUPPORTED
    except TimeoutError:
        log.warning("解析超时（%ss）：%s", config.parse_timeout_seconds, link.url)
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, REASON_FAILED
    except Exception as exc:
        log.warning("解析失败：%s | %s: %s", link.url, type(exc).__name__, exc)
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, REASON_FAILED

    title = result.title or ""
    text = (result.content or "").strip()
    platform = getattr(getattr(result, "platform", None), "id", None) or link.platform
    cover_url = _first_thumb(result.media)
    duration_s = _to_seconds(platform, _first_duration(result.media))

    if not download:
        kind = KIND_TEXT if text else KIND_IMAGES
        return (
            MediaJob(
                link=link,
                title=title,
                text=text,
                kind=kind,
                duration_s=duration_s,
                cover_url=cover_url,
                work_dir=work_dir,
            ),
            "",
        )

    paths: list[Path] = []
    if result.media is not None:
        try:
            downloaded = await asyncio.wait_for(
                result.download(path=work_dir, proxy=proxy),
                timeout=config.download_timeout_seconds,
            )
        except TimeoutError:
            log.warning("下载超时（%ss）：%s", config.download_timeout_seconds, link.url)
            shutil.rmtree(work_dir, ignore_errors=True)
            return None, REASON_FAILED
        except Exception as exc:
            log.warning("下载失败：%s | %s: %s", link.url, type(exc).__name__, exc)
            shutil.rmtree(work_dir, ignore_errors=True)
            return None, REASON_FAILED
        paths = _collect_paths(downloaded.media)

    videos, audios, images = _split_by_suffix(paths)
    kind = _kind_of(result.media, videos, audios, images)

    if kind == KIND_VIDEO and videos:
        job = MediaJob(
            link=link,
            title=title,
            text=text,
            kind=KIND_VIDEO,
            duration_s=duration_s,
            cover_url=cover_url,
            video_path=videos[0],
            work_dir=work_dir,
        )
    elif kind == KIND_AUDIO and audios:
        job = MediaJob(
            link=link,
            title=title,
            text=text,
            kind=KIND_AUDIO,
            duration_s=duration_s,
            audio_path=audios[0],
            work_dir=work_dir,
        )
    elif kind == KIND_IMAGES and images:
        job = MediaJob(
            link=link,
            title=title,
            text=text,
            kind=KIND_IMAGES,
            image_paths=images,
            work_dir=work_dir,
        )
    elif text:
        job = MediaJob(
            link=link,
            title=title,
            text=text,
            kind=KIND_TEXT,
            work_dir=work_dir,
        )
    else:
        log.warning("解析结果里没有可用内容（%s）：%s", type(result).__name__, link.url)
        shutil.rmtree(work_dir, ignore_errors=True)
        return None, REASON_FAILED

    log.info(
        "解析完成：%s | kind=%s | 图 %d | 视频 %d | 音频 %d | 正文 %d 字",
        link.url,
        job.kind,
        len(job.image_paths),
        1 if job.video_path else 0,
        1 if job.audio_path else 0,
        len(job.text),
    )
    return job, ""
