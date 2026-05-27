"""End-to-end data sync: login -> fetch -> parse -> persist."""

from __future__ import annotations

import sqlite3
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .api.xtream_client import XtreamClient, XtreamCredentials
from .db import store
from .epg import xmltv_parser
from .epg.match import build_epg_id_index, match_channel_to_epg


@dataclass(frozen=True)
class SyncResult:
    categories: int
    channels: int
    programs: int
    epg_matched: int
    xmltv_bytes: int


ProgressFn = Callable[[str], None]


def full_sync(
    conn: sqlite3.Connection,
    creds: XtreamCredentials,
    *,
    on_progress: ProgressFn | None = None,
) -> SyncResult:
    """Login, fetch live data + XMLTV, parse, persist to the given DB connection."""
    progress = on_progress or (lambda _msg: None)

    with XtreamClient(creds) as client:
        progress("Authenticating...")
        client.login()

        progress("Fetching categories...")
        cats = client.get_live_categories()

        progress("Fetching channel list...")
        streams = client.get_live_streams()

        progress("Downloading EPG...")
        xmltv_path = Path(
            tempfile.mkstemp(suffix=".xml", prefix="iptv-sync-")[1]
        )
        try:
            xmltv_bytes = client.stream_xmltv(str(xmltv_path))

            progress("Indexing EPG channels...")
            xmltv_ids = [
                c.id for c in xmltv_parser.parse_channels(str(xmltv_path))
            ]
            epg_index = build_epg_id_index(xmltv_ids)

            progress("Matching channels to EPG...")
            matched_epg: dict[int, str] = {}
            for s in streams:
                m = match_channel_to_epg(s.epg_channel_id, epg_index)
                if m is not None:
                    matched_epg[s.stream_id] = m

            progress("Saving channels...")
            with conn:
                store.upsert_categories(conn, cats)
                store.upsert_channels(conn, streams, matched_epg=matched_epg)
                store.mark_missing_inactive(
                    conn,
                    active_category_ids=[cat.id for cat in cats],
                    active_stream_ids=[stream.stream_id for stream in streams],
                )

            progress("Saving EPG programs...")
            with conn:
                inserted = store.replace_programs(
                    conn, xmltv_parser.parse_programs(str(xmltv_path))
                )
                store.mark_epg_refreshed(conn)
        finally:
            try:
                xmltv_path.unlink()
            except FileNotFoundError:
                pass

    return SyncResult(
        categories=len(cats),
        channels=len(streams),
        programs=inserted,
        epg_matched=len(matched_epg),
        xmltv_bytes=xmltv_bytes,
    )
