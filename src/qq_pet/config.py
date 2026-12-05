# 配置读取：.env 管机器和密钥，config.toml 管使用偏好

import logging
import os
import shutil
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


@dataclass(frozen=True)
class GeneralConfig:
    character: str = "default"  # 角色卡目录名，对应 roles/<id>/
    log_level: str = "info"  # info / debug


@dataclass(frozen=True)
class MediaForwardConfig:
    enabled: bool = True
    include_video: bool = True
    include_cover: bool = True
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
    if not isinstance(value, bool):
        raise TypeError(f"不是布尔值：{value!r}")
    return value


def _to_str(value: object) -> str:
    if not isinstance(value, str):
        raise TypeError(f"不是字符串：{value!r}")
    return value


def _to_lower_str(value: object) -> str:
    return _to_str(value).lower()


def _to_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"不是整数：{value!r}")
    return int(value)


def _to_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError(f"不是数字：{value!r}")
    return float(value)


def _load_toml(path: Path) -> dict | None:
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
    value = data.get(name)
    if isinstance(value, dict):
        return value
    if value is not None:
        log.warning("配置段 [%s] 不是表，已忽略", name)
    return {}


def _pick(raw: dict, key: str, default, *, cast, enum=None, check=None):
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
    value = (os.environ.get(key) or "").strip()
    if not value:
        raise SystemExit(f"{key} 没有配置，请在 .env 中设置")
    return value


def _required_int(key: str) -> int:
    raw = _required_str(key)
    try:
        return int(raw)
    except ValueError:
        raise SystemExit(f"{key} 不是整数：{raw!r}") from None


def _load_role_card(character_id: str) -> RoleCard:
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
    default = GeneralConfig()
    return GeneralConfig(
        character=_pick(raw, "character", default.character, cast=_to_str),
        log_level=_pick(raw, "log_level", default.log_level, cast=_to_lower_str, enum=LOG_LEVELS),
    )


def _load_media_forward(raw: dict) -> MediaForwardConfig:
    default = MediaForwardConfig()
    return MediaForwardConfig(
        enabled=_pick(raw, "enabled", default.enabled, cast=_to_bool),
        include_video=_pick(raw, "include_video", default.include_video, cast=_to_bool),
        include_cover=_pick(raw, "include_cover", default.include_cover, cast=_to_bool),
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
    default = PrivateConfig()
    return PrivateConfig(
        enabled=_pick(raw, "enabled", default.enabled, cast=_to_bool),
        allow_owner=_pick(raw, "allow_owner", default.allow_owner, cast=_to_bool),
        allowed=_to_int_tuple(raw.get("allowed")),
    )


def _load_group(raw: dict) -> GroupConfig:
    default = GroupConfig()
    return GroupConfig(
        enabled=_pick(raw, "enabled", default.enabled, cast=_to_bool),
        allowed=_to_int_tuple(raw.get("allowed")),
        reply=_pick(raw, "reply", default.reply, cast=_to_lower_str, enum=GROUP_REPLY_MODES),
    )


def _ensure_config_file(path: Path) -> None:
    if path.exists() or path != CONFIG_PATH or not CONFIG_EXAMPLE_PATH.is_file():
        return
    try:
        shutil.copyfile(CONFIG_EXAMPLE_PATH, path)
    except OSError as exc:
        log.warning("生成 config.toml 失败：%s", exc)
        return
    log.info("已从 config.toml.example 生成 config.toml（默认只回主人，群白名单为空）")


def load_settings() -> Settings:
    env = _load_env()
    _ensure_config_file(env.config_path)
    if not env.config_path.exists():
        log.info("未找到 %s，使用默认值；想启用群聊请复制 config.toml.example", env.config_path)
    data = _load_toml(env.config_path) or {}
    general = _load_general(_section(data, "general"))
    return Settings(
        env=env,
        general=general,
        media_forward=_load_media_forward(_section(data, "media_forward")),
        private=_load_private(_section(data, "private")),
        group=_load_group(_section(data, "group")),
        role=_load_role_card(general.character),
    )


# 后续要加（现在用不到，先不写）：
#   VideoForwardConfig —— 视频线那 12 个键，等 video_forward.py 出现
#   ConfigLoader —— 热重载，比 mtime，重读失败保留旧值
#   RoleCard —— roles/<id>/persona.md + card.toml，等 forward.py 要 nickname
