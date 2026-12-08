from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from .models import (
    AccountInfo,
    Category,
    LiveStream,
    LoginResponse,
    ServerInfo,
    ShortEpgEntry,
)


class XtreamError(RuntimeError):
    pass


@dataclass(frozen=True)
class XtreamCredentials:
    base_url: str
    username: str
    password: str

    def normalized_base_url(self) -> str:
        return self.base_url.rstrip("/")


def build_stream_url(
    creds: XtreamCredentials, stream_id: int, ext: str = "ts"
) -> str:
    """Pure URL builder; no HTTP client needed."""
    u = quote(creds.username, safe="")
    p = quote(creds.password, safe="")
    return f"{creds.normalized_base_url()}/live/{u}/{p}/{stream_id}.{ext}"


def _to_int(v: Any, default: int = 0) -> int:
    if v is None or v == "":
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _to_optional_int(v: Any) -> int | None:
    # Xtream uses "" / null / "0" as "no value" in many fields.
    if v is None or v == "" or v == "0" or v == 0:
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _to_str_or_none(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s if s else None


def _decode_b64_or_passthrough(v: str) -> str:
    if not v:
        return ""
    try:
        decoded = base64.b64decode(v, validate=True)
        return decoded.decode("utf-8", errors="replace")
    except (ValueError, UnicodeDecodeError):
        return v


class XtreamClient:
    def __init__(
        self,
        creds: XtreamCredentials,
        *,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self._creds = creds
        self._http = client or httpx.Client(
            base_url=creds.normalized_base_url(),
            timeout=timeout,
            follow_redirects=True,
            # Some providers reset connections from script-like agents
            # (python-httpx, curl), so identify as a media player.
            headers={"User-Agent": "VLC/3.0.20 LibVLC/3.0.20"},
        )
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._http.close()

    def __enter__(self) -> XtreamClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _player_api(self, *, action: str | None = None, **params: Any) -> Any:
        q: dict[str, str] = {
            "username": self._creds.username,
            "password": self._creds.password,
        }
        if action is not None:
            q["action"] = action
        for k, v in params.items():
            if v is not None:
                q[k] = str(v)
        r = self._http.get("/player_api.php", params=q)
        r.raise_for_status()
        return r.json()

    def login(self) -> LoginResponse:
        data = self._player_api()
        if not isinstance(data, dict):
            raise XtreamError(f"unexpected login response: {type(data).__name__}")
        user = data.get("user_info") or {}
        server = data.get("server_info") or {}

        if str(user.get("auth", "0")) != "1":
            raise XtreamError(
                f"authentication failed: {user.get('message', 'unknown reason')}"
            )

        return LoginResponse(
            server=ServerInfo(
                base_url=self._creds.normalized_base_url(),
                port=_to_int(server.get("port"), 80),
            ),
            account=AccountInfo(
                username=str(user.get("username", self._creds.username)),
                status=str(user.get("status", "Unknown")),
                expires_at=_to_optional_int(user.get("exp_date")),
                is_trial=str(user.get("is_trial", "0")) == "1",
                active_connections=_to_int(user.get("active_cons")),
                max_connections=_to_int(user.get("max_connections")),
            ),
        )

    def get_live_categories(self) -> list[Category]:
        data = self._player_api(action="get_live_categories")
        if not isinstance(data, list):
            raise XtreamError(
                f"expected list of categories, got {type(data).__name__}"
            )
        out: list[Category] = []
        for c in data:
            if not isinstance(c, dict):
                continue
            out.append(
                Category(
                    id=str(c.get("category_id", "")),
                    name=str(c.get("category_name", "")),
                    parent_id=_to_int(c.get("parent_id")),
                )
            )
        return out

    def get_live_streams(self, category_id: str | None = None) -> list[LiveStream]:
        kwargs: dict[str, Any] = {"action": "get_live_streams"}
        if category_id is not None:
            kwargs["category_id"] = category_id
        data = self._player_api(**kwargs)
        if not isinstance(data, list):
            raise XtreamError(
                f"expected list of streams, got {type(data).__name__}"
            )
        out: list[LiveStream] = []
        for s in data:
            if not isinstance(s, dict):
                continue
            sid = _to_optional_int(s.get("stream_id"))
            if sid is None:
                continue
            out.append(
                LiveStream(
                    stream_id=sid,
                    name=str(s.get("name", "")),
                    category_id=_to_str_or_none(s.get("category_id")),
                    epg_channel_id=_to_str_or_none(s.get("epg_channel_id")),
                    logo_url=_to_str_or_none(s.get("stream_icon")),
                    added_utc=_to_optional_int(s.get("added")),
                    is_adult=str(s.get("is_adult", "0")) == "1",
                    archive_duration_hours=_to_int(s.get("tv_archive_duration")),
                )
            )
        return out

    def get_short_epg(self, stream_id: int, limit: int = 4) -> list[ShortEpgEntry]:
        data = self._player_api(
            action="get_short_epg",
            stream_id=stream_id,
            limit=limit,
        )
        if not isinstance(data, dict):
            return []
        listings = data.get("epg_listings") or []
        if not isinstance(listings, list):
            return []
        out: list[ShortEpgEntry] = []
        for e in listings:
            if not isinstance(e, dict):
                continue
            start = _to_optional_int(e.get("start_timestamp"))
            stop = _to_optional_int(e.get("stop_timestamp"))
            if start is None or stop is None:
                continue
            out.append(
                ShortEpgEntry(
                    title=_decode_b64_or_passthrough(str(e.get("title", ""))),
                    description=_decode_b64_or_passthrough(
                        str(e.get("description", ""))
                    ),
                    start_utc=start,
                    stop_utc=stop,
                )
            )
        return out

    def build_stream_url(self, stream_id: int, ext: str = "ts") -> str:
        return build_stream_url(self._creds, stream_id, ext)

    def xmltv_url(self) -> str:
        u = quote(self._creds.username, safe="")
        p = quote(self._creds.password, safe="")
        return (
            f"{self._creds.normalized_base_url()}/xmltv.php"
            f"?username={u}&password={p}"
        )

    def stream_xmltv(self, dest_path: str) -> int:
        """Stream the provider's XMLTV feed to disk. Returns bytes written."""
        url = self.xmltv_url()
        total = 0
        with self._http.stream("GET", url) as r:
            r.raise_for_status()
            with open(dest_path, "wb") as f:
                for chunk in r.iter_bytes(chunk_size=64 * 1024):
                    f.write(chunk)
                    total += len(chunk)
        return total
