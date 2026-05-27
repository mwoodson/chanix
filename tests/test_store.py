from __future__ import annotations

from pathlib import Path

import pytest

from chanix.api.models import Category, LiveStream
from chanix.db import store
from chanix.epg.models import Program


@pytest.fixture
def conn(tmp_path: Path):  # type: ignore[no-untyped-def]
    c = store.connect(tmp_path / "test.sqlite")
    store.apply_schema(c)
    try:
        yield c
    finally:
        c.close()


def test_apply_schema_idempotent(tmp_path: Path) -> None:
    c = store.connect(tmp_path / "x.sqlite")
    store.apply_schema(c)
    store.apply_schema(c)  # second call must not raise
    c.close()


def test_upsert_categories_round_trip(conn) -> None:  # type: ignore[no-untyped-def]
    cats = [
        Category(id="1", name="Sports", parent_id=0),
        Category(id="2", name="News", parent_id=0),
    ]
    store.upsert_categories(conn, cats)
    out = store.list_categories(conn)
    names = [c.name for c in out]
    assert names == ["Sports", "News"]  # ordered by ord


def test_upsert_categories_updates_existing(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(conn, [Category(id="1", name="Sports", parent_id=0)])
    store.upsert_categories(conn, [Category(id="1", name="Sports & Games", parent_id=0)])
    out = store.list_categories(conn)
    assert len(out) == 1
    assert out[0].name == "Sports & Games"


def test_upsert_channels_with_match(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(conn, [Category(id="news", name="News", parent_id=0)])
    streams = [
        LiveStream(
            stream_id=100,
            name="CNN",
            category_id="news",
            epg_channel_id="cnn.us",
            logo_url=None,
            added_utc=None,
            is_adult=False,
            archive_duration_hours=24,
        ),
    ]
    store.upsert_channels(conn, streams, matched_epg={100: "cnn"})
    assert store.matched_epg_id_for(conn, 100) == "cnn"
    matched, total = store.epg_match_rate(conn)
    assert (matched, total) == (1, 1)
    chans = store.channels_in_category(conn, "news")
    assert len(chans) == 1
    assert chans[0].name == "CNN"
    assert chans[0].archive_duration_hours == 24


def test_channels_keep_provider_order(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(conn, [Category(id="news", name="News", parent_id=0)])
    streams = [
        LiveStream(
            stream_id=300,
            name="Zulu",
            category_id="news",
            epg_channel_id=None,
            logo_url=None,
            added_utc=None,
            is_adult=False,
            archive_duration_hours=0,
        ),
        LiveStream(
            stream_id=100,
            name="Alpha",
            category_id="news",
            epg_channel_id=None,
            logo_url=None,
            added_utc=None,
            is_adult=False,
            archive_duration_hours=0,
        ),
        LiveStream(
            stream_id=200,
            name="Middle",
            category_id="news",
            epg_channel_id=None,
            logo_url=None,
            added_utc=None,
            is_adult=False,
            archive_duration_hours=0,
        ),
    ]

    store.upsert_channels(conn, streams)

    assert [c.name for c in store.channels_in_category(conn, "news")] == [
        "Zulu",
        "Alpha",
        "Middle",
    ]
    assert [c.name for c in store.list_all_channels(conn)] == [
        "Zulu",
        "Alpha",
        "Middle",
    ]


def test_replace_programs_and_lookup(conn) -> None:  # type: ignore[no-untyped-def]
    programs = [
        Program("cnn", 100, 200, "Show A", "desc"),
        Program("cnn", 200, 300, "Show B", None),
        Program("bbc", 100, 250, "Show C", None),
    ]
    inserted = store.replace_programs(conn, programs, chunk=2)
    assert inserted == 3

    p = store.current_program(conn, "cnn", 150)
    assert p is not None and p.title == "Show A"

    p = store.current_program(conn, "cnn", 200)  # exact start of B
    assert p is not None and p.title == "Show B"

    p = store.current_program(conn, "bbc", 99)
    assert p is None  # before earliest

    rng = store.programs_in_range(conn, "cnn", 150, 250)
    titles = [p.title for p in rng]
    assert titles == ["Show A", "Show B"]


def test_batch_match_and_current_program_lookups(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(conn, [Category(id="news", name="News", parent_id=0)])
    streams = [
        LiveStream(
            stream_id=100,
            name="CNN",
            category_id="news",
            epg_channel_id="cnn.us",
            logo_url=None,
            added_utc=None,
            is_adult=False,
            archive_duration_hours=24,
        ),
        LiveStream(
            stream_id=200,
            name="BBC",
            category_id="news",
            epg_channel_id="bbc.uk",
            logo_url=None,
            added_utc=None,
            is_adult=False,
            archive_duration_hours=24,
        ),
    ]
    store.upsert_channels(conn, streams, matched_epg={100: "cnn", 200: "bbc"})
    store.replace_programs(
        conn,
        [
            Program("cnn", 100, 200, "Show A", "desc"),
            Program("bbc", 50, 250, "Show B", None),
        ],
    )

    assert store.matched_epg_ids_for_streams(conn, [100, 200, 300]) == {
        100: "cnn",
        200: "bbc",
    }
    current = store.current_programs_for_epg_ids(conn, ["cnn", "bbc", "none"], 150)
    assert current["cnn"].title == "Show A"
    assert current["bbc"].title == "Show B"


def test_replace_programs_wipes_previous(conn) -> None:  # type: ignore[no-untyped-def]
    store.replace_programs(conn, [Program("x", 0, 100, "Old", None)])
    store.replace_programs(conn, [Program("y", 0, 100, "New", None)])
    assert store.current_program(conn, "x", 50) is None
    assert store.current_program(conn, "y", 50) is not None


def test_epg_refresh_marker(conn) -> None:  # type: ignore[no-untyped-def]
    assert store.last_epg_refresh(conn) is None
    store.mark_epg_refreshed(conn, etag="abc")
    ts = store.last_epg_refresh(conn)
    assert ts is not None and ts > 0


def test_cache_summary_counts_entities(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(conn, [Category(id="news", name="News", parent_id=0)])
    store.upsert_channels(
        conn,
        [
            LiveStream(
                stream_id=100,
                name="CNN",
                category_id="news",
                epg_channel_id="cnn.us",
                logo_url=None,
                added_utc=None,
                is_adult=False,
                archive_duration_hours=24,
            )
        ],
        matched_epg={100: "cnn"},
    )
    store.replace_programs(conn, [Program("cnn", 100, 200, "Show A", "desc")])

    assert store.cache_summary(conn) == (1, 1, 1)


def test_inactive_and_user_hidden_items_are_not_visible(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(
        conn,
        [
            Category(id="news", name="News", parent_id=0),
            Category(id="sports", name="Sports", parent_id=0),
        ],
    )
    store.upsert_channels(
        conn,
        [
            _stream(100, "CNN", "news"),
            _stream(200, "ESPN", "sports"),
        ],
    )

    store.set_channel_hidden(conn, 100, True)
    store.mark_missing_inactive(
        conn,
        active_category_ids=["news"],
        active_stream_ids=[100],
        now_utc=1000,
    )

    assert [cat.id for cat in store.list_visible_categories(conn)] == ["news"]
    assert [cat.id for cat in store.list_visible_categories(conn, include_hidden=True)] == ["news"]
    assert store.visible_channels_in_category(conn, "news") == []
    assert [
        channel.stream_id
        for channel in store.visible_channels_in_category(conn, "news", include_hidden=True)
    ] == [100]
    assert store.channel_hidden(conn, 100) is True
    assert [channel.stream_id for channel in store.list_inactive_channels(conn)] == [200]


def test_returning_items_reactivate_and_keep_user_prefs(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(conn, [Category(id="news", name="News", parent_id=0)])
    store.upsert_channels(conn, [_stream(100, "CNN", "news")])
    store.set_channel_hidden(conn, 100, True)
    store.mark_missing_inactive(
        conn,
        active_category_ids=[],
        active_stream_ids=[],
        now_utc=1000,
    )

    assert [channel.stream_id for channel in store.list_inactive_channels(conn)] == [100]

    store.upsert_categories(conn, [Category(id="news", name="News", parent_id=0)])
    store.upsert_channels(conn, [_stream(100, "CNN HD", "news")])

    assert store.list_inactive_channels(conn) == []
    assert store.visible_channels_in_category(conn, "news") == []


def test_user_order_sorts_before_provider_order(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(
        conn,
        [
            Category(id="a", name="A", parent_id=0),
            Category(id="b", name="B", parent_id=0),
            Category(id="c", name="C", parent_id=0),
        ],
    )
    store.set_category_user_order(conn, "c", 0)

    assert [cat.id for cat in store.list_visible_categories(conn)] == ["c", "a", "b"]


def test_cleanup_preview_and_purge(conn) -> None:  # type: ignore[no-untyped-def]
    store.upsert_categories(
        conn,
        [
            Category(id="old", name="Old", parent_id=0),
            Category(id="kept", name="Kept", parent_id=0),
        ],
    )
    store.upsert_channels(
        conn,
        [
            _stream(100, "Gone", "old"),
            _stream(200, "Active", "kept"),
        ],
    )
    store.set_channel_hidden(conn, 100, True)
    store.mark_missing_inactive(
        conn,
        active_category_ids=["kept"],
        active_stream_ids=[200],
        now_utc=1000,
    )

    preview = store.preview_cleanup(conn, older_than_utc=2000)
    assert preview.channel_ids == [100]
    assert preview.category_ids == ["old"]

    result = store.purge_inactive(conn, older_than_utc=2000)
    assert result.channels_deleted == 1
    assert result.categories_deleted == 1
    assert [channel.stream_id for channel in store.list_all_channels(conn)] == [200]
    assert [cat.id for cat in store.list_categories(conn)] == ["kept"]


def _stream(stream_id: int, name: str, category_id: str) -> LiveStream:
    return LiveStream(
        stream_id=stream_id,
        name=name,
        category_id=category_id,
        epg_channel_id=None,
        logo_url=None,
        added_utc=None,
        is_adult=False,
        archive_duration_hours=0,
    )
