"""Play and switch IPTV channels via the mpv sidecar.

Usage:
    python -m chanix.scripts.play --list
    python -m chanix.scripts.play --list --category 5
    python -m chanix.scripts.play              # interactive, mpv idle
    python -m chanix.scripts.play 12345        # start on a stream_id
    python -m chanix.scripts.play --search espn
"""

from __future__ import annotations

import argparse
import readline  # noqa: F401  (enables line editing + history in input())
import signal
import sys
import time
from types import FrameType

from ..api.models import LiveStream
from ..api.xtream_client import XtreamClient
from ..config import config_path, load_credentials
from ..mpv_ipc.client import MpvIpcClient, MpvIpcError
from ..mpv_ipc.launcher import MpvLauncher
from ..mpv_ipc.player import ChannelPlayer


HELP = (
    "commands:\n"
    "  n            next channel       p           previous channel\n"
    "  /<text>      search by name     <stream_id> switch by id\n"
    "  l            list channels      c           show current\n"
    "  q            quit               ?           this help\n"
    "(in the mpv window: '>' next, '<' prev, 'Shift-O' on-screen playlist)"
)


def _print_list(streams: list[LiveStream], limit: int = 50) -> None:
    for s in streams[:limit]:
        print(f"  {s.stream_id:>7}  {s.name}")
    if len(streams) > limit:
        print(f"  ... ({len(streams)} total)")


def _say(s: LiveStream | None, total: int, *, prefix: str = "->") -> None:
    if s is None:
        print("(no match)")
    else:
        print(f"{prefix} {s.name}  (id={s.stream_id})  [{total} channels]")


def _repl(player: ChannelPlayer, launcher: MpvLauncher) -> None:
    print()
    print(HELP)
    print()
    total = len(player.streams)
    while launcher.is_alive():
        try:
            line = input("> ").strip()
        except EOFError:
            break
        except KeyboardInterrupt:
            print()
            break

        if not line:
            continue
        if line in ("q", "quit", "exit"):
            break
        if line in ("?", "h", "help"):
            print(HELP)
            continue
        if line in ("n", "next"):
            _say(player.next(), total)
            continue
        if line in ("p", "prev"):
            _say(player.prev(), total)
            continue
        if line in ("l", "list"):
            _print_list(player.streams)
            continue
        if line in ("c", "current"):
            cur = player.current()
            print(f"-- {cur.name} (id={cur.stream_id})" if cur else "-- nothing playing")
            continue
        if line.startswith("/"):
            _say(player.search(line[1:]), total)
            continue
        try:
            sid = int(line)
            _say(player.play_id(sid), total)
        except ValueError:
            _say(player.search(line), total)


def _cleanup_mpv(
    *,
    player: ChannelPlayer | None,
    ipc: MpvIpcClient | None,
    launcher: MpvLauncher,
) -> None:
    if ipc is not None:
        try:
            ipc.quit()
        except MpvIpcError:
            pass
    if player is not None:
        player.cleanup()
    if ipc is not None:
        ipc.close()
    launcher.stop()


def main() -> int:
    parser = argparse.ArgumentParser(description="Play IPTV channels via mpv")
    parser.add_argument("stream_id", nargs="?", type=int)
    parser.add_argument("--list", action="store_true", help="List channels and exit")
    parser.add_argument("--category", help="Filter --list by category id")
    parser.add_argument("--search", help="Start playing the first channel whose name matches")
    parser.add_argument("--profile", help="IPTV profile name (default: default profile)")
    parser.add_argument("--ext", default="ts", choices=("ts", "m3u8"),
                        help="Stream extension (default: ts)")
    args = parser.parse_args()

    creds = load_credentials(args.profile)
    if creds is None:
        print(f"missing IPTV profile (config: {config_path()})",
              file=sys.stderr)
        return 2

    with XtreamClient(creds) as client:
        if args.list:
            cats = {c.id: c.name for c in client.get_live_categories()}
            streams = client.get_live_streams(category_id=args.category)
            for s in streams:
                cat = cats.get(s.category_id or "", "?")
                print(f"  {s.stream_id:>7}  [{cat}] {s.name}")
            print(f"\n{len(streams)} channels")
            return 0

        print("fetching channel list ...")
        streams = client.get_live_streams()
        print(f"  {len(streams)} channels loaded")

        initial_id: int | None = None
        if args.search is not None:
            t = args.search.lower()
            match = next((s for s in streams if t in s.name.lower()), None)
            if match is None:
                print(f"no channel matching {args.search!r}", file=sys.stderr)
                return 1
            initial_id = match.stream_id
        elif args.stream_id is not None:
            if not any(s.stream_id == args.stream_id for s in streams):
                print(f"no channel with stream_id={args.stream_id}", file=sys.stderr)
                return 1
            initial_id = args.stream_id

        launcher = MpvLauncher()
        print("starting mpv ...")
        player: ChannelPlayer | None = None
        ipc: MpvIpcClient | None = None
        previous_sigint = signal.getsignal(signal.SIGINT)

        def handle_sigint(_signum: int, _frame: FrameType | None) -> None:
            print("\nCtrl-C: stopping mpv ...", file=sys.stderr)
            _cleanup_mpv(player=player, ipc=ipc, launcher=launcher)
            raise KeyboardInterrupt

        signal.signal(signal.SIGINT, handle_sigint)
        try:
            launcher.start()
            launcher.wait_ready(timeout=5.0)
            with MpvIpcClient(launcher.socket_path) as connected_ipc:
                ipc = connected_ipc
                url_for = lambda sid: client.build_stream_url(sid, ext=args.ext)
                player = ChannelPlayer(ipc, streams, url_for)
                player.setup()
                print(f"loaded {len(streams)} channels into mpv playlist")
                if initial_id is not None:
                    _say(player.play_id(initial_id), len(streams))
                _repl(player, launcher)
                try:
                    ipc.quit()
                except MpvIpcError:
                    pass
                ipc = None
            for _ in range(20):
                if not launcher.is_alive():
                    break
                time.sleep(0.05)
        except KeyboardInterrupt:
            return 130
        finally:
            signal.signal(signal.SIGINT, previous_sigint)
            _cleanup_mpv(player=player, ipc=ipc, launcher=launcher)

    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.default_int_handler)
    raise SystemExit(main())
