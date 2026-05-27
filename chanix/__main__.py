"""Chanix entry point."""

from __future__ import annotations

import signal
import shutil
import sys
import traceback
from types import FrameType, TracebackType

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from .config import config_path, load_app_config, load_profile, ordered_profiles
from .ui.main_window import MainWindow


MISSING_CREDS_MSG = (
    "No Xtream credentials found.\n\n"
    "Create a profile with:\n\n"
    "    python -m chanix.scripts.config set default "
    "--host http://your-host:port --user your-username\n\n"
    f"Profiles are saved in:\n{config_path()}\n\n"
    "Legacy .env credentials are still accepted."
)

MISSING_MPV_MSG = (
    "Chanix uses system mpv for video playback, but mpv was not found on PATH.\n\n"
    "You can still configure providers and browse cached data, but playback will "
    "not work until mpv is installed.\n\n"
    "Install it with your distro package manager, for example:\n\n"
    "    sudo apt install mpv\n\n"
    "Then restart Chanix."
)


DARK_STYLE = """
QMainWindow, QWidget {
    background: #0d1014;
    color: #e6edf3;
    font-size: 13px;
}
QFrame#NavRail {
    background: #10151b;
    border-right: 1px solid rgba(38, 48, 64, 0.85);
}
QFrame#Pane {
    background: #121720;
    border: 1px solid rgba(32, 40, 56, 0.95);
    border-radius: 11px;
}
QFrame#EpgCard {
    background: #151b23;
    border: 1px solid rgba(33, 42, 58, 0.95);
    border-radius: 12px;
}
QToolBar {
    background: #12161c;
    border: none;
    border-bottom: 1px solid rgba(39, 48, 65, 0.95);
    spacing: 8px;
    padding: 6px 12px;
}
QToolBar QWidget {
    background: transparent;
}
QToolButton {
    background: #151a21;
    border: 1px solid #273041;
    border-radius: 8px;
    color: #e6edf3;
    padding: 6px 10px;
}
QToolButton#VisibilityToggleButton {
    background: #151a21;
    border: 1px solid #232d3c;
    border-radius: 7px;
    padding: 2px;
    min-width: 22px;
    min-height: 22px;
}
QToolButton#VisibilityToggleButton:checked {
    background: rgba(110, 168, 254, 0.18);
    border-color: rgba(110, 168, 254, 0.48);
}
QToolButton#VisibilityToggleButton:checked:hover {
    background: rgba(110, 168, 254, 0.23);
    border-color: rgba(110, 168, 254, 0.58);
}
QToolButton:hover {
    background: #1b222d;
}
QToolButton:pressed {
    background: #1d2a3a;
}
QToolButton#PaneSearchButton {
    background: rgba(15, 17, 21, 0.6);
    border: 1px solid transparent;
    border-radius: 8px;
    color: #d7e1ec;
    padding: 5px 10px;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.2px;
    text-align: left;
}
QToolButton#PaneSearchButton:hover {
    background: rgba(26, 34, 48, 0.9);
    border-color: rgba(143, 165, 190, 0.2);
}
QToolButton#PaneSearchButton:focus {
    background: rgba(26, 34, 48, 0.95);
    border-color: rgba(110, 168, 254, 0.6);
}
QLineEdit#PaneSearchEdit {
    min-height: 28px;
}
QLabel#ToolbarStatus {
    color: #9aa4b2;
    padding: 0 6px;
}
QLabel#SectionLabel {
    color: #7f8a99;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.4px;
}
QLabel#PaneTitle {
    color: #8e98a6;
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1.3px;
    text-transform: uppercase;
}
QLabel#NowTitle {
    color: #e6edf3;
    font-size: 20px;
    font-weight: 700;
}
QLabel#NowMeta {
    color: #8f99a7;
    font-size: 11px;
}
QLabel#Muted {
    color: #8f99a7;
}
QPushButton#QuietActionButton {
    background: #151a21;
    border: 1px solid #232d3c;
    border-radius: 8px;
    color: #c9d1db;
    padding: 1px 7px;
    font-size: 10px;
}
QPushButton#QuietActionButton:hover {
    background: #1a2230;
    border-color: #2f3a4b;
}
QPushButton#QuietActionButton:focus {
    border-color: rgba(110, 168, 254, 0.55);
    background: #1a2230;
}
QPushButton#QuietActionButton:pressed {
    background: #1d2a3a;
}
QListView {
    background: transparent;
    border: none;
    outline: none;
    padding: 4px;
    color: #e6edf3;
}
QListView#NavList {
    padding: 0;
}
QListView#ChannelList,
QListView#EpgList {
    padding: 2px;
}
QListView::item {
    border-radius: 7px;
    min-height: 26px;
    padding: 5px 10px;
}
QListView::item:hover {
    background: rgba(255, 255, 255, 0.045);
}
QListView::item:selected {
    background: rgba(110, 168, 254, 0.18);
    color: #ffffff;
}
QListView::item:focus {
    outline: none;
    border: 1px solid rgba(110, 168, 254, 0.24);
}
QListView#NavList::item {
    min-height: 22px;
    padding: 3px 6px;
}
QListView#NavList::item:selected {
    background: rgba(110, 168, 254, 0.11);
}
QListView#NavList::item:hover {
    background: rgba(255, 255, 255, 0.03);
}
QLineEdit {
    background: #0f1115;
    border: 1px solid #273041;
    border-radius: 8px;
    padding: 6px 10px;
    color: #e6edf3;
    selection-background-color: #6ea8fe;
}
QLineEdit:focus {
    border-color: #6ea8fe;
    background: #121722;
}
QSplitter::handle {
    background: #0f1115;
}
QStatusBar {
    background: #121820;
    color: #9aa4b2;
}
QProgressBar {
    background: #10141a;
    border: 1px solid #223041;
    border-radius: 5px;
    height: 7px;
    text-align: center;
}
QProgressBar::chunk {
    background: #6ea8fe;
    border-radius: 4px;
}
"""


def _excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: TracebackType | None,
) -> None:
    """Log unhandled exceptions; do not abort the process.

    PyQt6 routes unhandled slot exceptions through sys.excepthook. The default
    excepthook prints the traceback and continues. We replace it to also
    survive worker-thread leaks of MpvIpcError / BrokenPipe so the GUI stays
    usable even when the mpv sidecar dies.
    """
    if exc_type is KeyboardInterrupt:
        app = QApplication.instance()
        if app is not None:
            app.closeAllWindows()
            app.quit()
        return
    traceback.print_exception(exc_type, exc_value, exc_tb)


def main() -> int:
    sys.excepthook = _excepthook

    app = QApplication(sys.argv)
    app.setApplicationName("Chanix")
    app.setOrganizationName("chanix")
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLE)

    if shutil.which("mpv") is None:
        QMessageBox.warning(None, "Chanix needs mpv", MISSING_MPV_MSG)

    config = load_app_config()
    profiles = [profile for profile in ordered_profiles(config) if profile.enabled]
    active_profile_name = (
        config.active_profile
        if config.active_profile in {profile.name for profile in profiles}
        else (profiles[0].name if profiles else None)
    )
    if not profiles:
        legacy_profile = load_profile()
        if legacy_profile is not None:
            profiles = [legacy_profile]
            active_profile_name = legacy_profile.name

    if not profiles:
        QMessageBox.critical(None, "Chanix", MISSING_CREDS_MSG)
        return 2

    win = MainWindow(profiles, active_profile_name=active_profile_name)
    win.show()
    _install_sigint_handler(app)
    return app.exec()


def _install_sigint_handler(app: QApplication) -> None:
    """Make Ctrl-C from a terminal close the Qt app and mpv sidecar.

    A tiny timer gives Python regular chances to run signal handlers while the
    Qt event loop is active. Without it, Ctrl-C can surface later as a
    KeyboardInterrupt inside an arbitrary PyQt slot and be swallowed by the
    custom excepthook.
    """
    timer = QTimer(app)
    timer.setInterval(200)
    timer.timeout.connect(lambda: None)
    timer.start()

    def handle_sigint(_signum: int, _frame: FrameType | None) -> None:
        app.closeAllWindows()
        app.quit()

    signal.signal(signal.SIGINT, handle_sigint)


if __name__ == "__main__":
    raise SystemExit(main())
