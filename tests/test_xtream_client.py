from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest

from chanix.api.xtream_client import (
    XtreamClient,
    XtreamCredentials,
    XtreamError,
)


def _client(handler) -> XtreamClient:  # type: ignore[no-untyped-def]
    creds = XtreamCredentials(
        base_url="http://example.test:8080",
        username="user",
        password="pass",
    )
    transport = httpx.MockTransport(handler)
    http = httpx.Client(
        base_url=creds.normalized_base_url(),
        transport=transport,
    )
    return XtreamClient(creds, client=http)


def test_login_parses_account(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["url"] = str(req.url)
        return httpx.Response(
            200,
            json={
                "user_info": {
                    "username": "user",
                    "auth": 1,
                    "status": "Active",
                    "exp_date": "1781912577",
                    "is_trial": "0",
                    "active_cons": "0",
                    "max_connections": "2",
                },
                "server_info": {"port": "8080"},
            },
        )

    with _client(handler) as c:
        login = c.login()

    assert "username=user" in captured["url"]
    assert "password=pass" in captured["url"]
    assert login.account.username == "user"
    assert login.account.status == "Active"
    assert login.account.expires_at == 1781912577
    assert login.account.max_connections == 2
    assert login.account.is_trial is False


def test_login_auth_failure_raises() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"user_info": {"auth": 0, "message": "bad creds"}})

    with _client(handler) as c, pytest.raises(XtreamError, match="bad creds"):
        c.login()


def test_get_live_categories() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert "action=get_live_categories" in str(req.url)
        return httpx.Response(
            200,
            json=[
                {"category_id": "1", "category_name": "Sports", "parent_id": 0},
                {"category_id": "2", "category_name": "News", "parent_id": "0"},
                "garbage",
            ],
        )

    with _client(handler) as c:
        cats = c.get_live_categories()

    assert len(cats) == 2
    assert cats[0].id == "1" and cats[0].name == "Sports"
    assert cats[1].parent_id == 0


def test_get_live_streams_filters_invalid_and_handles_string_ints() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "stream_id": "1234",  # string int
                    "name": "ESPN",
                    "category_id": "1",
                    "epg_channel_id": "espn.us",
                    "stream_icon": "http://x/logo.png",
                    "added": "1700000000",
                    "is_adult": "0",
                    "tv_archive_duration": "48",
                },
                {"stream_id": "0", "name": "Bogus"},  # filtered (no real id)
                {"name": "no id at all"},  # filtered
                {
                    "stream_id": 5678,
                    "name": "Adult",
                    "category_id": None,
                    "epg_channel_id": "",
                    "is_adult": "1",
                },
            ],
        )

    with _client(handler) as c:
        streams = c.get_live_streams()

    assert len(streams) == 2
    espn = streams[0]
    assert espn.stream_id == 1234
    assert espn.epg_channel_id == "espn.us"
    assert espn.added_utc == 1700000000
    assert espn.archive_duration_hours == 48
    assert espn.is_adult is False

    adult = streams[1]
    assert adult.stream_id == 5678
    assert adult.category_id is None
    assert adult.epg_channel_id is None
    assert adult.is_adult is True


def test_get_live_streams_with_category_id_param() -> None:
    captured: dict[str, str] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["url"] = str(req.url)
        return httpx.Response(200, json=[])

    with _client(handler) as c:
        c.get_live_streams(category_id="42")

    assert "category_id=42" in captured["url"]


def test_short_epg_decodes_base64() -> None:
    title_b64 = base64.b64encode("Hello World".encode()).decode()
    desc_b64 = base64.b64encode("Some description".encode()).decode()

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "epg_listings": [
                    {
                        "title": title_b64,
                        "description": desc_b64,
                        "start_timestamp": "1000",
                        "stop_timestamp": "2000",
                    },
                    {  # no timestamps - filtered
                        "title": title_b64,
                    },
                ]
            },
        )

    with _client(handler) as c:
        entries = c.get_short_epg(123)

    assert len(entries) == 1
    assert entries[0].title == "Hello World"
    assert entries[0].description == "Some description"
    assert entries[0].start_utc == 1000


def test_build_stream_url_url_encodes_creds() -> None:
    creds = XtreamCredentials(
        base_url="http://h:8080/",
        username="u/with/slash",
        password="p+plus",
    )
    c = XtreamClient(
        creds,
        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))),
    )
    try:
        url = c.build_stream_url(42)
    finally:
        c.close()
    assert url == "http://h:8080/live/u%2Fwith%2Fslash/p%2Bplus/42.ts"


def test_xmltv_url_format() -> None:
    creds = XtreamCredentials(base_url="http://h:8080", username="u", password="p")
    c = XtreamClient(
        creds,
        client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))),
    )
    try:
        assert c.xmltv_url() == "http://h:8080/xmltv.php?username=u&password=p"
    finally:
        c.close()
