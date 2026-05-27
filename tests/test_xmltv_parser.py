from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from chanix.epg.xmltv_parser import (
    _parse_xmltv_time,
    parse_channels,
    parse_programs,
)


def _utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> int:
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp())


def test_parse_time_utc() -> None:
    assert _parse_xmltv_time("20260101120000 +0000") == _utc(2026, 1, 1, 12, 0)


def test_parse_time_with_offset() -> None:
    # 17:00 -0500 == 22:00 UTC
    assert _parse_xmltv_time("20260101170000 -0500") == _utc(2026, 1, 1, 22, 0)


def test_parse_time_no_tz_treated_as_utc() -> None:
    assert _parse_xmltv_time("20260101120000") == _utc(2026, 1, 1, 12, 0)


def test_parse_time_invalid_returns_none() -> None:
    assert _parse_xmltv_time("") is None
    assert _parse_xmltv_time("bogus") is None
    assert _parse_xmltv_time("2026010112000") is None  # 13 digits


def test_parse_channels_yields_all(xmltv_path: Path) -> None:
    channels = list(parse_channels(str(xmltv_path)))
    ids = [c.id for c in channels]
    assert ids == ["bbc1.uk", "ESPN.US", "cnn"]
    bbc = channels[0]
    assert bbc.display_name == "BBC One"
    assert bbc.icon_url == "https://example.com/bbc1.png"
    assert channels[1].icon_url is None  # no <icon>


def test_parse_programs_yields_valid(xmltv_path: Path) -> None:
    programs = list(parse_programs(str(xmltv_path)))
    # malformed entry must be dropped
    titles = [p.title for p in programs]
    assert "Should be skipped" not in titles
    assert "BBC News at One" in titles
    assert "SportsCenter" in titles
    assert "Live News" in titles


def test_parse_programs_timestamps_correct(xmltv_path: Path) -> None:
    programs = {p.title: p for p in parse_programs(str(xmltv_path))}
    bbc = programs["BBC News at One"]
    assert bbc.start_utc == _utc(2026, 1, 1, 12, 0)
    assert bbc.stop_utc == _utc(2026, 1, 1, 13, 0)
    assert bbc.epg_channel_id == "bbc1.uk"
    assert bbc.description and "national" in bbc.description

    espn = programs["SportsCenter"]
    assert espn.start_utc == _utc(2026, 1, 1, 22, 0)


def test_parse_programs_missing_desc_is_none(xmltv_path: Path) -> None:
    programs = {p.title: p for p in parse_programs(str(xmltv_path))}
    assert programs["Bargain Hunt"].description is None


def test_gzipped_xmltv_parses_identically(xmltv_path: Path, xmltv_gz_path: Path) -> None:
    plain = list(parse_programs(str(xmltv_path)))
    gz = list(parse_programs(str(xmltv_gz_path)))
    assert plain == gz
