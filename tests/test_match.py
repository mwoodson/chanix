from __future__ import annotations

from chanix.epg.match import (
    build_epg_id_index,
    match_channel_to_epg,
    normalize_epg_id,
)


def test_normalize_strips_known_suffixes() -> None:
    assert normalize_epg_id("ESPN.US") == "espn"
    assert normalize_epg_id("BBC1.UK") == "bbc1"
    assert normalize_epg_id("Sky.de") == "sky"
    assert normalize_epg_id("  cnn  ") == "cnn"


def test_normalize_preserves_unknown_suffixes() -> None:
    assert normalize_epg_id("Channel.special") == "channel.special"
    assert normalize_epg_id("foo") == "foo"


def test_index_includes_lowercase_and_normalized_keys() -> None:
    idx = build_epg_id_index(["ESPN.US", "BBC1.uk", "CNN"])
    assert idx["espn.us"] == "ESPN.US"
    assert idx["espn"] == "ESPN.US"
    assert idx["bbc1.uk"] == "BBC1.uk"
    assert idx["bbc1"] == "BBC1.uk"
    assert idx["cnn"] == "CNN"


def test_match_direct_case_insensitive() -> None:
    idx = build_epg_id_index(["ESPN.US"])
    assert match_channel_to_epg("espn.us", idx) == "ESPN.US"
    assert match_channel_to_epg("ESPN.US", idx) == "ESPN.US"


def test_match_via_normalization() -> None:
    idx = build_epg_id_index(["ESPN.US"])
    # provider gave us "ESPN" without the suffix - should still match
    assert match_channel_to_epg("ESPN", idx) == "ESPN.US"


def test_match_returns_none_for_empty_or_missing() -> None:
    idx = build_epg_id_index(["ESPN.US"])
    assert match_channel_to_epg(None, idx) is None
    assert match_channel_to_epg("", idx) is None
    assert match_channel_to_epg("   ", idx) is None
    assert match_channel_to_epg("nothing-like-this", idx) is None


def test_index_first_wins_for_collisions() -> None:
    # Two XMLTV channels normalize to the same key. First entry wins.
    idx = build_epg_id_index(["ESPN.US", "ESPN.UK"])
    assert idx["espn"] == "ESPN.US"
