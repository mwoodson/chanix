"""End-to-end smoke check against a real Xtream provider.

Reads credentials from the default app config profile, or from legacy `.env` /
env vars as a fallback.

Runs the full sync pipeline and prints a summary.

Usage:
    python -m chanix.scripts.smoke
    python -m chanix.scripts.smoke --db /path/to/db.sqlite
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import time
from pathlib import Path

from ..api.xtream_client import XtreamCredentials
from ..config import config_path, load_credentials
from ..db import store
from ..sync import full_sync


def _read_creds(profile: str | None) -> XtreamCredentials:
    creds = load_credentials(profile)
    if creds is None:
        print(
            f"missing IPTV profile (create one with chanix.scripts.config; config: {config_path()})",
            file=sys.stderr,
        )
        sys.exit(2)
    return creds


def _human_bytes(n: int) -> str:
    val = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if val < 1024 or unit == "GB":
            return f"{val:.1f}{unit}" if unit != "B" else f"{int(val)}{unit}"
        val /= 1024
    return f"{val:.1f}GB"


def main() -> int:
    parser = argparse.ArgumentParser(description="IPTV smoke check")
    parser.add_argument("--profile", help="IPTV profile name (default: default profile)")
    parser.add_argument("--db", type=Path, default=None,
                        help="Path to SQLite DB (default: a temp file).")
    args = parser.parse_args()

    creds = _read_creds(args.profile)
    db_path = args.db or Path(
        tempfile.mkstemp(suffix=".sqlite", prefix="iptv-smoke-")[1]
    )
    if args.db is None:
        db_path.unlink(missing_ok=True)

    print("== chanix smoke ==")
    print(f"host:    {creds.base_url}")
    print(f"db:      {db_path}")
    print()

    conn = store.connect(db_path)
    store.apply_schema(conn)
    try:
        t0 = time.monotonic()
        result = full_sync(conn, creds, on_progress=lambda m: print(f"  {m}"))
        dt = time.monotonic() - t0

        print()
        print(f"sync took {dt:.1f}s")
        print(f"  categories:   {result.categories}")
        print(f"  channels:     {result.channels}")
        print(f"  programs:     {result.programs}")
        print(f"  XMLTV size:   {_human_bytes(result.xmltv_bytes)}")
        match_pct = 100 * result.epg_matched / max(1, result.channels)
        print(f"  EPG match:    {result.epg_matched}/{result.channels} ({match_pct:.1f}%)")

        # spot-check: pick first matched channel, look up current program
        now = int(time.time())
        cur = conn.execute(
            "SELECT name, matched_epg_id FROM channels "
            "WHERE matched_epg_id IS NOT NULL LIMIT 1"
        ).fetchone()
        if cur is not None:
            p = store.current_program(conn, cur["matched_epg_id"], now)
            if p is not None:
                print(f"  now on {cur['name']!r}: {p.title!r}")
    finally:
        conn.close()

    print()
    match_pct = 100 * result.epg_matched / max(1, result.channels)
    print(f"OK: EPG match rate {match_pct:.1f}%" if match_pct >= 80
          else f"WARN: EPG match rate {match_pct:.1f}% (< 80%)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
