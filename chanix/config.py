from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .api.xtream_client import XtreamCredentials


CONFIG_VERSION = 2
APP_DIR_NAME = "chanix"


@dataclass(frozen=True)
class IptvProfile:
    name: str
    credentials: XtreamCredentials
    db_path: Path | None = None
    enabled: bool = True


@dataclass(frozen=True)
class UiConfig:
    theme: str = "dark"
    splitter_sizes: list[int] = field(default_factory=lambda: [180, 220, 520, 360])
    reorder_jump_size: int = 10


@dataclass(frozen=True)
class PlaybackConfig:
    show_mpv_info_key: str = "i"
    info_osd_duration_ms: int = 10_000


@dataclass(frozen=True)
class RefreshConfig:
    startup_delay_ms: int = 3_000
    program_poll_ms: int = 60_000


@dataclass(frozen=True)
class AppConfig:
    active_profile: str | None
    profiles: dict[str, IptvProfile]
    version: int = CONFIG_VERSION
    profile_order: list[str] = field(default_factory=list)
    ui: UiConfig = field(default_factory=UiConfig)
    playback: PlaybackConfig = field(default_factory=PlaybackConfig)
    refresh: RefreshConfig = field(default_factory=RefreshConfig)


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / ".config" / APP_DIR_NAME


def config_path() -> Path:
    return config_dir() / "config.json"


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / ".local" / "share" / APP_DIR_NAME


def load_dotenv(path: Path = Path(".env")) -> None:
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        if "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), val)


def load_app_config(path: Path | None = None) -> AppConfig:
    cfg_path = path or config_path()
    if not cfg_path.is_file():
        return AppConfig(active_profile=None, profiles={})

    raw = json.loads(cfg_path.read_text())
    if not isinstance(raw, dict):
        raise ValueError(f"invalid config file: {cfg_path}")

    active_raw = raw.get("active_profile")
    active = active_raw if isinstance(active_raw, str) else None
    profiles_raw = raw.get("profiles", [])
    if not isinstance(profiles_raw, list):
        raise ValueError(f"invalid profiles in config file: {cfg_path}")

    profiles: dict[str, IptvProfile] = {}
    for item in profiles_raw:
        if not isinstance(item, dict):
            continue
        profile = _profile_from_json(item)
        profiles[profile.name] = profile

    if active is None and profiles:
        active = next(iter(profiles))
    profile_order = _normalize_profile_order(raw.get("profile_order"), profiles)

    return AppConfig(
        version=_int_value(raw.get("version"), CONFIG_VERSION),
        active_profile=active,
        profiles=profiles,
        profile_order=profile_order,
        ui=_ui_config_from_json(raw.get("ui")),
        playback=_playback_config_from_json(raw.get("playback")),
        refresh=_refresh_config_from_json(raw.get("refresh")),
    )


def save_app_config(config: AppConfig, path: Path | None = None) -> None:
    cfg_path = path or config_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": config.version,
        "active_profile": config.active_profile,
        "profile_order": ordered_profile_names(config),
        "profiles": [_profile_to_json(p) for p in ordered_profiles(config)],
        "ui": _ui_config_to_json(config.ui),
        "playback": _playback_config_to_json(config.playback),
        "refresh": _refresh_config_to_json(config.refresh),
    }
    cfg_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def upsert_profile(
    config: AppConfig,
    profile: IptvProfile,
    *,
    make_active: bool = True,
) -> AppConfig:
    profiles = dict(config.profiles)
    is_new = profile.name not in profiles
    profiles[profile.name] = profile
    active = profile.name if make_active else config.active_profile
    if active is None:
        active = profile.name
    profile_order = _normalize_profile_order(config.profile_order, profiles)
    if is_new and profile.name not in profile_order:
        profile_order.append(profile.name)
    return AppConfig(
        version=config.version,
        active_profile=active,
        profiles=profiles,
        profile_order=profile_order,
        ui=config.ui,
        playback=config.playback,
        refresh=config.refresh,
    )


def delete_profile(config: AppConfig, name: str) -> AppConfig:
    profiles = dict(config.profiles)
    profiles.pop(name, None)
    active = config.active_profile
    if active == name:
        active = next(iter(profiles), None)
    return AppConfig(
        version=config.version,
        active_profile=active,
        profiles=profiles,
        profile_order=_normalize_profile_order(config.profile_order, profiles),
        ui=config.ui,
        playback=config.playback,
        refresh=config.refresh,
    )


def set_active_profile(config: AppConfig, name: str | None) -> AppConfig:
    active = name if name in config.profiles or name is None else config.active_profile
    return AppConfig(
        version=config.version,
        active_profile=active,
        profiles=dict(config.profiles),
        profile_order=_normalize_profile_order(config.profile_order, config.profiles),
        ui=config.ui,
        playback=config.playback,
        refresh=config.refresh,
    )


def set_ui_config(config: AppConfig, ui: UiConfig) -> AppConfig:
    return AppConfig(
        version=config.version,
        active_profile=config.active_profile,
        profiles=dict(config.profiles),
        profile_order=list(config.profile_order),
        ui=ui,
        playback=config.playback,
        refresh=config.refresh,
    )


def set_playback_config(config: AppConfig, playback: PlaybackConfig) -> AppConfig:
    return AppConfig(
        version=config.version,
        active_profile=config.active_profile,
        profiles=dict(config.profiles),
        profile_order=list(config.profile_order),
        ui=config.ui,
        playback=playback,
        refresh=config.refresh,
    )


def set_refresh_config(config: AppConfig, refresh: RefreshConfig) -> AppConfig:
    return AppConfig(
        version=config.version,
        active_profile=config.active_profile,
        profiles=dict(config.profiles),
        profile_order=list(config.profile_order),
        ui=config.ui,
        playback=config.playback,
        refresh=refresh,
    )


def active_profile(config: AppConfig, name: str | None = None) -> IptvProfile | None:
    selected = name or config.active_profile
    if selected is None:
        return None
    return config.profiles.get(selected)


def ordered_profile_names(config: AppConfig) -> list[str]:
    return _normalize_profile_order(config.profile_order, config.profiles)


def ordered_profiles(config: AppConfig) -> list[IptvProfile]:
    return [config.profiles[name] for name in ordered_profile_names(config)]


def reorder_profile(config: AppConfig, name: str, direction: int) -> AppConfig:
    order = ordered_profile_names(config)
    if name not in order:
        return config
    idx = order.index(name)
    new_idx = idx + direction
    if not (0 <= new_idx < len(order)):
        return config
    order[idx], order[new_idx] = order[new_idx], order[idx]
    return AppConfig(
        version=config.version,
        active_profile=config.active_profile,
        profiles=dict(config.profiles),
        profile_order=order,
        ui=config.ui,
        playback=config.playback,
        refresh=config.refresh,
    )


def default_profile_db_path(profile_name: str) -> Path:
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "-", profile_name).strip(".-")
    safe_name = safe_name or "default"
    return data_dir() / f"{safe_name}.sqlite"


def profile_db_path(profile: IptvProfile) -> Path:
    return profile.db_path or default_profile_db_path(profile.name)


def load_profile(name: str | None = None) -> IptvProfile | None:
    config = load_app_config()
    profile = active_profile(config, name)
    if profile is not None:
        return profile
    if name is not None:
        return None
    creds = load_credentials_from_env()
    if creds is None:
        return None
    return IptvProfile(name="env", credentials=creds)


def load_credentials(name: str | None = None) -> XtreamCredentials | None:
    profile = load_profile(name)
    if profile is None:
        return None
    return profile.credentials


def load_credentials_from_env() -> XtreamCredentials | None:
    load_dotenv()
    host = os.environ.get("IPTV_HOST", "").strip()
    user = os.environ.get("IPTV_USER", "").strip()
    pwd = os.environ.get("IPTV_PASS", "").strip()
    if not (host and user and pwd):
        return None
    return XtreamCredentials(base_url=host, username=user, password=pwd)


def _profile_from_json(raw: dict[str, Any]) -> IptvProfile:
    values = (raw.get("name"), raw.get("host"), raw.get("username"), raw.get("password"))
    if not all(isinstance(v, str) and v for v in values):
        raise ValueError("profile requires name, host, username, and password")
    name, host, user, pwd = (str(v) for v in values)

    db_raw = raw.get("db_path")
    db_path = Path(db_raw).expanduser() if isinstance(db_raw, str) and db_raw else None
    enabled = raw.get("enabled")
    return IptvProfile(
        name=name,
        credentials=XtreamCredentials(base_url=host, username=user, password=pwd),
        db_path=db_path,
        enabled=enabled if isinstance(enabled, bool) else True,
    )


def _profile_to_json(profile: IptvProfile) -> dict[str, str | bool | None]:
    return {
        "name": profile.name,
        "host": profile.credentials.base_url,
        "username": profile.credentials.username,
        "password": profile.credentials.password,
        "db_path": str(profile.db_path) if profile.db_path is not None else None,
        "enabled": profile.enabled,
    }


def _ui_config_from_json(raw: Any) -> UiConfig:
    data = raw if isinstance(raw, dict) else {}
    splitter = data.get("splitter_sizes")
    if not isinstance(splitter, list) or not all(isinstance(v, int) for v in splitter):
        splitter = UiConfig().splitter_sizes
    theme = data.get("theme")
    return UiConfig(
        theme=theme if isinstance(theme, str) and theme else "dark",
        splitter_sizes=list(splitter),
        reorder_jump_size=_int_value(data.get("reorder_jump_size"), 10),
    )


def _playback_config_from_json(raw: Any) -> PlaybackConfig:
    data = raw if isinstance(raw, dict) else {}
    key = data.get("show_mpv_info_key")
    duration = data.get("info_osd_duration_ms")
    return PlaybackConfig(
        show_mpv_info_key=key if isinstance(key, str) and key else "i",
        info_osd_duration_ms=_int_value(duration, 10_000),
    )


def _refresh_config_from_json(raw: Any) -> RefreshConfig:
    data = raw if isinstance(raw, dict) else {}
    startup = data.get("startup_delay_ms")
    poll = data.get("program_poll_ms")
    return RefreshConfig(
        startup_delay_ms=_int_value(startup, 3_000),
        program_poll_ms=_int_value(poll, 60_000),
    )


def _ui_config_to_json(config: UiConfig) -> dict[str, object]:
    return {
        "theme": config.theme,
        "splitter_sizes": list(config.splitter_sizes),
        "reorder_jump_size": config.reorder_jump_size,
    }


def _playback_config_to_json(config: PlaybackConfig) -> dict[str, object]:
    return {
        "show_mpv_info_key": config.show_mpv_info_key,
        "info_osd_duration_ms": config.info_osd_duration_ms,
    }


def _refresh_config_to_json(config: RefreshConfig) -> dict[str, object]:
    return {
        "startup_delay_ms": config.startup_delay_ms,
        "program_poll_ms": config.program_poll_ms,
    }


def _int_value(value: Any, default: int) -> int:
    return value if isinstance(value, int) and value > 0 else default


def _normalize_profile_order(raw: Any, profiles: dict[str, IptvProfile]) -> list[str]:
    order: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str) and item in profiles and item not in order:
                order.append(item)
    for name in profiles:
        if name not in order:
            order.append(name)
    return order
