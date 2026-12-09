# 配置读取：.env 管机器和密钥，config.toml 管使用偏好

import logging
import os
import shutil
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

log = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]  # 往上三层 = 仓库根
CONFIG_PATH = REPO_ROOT / "config.toml"
CONFIG_EXAMPLE_PATH = REPO_ROOT / "config.toml.example"
ROLES_DIR = REPO_ROOT / "roles"
DEFAULT_GATEWAY_WS_URL = "ws://127.0.0.1:3001/"
LOG_LEVELS = ("info", "debug")
GROUP_REPLY_MODES = ("at", "all")
CONFIG_CHECK_INTERVAL_S = 1.0
LEGACY_MEDIA_KEYS = {
    "include_video": "media_forward.video.include",
    "include_cover": "media_forward.video.cover",
    "include_images": "media_forward.images.include",
    "forward": "media_forward.video / images / text / audio 各自的 forward",
    "forward_video": "media_forward.video.forward",
    "forward_images": "media_forward.images.forward",
}


@dataclass(frozen=True)
class GeneralConfig:
    character: str = "default"  # 角色卡目录名，对应 roles/<id>/
    log_level: str = "info"  # info / debug


@dataclass(frozen=True)
class VideoConfig:
    include: bool = True  # 发不发视频本体
    cover: bool = True  # 发不发封面（只有视频有封面节点）
    forward: bool = True  # true = 打包成一条聊天记录；false = 逐条单独发


@dataclass(frozen=True)
class ImagesConfig:
    include: bool = True  # 发不发图集里的图片
    forward: bool = True


@dataclass(frozen=True)
class TextConfig:
    include: bool = True  # 发不发正文（关掉只剩文字卡）
    forward: bool = True


@dataclass(frozen=True)
class AudioConfig:
    include: bool = True  # 发不发语音（关掉只剩文字卡）
    forward: bool = True


@dataclass(frozen=True)
class MediaForwardConfig:
    enabled: bool = True
    video: VideoConfig = field(default_factory=VideoConfig)
    images: ImagesConfig = field(default_factory=ImagesConfig)
    text: TextConfig = field(default_factory=TextConfig)
    audio: AudioConfig = field(default_factory=AudioConfig)
    show_card: bool = True  # 发不发文字卡片（标题 / 时长 / 链接那张）
    show_author: bool = True
    show_duration: bool = True
    show_link: bool = True
    dedupe_seconds: int = 300
    parse_timeout_seconds: float = 10.0
    download_timeout_seconds: float = 20.0
    notify_while_parsing: bool = True
    quote: bool = True
    download_dir: str = ".tmp/video"


@dataclass(frozen=True)
class PrivateConfig:
    enabled: bool = True  # 私聊总开关
    allow_owner: bool = True  # 主人始终放行，号在 .env 的 OWNER_UIN
    allowed: tuple[int, ...] = ()  # 主人之外还放谁，空 = 只回主人


@dataclass(frozen=True)
class GroupConfig:
    enabled: bool = True  # 群聊总开关
    allowed: tuple[int, ...] = ()  # 群号白名单，空 = 谁都不放
    reply: str = "at"  # at / all


@dataclass(frozen=True)
class RoleCard:
    id: str = "default"
    name: str = "qq-pet"
    persona: str = ""
    wording: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class EnvConfig:
    pet_uin: int
    owner_uin: int
    ws_token: str
    gateway_ws_url: str = DEFAULT_GATEWAY_WS_URL
    config_path: Path = CONFIG_PATH


@dataclass(frozen=True)
class Settings:
    env: EnvConfig
    general: GeneralConfig = field(default_factory=GeneralConfig)
    media_forward: MediaForwardConfig = field(default_factory=MediaForwardConfig)
    role: RoleCard = field(default_factory=RoleCard)
    private: PrivateConfig = field(default_factory=PrivateConfig)
    group: GroupConfig = field(default_factory=GroupConfig)


def _to_bool(value: object) -> bool:
    # 严格判布尔，字符串 "true" 也算类型不对
    if not isinstance(value, bool):
        raise TypeError(f"不是布尔值：{value!r}")
    return value


def _to_str(value: object) -> str:
    # 只收字符串
    if not isinstance(value, str):
        raise TypeError(f"不是字符串：{value!r}")
    return value


def _to_lower_str(value: object) -> str:
    # 转小写，给枚举项用
    return _to_str(value).lower()


def _to_int(value: object) -> int:
    # 布尔不算整数，字符串数字可以转
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"不是整数：{value!r}")
    return int(value)


def _to_float(value: object) -> float:
    # 同上，转成浮点
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"不是数字：{value!r}")
    return float(value)


def _load_toml(path: Path) -> dict | None:
    # 读 toml：{} = 文件不在；None = 读坏或解析失败
    try:
        content = path.read_text(encoding="utf-8")
        return tomllib.loads(content)
    except FileNotFoundError:
        return {}
    except OSError as e:
        log.warning("配置文件 %s 读取失败：%s", path, e)
        return None
    except tomllib.TOMLDecodeError as e:
        log.warning("配置文件 %s 解析失败：%s", path, e)
        return None


def _section(data: dict, name: str) -> dict:
    # 取配置段，不是表就当空段
    value = data.get(name)
    if isinstance(value, dict):
        return value
    if value is not None:
        log.warning("配置段 [%s] 不是表，已忽略", name)
    return {}


def _pick(raw: dict, key: str, default, *, cast, enum=None, check=None):
    # 取一项配置：类型不对或值不合法都退回默认并 warn
    if key not in raw:
        return default
    value = raw[key]
    try:
        value = cast(value)
    except TypeError, ValueError:
        log.warning("配置项 %s 类型不对（%r），改用默认值 %r", key, raw[key], default)
        return default
    if enum is not None and value not in enum:
        log.warning("配置项 %s 不在 %s 内（%r），改用默认值 %r", key, enum, value, default)
        return default
    if check is not None and not check(value):
        log.warning("配置项 %s 的值 %r 不合法，改用默认值 %r", key, value, default)
        return default
    return value


def _to_int_tuple(value: object) -> tuple[int, ...]:
    # 白名单转整数元组，坏的项跳过
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)):
        log.warning("白名单不是数组（%r），按空处理", value)
        return ()
    numbers: list[int] = []
    for item in value:
        try:
            numbers.append(int(item))
        except TypeError, ValueError:
            log.warning("白名单里有非整数（%r），已跳过", item)
    return tuple(numbers)


def _required_str(key: str) -> str:
    # 必填项：缺了就退出程序
    value = (os.environ.get(key) or "").strip()
    if not value:
        raise SystemExit(f"{key} 没有配置，请在 .env 中设置")
    return value


def _required_int(key: str) -> int:
    # 必填的号，必须是整数
    raw = _required_str(key)
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{key} 不是整数：{raw!r}") from None


def _load_role_card(character_id: str) -> RoleCard:
    # 读 roles/<id>/ 下的人格与话术池
    card_dir = ROLES_DIR / character_id
    if not card_dir.is_dir():
        log.warning("角色卡目录不存在：%s（使用默认名与内置话术）", card_dir)
        return RoleCard(id=character_id)

    persona = ""
    persona_path = card_dir / "persona.md"
    if persona_path.is_file():
        try:
            persona = persona_path.read_text(encoding="utf-8").strip()
        except OSError as e:
            log.warning("读取 %s 失败：%s", persona_path, e)

    card = _load_toml(card_dir / "card.toml") or {}
    wording: dict[str, tuple[str, ...]] = {}
    raw_wording = card.get("wording")
    if isinstance(raw_wording, dict):
        for key, value in raw_wording.items():
            candidates = [value] if isinstance(value, str) else value
            if not isinstance(candidates, (list, tuple)):
                log.warning("话术 %s 不是数组（%r），已跳过", key, value)
                continue
            lines = tuple(str(item).strip() for item in candidates if str(item).strip())
            if lines:
                wording[str(key)] = lines
    elif raw_wording is not None:
        log.warning("card.toml 的 [wording] 不是表，已忽略")

    return RoleCard(
        id=character_id,
        name=_pick(card, "name", "qq-pet", cast=_to_str),
        persona=persona,
        wording=wording,
    )


def _load_env() -> EnvConfig:
    # 读 .env，只有这里碰环境变量
    load_dotenv()
    raw_config = os.environ.get("QQ_PET_CONFIG") or ""
    return EnvConfig(
        pet_uin=_required_int("PET_UIN"),
        owner_uin=_required_int("OWNER_UIN"),
        ws_token=_required_str("PET_WS_TOKEN"),
        gateway_ws_url=os.environ.get("GATEWAY_WS_URL") or DEFAULT_GATEWAY_WS_URL,
        config_path=Path(raw_config).expanduser() if raw_config else CONFIG_PATH,
    )


def _load_general(raw: dict) -> GeneralConfig:
    # [general] 段
    default = GeneralConfig()
    return GeneralConfig(
        character=_pick(raw, "character", default.character, cast=_to_str),
        log_level=_pick(raw, "log_level", default.log_level, cast=_to_lower_str, enum=LOG_LEVELS),
    )


def _load_video(raw: dict) -> VideoConfig:
    # [media_forward.video] 段
    default = VideoConfig()
    return VideoConfig(
        include=_pick(raw, "include", default.include, cast=_to_bool),
        cover=_pick(raw, "cover", default.cover, cast=_to_bool),
        forward=_pick(raw, "forward", default.forward, cast=_to_bool),
    )


def _load_images(raw: dict) -> ImagesConfig:
    # [media_forward.images] 段
    default = ImagesConfig()
    return ImagesConfig(
        include=_pick(raw, "include", default.include, cast=_to_bool),
        forward=_pick(raw, "forward", default.forward, cast=_to_bool),
    )


def _load_text(raw: dict) -> TextConfig:
    # [media_forward.text] 段
    default = TextConfig()
    return TextConfig(
        include=_pick(raw, "include", default.include, cast=_to_bool),
        forward=_pick(raw, "forward", default.forward, cast=_to_bool),
    )


def _load_audio(raw: dict) -> AudioConfig:
    # [media_forward.audio] 段
    default = AudioConfig()
    return AudioConfig(
        include=_pick(raw, "include", default.include, cast=_to_bool),
        forward=_pick(raw, "forward", default.forward, cast=_to_bool),
    )


def _warn_legacy_keys(raw: dict) -> None:
    # 平铺老键已迁进子表，值被忽略但要说出来
    for old, new in LEGACY_MEDIA_KEYS.items():
        if old in raw:
            log.warning("配置项 %s 已迁移为 %s，当前值被忽略", old, new)


def _load_media_forward(raw: dict) -> MediaForwardConfig:
    # [media_forward] 段：全局键 + video / images / text / audio 四个子表
    default = MediaForwardConfig()
    _warn_legacy_keys(raw)
    return MediaForwardConfig(
        enabled=_pick(raw, "enabled", default.enabled, cast=_to_bool),
        video=_load_video(_section(raw, "video")),
        images=_load_images(_section(raw, "images")),
        text=_load_text(_section(raw, "text")),
        audio=_load_audio(_section(raw, "audio")),
        show_card=_pick(raw, "show_card", default.show_card, cast=_to_bool),
        show_author=_pick(raw, "show_author", default.show_author, cast=_to_bool),
        show_duration=_pick(raw, "show_duration", default.show_duration, cast=_to_bool),
        show_link=_pick(raw, "show_link", default.show_link, cast=_to_bool),
        dedupe_seconds=_pick(
            raw,
            "dedupe_seconds",
            default.dedupe_seconds,
            cast=_to_int,
            check=lambda value: value >= 0,
        ),
        parse_timeout_seconds=_pick(
            raw,
            "parse_timeout_seconds",
            default.parse_timeout_seconds,
            cast=_to_float,
            check=lambda value: value > 0,
        ),
        download_timeout_seconds=_pick(
            raw,
            "download_timeout_seconds",
            default.download_timeout_seconds,
            cast=_to_float,
            check=lambda value: value > 0,
        ),
        notify_while_parsing=_pick(
            raw, "notify_while_parsing", default.notify_while_parsing, cast=_to_bool
        ),
        quote=_pick(raw, "quote", default.quote, cast=_to_bool),
        download_dir=_pick(raw, "download_dir", default.download_dir, cast=_to_str),
    )


def _load_private(raw: dict) -> PrivateConfig:
    # [private] 段
    default = PrivateConfig()
    return PrivateConfig(
        enabled=_pick(raw, "enabled", default.enabled, cast=_to_bool),
        allow_owner=_pick(raw, "allow_owner", default.allow_owner, cast=_to_bool),
        allowed=_to_int_tuple(raw.get("allowed")),
    )


def _load_group(raw: dict) -> GroupConfig:
    # [group] 段
    default = GroupConfig()
    return GroupConfig(
        enabled=_pick(raw, "enabled", default.enabled, cast=_to_bool),
        allowed=_to_int_tuple(raw.get("allowed")),
        reply=_pick(raw, "reply", default.reply, cast=_to_lower_str, enum=GROUP_REPLY_MODES),
    )


def _ensure_config_file(path: Path) -> None:
    # 首次启动时从模板复制出 config.toml
    if path.exists() or path != CONFIG_PATH or not CONFIG_EXAMPLE_PATH.is_file():
        return
    try:
        shutil.copyfile(CONFIG_EXAMPLE_PATH, path)
    except OSError as exc:
        log.warning("生成 config.toml 失败：%s", exc)
        return
    log.info("已从 config.toml.example 生成 config.toml（默认只回主人，群白名单为空）")


def _settings_from(env: EnvConfig, data: dict) -> Settings:
    # 把 toml 内容拼成 Settings，不碰 IO
    general = _load_general(_section(data, "general"))
    return Settings(
        env=env,
        general=general,
        media_forward=_load_media_forward(_section(data, "media_forward")),
        private=_load_private(_section(data, "private")),
        group=_load_group(_section(data, "group")),
        role=_load_role_card(general.character),
    )


def reload_settings(env: EnvConfig) -> Settings | None:
    # 重读配置：读不到或解析坏都返回 None，让调用方保留旧值
    data = _load_toml(env.config_path)
    if data is None:
        return None
    if not data and not env.config_path.is_file():
        log.warning("配置文件 %s 已不存在，保留旧配置", env.config_path)
        return None
    return _settings_from(env, data)


def load_settings() -> Settings:
    # 启动时读一次：.env + 建文件 + config.toml
    env = _load_env()
    _ensure_config_file(env.config_path)
    if not env.config_path.exists():
        log.info("未找到 %s，使用默认值；想启用群聊请复制 config.toml.example", env.config_path)
    return _settings_from(env, _load_toml(env.config_path) or {})


Snapshot = tuple[tuple[int, int] | None, ...]


def _snapshot(path: Path) -> tuple[int, int] | None:
    # 一个文件的 (mtime_ns, size)；不存在或读不了记 None
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size



def _watched_paths(settings: Settings) -> list[Path]:
    # 要盯的三份：config.toml + 当前角色卡的 card.toml / persona.md
    return [
        settings.env.config_path,
        ROLES_DIR / settings.general.character / "card.toml",
        ROLES_DIR / settings.general.character / "persona.md",
    ]


class ConfigLoader:
    def __init__(
        self, env: EnvConfig, initial: Settings, *, interval_s: float = CONFIG_CHECK_INTERVAL_S
    ) -> None:
        # 存初始配置与三个状态：上次成功快照、上次失败快照、下次检查时间
        self._env = env
        self._settings = initial
        self._interval_s = interval_s
        self._snapshot: Snapshot = self._take_snapshot()
        self._failed_snapshot: Snapshot | None = None
        self._next_check = 0.0


    @property
    def settings(self) -> Settings:
        # 当前生效的配置
        return self._settings

    def _take_snapshot(self) -> Snapshot:
        # 按当前配置算出要盯的路径，取三份快照
        paths = _watched_paths(self._settings)
        return tuple(_snapshot(path) for path in paths)

    def maybe_reload(self) -> Settings | None:
        # 节流 → 比快照 → 重读；失败只记一次，旧值继续用
        now = time.monotonic()
        if now < self._next_check:
            return None
        self._next_check = now + self._interval_s
        new_snapshot = self._take_snapshot()
        if new_snapshot == self._snapshot:
            return None
        if new_snapshot == self._failed_snapshot:
            return None
        new_settings = reload_settings(self._env)
        if new_settings is None:
            self._failed_snapshot = new_snapshot
            return None
        self._snapshot = new_snapshot
        self._failed_snapshot = None
        self._settings = new_settings
        return new_settings

