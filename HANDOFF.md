# Chanix — Handoff

Chanix is a Linux-first IPTV desktop app for Xtream Codes providers. It stores provider profiles under the hard-cut Chanix app identity; there is no migration or fallback from the previous app name.

## Current entry points

- `python -m chanix` — Qt main window.
- `python -m chanix.scripts.config ...` — manage provider profiles in `~/.config/chanix/config.json`.
- `python -m chanix.scripts.smoke` — run a real-provider sync smoke check.
- `python -m chanix.scripts.play [stream_id|--search TEXT|--list]` — CLI playback via mpv.

## Data paths

- Config: `~/.config/chanix/config.json` unless `XDG_CONFIG_HOME` is set.
- Data: `~/.local/share/chanix/` unless `XDG_DATA_HOME` is set.
- Per-profile SQLite DBs default to the Chanix data dir.

## Architecture

- `chanix/api/` — Xtream Codes models/client.
- `chanix/db/` — SQLite schema and store functions.
- `chanix/epg/` — XMLTV parsing and EPG matching.
- `chanix/mpv_ipc/` — system mpv launcher/client/player sidecar.
- `chanix/ui/` — PyQt Widgets UI models, delegates, dialogs, and main window.
- `chanix/scripts/` — CLI helpers.

## Verification

Run:

```sh
.venv/bin/pytest -q
.venv/bin/mypy
```

Manual smoke commands:

```sh
.venv/bin/python -m chanix
.venv/bin/python -m chanix.scripts.config path
.venv/bin/python -m chanix.scripts.config list
.venv/bin/python -m chanix.scripts.smoke
```

## Notes

- Requires host `mpv` for playback.
- README is now the public-facing project summary.
- Release packaging is intentionally deferred.
