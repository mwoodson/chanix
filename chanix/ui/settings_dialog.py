from __future__ import annotations

from pathlib import Path
from datetime import datetime
import time

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QFormLayout,
    QGridLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..api.xtream_client import XtreamCredentials
from ..api.xtream_client import XtreamClient, XtreamError
from ..config import (
    AppConfig,
    IptvProfile,
    PlaybackConfig,
    RefreshConfig,
    UiConfig,
    config_path,
    delete_profile,
    load_app_config,
    ordered_profiles,
    profile_db_path,
    reorder_profile,
    save_app_config,
    set_playback_config,
    set_active_profile,
    set_refresh_config,
    set_ui_config,
    upsert_profile,
)
from ..db import store


class SettingsDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(860, 520)

        self._config = load_app_config()
        self._selected_name: str | None = None

        self._build_ui()
        self._load_provider_list()

    def saved_config(self) -> AppConfig:
        return self._config

    def accept(self) -> None:
        try:
            self._save_form_into_config()
            self._save_other_tabs_into_config()
        except _AbortSave:
            return
        if not self._config.profiles:
            QMessageBox.warning(self, "Settings", "Add at least one provider before saving.")
            return
        save_app_config(self._config)
        super().accept()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        tabs = QTabWidget()
        tabs.addTab(self._build_providers_tab(), "Providers")
        tabs.addTab(self._build_playback_tab(), "Playback")
        tabs.addTab(self._build_ui_tab(), "UI")
        tabs.addTab(self._build_refresh_tab(), "Refresh")
        tabs.addTab(self._build_maintenance_tab(), "Maintenance")
        layout.addWidget(tabs)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _build_providers_tab(self) -> QWidget:
        tab = QWidget()
        layout = QGridLayout(tab)
        layout.setColumnStretch(0, 1)
        layout.setColumnStretch(1, 2)

        self.provider_list = QListWidget()
        self.provider_list.currentItemChanged.connect(self._on_provider_selected)

        list_actions = QHBoxLayout()
        self.new_button = QPushButton("New")
        self.new_button.clicked.connect(self._new_provider)
        self.delete_button = QPushButton("Delete")
        self.delete_button.clicked.connect(self._delete_provider)
        self.active_button = QPushButton("Set Default")
        self.active_button.clicked.connect(self._set_active_provider)
        self.provider_up_button = QPushButton("Up")
        self.provider_up_button.clicked.connect(lambda: self._move_provider(-1))
        self.provider_down_button = QPushButton("Down")
        self.provider_down_button.clicked.connect(lambda: self._move_provider(1))
        list_actions.addWidget(self.new_button)
        list_actions.addWidget(self.delete_button)
        list_actions.addWidget(self.active_button)
        list_actions.addWidget(self.provider_up_button)
        list_actions.addWidget(self.provider_down_button)

        left = QVBoxLayout()
        left.addWidget(QLabel("Providers"))
        left.addWidget(self.provider_list)
        left.addLayout(list_actions)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.host_edit = QLineEdit()
        self.user_edit = QLineEdit()
        self.password_edit = QLineEdit()
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.db_path_edit = QLineEdit()
        self.enabled_check = QCheckBox("Enabled")
        self.enabled_check.setChecked(True)
        self.account_card = self._build_account_card()

        db_row = QHBoxLayout()
        db_row.addWidget(self.db_path_edit)
        browse = QPushButton("Browse")
        browse.clicked.connect(self._browse_db_path)
        db_row.addWidget(browse)

        form.addRow("Name", self.name_edit)
        form.addRow("Host", self.host_edit)
        form.addRow("Username", self.user_edit)
        form.addRow("Password", self.password_edit)
        form.addRow("DB path", _wrap_layout(db_row))
        form.addRow("", self.enabled_check)

        save_provider = QPushButton("Save Provider")
        save_provider.clicked.connect(self._save_provider_clicked)
        test_button = QPushButton("Test Connection")
        test_button.clicked.connect(self._test_provider_connection)

        right = QVBoxLayout()
        right.addWidget(QLabel(f"Config: {config_path()}"))
        right.addLayout(form)
        right.addWidget(self.account_card)
        right.addStretch(1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(test_button)
        actions.addWidget(save_provider)
        right.addLayout(actions)

        layout.addLayout(left, 0, 0)
        layout.addLayout(right, 0, 1)
        return tab

    def _build_account_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("EpgCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        title = QLabel("Account")
        title.setObjectName("PaneTitle")
        layout.addWidget(title)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.account_status_value = QLabel("Not tested")
        self.account_expiry_value = QLabel("Unknown")
        self.account_connections_value = QLabel("Unknown")
        self.account_trial_value = QLabel("Unknown")
        self.account_last_refresh_value = QLabel("Never")
        self.account_cache_value = QLabel("No cache yet")
        self.account_message_value = QLabel("Use Test Connection to fetch account details.")
        self.account_message_value.setWordWrap(True)
        self.account_message_value.setObjectName("Muted")

        rows = [
            ("Status", self.account_status_value),
            ("Expiry", self.account_expiry_value),
            ("Connections", self.account_connections_value),
            ("Trial", self.account_trial_value),
            ("Last refresh", self.account_last_refresh_value),
            ("Cache", self.account_cache_value),
        ]
        for row, (label_text, value_label) in enumerate(rows):
            label = QLabel(label_text)
            label.setObjectName("Muted")
            grid.addWidget(label, row, 0)
            grid.addWidget(value_label, row, 1)

        layout.addLayout(grid)
        layout.addWidget(self.account_message_value)
        return card

    def _build_playback_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        self.mpv_info_key_edit = QLineEdit(self._config.playback.show_mpv_info_key)
        self.mpv_info_key_edit.setMaxLength(1)
        self.mpv_info_duration_spin = QSpinBox()
        self.mpv_info_duration_spin.setRange(1000, 60000)
        self.mpv_info_duration_spin.setSingleStep(1000)
        self.mpv_info_duration_spin.setSuffix(" ms")
        self.mpv_info_duration_spin.setValue(self._config.playback.info_osd_duration_ms)
        form.addRow("Info key", self.mpv_info_key_edit)
        form.addRow("Info OSD duration", self.mpv_info_duration_spin)
        return tab

    def _build_ui_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        self.ui_theme_edit = QLineEdit(self._config.ui.theme)
        self.splitter_sizes_edit = QLineEdit(
            ", ".join(str(v) for v in self._config.ui.splitter_sizes)
        )
        self.reorder_jump_spin = QSpinBox()
        self.reorder_jump_spin.setRange(2, 100)
        self.reorder_jump_spin.setValue(self._config.ui.reorder_jump_size)
        form.addRow("Theme", self.ui_theme_edit)
        form.addRow("Splitter sizes", self.splitter_sizes_edit)
        form.addRow("Reorder jump size", self.reorder_jump_spin)
        return tab

    def _build_refresh_tab(self) -> QWidget:
        tab = QWidget()
        form = QFormLayout(tab)
        self.startup_delay_spin = QSpinBox()
        self.startup_delay_spin.setRange(0, 60000)
        self.startup_delay_spin.setSingleStep(500)
        self.startup_delay_spin.setSuffix(" ms")
        self.startup_delay_spin.setValue(self._config.refresh.startup_delay_ms)
        self.program_poll_spin = QSpinBox()
        self.program_poll_spin.setRange(5000, 600000)
        self.program_poll_spin.setSingleStep(5000)
        self.program_poll_spin.setSuffix(" ms")
        self.program_poll_spin.setValue(self._config.refresh.program_poll_ms)
        form.addRow("Startup refresh delay", self.startup_delay_spin)
        form.addRow("Program poll interval", self.program_poll_spin)
        return tab

    def _build_maintenance_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        form = QFormLayout()
        self.cleanup_days_spin = QSpinBox()
        self.cleanup_days_spin.setRange(1, 3650)
        self.cleanup_days_spin.setValue(30)
        self.cleanup_days_spin.setSuffix(" days")
        form.addRow("Inactive retention", self.cleanup_days_spin)
        layout.addLayout(form)

        actions = QHBoxLayout()
        self.preview_cleanup_button = QPushButton("Preview Cleanup")
        self.preview_cleanup_button.clicked.connect(self._preview_cleanup)
        self.run_cleanup_button = QPushButton("Confirm Cleanup")
        self.run_cleanup_button.clicked.connect(self._run_cleanup)
        actions.addWidget(self.preview_cleanup_button)
        actions.addWidget(self.run_cleanup_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.cleanup_preview_text = QPlainTextEdit()
        self.cleanup_preview_text.setReadOnly(True)
        self.cleanup_preview_text.setPlainText(
            "Preview inactive groups/channels eligible for cleanup across all playlists."
        )
        layout.addWidget(self.cleanup_preview_text)
        return tab

    def _load_provider_list(self) -> None:
        self.provider_list.clear()
        for profile in ordered_profiles(self._config):
            label = profile.name
            if profile.name == self._config.active_profile:
                label = f"* {label}"
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, profile.name)
            self.provider_list.addItem(item)

        if self._selected_name and self._selected_name in self._config.profiles:
            self._select_provider(self._selected_name)
        elif self._config.active_profile is not None:
            self._select_provider(self._config.active_profile)
        elif self.provider_list.count() > 0:
            self.provider_list.setCurrentRow(0)
        else:
            self._clear_form()

    def _select_provider(self, name: str) -> None:
        for row in range(self.provider_list.count()):
            item = self.provider_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == name:
                self.provider_list.setCurrentItem(item)
                return

    def _on_provider_selected(self, current: QListWidgetItem | None, _previous: QListWidgetItem | None) -> None:
        if current is None:
            self._selected_name = None
            self._clear_form()
            return
        name = current.data(Qt.ItemDataRole.UserRole)
        if not isinstance(name, str):
            return
        self._selected_name = name
        profile = self._config.profiles.get(name)
        if profile is None:
            return
        self.name_edit.setText(profile.name)
        self.host_edit.setText(profile.credentials.base_url)
        self.user_edit.setText(profile.credentials.username)
        self.password_edit.setText(profile.credentials.password)
        self.db_path_edit.setText(str(profile.db_path) if profile.db_path is not None else "")
        self.enabled_check.setChecked(profile.enabled)
        self._reset_account_status()
        self._load_cache_status(profile)

    def _new_provider(self) -> None:
        self._selected_name = None
        self.provider_list.clearSelection()
        self._clear_form()
        self.name_edit.setFocus()

    def _clear_form(self) -> None:
        self.name_edit.clear()
        self.host_edit.clear()
        self.user_edit.clear()
        self.password_edit.clear()
        self.db_path_edit.clear()
        self.enabled_check.setChecked(True)
        self._reset_account_status()

    def _save_provider_clicked(self) -> None:
        try:
            self._save_form_into_config()
        except _AbortSave:
            return

    def _save_form_into_config(self) -> None:
        name = self.name_edit.text().strip()
        host = self.host_edit.text().strip()
        user = self.user_edit.text().strip()
        password = self.password_edit.text().strip()
        if not any((name, host, user, password)):
            return
        if not all((name, host, user, password)):
            QMessageBox.warning(self, "Settings", "Name, host, username, and password are required.")
            raise _AbortSave

        old_name = self._selected_name
        if old_name is not None and old_name != name:
            self._config = delete_profile(self._config, old_name)

        db_path_text = self.db_path_edit.text().strip()
        profile = IptvProfile(
            name=name,
            credentials=XtreamCredentials(
                base_url=host,
                username=user,
                password=password,
            ),
            db_path=Path(db_path_text).expanduser() if db_path_text else None,
            enabled=self.enabled_check.isChecked(),
        )
        make_active = self._config.active_profile is None or self._config.active_profile == old_name
        self._config = upsert_profile(self._config, profile, make_active=make_active)
        self._selected_name = name
        self._load_provider_list()
        self._load_cache_status(profile)

    def _delete_provider(self) -> None:
        if self._selected_name is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete Provider",
            f"Delete provider {self._selected_name!r}?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._config = delete_profile(self._config, self._selected_name)
        self._selected_name = None
        self._load_provider_list()

    def _set_active_provider(self) -> None:
        if self._selected_name is None:
            return
        self._config = set_active_profile(self._config, self._selected_name)
        self._load_provider_list()

    def _move_provider(self, direction: int) -> None:
        if self._selected_name is None:
            return
        self._config = reorder_profile(self._config, self._selected_name, direction)
        self._load_provider_list()

    def _browse_db_path(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Choose DB path", self.db_path_edit.text(), "SQLite DB (*.sqlite);;All files (*)")
        if path:
            self.db_path_edit.setText(path)

    def _test_provider_connection(self) -> None:
        host = self.host_edit.text().strip()
        user = self.user_edit.text().strip()
        password = self.password_edit.text().strip()
        if not all((host, user, password)):
            QMessageBox.warning(self, "Settings", "Host, username, and password are required to test a provider.")
            return
        creds = XtreamCredentials(base_url=host, username=user, password=password)
        try:
            with XtreamClient(creds) as client:
                login = client.login()
        except (XtreamError, Exception) as exc:
            self.account_status_value.setText("Failed")
            self.account_expiry_value.setText("Unknown")
            self.account_connections_value.setText("Unknown")
            self.account_trial_value.setText("Unknown")
            self.account_message_value.setText(f"Connection failed: {exc}")
            return

        expires = _format_expiry(login.account.expires_at)
        self.account_status_value.setText(login.account.status)
        self.account_expiry_value.setText(expires)
        self.account_connections_value.setText(
            f"{login.account.active_connections}/{login.account.max_connections}"
        )
        self.account_trial_value.setText("Yes" if login.account.is_trial else "No")
        self.account_message_value.setText(
            f"Authenticated as {login.account.username} on {login.server.base_url}."
        )

    def _reset_account_status(self) -> None:
        self.account_status_value.setText("Not tested")
        self.account_expiry_value.setText("Unknown")
        self.account_connections_value.setText("Unknown")
        self.account_trial_value.setText("Unknown")
        self.account_last_refresh_value.setText("Never")
        self.account_cache_value.setText("No cache yet")
        self.account_message_value.setText("Use Test Connection to fetch account details.")

    def _load_cache_status(self, profile: IptvProfile) -> None:
        db_path = profile_db_path(profile)
        if not db_path.exists():
            self.account_last_refresh_value.setText("Never")
            self.account_cache_value.setText("No cache yet")
            return
        conn = store.connect(db_path)
        try:
            store.apply_schema(conn)
            last_refresh = store.last_epg_refresh(conn)
            categories, channels, programs = store.cache_summary(conn)
        finally:
            conn.close()
        self.account_last_refresh_value.setText(_format_expiry(last_refresh))
        self.account_cache_value.setText(
            f"{categories} groups, {channels} channels, {programs} programs"
        )

    def _preview_cleanup(self) -> None:
        previews = self._cleanup_previews_for_all_profiles()
        self.cleanup_preview_text.setPlainText(
            _format_cleanup_previews(previews)
        )

    def _run_cleanup(self) -> None:
        previews = self._cleanup_previews_for_all_profiles()
        total_channels = sum(len(preview.channel_ids) for _profile, preview in previews)
        total_categories = sum(len(preview.category_ids) for _profile, preview in previews)
        if total_channels == 0 and total_categories == 0:
            self.cleanup_preview_text.setPlainText(
                _format_cleanup_previews(previews)
            )
            return
        answer = QMessageBox.question(
            self,
            "Confirm Cleanup",
            f"Delete {total_channels} inactive channels and "
            f"{total_categories} inactive groups across all playlists?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        cutoff = self._cleanup_cutoff_utc()
        deleted_channels = 0
        deleted_categories = 0
        result_lines = ["Cleanup complete.", ""]
        for profile, _preview in previews:
            conn = store.connect(profile_db_path(profile))
            try:
                store.apply_schema(conn)
                with conn:
                    result = store.purge_inactive(conn, cutoff)
            finally:
                conn.close()
            deleted_channels += result.channels_deleted
            deleted_categories += result.categories_deleted
            result_lines.append(
                f"{profile.name}: deleted {result.channels_deleted} channels, "
                f"{result.categories_deleted} groups"
            )
        self.cleanup_preview_text.setPlainText(
            "\n".join(
                [
                    f"Deleted {deleted_channels} channels and {deleted_categories} groups total.",
                    "",
                    *result_lines,
                ]
            )
        )
        selected = self._selected_profile()
        if selected is not None:
            self._load_cache_status(selected)

    def _selected_profile(self) -> IptvProfile | None:
        if self._selected_name is None:
            return None
        return self._config.profiles.get(self._selected_name)

    def _cleanup_preview_for(self, profile: IptvProfile) -> store.CleanupPreview:
        conn = store.connect(profile_db_path(profile))
        try:
            store.apply_schema(conn)
            return store.preview_cleanup(conn, self._cleanup_cutoff_utc())
        finally:
            conn.close()

    def _cleanup_previews_for_all_profiles(self) -> list[tuple[IptvProfile, store.CleanupPreview]]:
        return [
            (profile, self._cleanup_preview_for(profile))
            for profile in ordered_profiles(self._config)
        ]

    def _cleanup_cutoff_utc(self) -> int:
        return int(time.time()) - self.cleanup_days_spin.value() * 24 * 60 * 60

    def _save_other_tabs_into_config(self) -> None:
        key = self.mpv_info_key_edit.text().strip() or "i"
        self._config = set_playback_config(
            self._config,
            PlaybackConfig(
                show_mpv_info_key=key[0],
                info_osd_duration_ms=self.mpv_info_duration_spin.value(),
            ),
        )
        splitter_sizes = _parse_splitter_sizes(self.splitter_sizes_edit.text())
        if splitter_sizes is None:
            QMessageBox.warning(
                self,
                "Settings",
                "Splitter sizes must be a comma-separated list of positive integers.",
            )
            raise _AbortSave
        theme = self.ui_theme_edit.text().strip() or "dark"
        self._config = set_ui_config(
            self._config,
            UiConfig(
                theme=theme,
                splitter_sizes=splitter_sizes,
                reorder_jump_size=self.reorder_jump_spin.value(),
            ),
        )
        self._config = set_refresh_config(
            self._config,
            RefreshConfig(
                startup_delay_ms=self.startup_delay_spin.value(),
                program_poll_ms=self.program_poll_spin.value(),
            ),
        )


class _AbortSave(Exception):
    pass


def _parse_splitter_sizes(text: str) -> list[int] | None:
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if not parts:
        return None
    values: list[int] = []
    for part in parts:
        try:
            value = int(part)
        except ValueError:
            return None
        if value <= 0:
            return None
        values.append(value)
    return values


def _wrap_layout(layout: QHBoxLayout) -> QWidget:
    widget = QWidget()
    widget.setLayout(layout)
    return widget


def _format_expiry(timestamp: int | None) -> str:
    if timestamp is None:
        return "Unknown"
    return datetime.fromtimestamp(timestamp).strftime("%Y-%m-%d %H:%M")


def _format_cleanup_preview(provider_name: str, preview: store.CleanupPreview) -> str:
    lines = [
        f"Provider: {provider_name}",
        f"Inactive channels eligible: {len(preview.channel_ids)}",
        f"Inactive groups eligible: {len(preview.category_ids)}",
    ]
    if not preview.channel_ids and not preview.category_ids:
        lines.append("")
        lines.append("Nothing is eligible for cleanup.")
        return "\n".join(lines)
    if preview.channel_ids:
        lines.append("")
        lines.append("Channels:")
        lines.extend(f"  {stream_id}" for stream_id in preview.channel_ids[:200])
        if len(preview.channel_ids) > 200:
            lines.append(f"  ... {len(preview.channel_ids) - 200} more")
    if preview.category_ids:
        lines.append("")
        lines.append("Groups:")
        lines.extend(f"  {category_id}" for category_id in preview.category_ids[:200])
        if len(preview.category_ids) > 200:
            lines.append(f"  ... {len(preview.category_ids) - 200} more")
    return "\n".join(lines)


def _format_cleanup_previews(previews: list[tuple[IptvProfile, store.CleanupPreview]]) -> str:
    total_channels = sum(len(preview.channel_ids) for _profile, preview in previews)
    total_categories = sum(len(preview.category_ids) for _profile, preview in previews)
    lines = [
        "All playlists",
        f"Inactive channels eligible: {total_channels}",
        f"Inactive groups eligible: {total_categories}",
    ]
    if total_channels == 0 and total_categories == 0:
        lines.append("")
        lines.append("Nothing is eligible for cleanup.")
        return "\n".join(lines)
    for profile, preview in previews:
        if not preview.channel_ids and not preview.category_ids:
            continue
        lines.append("")
        lines.append(_format_cleanup_preview(profile.name, preview))
    return "\n".join(lines)
