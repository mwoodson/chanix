from __future__ import annotations

from datetime import datetime
from typing import Any

from PyQt6.QtCore import QAbstractListModel, QModelIndex, Qt

from ..api.models import Category, LiveStream
from ..epg.models import Program
from ..config import IptvProfile


class ChannelRoles:
    STREAM_ID = int(Qt.ItemDataRole.UserRole) + 1
    CHANNEL_NUMBER = int(Qt.ItemDataRole.UserRole) + 2
    CHANNEL_NAME = int(Qt.ItemDataRole.UserRole) + 3
    LOGO_URL = int(Qt.ItemDataRole.UserRole) + 4
    CURRENT_PROGRAM_TEXT = int(Qt.ItemDataRole.UserRole) + 5
    IS_PLAYING = int(Qt.ItemDataRole.UserRole) + 6
    IS_HIDDEN = int(Qt.ItemDataRole.UserRole) + 7


class CategoryRoles:
    HIDDEN = int(Qt.ItemDataRole.UserRole) + 1


class PlaylistListModel(QAbstractListModel):
    def __init__(self) -> None:
        super().__init__()
        self._profiles: list[IptvProfile] = []

    def set_profiles(self, profiles: list[IptvProfile]) -> None:
        self.beginResetModel()
        self._profiles = profiles
        self.endResetModel()

    def profile_at(self, index: QModelIndex) -> IptvProfile | None:
        if not index.isValid() or index.row() >= len(self._profiles):
            return None
        return self._profiles[index.row()]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._profiles)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= len(self._profiles):
            return None
        profile = self._profiles[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return profile.name
        if role == Qt.ItemDataRole.ToolTipRole:
            return profile.credentials.base_url
        return None


class CategoryListModel(QAbstractListModel):
    def __init__(self) -> None:
        super().__init__()
        self._cats: list[Category] = []
        self._hidden_ids: set[str] = set()

    def set_categories(self, cats: list[Category], hidden_ids: set[str] | None = None) -> None:
        self.beginResetModel()
        self._cats = cats
        self._hidden_ids = set(hidden_ids or set())
        self.endResetModel()

    def category_at(self, index: QModelIndex) -> Category | None:
        if not index.isValid() or index.row() >= len(self._cats):
            return None
        return self._cats[index.row()]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._cats)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= len(self._cats):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return self._cats[index.row()].name
        if role == CategoryRoles.HIDDEN:
            return self._cats[index.row()].id in self._hidden_ids
        return None


class ChannelListModel(QAbstractListModel):
    def __init__(self) -> None:
        super().__init__()
        self._channels: list[LiveStream] = []
        self._program_texts: dict[int, str] = {}
        self._playing_stream_id: int | None = None
        self._hidden_stream_ids: set[int] = set()

    def set_channels(self, channels: list[LiveStream], hidden_stream_ids: set[int] | None = None) -> None:
        self.beginResetModel()
        self._channels = channels
        self._program_texts = {}
        self._hidden_stream_ids = set(hidden_stream_ids or set())
        self.endResetModel()

    def set_program_texts(self, program_texts: dict[int, str]) -> None:
        self._program_texts = program_texts
        if self._channels:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._channels) - 1, 0)
            self.dataChanged.emit(top_left, bottom_right, [ChannelRoles.CURRENT_PROGRAM_TEXT])

    def set_playing_stream_id(self, stream_id: int | None) -> None:
        previous = self._playing_stream_id
        self._playing_stream_id = stream_id
        changed_rows = [
            i for i, ch in enumerate(self._channels)
            if ch.stream_id in (previous, stream_id)
        ]
        for row in changed_rows:
            idx = self.index(row, 0)
            self.dataChanged.emit(idx, idx, [ChannelRoles.IS_PLAYING])

    def channel_at(self, index: QModelIndex) -> LiveStream | None:
        if not index.isValid() or index.row() >= len(self._channels):
            return None
        return self._channels[index.row()]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        return len(self._channels)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= len(self._channels):
            return None
        channel = self._channels[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return f"{index.row() + 1:>3}  {channel.name}"
        if role == ChannelRoles.STREAM_ID:
            return channel.stream_id
        if role == ChannelRoles.CHANNEL_NUMBER:
            return index.row() + 1
        if role == ChannelRoles.CHANNEL_NAME:
            return channel.name
        if role == ChannelRoles.LOGO_URL:
            return channel.logo_url
        if role == ChannelRoles.CURRENT_PROGRAM_TEXT:
            return self._program_texts.get(channel.stream_id, "")
        if role == ChannelRoles.IS_PLAYING:
            return channel.stream_id == self._playing_stream_id
        if role == ChannelRoles.IS_HIDDEN:
            return channel.stream_id in self._hidden_stream_ids
        return None


class EpgListModel(QAbstractListModel):
    def __init__(self) -> None:
        super().__init__()
        self._programs: list[Program] = []
        self._message = "Select a channel to see today's EPG."

    def set_message(self, message: str) -> None:
        self.beginResetModel()
        self._programs = []
        self._message = message
        self.endResetModel()

    def set_programs(self, programs: list[Program]) -> None:
        self.beginResetModel()
        self._programs = programs
        self._message = ""
        self.endResetModel()

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        if parent.isValid():
            return 0
        if self._programs:
            return len(self._programs)
        return 1

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or index.row() >= self.rowCount():
            return None

        if not self._programs:
            if role == Qt.ItemDataRole.DisplayRole:
                return self._message
            return None

        program = self._programs[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            start = _format_local_time(program.start_utc)
            stop = _format_local_time(program.stop_utc)
            return f"{start}–{stop}  {program.title}"
        if role == Qt.ItemDataRole.ToolTipRole:
            return program.description
        return None


def _format_local_time(timestamp_utc: int) -> str:
    return datetime.fromtimestamp(timestamp_utc).strftime("%H:%M")
