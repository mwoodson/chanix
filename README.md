# Chanix

Chanix is a Linux-first desktop IPTV app for Xtream Codes providers. It focuses on fast provider setup, live TV playback through system `mpv`, EPG browsing, and practical playlist organization.

## Status

Chanix is actively evolving. The current app has a working PyQt desktop UI, provider profiles, EPG sync/browsing, mpv playback, cleanup tools, and hide/reorder controls for playlists, groups, and channels.

## VIBE CODED

This project is **VIBE CODED** and not pretending otherwise: built through fast iteration, strong human direction, real-world testing, and a bias toward shipping useful Linux desktop software instead of overengineering it upfront.

That does not mean careless. The project has automated tests, type checking, and a clear Linux-first scope.

## Features

- Multiple Xtream Codes provider profiles.
- Live TV channel sync into local SQLite databases.
- XMLTV/EPG sync, matching, and now/next browsing.
- System `mpv` playback with playlist navigation.
- Channel metadata pushed to mpv titles/OSD.
- Hide/unhide playlists, groups, and channels.
- Reorder playlists, groups, and channels, including multi-select moves.
- Maintenance tools for previewing and purging inactive channels/groups.
- Keyboard shortcuts for common organization actions.

## Requirements

- Linux.
- Python 3.12+.
- `mpv` installed on the host system.

Example on Debian/Ubuntu-style systems:

```sh
sudo apt install mpv python3 python3-venv
```

## Install from source

```sh
git clone <repo-url> chanix
cd chanix
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
```

## Configure a provider

The easiest way to add providers is from the app:

1. Launch Chanix.
2. Open `Settings` from the app menu.
3. Go to `Providers`.
4. Add your Xtream Codes host, username, and password.
5. Save the provider, then refresh the playlist.

The CLI is optional and mostly useful for scripting or quick setup:

```sh
.venv/bin/python -m chanix.scripts.config set default \
  --host http://your-provider-host:port \
  --user your-username
```

You will be prompted for the password unless `--password` is supplied.

List profiles:

```sh
.venv/bin/python -m chanix.scripts.config list
```

The `*` beside a listed profile marks the default profile. Chanix selects that
profile on startup and CLI helpers use it when `--profile` is not supplied.

Show the config path:

```sh
.venv/bin/python -m chanix.scripts.config path
```

## Run

```sh
.venv/bin/python -m chanix
```

On first launch, select or refresh a playlist to sync categories, channels, and EPG data.

## AppImage builds

GitHub release builds can provide a `Chanix-*-x86_64.AppImage` asset. Download
it, make it executable, and run it:

```sh
chmod +x Chanix-*-x86_64.AppImage
./Chanix-*-x86_64.AppImage
```

The AppImage bundles Chanix, Python, PyQt, and Qt libraries. It still expects
`mpv` to be installed on the host system for playback.

## CLI helpers

Run a sync smoke check:

```sh
.venv/bin/python -m chanix.scripts.smoke
```

Use the CLI player:

```sh
.venv/bin/python -m chanix.scripts.play --search news
```

## Keyboard shortcuts

- `Alt+Up` / `Alt+Down` — move selected playlist/group/channel.
- `Alt+PageUp` / `Alt+PageDown` — jump-move selected items.
- `Ctrl+H` — hide/unhide the focused group or channel selection.
- `i` in mpv — show Chanix stream/program info OSD.

## Config and data paths

Chanix uses a hard-cut app identity. It does not migrate or read from older app names.

- Config: `~/.config/chanix/config.json`
- Data: `~/.local/share/chanix/`

Both respect XDG overrides:

- `XDG_CONFIG_HOME`
- `XDG_DATA_HOME`

## Troubleshooting

If playback does not start, confirm `mpv` is installed and available on your `PATH`:

```sh
mpv --version
```

If there are no channels or EPG entries, run refresh from the GUI or try the smoke script to verify provider credentials and network access.

## Packaging

Source install is the current path. Release packaging can come later.

## License

MIT. This license applies to the Chanix source code, not to any IPTV streams,
providers, playlists, or content accessed with the app.
