from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ServerInfo:
    base_url: str
    port: int


@dataclass(frozen=True)
class AccountInfo:
    username: str
    status: str
    expires_at: int | None
    is_trial: bool
    active_connections: int
    max_connections: int


@dataclass(frozen=True)
class LoginResponse:
    server: ServerInfo
    account: AccountInfo


@dataclass(frozen=True)
class Category:
    id: str
    name: str
    parent_id: int


@dataclass(frozen=True)
class LiveStream:
    stream_id: int
    name: str
    category_id: str | None
    epg_channel_id: str | None
    logo_url: str | None
    added_utc: int | None
    is_adult: bool
    archive_duration_hours: int


@dataclass(frozen=True)
class ShortEpgEntry:
    title: str
    description: str
    start_utc: int
    stop_utc: int
