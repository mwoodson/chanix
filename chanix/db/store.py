from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from ..api.models import Category, LiveStream
from ..epg.models import Program


SQL_PARAM_CHUNK_SIZE = 900


@dataclass(frozen=True)
class CleanupPreview:
    channel_ids: list[int]
    category_ids: list[str]


@dataclass(frozen=True)
class CleanupResult:
    channels_deleted: int
    categories_deleted: int


def default_db_path() -> Path:
    base = Path.home() / ".local" / "share" / "chanix"
    return base / "db.sqlite"


def connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    p = Path(db_path) if db_path else default_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def apply_schema(conn: sqlite3.Connection) -> None:
    sql = (resources.files("chanix.db") / "schema.sql").read_text()
    conn.executescript(sql)
    _ensure_column(conn, "categories", "ord", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "categories", "is_active", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(conn, "categories", "inactive_since", "INTEGER")
    _ensure_column(conn, "channels", "ord", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column(conn, "channels", "is_active", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(conn, "channels", "inactive_since", "INTEGER")


def _ensure_column(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    definition: str,
) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def upsert_categories(
    conn: sqlite3.Connection, cats: Iterable[Category]
) -> int:
    rows = [(c.id, c.name, c.parent_id, i) for i, c in enumerate(cats)]
    conn.executemany(
        """
        INSERT INTO categories (id, name, parent_id, ord, is_active, inactive_since)
        VALUES (?, ?, ?, ?, 1, NULL)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            parent_id = excluded.parent_id,
            ord = excluded.ord,
            is_active = 1,
            inactive_since = NULL
        """,
        rows,
    )
    return len(rows)


def upsert_channels(
    conn: sqlite3.Connection,
    streams: Iterable[LiveStream],
    matched_epg: dict[int, str] | None = None,
) -> int:
    matched = matched_epg or {}
    rows = [
        (
            s.stream_id,
            s.name,
            s.category_id,
            s.epg_channel_id,
            matched.get(s.stream_id),
            s.logo_url,
            s.added_utc,
            int(s.is_adult),
            s.archive_duration_hours,
            i,
        )
        for i, s in enumerate(streams)
    ]
    conn.executemany(
        """
        INSERT INTO channels
            (stream_id, name, category_id, epg_channel_id, matched_epg_id,
             logo_url, added_utc, is_adult, archive_hours, ord, is_active, inactive_since)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, NULL)
        ON CONFLICT(stream_id) DO UPDATE SET
            name = excluded.name,
            category_id = excluded.category_id,
            epg_channel_id = excluded.epg_channel_id,
            matched_epg_id = excluded.matched_epg_id,
            logo_url = excluded.logo_url,
            added_utc = excluded.added_utc,
            is_adult = excluded.is_adult,
            archive_hours = excluded.archive_hours,
            ord = excluded.ord,
            is_active = 1,
            inactive_since = NULL
        """,
        rows,
    )
    return len(rows)


def mark_missing_inactive(
    conn: sqlite3.Connection,
    *,
    active_category_ids: Iterable[str],
    active_stream_ids: Iterable[int],
    now_utc: int | None = None,
) -> None:
    now = int(time.time()) if now_utc is None else now_utc
    _mark_missing_inactive(conn, "categories", "id", list(active_category_ids), now)
    _mark_missing_inactive(conn, "channels", "stream_id", list(active_stream_ids), now)


def _mark_missing_inactive(
    conn: sqlite3.Connection,
    table: str,
    id_column: str,
    active_ids: list[str] | list[int],
    now_utc: int,
) -> None:
    if active_ids:
        _mark_rows_not_in_ids_inactive(conn, table, id_column, active_ids, now_utc)
    else:
        conn.execute(
            f"""
            UPDATE {table}
            SET is_active = 0,
                inactive_since = CASE WHEN inactive_since IS NULL THEN ? ELSE inactive_since END
            """,
            (now_utc,),
        )


def _mark_rows_not_in_ids_inactive(
    conn: sqlite3.Connection,
    table: str,
    id_column: str,
    active_ids: list[str] | list[int],
    now_utc: int,
) -> None:
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS temp_active_ids (id PRIMARY KEY)")
    conn.execute("DELETE FROM temp_active_ids")
    try:
        conn.executemany(
            "INSERT OR IGNORE INTO temp_active_ids (id) VALUES (?)",
            ((active_id,) for active_id in active_ids),
        )
        conn.execute(
            f"""
            UPDATE {table}
            SET is_active = 0,
                inactive_since = CASE WHEN inactive_since IS NULL THEN ? ELSE inactive_since END
            WHERE NOT EXISTS (
                SELECT 1 FROM temp_active_ids active
                WHERE active.id = {table}.{id_column}
            )
            """,
            (now_utc,),
        )
    finally:
        conn.execute("DELETE FROM temp_active_ids")


def _chunks[T](items: Sequence[T], size: int = SQL_PARAM_CHUNK_SIZE) -> Iterable[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def replace_programs(
    conn: sqlite3.Connection,
    programs: Iterable[Program],
    *,
    chunk: int = 1000,
) -> int:
    """Wipe the EPG and bulk-insert. Programs are full-refresh data."""
    conn.execute("DELETE FROM programs")
    insert = (
        "INSERT OR REPLACE INTO programs "
        "(epg_channel_id, start_utc, stop_utc, title, description) "
        "VALUES (?, ?, ?, ?, ?)"
    )
    count = 0
    batch: list[tuple[str, int, int, str, str | None]] = []
    for p in programs:
        batch.append(
            (p.epg_channel_id, p.start_utc, p.stop_utc, p.title, p.description)
        )
        if len(batch) >= chunk:
            conn.executemany(insert, batch)
            count += len(batch)
            batch.clear()
    if batch:
        conn.executemany(insert, batch)
        count += len(batch)
    return count


def mark_epg_refreshed(
    conn: sqlite3.Connection, *, etag: str | None = None
) -> None:
    conn.execute(
        """
        INSERT INTO epg_refresh (id, last_refresh, source_etag)
        VALUES (1, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            last_refresh = excluded.last_refresh,
            source_etag = excluded.source_etag
        """,
        (int(time.time()), etag),
    )


def last_epg_refresh(conn: sqlite3.Connection) -> int | None:
    row = conn.execute(
        "SELECT last_refresh FROM epg_refresh WHERE id = 1"
    ).fetchone()
    return int(row["last_refresh"]) if row else None


def list_categories(conn: sqlite3.Connection) -> list[Category]:
    rows = conn.execute(
        "SELECT id, name, parent_id FROM categories ORDER BY ord, name"
    ).fetchall()
    return _categories_from_rows(rows)


def list_visible_categories(
    conn: sqlite3.Connection,
    *,
    include_hidden: bool = False,
) -> list[Category]:
    hidden_filter = "" if include_hidden else "AND COALESCE(p.user_hidden, 0) = 0"
    rows = conn.execute(
        f"""
        SELECT c.id, c.name, c.parent_id
        FROM categories c
        LEFT JOIN category_prefs p ON p.category_id = c.id
        WHERE c.is_active = 1
          {hidden_filter}
        ORDER BY
          CASE WHEN p.user_ord IS NULL THEN 1 ELSE 0 END,
          p.user_ord,
          c.ord,
          c.name
        """
    ).fetchall()
    return _categories_from_rows(rows)


def _categories_from_rows(rows: Iterable[sqlite3.Row]) -> list[Category]:
    return [
        Category(id=r["id"], name=r["name"], parent_id=r["parent_id"])
        for r in rows
    ]


def list_all_channels(conn: sqlite3.Connection) -> list[LiveStream]:
    rows = conn.execute(
        """
        SELECT stream_id, name, category_id, epg_channel_id, logo_url,
               added_utc, is_adult, archive_hours
        FROM channels
        ORDER BY ord, stream_id
        """
    ).fetchall()
    return _streams_from_rows(rows)


def list_visible_channels(
    conn: sqlite3.Connection,
    *,
    include_hidden: bool = False,
) -> list[LiveStream]:
    hidden_filter = "" if include_hidden else "AND COALESCE(p.user_hidden, 0) = 0"
    rows = conn.execute(
        f"""
        SELECT c.stream_id, c.name, c.category_id, c.epg_channel_id, c.logo_url,
               c.added_utc, c.is_adult, c.archive_hours
        FROM channels c
        LEFT JOIN channel_prefs p ON p.stream_id = c.stream_id
        WHERE c.is_active = 1
          {hidden_filter}
        ORDER BY
          CASE WHEN p.user_ord IS NULL THEN 1 ELSE 0 END,
          p.user_ord,
          c.ord,
          c.stream_id
        """
    ).fetchall()
    return _streams_from_rows(rows)


def channels_in_category(
    conn: sqlite3.Connection, category_id: str
) -> list[LiveStream]:
    rows = conn.execute(
        """
        SELECT stream_id, name, category_id, epg_channel_id, logo_url,
               added_utc, is_adult, archive_hours
        FROM channels WHERE category_id = ?
        ORDER BY ord, stream_id
        """,
        (category_id,),
    ).fetchall()
    return _streams_from_rows(rows)


def visible_channels_in_category(
    conn: sqlite3.Connection,
    category_id: str,
    *,
    include_hidden: bool = False,
) -> list[LiveStream]:
    hidden_filter = "" if include_hidden else "AND COALESCE(p.user_hidden, 0) = 0"
    rows = conn.execute(
        f"""
        SELECT c.stream_id, c.name, c.category_id, c.epg_channel_id, c.logo_url,
               c.added_utc, c.is_adult, c.archive_hours
        FROM channels c
        LEFT JOIN channel_prefs p ON p.stream_id = c.stream_id
        WHERE c.category_id = ?
          AND c.is_active = 1
          {hidden_filter}
        ORDER BY
          CASE WHEN p.user_ord IS NULL THEN 1 ELSE 0 END,
          p.user_ord,
          c.ord,
          c.stream_id
        """,
        (category_id,),
    ).fetchall()
    return _streams_from_rows(rows)


def _streams_from_rows(rows: Iterable[sqlite3.Row]) -> list[LiveStream]:
    return [
        LiveStream(
            stream_id=r["stream_id"],
            name=r["name"],
            category_id=r["category_id"],
            epg_channel_id=r["epg_channel_id"],
            logo_url=r["logo_url"],
            added_utc=r["added_utc"],
            is_adult=bool(r["is_adult"]),
            archive_duration_hours=r["archive_hours"],
        )
        for r in rows
    ]


def set_category_hidden(conn: sqlite3.Connection, category_id: str, hidden: bool) -> None:
    conn.execute(
        """
        INSERT INTO category_prefs (category_id, user_hidden)
        VALUES (?, ?)
        ON CONFLICT(category_id) DO UPDATE SET user_hidden = excluded.user_hidden
        """,
        (category_id, int(hidden)),
    )


def set_channel_hidden(conn: sqlite3.Connection, stream_id: int, hidden: bool) -> None:
    conn.execute(
        """
        INSERT INTO channel_prefs (stream_id, user_hidden)
        VALUES (?, ?)
        ON CONFLICT(stream_id) DO UPDATE SET user_hidden = excluded.user_hidden
        """,
        (stream_id, int(hidden)),
    )


def category_hidden(conn: sqlite3.Connection, category_id: str) -> bool:
    row = conn.execute(
        "SELECT user_hidden FROM category_prefs WHERE category_id = ?",
        (category_id,),
    ).fetchone()
    return bool(row is not None and row["user_hidden"])


def channel_hidden(conn: sqlite3.Connection, stream_id: int) -> bool:
    row = conn.execute(
        "SELECT user_hidden FROM channel_prefs WHERE stream_id = ?",
        (stream_id,),
    ).fetchone()
    return bool(row is not None and row["user_hidden"])


def set_category_user_order(conn: sqlite3.Connection, category_id: str, user_ord: int | None) -> None:
    conn.execute(
        """
        INSERT INTO category_prefs (category_id, user_ord)
        VALUES (?, ?)
        ON CONFLICT(category_id) DO UPDATE SET user_ord = excluded.user_ord
        """,
        (category_id, user_ord),
    )


def set_channel_user_order(conn: sqlite3.Connection, stream_id: int, user_ord: int | None) -> None:
    conn.execute(
        """
        INSERT INTO channel_prefs (stream_id, user_ord)
        VALUES (?, ?)
        ON CONFLICT(stream_id) DO UPDATE SET user_ord = excluded.user_ord
        """,
        (stream_id, user_ord),
    )


def matched_epg_id_for(
    conn: sqlite3.Connection, stream_id: int
) -> str | None:
    row = conn.execute(
        "SELECT matched_epg_id FROM channels WHERE stream_id = ?",
        (stream_id,),
    ).fetchone()
    if row is None:
        return None
    val = row["matched_epg_id"]
    return str(val) if val is not None else None


def matched_epg_ids_for_streams(
    conn: sqlite3.Connection, stream_ids: Iterable[int]
) -> dict[int, str]:
    ids = list(stream_ids)
    if not ids:
        return {}
    out: dict[int, str] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"SELECT stream_id, matched_epg_id FROM channels WHERE stream_id IN ({placeholders})",
            chunk,
        ).fetchall()
        for row in rows:
            matched = row["matched_epg_id"]
            if matched is not None:
                out[int(row["stream_id"])] = str(matched)
    return out


def current_program(
    conn: sqlite3.Connection,
    epg_channel_id: str,
    now_utc: int,
) -> Program | None:
    row = conn.execute(
        """
        SELECT epg_channel_id, start_utc, stop_utc, title, description
        FROM programs
        WHERE epg_channel_id = ? AND start_utc <= ? AND stop_utc > ?
        LIMIT 1
        """,
        (epg_channel_id, now_utc, now_utc),
    ).fetchone()
    if row is None:
        return None
    return Program(
        epg_channel_id=row["epg_channel_id"],
        start_utc=row["start_utc"],
        stop_utc=row["stop_utc"],
        title=row["title"],
        description=row["description"],
    )


def current_programs_for_epg_ids(
    conn: sqlite3.Connection,
    epg_channel_ids: Iterable[str],
    now_utc: int,
) -> dict[str, Program]:
    ids = list(epg_channel_ids)
    if not ids:
        return {}
    out: dict[str, Program] = {}
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT epg_channel_id, start_utc, stop_utc, title, description
            FROM programs
            WHERE epg_channel_id IN ({placeholders})
              AND start_utc <= ? AND stop_utc > ?
            ORDER BY start_utc DESC
            """,
            [*chunk, now_utc, now_utc],
        ).fetchall()
        for row in rows:
            epg_id = str(row["epg_channel_id"])
            if epg_id in out:
                continue
            out[epg_id] = Program(
                epg_channel_id=epg_id,
                start_utc=row["start_utc"],
                stop_utc=row["stop_utc"],
                title=row["title"],
                description=row["description"],
            )
    return out


def programs_in_range(
    conn: sqlite3.Connection,
    epg_channel_id: str,
    start_utc: int,
    end_utc: int,
) -> list[Program]:
    rows = conn.execute(
        """
        SELECT epg_channel_id, start_utc, stop_utc, title, description
        FROM programs
        WHERE epg_channel_id = ?
          AND start_utc < ? AND stop_utc > ?
        ORDER BY start_utc
        """,
        (epg_channel_id, end_utc, start_utc),
    ).fetchall()
    return [
        Program(
            epg_channel_id=r["epg_channel_id"],
            start_utc=r["start_utc"],
            stop_utc=r["stop_utc"],
            title=r["title"],
            description=r["description"],
        )
        for r in rows
    ]


def epg_match_rate(conn: sqlite3.Connection) -> tuple[int, int]:
    """Return (matched_channel_count, total_channel_count)."""
    row = conn.execute(
        """
        SELECT
            SUM(CASE WHEN matched_epg_id IS NOT NULL THEN 1 ELSE 0 END) AS matched,
            COUNT(*) AS total
        FROM channels
        """
    ).fetchone()
    if row is None:
        return (0, 0)
    matched = int(row["matched"] or 0)
    total = int(row["total"] or 0)
    return (matched, total)


def cache_summary(conn: sqlite3.Connection) -> tuple[int, int, int]:
    categories = int(conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0])
    channels = int(conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0])
    programs = int(conn.execute("SELECT COUNT(*) FROM programs").fetchone()[0])
    return (categories, channels, programs)


def list_inactive_categories(
    conn: sqlite3.Connection,
    older_than_utc: int | None = None,
) -> list[Category]:
    where = "is_active = 0"
    params: tuple[int, ...] = ()
    if older_than_utc is not None:
        where += " AND inactive_since IS NOT NULL AND inactive_since < ?"
        params = (older_than_utc,)
    rows = conn.execute(
        f"SELECT id, name, parent_id FROM categories WHERE {where} ORDER BY inactive_since, ord, name",
        params,
    ).fetchall()
    return _categories_from_rows(rows)


def list_inactive_channels(
    conn: sqlite3.Connection,
    older_than_utc: int | None = None,
) -> list[LiveStream]:
    where = "is_active = 0"
    params: tuple[int, ...] = ()
    if older_than_utc is not None:
        where += " AND inactive_since IS NOT NULL AND inactive_since < ?"
        params = (older_than_utc,)
    rows = conn.execute(
        f"""
        SELECT stream_id, name, category_id, epg_channel_id, logo_url,
               added_utc, is_adult, archive_hours
        FROM channels
        WHERE {where}
        ORDER BY inactive_since, ord, stream_id
        """,
        params,
    ).fetchall()
    return _streams_from_rows(rows)


def preview_cleanup(conn: sqlite3.Connection, older_than_utc: int) -> CleanupPreview:
    channel_rows = conn.execute(
        """
        SELECT stream_id
        FROM channels
        WHERE is_active = 0
          AND inactive_since IS NOT NULL
          AND inactive_since < ?
        ORDER BY inactive_since, ord, stream_id
        """,
        (older_than_utc,),
    ).fetchall()
    category_rows = conn.execute(
        """
        SELECT c.id
        FROM categories c
        WHERE c.is_active = 0
          AND c.inactive_since IS NOT NULL
          AND c.inactive_since < ?
          AND NOT EXISTS (
            SELECT 1 FROM channels ch
            WHERE ch.category_id = c.id AND ch.is_active = 1
          )
        ORDER BY c.inactive_since, c.ord, c.name
        """,
        (older_than_utc,),
    ).fetchall()
    return CleanupPreview(
        channel_ids=[int(row["stream_id"]) for row in channel_rows],
        category_ids=[str(row["id"]) for row in category_rows],
    )


def purge_inactive(conn: sqlite3.Connection, older_than_utc: int) -> CleanupResult:
    preview = preview_cleanup(conn, older_than_utc)
    channels_deleted = _delete_by_ids(conn, "channels", "stream_id", preview.channel_ids)
    categories_deleted = _delete_by_ids(conn, "categories", "id", preview.category_ids)
    return CleanupResult(
        channels_deleted=channels_deleted,
        categories_deleted=categories_deleted,
    )


def _delete_by_ids(
    conn: sqlite3.Connection,
    table: str,
    id_column: str,
    ids: list[int] | list[str],
) -> int:
    if not ids:
        return 0
    deleted = 0
    for chunk in _chunks(ids):
        placeholders = ", ".join("?" for _ in chunk)
        cursor = conn.execute(
            f"DELETE FROM {table} WHERE {id_column} IN ({placeholders})",
            chunk,
        )
        deleted += int(cursor.rowcount if cursor.rowcount is not None else 0)
    return deleted
