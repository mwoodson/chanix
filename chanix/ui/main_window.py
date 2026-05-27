from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
import sqlite3

from PyQt6.QtCore import QEvent, QObject, QModelIndex, QItemSelectionModel, QSortFilterProxyModel, QThreadPool, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QCloseEvent, QColor, QIcon, QKeyEvent, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QPushButton,
    QProgressBar,
    QSplitter,
    QSizePolicy,
    QStackedLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..api.models import Category, LiveStream
from ..api.xtream_client import XtreamCredentials, build_stream_url
from ..config import IptvProfile, UiConfig, load_app_config, load_profile, ordered_profiles, profile_db_path, save_app_config, set_ui_config
from ..db import store
from ..epg.models import Program
from ..mpv_ipc.client import MpvIpcClient, MpvIpcError
from ..mpv_ipc.launcher import MpvLauncher
from ..mpv_ipc.player import ChannelPlayer
from ..sync import SyncResult
from .models import CategoryListModel, ChannelListModel, ChannelRoles, EpgListModel, PlaylistListModel
from .delegates import CategoryItemDelegate, ChannelItemDelegate, EpgItemDelegate
from .logo_cache import LogoCache
from .metadata import (
    StreamQualityInfo,
    format_program_subtitle,
    mpv_osd_text,
    mpv_title,
    normalize_description,
    stream_quality_from_mpv_properties,
)
from .refresh import RefreshTask
from .settings_dialog import SettingsDialog


class MpvUiSignals(QObject):
    playlist_pos_changed = pyqtSignal(int)
    info_osd_requested = pyqtSignal()
    next_requested = pyqtSignal()
    previous_requested = pyqtSignal()


class MainWindow(QMainWindow):
    def __init__(
        self,
        profiles: list[IptvProfile],
        *,
        active_profile_name: str | None = None,
    ) -> None:
        super().__init__()
        self.setWindowTitle("Chanix")
        self.resize(1280, 740)

        self._profiles = profiles
        self._app_config = load_app_config()
        self._active_profile: IptvProfile | None = None
        self._creds: XtreamCredentials | None = None
        self._db_path: Path | None = None
        self._conn: sqlite3.Connection | None = None

        # mpv sidecar (lazy: started on first channel click)
        self._launcher: MpvLauncher | None = None
        self._ipc: MpvIpcClient | None = None
        self._player: ChannelPlayer | None = None
        self._player_profile_name: str | None = None
        self._player_category_id: str | None = None
        self._player_db_path: Path | None = None
        self._selected_channel_boundary_utc: int | None = None
        self._last_volume: float | None = None
        self._refreshing_profiles: set[str] = set()
        self._logo_cache = LogoCache()
        self._mpv_signals = MpvUiSignals()
        self._mpv_signals.playlist_pos_changed.connect(self._on_mpv_playlist_pos_changed)
        self._mpv_signals.info_osd_requested.connect(self._show_current_player_osd)
        self._mpv_signals.next_requested.connect(self._play_next_from_mpv)
        self._mpv_signals.previous_requested.connect(self._play_previous_from_mpv)

        self._build_ui()
        self._build_menu()
        self._install_shortcuts()
        self.playlist_model.set_profiles(profiles)
        self._select_initial_profile(active_profile_name)

        # auto-refresh shortly after startup
        QTimer.singleShot(self._app_config.refresh.startup_delay_ms, self._start_refresh)
        self._program_timer = QTimer(self)
        self._program_timer.setInterval(self._app_config.refresh.program_poll_ms)
        self._program_timer.timeout.connect(self._refresh_visible_program_context)
        self._program_timer.start()
        self._epg_boundary_timer = QTimer(self)
        self._epg_boundary_timer.setSingleShot(True)
        self._epg_boundary_timer.timeout.connect(self._refresh_visible_program_context)

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu("Settings")
        settings_action = menu.addAction("Settings...")
        settings_action.triggered.connect(self._open_settings_dialog)

    def _install_shortcuts(self) -> None:
        self._shortcut_find = QShortcut(QKeySequence.StandardKey.Find, self)
        self._shortcut_find.activated.connect(self._focus_contextual_search)
        self._shortcut_alt_up = QShortcut(QKeySequence("Alt+Up"), self)
        self._shortcut_alt_up.activated.connect(lambda: self._move_focused_list(-1))
        self._shortcut_alt_down = QShortcut(QKeySequence("Alt+Down"), self)
        self._shortcut_alt_down.activated.connect(lambda: self._move_focused_list(1))
        self._shortcut_alt_page_up = QShortcut(QKeySequence("Alt+PgUp"), self)
        self._shortcut_alt_page_up.activated.connect(
            lambda: self._move_focused_list(-self._app_config.ui.reorder_jump_size)
        )
        self._shortcut_alt_page_down = QShortcut(QKeySequence("Alt+PgDown"), self)
        self._shortcut_alt_page_down.activated.connect(
            lambda: self._move_focused_list(self._app_config.ui.reorder_jump_size)
        )
        self._shortcut_hide = QShortcut(QKeySequence("Ctrl+H"), self)
        self._shortcut_hide.activated.connect(self._toggle_hidden_for_focused_list)

    def _focus_contextual_search(self) -> None:
        if (
            self._focus_within(self.cat_view)
            or self._focus_within(self.group_search_header)
            or self._focus_within(self.playlist_view)
        ):
            self.group_search_header.activate()
        else:
            self.channel_search_header.activate()

    def _move_focused_list(self, direction: int) -> None:
        if self._focus_within(self.playlist_view):
            self._move_current_playlist(direction)
        elif self._focus_within(self.cat_view):
            self._move_current_category(direction)
        elif self._focus_within(self.ch_view):
            self._move_current_channel(direction)

    def _toggle_hidden_for_focused_list(self) -> None:
        if self._focus_within(self.cat_view):
            self._toggle_current_category_hidden()
        elif self._focus_within(self.ch_view):
            self._toggle_current_channel_hidden()

    def _focus_within(self, widget: QWidget) -> bool:
        focused = self.focusWidget()
        while focused is not None:
            if focused is widget:
                return True
            focused = focused.parentWidget()
        return False

    # ---- ui ----------------------------------------------------------

    def _build_ui(self) -> None:
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(6)
        self.splitter.setChildrenCollapsible(False)

        self.playlist_view = QListView()
        self.playlist_model = PlaylistListModel()
        self.playlist_view.setModel(self.playlist_model)
        self.playlist_view.setObjectName("NavList")
        self.playlist_view.setFrameShape(QFrame.Shape.NoFrame)
        self.playlist_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.playlist_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.playlist_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.playlist_view.setSpacing(1)
        self.playlist_view.setMaximumHeight(120)
        self.playlist_view.setMinimumHeight(74)
        self.playlist_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.playlist_refresh_button = QToolButton()
        self.playlist_refresh_button.setText("↻")
        self.playlist_refresh_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.playlist_refresh_button.setToolTip("Refresh the selected playlist")
        self.playlist_refresh_button.clicked.connect(self._start_refresh)
        playlist_sel = self.playlist_view.selectionModel()
        if playlist_sel is not None:
            playlist_sel.currentChanged.connect(self._on_playlist_changed)

        self.playlist_up_button = QPushButton("↑")
        self.playlist_up_button.setToolTip("Move selected playlist up")
        _enable_auto_repeat(self.playlist_up_button)
        self.playlist_up_button.clicked.connect(lambda: self._move_current_playlist(-1))
        self.playlist_down_button = QPushButton("↓")
        self.playlist_down_button.setToolTip("Move selected playlist down")
        _enable_auto_repeat(self.playlist_down_button)
        self.playlist_down_button.clicked.connect(lambda: self._move_current_playlist(1))
        playlist_actions = _quiet_button_row(
            self.playlist_refresh_button,
            self.playlist_up_button,
            self.playlist_down_button,
        )

        self.cat_view = QListView()
        self.cat_model = CategoryListModel()
        self.cat_proxy = QSortFilterProxyModel()
        self.cat_proxy.setSourceModel(self.cat_model)
        self.cat_proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.cat_proxy.setFilterRole(Qt.ItemDataRole.DisplayRole)
        self.group_search_header = _PaneSearchHeader("Groups", "Search groups…", "Ctrl+F")
        self.group_search = self.group_search_header.line_edit
        self.group_search_header.line_edit.textChanged.connect(self.cat_proxy.setFilterFixedString)
        self.cat_view.setModel(self.cat_proxy)
        self.cat_view.setItemDelegate(CategoryItemDelegate(self.cat_view))
        self.cat_view.setObjectName("NavList")
        self.cat_view.setFrameShape(QFrame.Shape.NoFrame)
        self.cat_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.cat_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cat_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.cat_view.setSpacing(1)
        sel = self.cat_view.selectionModel()
        if sel is not None:
            sel.currentChanged.connect(self._on_category_changed)
            sel.selectionChanged.connect(lambda _selected, _deselected: self._update_category_hidden_button())

        self.group_up_button = QPushButton("↑")
        self.group_up_button.setToolTip("Move selected group up")
        _enable_auto_repeat(self.group_up_button)
        self.group_up_button.clicked.connect(lambda: self._move_current_category(-1))
        self.group_down_button = QPushButton("↓")
        self.group_down_button.setToolTip("Move selected group down")
        _enable_auto_repeat(self.group_down_button)
        self.group_down_button.clicked.connect(lambda: self._move_current_category(1))
        self.group_hide_button = QPushButton("Hide")
        self.group_hide_button.setToolTip("Hide or unhide selected group")
        self.group_hide_button.clicked.connect(self._toggle_current_category_hidden)
        self.show_hidden_groups_check = _visibility_toggle_button(
            tooltip_off="Show hidden groups",
            tooltip_on="Showing hidden groups",
            checked=False,
        )
        self.show_hidden_groups_check.setMaximumWidth(24)
        self.show_hidden_groups_check.toggled.connect(lambda _checked: self._reload_categories())
        group_actions = _quiet_button_row(
            self.group_up_button,
            self.group_down_button,
            self.group_hide_button,
            self.show_hidden_groups_check,
        )

        self.left_rail = QFrame()
        self.left_rail.setObjectName("NavRail")
        left_layout = QVBoxLayout(self.left_rail)
        left_layout.setContentsMargins(12, 14, 12, 14)
        left_layout.setSpacing(10)
        playlists_header = QWidget()
        playlists_header_layout = QHBoxLayout(playlists_header)
        playlists_header_layout.setContentsMargins(0, 0, 0, 0)
        playlists_header_layout.setSpacing(8)
        playlists_header_layout.addWidget(_section_label("Playlists"))
        playlists_header_layout.addStretch(1)
        playlists_header_layout.addWidget(playlist_actions)
        left_layout.addWidget(playlists_header)
        left_layout.addWidget(self.playlist_view)
        left_layout.addSpacing(4)
        groups_header = QWidget()
        groups_header_layout = QHBoxLayout(groups_header)
        groups_header_layout.setContentsMargins(0, 0, 0, 0)
        groups_header_layout.setSpacing(8)
        groups_header_layout.addWidget(self.group_search_header, 1)
        groups_header_layout.addWidget(group_actions)
        left_layout.addWidget(groups_header)
        left_layout.addWidget(self.cat_view, 1)

        self.ch_view = QListView()
        self.ch_model = ChannelListModel()
        self.ch_proxy = QSortFilterProxyModel()
        self.ch_proxy.setSourceModel(self.ch_model)
        self.ch_proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.ch_proxy.setFilterRole(ChannelRoles.CHANNEL_NAME)
        self.channel_search_header = _PaneSearchHeader("Channels", "Search channels…", "Ctrl+F")
        self.channel_search = self.channel_search_header.line_edit
        self.channel_search_header.line_edit.setMinimumWidth(220)
        self.channel_search_header.line_edit.textChanged.connect(self.ch_proxy.setFilterFixedString)
        self.channel_context_status = QLabel("No playlist selected")
        self.channel_context_status.setObjectName("ToolbarStatus")
        self.channel_context_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ch_view.setModel(self.ch_proxy)
        self.ch_view.setObjectName("ChannelList")
        self.ch_view.setItemDelegate(ChannelItemDelegate(self._logo_cache, self.ch_view))
        self.ch_view.setFrameShape(QFrame.Shape.NoFrame)
        self.ch_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.ch_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.ch_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.ch_view.setMouseTracking(True)
        self.ch_view.setSpacing(0)
        self._logo_cache.loaded.connect(lambda _url: self.ch_view.viewport().update())
        ch_sel = self.ch_view.selectionModel()
        if ch_sel is not None:
            ch_sel.currentChanged.connect(self._on_channel_changed)
            ch_sel.selectionChanged.connect(lambda _selected, _deselected: self._update_channel_hidden_button())
        # 'activated' = double-click or Enter; doubleClicked is redundant but
        # makes single-click behaviour clearer if we ever want to add it.
        self.ch_view.activated.connect(self._on_channel_activated)
        self.ch_view.doubleClicked.connect(self._on_channel_activated)

        self.channel_up_button = QPushButton("↑")
        self.channel_up_button.setToolTip("Move selected channel up")
        _enable_auto_repeat(self.channel_up_button)
        self.channel_up_button.clicked.connect(lambda: self._move_current_channel(-1))
        self.channel_down_button = QPushButton("↓")
        self.channel_down_button.setToolTip("Move selected channel down")
        _enable_auto_repeat(self.channel_down_button)
        self.channel_down_button.clicked.connect(lambda: self._move_current_channel(1))
        self.channel_hide_button = QPushButton("Hide")
        self.channel_hide_button.setToolTip("Hide or unhide selected channel")
        self.channel_hide_button.clicked.connect(self._toggle_current_channel_hidden)
        self.show_hidden_channels_check = _visibility_toggle_button(
            tooltip_off="Show hidden channels",
            tooltip_on="Showing hidden channels",
            checked=False,
        )
        self.show_hidden_channels_check.setMaximumWidth(24)
        self.show_hidden_channels_check.toggled.connect(lambda _checked: self._reload_current_category_channels())
        channel_actions = _quiet_button_row(
            self.channel_up_button,
            self.channel_down_button,
            self.channel_hide_button,
            self.show_hidden_channels_check,
        )
        channel_header = QWidget()
        channel_header_layout = QHBoxLayout(channel_header)
        channel_header_layout.setContentsMargins(0, 0, 0, 0)
        channel_header_layout.setSpacing(8)
        channel_header_layout.addWidget(self.channel_search_header, 1)
        channel_header_layout.addWidget(self.channel_context_status)
        channel_header_layout.addWidget(channel_actions)

        self.now_title = QLabel("Select a channel")
        self.now_title.setObjectName("NowTitle")
        self.now_time = QLabel("Now")
        self.now_time.setObjectName("Muted")
        self.now_progress = QProgressBar()
        self.now_progress.setRange(0, 100)
        self.now_progress.setValue(0)
        self.now_progress.setTextVisible(False)
        self.next_title = QLabel("Next: —")
        self.next_title.setObjectName("Muted")
        self.now_description = QLabel("No description available.")
        self.now_description.setObjectName("Muted")
        self.now_description.setWordWrap(True)
        self.now_card = QFrame()
        self.now_card.setObjectName("EpgCard")
        now_layout = QVBoxLayout(self.now_card)
        now_layout.setContentsMargins(18, 18, 18, 18)
        now_layout.setSpacing(12)
        self.now_time.setObjectName("NowMeta")
        self.now_title.setWordWrap(True)
        now_layout.addWidget(self.now_time)
        now_layout.addWidget(self.now_title)
        now_layout.addSpacing(4)
        now_layout.addWidget(self.now_progress)
        now_layout.addWidget(self.now_description)
        now_layout.addSpacing(2)
        now_layout.addWidget(self.next_title)

        self.epg_view = QListView()
        self.epg_model = EpgListModel()
        self.epg_view.setModel(self.epg_model)
        self.epg_view.setObjectName("EpgList")
        self.epg_view.setItemDelegate(EpgItemDelegate(self.epg_view))
        self.epg_view.setFrameShape(QFrame.Shape.NoFrame)
        self.epg_view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.epg_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.epg_view.setMouseTracking(True)
        self.epg_view.setSpacing(2)

        self.splitter.addWidget(self.left_rail)
        self.splitter.addWidget(_pane("Channels", self.ch_view, header_widget=channel_header))
        self.splitter.addWidget(_pane("EPG", self.now_card, self.epg_view))
        self.splitter.setSizes(_shell_splitter_sizes(self._app_config.ui.splitter_sizes))
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)

        self.setCentralWidget(self.splitter)
        self.statusBar().showMessage("Ready")

    def _open_settings_dialog(self) -> None:
        dialog = SettingsDialog(self)
        if dialog.exec() == SettingsDialog.DialogCode.Accepted:
            self._reload_profiles_from_config()

    def _reload_profiles_from_config(self) -> None:
        config = load_app_config()
        self._app_config = config
        profiles = [profile for profile in ordered_profiles(config) if profile.enabled]
        enabled_names = {profile.name for profile in profiles}
        active_profile_name = (
            config.active_profile if config.active_profile in enabled_names else None
        )
        if not profiles:
            legacy_profile = load_profile()
            if legacy_profile is not None:
                profiles = [legacy_profile]
                active_profile_name = legacy_profile.name

        self._profiles = profiles
        self.playlist_model.set_profiles(profiles)
        self.splitter.setSizes(_shell_splitter_sizes(config.ui.splitter_sizes))
        self._program_timer.setInterval(config.refresh.program_poll_ms)
        if self._ipc is not None:
            self._install_mpv_info_binding(self._ipc)
        if profiles:
            target = self._active_profile.name if self._active_profile is not None else active_profile_name
            self._select_initial_profile(target)
        else:
            self._set_toolbar_status("No playlists configured")

    # ---- model loading ----------------------------------------------

    def _select_initial_profile(self, active_profile_name: str | None) -> None:
        if not self._profiles:
            self.statusBar().showMessage("No playlists configured")
            self._set_toolbar_status("No playlists configured")
            return

        row = 0
        if active_profile_name is not None:
            for i, profile in enumerate(self._profiles):
                if profile.name == active_profile_name:
                    row = i
                    break

        index = self.playlist_model.index(row, 0)
        self.playlist_view.setCurrentIndex(index)
        self._switch_profile(self._profiles[row])

    def _on_playlist_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        profile = self.playlist_model.profile_at(current)
        if profile is None:
            return
        self._switch_profile(profile)

    def _move_current_playlist(self, direction: int) -> None:
        if not self._profiles:
            return
        rows = self._selected_playlist_rows()
        if not rows:
            return
        profiles = list(self._profiles)
        selected_names = [profiles[row].name for row in rows if 0 <= row < len(profiles)]
        new_rows = _move_selected_rows(profiles, rows, direction)
        if new_rows == rows:
            return
        self._profiles = profiles
        self.playlist_model.set_profiles(profiles)
        self._select_playlist_names(selected_names)
        self._app_config = load_app_config()
        self._app_config = _set_profile_order(self._app_config, [profile.name for profile in profiles])
        save_app_config(self._app_config)

    def _selected_playlist_rows(self) -> list[int]:
        selection = self.playlist_view.selectionModel()
        if selection is None:
            return []
        rows = {index.row() for index in selection.selectedIndexes() if index.isValid()}
        current = self.playlist_view.currentIndex()
        if current.isValid():
            rows.add(current.row())
        return sorted(row for row in rows if 0 <= row < self.playlist_model.rowCount())

    def _select_playlist_rows(self, rows: list[int]) -> None:
        selection = self.playlist_view.selectionModel()
        if selection is None or not rows:
            return
        selection.clearSelection()
        for row in rows:
            index = self.playlist_model.index(row, 0)
            selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        selection.setCurrentIndex(
            self.playlist_model.index(rows[0], 0),
            QItemSelectionModel.SelectionFlag.NoUpdate,
        )

    def _select_playlist_names(self, names: list[str]) -> None:
        rows = [
            row
            for row, profile in enumerate(self._profiles)
            if profile.name in set(names)
        ]
        self._select_playlist_rows(rows)

    def _switch_profile(self, profile: IptvProfile) -> None:
        if self._active_profile is not None and self._active_profile.name == profile.name:
            return

        if self._conn is not None:
            self._conn.close()

        self._active_profile = profile
        self._creds = profile.credentials
        self._db_path = profile_db_path(profile)
        self._conn = store.connect(self._db_path)
        store.apply_schema(self._conn)
        self.ch_model.set_channels([])
        self.ch_model.set_playing_stream_id(None)
        self.channel_search.clear()
        self._reset_epg_card("Select a channel", "Now", "Next: —")
        self.epg_model.set_message("Select a channel to see today's EPG.")
        self._reload_categories()
        if self.cat_model.rowCount() == 0:
            self._start_refresh()
        self.statusBar().showMessage(f"Playlist: {profile.name}")
        self._set_toolbar_status(f"Playlist · {profile.name}")

    def _reload_categories(self) -> None:
        if self._conn is None:
            return
        cats = store.list_visible_categories(
            self._conn,
            include_hidden=self.show_hidden_groups_check.isChecked(),
        )
        self.cat_model.set_categories(cats, self._hidden_category_ids(cats))
        if cats:
            self.statusBar().showMessage(f"{len(cats)} categories")
            self._set_toolbar_status(f"Groups · {len(cats)}")
        else:
            self.statusBar().showMessage("No categories yet — refresh in progress…")
            self._set_toolbar_status("Groups · loading…")
        self._update_visibility_toggle(self.show_hidden_groups_check)

    def _on_category_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if self._conn is None:
            return
        cat = self._category_at_view_index(current)
        if cat is None:
            self.ch_model.set_channels([])
            self.ch_model.set_program_texts({})
            self._reset_epg_card("Select a channel", "Now", "Next: —")
            self.epg_model.set_message("Select a channel to see today's EPG.")
            self._set_toolbar_status("Channels · none")
            self._update_category_hidden_button()
            self._update_channel_hidden_button()
            return
        channels = store.visible_channels_in_category(
            self._conn,
            cat.id,
            include_hidden=self.show_hidden_channels_check.isChecked(),
        )
        self.ch_model.set_channels(channels, self._hidden_channel_ids(channels))
        self._update_channel_program_texts(channels)
        self.channel_search.clear()
        self._reset_epg_card("Select a channel", "Now", "Next: —")
        self.epg_model.set_message("Select a channel to see today's EPG.")
        self.statusBar().showMessage(f"{cat.name}: {len(channels)} channels")
        self._set_toolbar_status(f"{cat.name} · {len(channels)} channels")
        self._update_category_hidden_button()

    def _toggle_current_category_hidden(self) -> None:
        if self._conn is None:
            return
        cats = self._selected_categories()
        if not cats:
            return
        hide = all(store.category_hidden(self._conn, cat.id) for cat in cats)
        with self._conn:
            for cat in cats:
                store.set_category_hidden(self._conn, cat.id, not hide)
        action = "Unhid" if hide else "Hidden"
        noun = "groups" if len(cats) != 1 else "group"
        self.statusBar().showMessage(f"{action} {len(cats)} {noun}")
        self._reload_categories()

    def _move_current_category(self, direction: int) -> None:
        if self._conn is None:
            return
        cats = store.list_visible_categories(
            self._conn,
            include_hidden=self.show_hidden_groups_check.isChecked(),
        )
        selected_rows = self._selected_category_rows()
        if not selected_rows:
            return
        selected_ids = [cats[row].id for row in selected_rows if 0 <= row < len(cats)]
        new_rows = _move_selected_rows(cats, selected_rows, direction)
        if new_rows == selected_rows:
            return
        with self._conn:
            for idx, cat in enumerate(cats):
                store.set_category_user_order(self._conn, cat.id, idx)
        self.cat_model.set_categories(cats, self._hidden_category_ids(cats))
        self._select_category_ids(selected_ids)

    def _toggle_current_channel_hidden(self) -> None:
        if self._conn is None:
            return
        channels = self._selected_channels()
        if not channels:
            return
        hide = all(store.channel_hidden(self._conn, channel.stream_id) for channel in channels)
        with self._conn:
            for channel in channels:
                store.set_channel_hidden(self._conn, channel.stream_id, not hide)
        action = "Unhid" if hide else "Hidden"
        noun = "channels" if len(channels) != 1 else "channel"
        self.statusBar().showMessage(f"{action} {len(channels)} {noun}")
        self._reload_current_category_channels()

    def _move_current_channel(self, direction: int) -> None:
        if self._conn is None:
            return
        cat = self._current_category()
        channels = (
            store.list_visible_channels(
                self._conn,
                include_hidden=self.show_hidden_channels_check.isChecked(),
            )
            if cat is None
            else store.visible_channels_in_category(
                self._conn,
                cat.id,
                include_hidden=self.show_hidden_channels_check.isChecked(),
            )
        )
        selected_rows = self._selected_channel_source_rows()
        if not selected_rows:
            return
        selected_ids = [channels[row].stream_id for row in selected_rows if 0 <= row < len(channels)]
        new_rows = _move_selected_rows(channels, selected_rows, direction)
        if new_rows == selected_rows:
            return
        with self._conn:
            for idx, channel in enumerate(channels):
                store.set_channel_user_order(self._conn, channel.stream_id, idx)
        self.ch_model.set_channels(channels, self._hidden_channel_ids(channels))
        self._update_channel_program_texts(channels)
        self._select_channel_ids(selected_ids)

    def _reload_current_category_channels(self) -> None:
        if self._conn is None:
            return
        cat = self._current_category()
        channels = (
            []
            if cat is None
            else store.visible_channels_in_category(
                self._conn,
                cat.id,
                include_hidden=self.show_hidden_channels_check.isChecked(),
            )
        )
        self.ch_model.set_channels(channels, self._hidden_channel_ids(channels))
        self._update_channel_program_texts(channels)
        self._update_channel_hidden_button()

    def _selected_categories(self) -> list[Category]:
        return [
            cat
            for row in self._selected_category_rows()
            if (cat := self.cat_model.category_at(self.cat_model.index(row, 0))) is not None
        ]

    def _selected_category_rows(self) -> list[int]:
        selection = self.cat_view.selectionModel()
        if selection is None:
            return []
        rows = {
            self.cat_proxy.mapToSource(index).row()
            for index in selection.selectedIndexes()
            if index.isValid() and self.cat_proxy.mapToSource(index).isValid()
        }
        current = self.cat_proxy.mapToSource(self.cat_view.currentIndex())
        if current.isValid():
            rows.add(current.row())
        return sorted(row for row in rows if 0 <= row < self.cat_model.rowCount())

    def _select_category_rows(self, rows: list[int]) -> None:
        selection = self.cat_view.selectionModel()
        if selection is None or not rows:
            return
        selection.clearSelection()
        for row in rows:
            index = self.cat_proxy.mapFromSource(self.cat_model.index(row, 0))
            if index.isValid():
                selection.select(index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        first = self.cat_proxy.mapFromSource(self.cat_model.index(rows[0], 0))
        if first.isValid():
            selection.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)

    def _select_category_ids(self, category_ids: list[str]) -> None:
        ids = set(category_ids)
        rows = [
            row
            for row in range(self.cat_model.rowCount())
            if (cat := self.cat_model.category_at(self.cat_model.index(row, 0))) is not None
            and cat.id in ids
        ]
        self._select_category_rows(rows)

    def _category_at_view_index(self, index: QModelIndex) -> Category | None:
        if not index.isValid():
            return None
        return self.cat_model.category_at(self.cat_proxy.mapToSource(index))

    def _current_category(self) -> Category | None:
        return self._category_at_view_index(self.cat_view.currentIndex())

    def _selected_channels(self) -> list[LiveStream]:
        return [
            channel
            for row in self._selected_channel_source_rows()
            if (channel := self.ch_model.channel_at(self.ch_model.index(row, 0))) is not None
        ]

    def _selected_channel_source_rows(self) -> list[int]:
        selection = self.ch_view.selectionModel()
        if selection is None:
            return []
        rows = {
            self.ch_proxy.mapToSource(index).row()
            for index in selection.selectedIndexes()
            if index.isValid() and self.ch_proxy.mapToSource(index).isValid()
        }
        current = self.ch_proxy.mapToSource(self.ch_view.currentIndex())
        if current.isValid():
            rows.add(current.row())
        return sorted(row for row in rows if 0 <= row < self.ch_model.rowCount())

    def _select_channel_source_rows(self, rows: list[int]) -> None:
        selection = self.ch_view.selectionModel()
        if selection is None or not rows:
            return
        selection.clearSelection()
        first_proxy: QModelIndex | None = None
        for row in rows:
            proxy_index = self.ch_proxy.mapFromSource(self.ch_model.index(row, 0))
            if not proxy_index.isValid():
                continue
            if first_proxy is None:
                first_proxy = proxy_index
            selection.select(proxy_index, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if first_proxy is not None:
            selection.setCurrentIndex(
                first_proxy,
                QItemSelectionModel.SelectionFlag.NoUpdate,
            )

    def _select_channel_ids(self, stream_ids: list[int]) -> None:
        ids = set(stream_ids)
        rows = [
            row
            for row in range(self.ch_model.rowCount())
            if (channel := self.ch_model.channel_at(self.ch_model.index(row, 0))) is not None
            and channel.stream_id in ids
        ]
        self._select_channel_source_rows(rows)

    def _update_category_hidden_button(self) -> None:
        if self._conn is None:
            self.group_hide_button.setText("Hide")
            return
        cats = self._selected_categories()
        hidden = bool(cats and all(store.category_hidden(self._conn, cat.id) for cat in cats))
        self.group_hide_button.setText("Unhide" if hidden else "Hide")

    def _update_channel_hidden_button(self) -> None:
        if self._conn is None:
            self.channel_hide_button.setText("Hide")
            return
        channels = self._selected_channels()
        hidden = bool(channels and all(store.channel_hidden(self._conn, channel.stream_id) for channel in channels))
        self.channel_hide_button.setText("Unhide" if hidden else "Hide")

    def _update_visibility_toggle(self, button: QToolButton) -> None:
        button.setIcon(_visibility_icon(button.isChecked()))
        if button is self.show_hidden_groups_check:
            button.setToolTip("Showing hidden groups" if button.isChecked() else "Show hidden groups")
        else:
            button.setToolTip("Showing hidden channels" if button.isChecked() else "Show hidden channels")

    def _hidden_category_ids(self, cats: list[Category]) -> set[str]:
        if self._conn is None:
            return set()
        return {
            cat.id
            for cat in cats
            if store.category_hidden(self._conn, cat.id)
        }

    def _hidden_channel_ids(self, channels: list[LiveStream]) -> set[int]:
        if self._conn is None:
            return set()
        return {
            channel.stream_id
            for channel in channels
            if store.channel_hidden(self._conn, channel.stream_id)
        }

    def _on_channel_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if self._conn is None:
            return
        ch = self._channel_at_view_index(current)
        self._update_channel_hidden_button()
        if ch is None:
            self._selected_channel_boundary_utc = None
            self._epg_boundary_timer.stop()
            self._reset_epg_card("Select a channel", "Now", "Next: —")
            self.epg_model.set_message("Select a channel to see today's EPG.")
            self._set_toolbar_status("Channel · none")
            return

        matched_epg_id = store.matched_epg_id_for(self._conn, ch.stream_id)
        if matched_epg_id is None:
            self._selected_channel_boundary_utc = None
            self._epg_boundary_timer.stop()
            self._reset_epg_card("No EPG match", ch.name, "Next: —")
            self.epg_model.set_message(f"No EPG match for {ch.name}.")
            self._set_toolbar_status(f"Channel · {ch.name}")
            return

        now = int(time.time())
        current_program = store.current_program(self._conn, matched_epg_id, now)
        start_utc, end_utc = _today_bounds_utc()
        programs = store.programs_in_range(self._conn, matched_epg_id, start_utc, end_utc)
        if not programs:
            self._selected_channel_boundary_utc = None
            self._epg_boundary_timer.stop()
            self._reset_epg_card("No programs today", ch.name, "Next: —")
            self.epg_model.set_message(f"No programs today for {ch.name}.")
            self._set_toolbar_status(f"Channel · {ch.name}")
            return

        self._update_epg_card(ch.name, programs, current_program, now)
        self.epg_model.set_programs(programs)
        self._schedule_epg_boundary_refresh(current_program)
        self._set_toolbar_status(f"Channel · {ch.name}")

    def _channel_at_view_index(self, index: QModelIndex) -> LiveStream | None:
        if not index.isValid():
            return None
        source_index = self.ch_proxy.mapToSource(index)
        return self.ch_model.channel_at(source_index)

    def _reset_epg_card(self, title: str, subtitle: str, next_text: str) -> None:
        self.now_time.setText(subtitle)
        self.now_title.setText(title)
        self.now_progress.setValue(0)
        self.now_description.setText("No description available.")
        self.next_title.setText(next_text)

    def _update_epg_card(
        self,
        channel_name: str,
        programs: list[Program],
        current_program: Program | None,
        now_utc: int,
    ) -> None:
        current = current_program
        if current is None:
            self._reset_epg_card("No current program", channel_name, _next_program_text(programs, now_utc))
            return

        self.now_time.setText(
            f"Now · {_format_local_time(current.start_utc)}–{_format_local_time(current.stop_utc)}"
        )
        self.now_title.setText(current.title)
        self.now_description.setText(normalize_description(current.description))
        duration = max(1, current.stop_utc - current.start_utc)
        elapsed = max(0, min(duration, now_utc - current.start_utc))
        self.now_progress.setValue(int(100 * elapsed / duration))
        self.next_title.setText(_next_program_text(programs, current.stop_utc))

    def _update_channel_program_texts(self, channels: list[LiveStream]) -> None:
        if self._conn is None:
            return
        now = int(time.time())
        matched = store.matched_epg_ids_for_streams(self._conn, [channel.stream_id for channel in channels])
        programs = store.current_programs_for_epg_ids(self._conn, matched.values(), now)
        texts: dict[int, str] = {}
        for channel in channels:
            matched_epg_id = matched.get(channel.stream_id)
            program = programs.get(matched_epg_id) if matched_epg_id is not None else None
            if program is None:
                texts[channel.stream_id] = "No EPG" if matched_epg_id is None else "No program now"
            else:
                texts[channel.stream_id] = format_program_subtitle(program)
        self.ch_model.set_program_texts(texts)

    def _schedule_epg_boundary_refresh(self, current_program: Program | None) -> None:
        self._epg_boundary_timer.stop()
        self._selected_channel_boundary_utc = current_program.stop_utc if current_program is not None else None
        if current_program is None:
            return
        delay_ms = max(1000, (current_program.stop_utc - int(time.time())) * 1000 + 250)
        self._epg_boundary_timer.start(delay_ms)

    def _refresh_visible_program_context(self) -> None:
        if self._conn is None:
            return
        channels = self._channels_for_playback(self._current_category_id())
        self._update_channel_program_texts(channels)
        current = self.ch_view.currentIndex()
        if current.isValid():
            self._on_channel_changed(current, QModelIndex())

    def _current_program_for(self, channel: LiveStream, now_utc: int | None = None) -> Program | None:
        if self._conn is None:
            return None
        matched_epg_id = store.matched_epg_id_for(self._conn, channel.stream_id)
        if matched_epg_id is None:
            return None
        return store.current_program(self._conn, matched_epg_id, now_utc or int(time.time()))

    # ---- channel activation -----------------------------------------

    def _on_channel_activated(self, index: QModelIndex) -> None:
        ch = self._channel_at_view_index(index)
        if ch is None:
            return

        # If mpv died (window closed, crashed) since we last touched it,
        # tear down stale state so the next ensure-start spawns fresh.
        if self._launcher is not None and not self._launcher.is_alive():
            self._teardown_player()

        category_id = self._current_category_id()
        if not self._ensure_player_started(category_id):
            return
        assert self._player is not None

        try:
            result = self._player.play_id(ch.stream_id)
        except MpvIpcError as e:
            # mpv died between is_alive() and the send; retry once with a fresh sidecar.
            self.statusBar().showMessage(f"mpv unreachable ({e}); restarting…")
            self._teardown_player()
            if not self._ensure_player_started(category_id):
                return
            assert self._player is not None
            try:
                result = self._player.play_id(ch.stream_id)
            except MpvIpcError as e2:
                self.statusBar().showMessage(f"play failed: {e2}")
                return

        if result is None:
            self.statusBar().showMessage(
                f"channel id={ch.stream_id} not in playlist (try refreshing)"
            )
        else:
            self.ch_model.set_playing_stream_id(result.stream_id)
            self._push_mpv_metadata(result)
            self.statusBar().showMessage(f"playing: {result.name}")

    def _push_mpv_metadata(self, channel: LiveStream) -> None:
        if self._ipc is None:
            return
        program = self._current_program_for(channel)
        try:
            self._ipc.set_property("force-media-title", mpv_title(channel, program))
        except MpvIpcError:
            pass

    def _push_mpv_metadata_for_player_context(self, channel: LiveStream) -> None:
        if self._ipc is None:
            return
        program = self._current_program_for_player_context(channel)
        try:
            self._ipc.set_property("force-media-title", mpv_title(channel, program))
        except MpvIpcError:
            pass

    def _show_current_player_osd(self) -> None:
        if self._ipc is None or self._player is None:
            return
        channel = self._player.current()
        if channel is None:
            return
        program = self._current_program_for_player_context(channel)
        quality = self._current_stream_quality()
        try:
            self._ipc.show_text(
                mpv_osd_text(channel, program, quality),
                duration_ms=self._app_config.playback.info_osd_duration_ms,
            )
        except MpvIpcError:
            pass

    def _current_stream_quality(self) -> StreamQualityInfo | None:
        if self._ipc is None:
            return None
        props: dict[str, object] = {}
        for name in (
            "width",
            "height",
            "video-codec",
            "container-fps",
            "estimated-vf-fps",
            "video-bitrate",
            "audio-codec",
            "audio-params/hr-channels",
            "audio-params/channel-count",
            "audio-params/samplerate",
            "audio-bitrate",
            "file-format",
        ):
            try:
                value = self._ipc.command("get_property", name, timeout=0.25)
            except MpvIpcError:
                continue
            if value is not None:
                props[name] = value
        return stream_quality_from_mpv_properties(props)

    def _current_program_for_player_context(self, channel: LiveStream) -> Program | None:
        if self._player_db_path is None:
            return self._current_program_for(channel)
        conn = store.connect(self._player_db_path)
        try:
            matched_epg_id = store.matched_epg_id_for(conn, channel.stream_id)
            if matched_epg_id is None:
                return None
            return store.current_program(conn, matched_epg_id, int(time.time()))
        finally:
            conn.close()

    def _on_mpv_event(self, msg: dict[str, object]) -> None:
        event = msg.get("event")
        if event == "client-message":
            args = msg.get("args")
            if isinstance(args, list) and args[:1] == ["iptv-show-osd"]:
                self._mpv_signals.info_osd_requested.emit()
            elif isinstance(args, list) and args[:1] == ["chanix-next"]:
                self._mpv_signals.next_requested.emit()
            elif isinstance(args, list) and args[:1] == ["chanix-prev"]:
                self._mpv_signals.previous_requested.emit()
            return

        if event != "property-change":
            return
        if msg.get("name") != "playlist-pos":
            return
        pos = msg.get("data")
        if isinstance(pos, int):
            self._mpv_signals.playlist_pos_changed.emit(pos)

    def _install_mpv_info_binding(self, ipc: MpvIpcClient) -> None:
        try:
            ipc.command(
                "define-section",
                "chanix",
                _mpv_info_binding(self._app_config.playback.show_mpv_info_key),
                "force",
            )
            ipc.command("enable-section", "chanix")
        except MpvIpcError:
            pass

    def _on_mpv_playlist_pos_changed(self, pos: int) -> None:
        if self._player is None or not (0 <= pos < len(self._player.streams)):
            return
        channel = self._player.streams[pos]
        self.ch_model.set_playing_stream_id(channel.stream_id)
        self._push_mpv_metadata_for_player_context(channel)
        self._sync_channel_selection(channel.stream_id)
        self.statusBar().showMessage(f"playing: {channel.name}")

    def _sync_channel_selection(self, stream_id: int) -> None:
        if self._player_profile_name != (self._active_profile.name if self._active_profile else None):
            return
        for row in range(self.ch_model.rowCount()):
            idx = self.ch_model.index(row, 0)
            channel = self.ch_model.channel_at(idx)
            if channel is None or channel.stream_id != stream_id:
                continue
            proxy_idx = self.ch_proxy.mapFromSource(idx)
            if not proxy_idx.isValid():
                return
            selection = self.ch_view.selectionModel()
            if selection is not None:
                selection.setCurrentIndex(
                    proxy_idx,
                    selection.SelectionFlag.ClearAndSelect | selection.SelectionFlag.Rows,
                )
            self.ch_view.scrollTo(proxy_idx, QListView.ScrollHint.PositionAtCenter)
            return

    def _play_next_from_mpv(self) -> None:
        if self._player is None:
            return
        channel = self._player.next()
        if channel is not None:
            self._on_mpv_playlist_pos_changed(self._player.streams.index(channel))

    def _play_previous_from_mpv(self) -> None:
        if self._player is None:
            return
        channel = self._player.prev()
        if channel is not None:
            self._on_mpv_playlist_pos_changed(self._player.streams.index(channel))

    def _teardown_player(self) -> None:
        """Forget the current mpv sidecar so the next click respawns."""
        if self._player is not None:
            volume = self._player.volume()
            if volume is not None:
                self._last_volume = volume
            try:
                self._player.cleanup()
            except Exception:
                pass
            self._player = None
        if self._ipc is not None:
            try:
                self._ipc.close()
            except Exception:
                pass
            self._ipc = None
        if self._launcher is not None:
            try:
                self._launcher.stop()
            except Exception:
                pass
            self._launcher = None
        self._player_profile_name = None
        self._player_category_id = None
        self._player_db_path = None

    def _ensure_player_started(self, category_id: str | None) -> bool:
        if (
            self._player is not None
            and self._active_profile is not None
            and self._player_profile_name == self._active_profile.name
            and self._player_category_id == category_id
        ):
            return True
        if self._conn is None or self._creds is None:
            self.statusBar().showMessage("Select a playlist first.")
            return False
        if self._player is not None:
            self._teardown_player()
        channels = self._channels_for_playback(category_id)
        if not channels:
            self.statusBar().showMessage("No channels in DB yet; let the refresh finish.")
            return False
        try:
            launcher = MpvLauncher()
            launcher.start()
            launcher.wait_ready(timeout=5.0)
            ipc = MpvIpcClient(launcher.socket_path)
            ipc.connect()
            ipc.add_event_handler(self._on_mpv_event)
            ipc.observe_property(1, "playlist-pos")
            self._install_mpv_info_binding(ipc)
            player = ChannelPlayer(
                ipc,
                channels,
                url_for=lambda sid: build_stream_url(self._creds, sid),
            )
            player.setup()
            if self._last_volume is not None:
                player.set_volume(self._last_volume)
        except Exception as e:
            self.statusBar().showMessage(f"failed to start mpv: {e}")
            return False
        self._launcher = launcher
        self._ipc = ipc
        self._player = player
        self._player_profile_name = self._active_profile.name if self._active_profile else None
        self._player_category_id = category_id
        self._player_db_path = self._db_path
        self.statusBar().showMessage(
            f"mpv up; {len(channels)} channels in playlist"
        )
        return True

    def _current_category_id(self) -> str | None:
        cat = self._current_category()
        return cat.id if cat is not None else None

    def _channels_for_playback(self, category_id: str | None) -> list[LiveStream]:
        if self._conn is None:
            return []
        if category_id is None:
            return store.list_visible_channels(self._conn)
        return store.visible_channels_in_category(self._conn, category_id)

    # ---- background refresh -----------------------------------------

    def _start_refresh(self) -> None:
        if self._creds is None or self._db_path is None or self._active_profile is None:
            self.statusBar().showMessage("No playlist selected")
            self._set_toolbar_status("No playlist selected")
            return
        profile_name = self._active_profile.name
        if profile_name in self._refreshing_profiles:
            self.statusBar().showMessage(f"Refreshing {profile_name} already in progress…")
            self._set_toolbar_status(f"Refresh · {profile_name}")
            return
        self._refreshing_profiles.add(profile_name)
        self.statusBar().showMessage(f"Refreshing {profile_name} in background…")
        self._set_toolbar_status(f"Refresh · {profile_name}")
        task = RefreshTask(self._creds, self._db_path)
        task.signals.progress.connect(
            lambda m, name=profile_name: self._on_refresh_progress(name, m)
        )
        task.signals.done.connect(
            lambda result, name=profile_name: self._on_refresh_done(name, result)
        )
        task.signals.error.connect(
            lambda msg, name=profile_name: self._on_refresh_error(name, msg)
        )
        QThreadPool.globalInstance().start(task)

    def _on_refresh_progress(self, profile_name: str, msg: str) -> None:
        if self._active_profile is not None and self._active_profile.name == profile_name:
            self.statusBar().showMessage(msg)

    def _on_refresh_done(self, profile_name: str, result: SyncResult) -> None:
        self._refreshing_profiles.discard(profile_name)
        if self._active_profile is None or self._active_profile.name != profile_name:
            return
        self._reload_categories()
        idx = self.cat_view.currentIndex()
        if idx.isValid():
            self._on_category_changed(idx, QModelIndex())
        ch_idx = self.ch_view.currentIndex()
        if ch_idx.isValid():
            self._on_channel_changed(ch_idx, QModelIndex())
        match_pct = 100 * result.epg_matched / max(1, result.channels)
        self.statusBar().showMessage(
            f"Refreshed: {result.channels} channels, "
            f"{result.programs} programs, {match_pct:.0f}% EPG match"
        )
        self._set_toolbar_status(f"{profile_name} · {result.channels} channels")

    def _on_refresh_error(self, profile_name: str, msg: str) -> None:
        self._refreshing_profiles.discard(profile_name)
        if self._active_profile is None or self._active_profile.name != profile_name:
            return
        self.statusBar().showMessage(f"Refresh failed: {msg}")
        self._set_toolbar_status(f"Refresh failed · {profile_name}")

    # ---- shutdown ----------------------------------------------------

    def closeEvent(self, event: QCloseEvent | None) -> None:
        try:
            self._save_ui_config()
            if self._player is not None:
                self._player.cleanup()
            if self._ipc is not None:
                try:
                    self._ipc.quit()
                except MpvIpcError:
                    pass
                self._ipc.close()
            if self._launcher is not None:
                self._launcher.stop()
            if self._conn is not None:
                self._conn.close()
        finally:
            super().closeEvent(event)

    def _save_ui_config(self) -> None:
        sizes = [int(size) for size in self.splitter.sizes()]
        if not sizes:
            return
        self._app_config = set_ui_config(
            self._app_config,
            UiConfig(theme=self._app_config.ui.theme, splitter_sizes=sizes),
        )
        save_app_config(self._app_config)

    def _set_toolbar_status(self, text: str) -> None:
        self.channel_context_status.setText(text)


class _PaneSearchHeader(QWidget):
    def __init__(self, title: str, placeholder: str, shortcut_hint: str) -> None:
        super().__init__()
        self._title = title
        self._placeholder = placeholder
        self._shortcut_hint = shortcut_hint
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.setSpacing(0)

        self._button = QToolButton()
        self._button.setObjectName("PaneSearchButton")
        self._button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._button.setAutoRaise(False)
        self._button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._button.setText(title.upper())
        self._button.setIcon(_search_icon())
        self._button.setToolTip(f"Click to search {title.lower()} ({shortcut_hint})")
        self._button.clicked.connect(self.activate)

        self._edit = QLineEdit()
        self._edit.setObjectName("PaneSearchEdit")
        self._edit.setPlaceholderText(placeholder)
        self._edit.setClearButtonEnabled(True)
        self._edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._edit.installEventFilter(self)

        self._stack.addWidget(self._button)
        self._stack.addWidget(self._edit)
        self._stack.setCurrentWidget(self._button)

    @property
    def line_edit(self) -> QLineEdit:
        return self._edit

    def activate(self) -> None:
        self._stack.setCurrentWidget(self._edit)
        self._edit.setFocus(Qt.FocusReason.MouseFocusReason)
        self._edit.selectAll()

    def deactivate(self) -> None:
        self._edit.clearFocus()
        self._stack.setCurrentWidget(self._button)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self._edit and event.type() == QEvent.Type.KeyPress:
            key_event = event
            if isinstance(key_event, QKeyEvent) and key_event.key() == Qt.Key.Key_Escape:
                if self._edit.text():
                    self._edit.clear()
                else:
                    self.deactivate()
                return True
        return super().eventFilter(obj, event)


def _search_icon() -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor("#9aa4b2"), 1.4)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(3, 3, 8, 8)
    painter.drawLine(9, 9, 13, 13)
    painter.end()
    return QIcon(pixmap)


def _today_bounds_utc() -> tuple[int, int]:
    now_local = datetime.fromtimestamp(time.time())
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = int(start_local.timestamp())
    return start_utc, start_utc + 24 * 60 * 60


def _pane(title: str, *widgets: QWidget, header_widget: QWidget | None = None) -> QFrame:
    frame = QFrame()
    frame.setObjectName("Pane")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(10, 10, 10, 10)
    layout.setSpacing(6)
    label = QLabel(title.upper())
    label.setObjectName("PaneTitle")
    if header_widget is None:
        layout.addWidget(label)
    else:
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(6)
        header_layout.addWidget(label)
        header_layout.addStretch(1)
        header_layout.addWidget(header_widget)
        layout.addWidget(header)
    for widget in widgets:
        layout.addWidget(widget)
    return frame


def _button_row(*buttons: QWidget) -> QWidget:
    widget = QWidget()
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(3)
    for button in buttons:
        if not button.objectName():
            button.setObjectName("QuietActionButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMaximumWidth(min(button.maximumWidth(), 42))
        button.setFixedHeight(24)
        layout.addWidget(button)
    return widget


def _quiet_button_row(*buttons: QWidget) -> QWidget:
    return _button_row(*buttons)


def _header_controls(*widgets: QWidget) -> QWidget:
    widget = QWidget()
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(6)
    for child in widgets:
        layout.addWidget(child)
    return widget


def _enable_auto_repeat(button: QPushButton) -> None:
    button.setAutoRepeat(True)
    button.setAutoRepeatDelay(275)
    button.setAutoRepeatInterval(70)


def _section_label(text: str) -> QLabel:
    label = QLabel(text.upper())
    label.setObjectName("SectionLabel")
    return label


def _visibility_toggle_button(*, tooltip_off: str, tooltip_on: str, checked: bool) -> QToolButton:
    button = QToolButton()
    button.setObjectName("VisibilityToggleButton")
    button.setCheckable(True)
    button.setChecked(checked)
    button.setAutoRaise(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
    button.setIcon(_visibility_icon(checked))
    button.setToolTip(tooltip_on if checked else tooltip_off)

    def _sync(state: bool) -> None:
        button.setIcon(_visibility_icon(state))
        button.setToolTip(tooltip_on if state else tooltip_off)

    button.toggled.connect(_sync)
    return button


def _visibility_icon(show_hidden: bool) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor("#9fc8ff") if show_hidden else QColor("#9aa4b2")
    painter.setPen(QPen(color, 1.35 if show_hidden else 1.2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(3, 5, 10, 6)
    painter.drawEllipse(6, 7, 4, 2)
    if not show_hidden:
        painter.drawLine(3, 13, 13, 3)
    painter.end()
    return QIcon(pixmap)


def _move_selected_rows[T](items: list[T], selected_rows: list[int], direction: int) -> list[int]:
    selected = set(selected_rows)
    for _ in range(abs(direction)):
        previous = set(selected)
        if direction < 0:
            for row in range(1, len(items)):
                if row in selected and row - 1 not in selected:
                    items[row - 1], items[row] = items[row], items[row - 1]
                    selected.remove(row)
                    selected.add(row - 1)
        elif direction > 0:
            for row in range(len(items) - 2, -1, -1):
                if row in selected and row + 1 not in selected:
                    items[row + 1], items[row] = items[row], items[row + 1]
                    selected.remove(row)
                    selected.add(row + 1)
        if selected == previous:
            break
    return sorted(selected)


def _set_profile_order(config, order: list[str]):  # type: ignore[no-untyped-def]
    return type(config)(
        version=config.version,
        active_profile=config.active_profile,
        profiles=dict(config.profiles),
        profile_order=order,
        ui=config.ui,
        playback=config.playback,
        refresh=config.refresh,
    )


def _shell_splitter_sizes(sizes: list[int]) -> list[int]:
    if len(sizes) >= 4:
        return [max(1, max(sizes[0], sizes[1])), max(1, sizes[2]), max(1, sizes[3])]
    if len(sizes) == 3:
        return [max(1, size) for size in sizes]
    if len(sizes) == 2:
        return [max(1, sizes[0]), max(1, sizes[1]), 360]
    if len(sizes) == 1:
        return [max(1, sizes[0]), 720, 360]
    return [260, 720, 360]


def _mpv_info_binding(key: str) -> str:
    clean = (key.strip() or "i")[0]
    bindings = [
        "> script-message chanix-next",
        "Shift+. script-message chanix-next",
        "< script-message chanix-prev",
        "Shift+, script-message chanix-prev",
        f"{clean} script-message iptv-show-osd",
    ]
    upper = clean.upper()
    lower = clean.lower()
    if upper != clean:
        bindings.append(f"{upper} script-message iptv-show-osd")
    if lower != clean and lower != upper:
        bindings.append(f"{lower} script-message iptv-show-osd")
    return "\n".join(dict.fromkeys(bindings))


def _format_local_time(timestamp_utc: int) -> str:
    return datetime.fromtimestamp(timestamp_utc).strftime("%H:%M")


def _next_program_text(programs: list[Program], after_utc: int) -> str:
    next_program = next((p for p in programs if p.start_utc >= after_utc), None)
    if next_program is None:
        return "Next: —"
    return f"Next: {_format_local_time(next_program.start_utc)}  {next_program.title}"
