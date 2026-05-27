-- iptv-viewer SQLite schema. Cross-language contract: same file usable
-- from a future Rust port. Keep changes additive (new tables/columns)
-- so a Python-written DB and a Rust-written DB share the same shape.

CREATE TABLE IF NOT EXISTS categories (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    parent_id    INTEGER NOT NULL DEFAULT 0,
    ord          INTEGER NOT NULL DEFAULT 0,
    is_active    INTEGER NOT NULL DEFAULT 1,
    inactive_since INTEGER
);

CREATE TABLE IF NOT EXISTS channels (
    stream_id       INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    category_id     TEXT REFERENCES categories(id),
    epg_channel_id  TEXT,
    matched_epg_id  TEXT,
    logo_url        TEXT,
    added_utc       INTEGER,
    is_adult        INTEGER NOT NULL DEFAULT 0,
    archive_hours   INTEGER NOT NULL DEFAULT 0,
    ord             INTEGER NOT NULL DEFAULT 0,
    is_active       INTEGER NOT NULL DEFAULT 1,
    inactive_since  INTEGER
);

CREATE INDEX IF NOT EXISTS idx_channels_category ON channels(category_id);
CREATE INDEX IF NOT EXISTS idx_channels_matched_epg ON channels(matched_epg_id);

CREATE TABLE IF NOT EXISTS category_prefs (
    category_id  TEXT PRIMARY KEY
        REFERENCES categories(id) ON DELETE CASCADE,
    user_hidden  INTEGER NOT NULL DEFAULT 0,
    user_ord     INTEGER
);

CREATE TABLE IF NOT EXISTS channel_prefs (
    stream_id    INTEGER PRIMARY KEY
        REFERENCES channels(stream_id) ON DELETE CASCADE,
    user_hidden  INTEGER NOT NULL DEFAULT 0,
    user_ord     INTEGER
);

CREATE TABLE IF NOT EXISTS programs (
    epg_channel_id  TEXT NOT NULL,
    start_utc       INTEGER NOT NULL,
    stop_utc        INTEGER NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT,
    PRIMARY KEY (epg_channel_id, start_utc)
);

CREATE INDEX IF NOT EXISTS idx_programs_range
    ON programs(epg_channel_id, start_utc);

CREATE TABLE IF NOT EXISTS favorites (
    stream_id  INTEGER PRIMARY KEY
        REFERENCES channels(stream_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS epg_refresh (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    last_refresh  INTEGER NOT NULL,
    source_etag   TEXT
);
