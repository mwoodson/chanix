from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

from ..api.models import LiveStream
from .client import MpvIpcClient, MpvIpcError


def _sanitize_name(name: str, fallback: str) -> str:
    cleaned = " ".join(name.split())
    return cleaned or fallback


def write_channel_m3u(
    streams: list[LiveStream], url_for: Callable[[int], str]
) -> Path:
    """Write a temporary M3U with channel names. Caller is responsible for unlinking."""
    fd, path = tempfile.mkstemp(prefix="iptv-channels-", suffix=".m3u")
    p = Path(path)
    with open(fd, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for i, s in enumerate(streams, start=1):
            name = _sanitize_name(s.name, f"#{s.stream_id}")
            f.write(f"#EXTINF:-1,{i}. {name}\n{url_for(s.stream_id)}\n")
    return p


class ChannelPlayer:
    """Channel switcher backed by mpv's built-in playlist.

    Loads all known channels into mpv's playlist as an M3U; switches by
    setting `playlist-pos`. mpv's '>' / '<' keys (or shift-O playlist UI)
    drive the same property, so terminal/UI commands and mpv hotkeys stay
    in sync. `current()` reads back from mpv so it's always fresh.
    """

    def __init__(
        self,
        ipc: MpvIpcClient,
        streams: list[LiveStream],
        url_for: Callable[[int], str],
    ) -> None:
        self._ipc = ipc
        self._streams = streams
        self._by_id: dict[int, LiveStream] = {s.stream_id: s for s in streams}
        self._index_of_id: dict[int, int] = {
            s.stream_id: i for i, s in enumerate(streams)
        }
        self._url_for = url_for
        self._m3u_path: Path | None = None

    @property
    def streams(self) -> list[LiveStream]:
        return self._streams

    def setup(self) -> None:
        self._m3u_path = write_channel_m3u(self._streams, self._url_for)
        self._ipc.command("loadlist", str(self._m3u_path), "replace")

    def cleanup(self) -> None:
        if self._m3u_path is not None:
            try:
                self._m3u_path.unlink()
            except FileNotFoundError:
                pass
            self._m3u_path = None

    def current(self) -> LiveStream | None:
        pos = self._ipc.get_property("playlist-pos")
        if not isinstance(pos, int) or not (0 <= pos < len(self._streams)):
            return None
        return self._streams[pos]

    def _current_index(self) -> int | None:
        pos = self._ipc.get_property("playlist-pos")
        return pos if isinstance(pos, int) and 0 <= pos < len(self._streams) else None

    def play_index(self, idx: int) -> LiveStream | None:
        if not (0 <= idx < len(self._streams)):
            return None
        volume = self.volume()
        self._ipc.set_property("playlist-pos", idx)
        if volume is not None:
            self.set_volume(volume)
        return self._streams[idx]

    def volume(self) -> float | None:
        try:
            volume = self._ipc.get_property("volume")
        except MpvIpcError:
            return None
        if isinstance(volume, int | float):
            return float(volume)
        return None

    def set_volume(self, volume: float) -> None:
        try:
            self._ipc.set_property("volume", volume)
        except MpvIpcError:
            pass

    def play_id(self, stream_id: int) -> LiveStream | None:
        idx = self._index_of_id.get(stream_id)
        if idx is None:
            return None
        return self.play_index(idx)

    def search(self, query: str) -> LiveStream | None:
        target = query.strip().lower()
        if not target:
            return None
        cur = self._current_index()
        start = (cur + 1) if cur is not None else 0
        for offset in range(len(self._streams)):
            i = (start + offset) % len(self._streams)
            if target in self._streams[i].name.lower():
                return self.play_index(i)
        return None

    def next(self) -> LiveStream | None:
        if not self._streams:
            return None
        cur = self._current_index()
        nxt = 0 if cur is None else (cur + 1) % len(self._streams)
        return self.play_index(nxt)

    def prev(self) -> LiveStream | None:
        if not self._streams:
            return None
        cur = self._current_index()
        prv = 0 if cur is None else (cur - 1) % len(self._streams)
        return self.play_index(prv)
