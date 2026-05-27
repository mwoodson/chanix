from __future__ import annotations

from PyQt6.QtCore import Qt

from chanix.api.models import LiveStream
from chanix.ui.models import ChannelListModel, ChannelRoles


def _stream(stream_id: int, name: str, logo_url: str | None = None) -> LiveStream:
    return LiveStream(
        stream_id=stream_id,
        name=name,
        category_id=None,
        epg_channel_id=None,
        logo_url=logo_url,
        added_utc=None,
        is_adult=False,
        archive_duration_hours=0,
    )


def test_channel_model_roles_expose_delegate_data() -> None:
    model = ChannelListModel()
    model.set_channels([_stream(10, "Alpha", "https://example/logo.png")])
    model.set_program_texts({10: "11:00-12:00  Show"})
    model.set_playing_stream_id(10)
    idx = model.index(0, 0)

    assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "  1  Alpha"
    assert model.data(idx, ChannelRoles.STREAM_ID) == 10
    assert model.data(idx, ChannelRoles.CHANNEL_NUMBER) == 1
    assert model.data(idx, ChannelRoles.CHANNEL_NAME) == "Alpha"
    assert model.data(idx, ChannelRoles.LOGO_URL) == "https://example/logo.png"
    assert model.data(idx, ChannelRoles.CURRENT_PROGRAM_TEXT) == "11:00-12:00  Show"
    assert model.data(idx, ChannelRoles.IS_PLAYING) is True


def test_channel_model_clears_program_texts_when_channels_change() -> None:
    model = ChannelListModel()
    model.set_channels([_stream(10, "Alpha")])
    model.set_program_texts({10: "11:00-12:00  Show"})
    model.set_channels([_stream(20, "Beta")])

    assert model.data(model.index(0, 0), ChannelRoles.CURRENT_PROGRAM_TEXT) == ""
