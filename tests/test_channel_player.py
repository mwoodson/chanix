from __future__ import annotations

from typing import Any

from chanix.api.models import LiveStream
from chanix.mpv_ipc.player import ChannelPlayer
from chanix.mpv_ipc.launcher import DEFAULT_ARGS


class FakeIpc:
    def __init__(self) -> None:
        self.properties: dict[str, Any] = {"volume": 42.5, "playlist-pos": 0}
        self.commands: list[tuple[Any, ...]] = []

    def command(self, *args: Any, timeout: float = 5.0) -> Any:
        self.commands.append(args)
        if args[0] == "set_property":
            self.properties[str(args[1])] = args[2]
        return None

    def get_property(self, name: str) -> Any:
        return self.properties.get(name)

    def set_property(self, name: str, value: Any) -> None:
        self.command("set_property", name, value)


def _stream(stream_id: int, name: str) -> LiveStream:
    return LiveStream(
        stream_id=stream_id,
        name=name,
        category_id=None,
        epg_channel_id=None,
        logo_url=None,
        added_utc=None,
        is_adult=False,
        archive_duration_hours=0,
    )


def test_play_id_preserves_current_mpv_volume() -> None:
    ipc = FakeIpc()
    player = ChannelPlayer(
        ipc,  # type: ignore[arg-type]
        [_stream(1, "One"), _stream(2, "Two")],
        url_for=lambda sid: f"http://example/{sid}",
    )

    assert player.play_id(2).name == "Two"

    assert ("set_property", "playlist-pos", 1) in ipc.commands
    assert ipc.commands[-1] == ("set_property", "volume", 42.5)
    assert ipc.properties["volume"] == 42.5


def test_mpv_playlist_looping_is_enabled() -> None:
    assert "--loop-playlist=inf" in DEFAULT_ARGS
