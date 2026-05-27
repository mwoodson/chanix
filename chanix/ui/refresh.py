from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal

from ..api.xtream_client import XtreamCredentials
from ..db import store
from ..sync import full_sync


T = TypeVar("T")


class RefreshSignals(QObject):
    progress = pyqtSignal(str)
    done = pyqtSignal(object)   # SyncResult
    error = pyqtSignal(str)


class RefreshTask(QRunnable):
    """Runs `full_sync` on a worker thread and emits Qt signals.

    The SQLite connection lives entirely on the worker thread (sqlite3
    connections aren't shareable across threads in default mode).
    """

    def __init__(self, creds: XtreamCredentials, db_path: Path) -> None:
        super().__init__()
        self.creds = creds
        self.db_path = db_path
        self.signals = RefreshSignals()

    def run(self) -> None:
        try:
            conn = store.connect(self.db_path)
            try:
                store.apply_schema(conn)
                result = full_sync(
                    conn,
                    self.creds,
                    on_progress=lambda msg: _safe_emit(
                        lambda: self.signals.progress.emit,
                        msg,
                    ),
                )
            finally:
                conn.close()
            _safe_emit(lambda: self.signals.done.emit, result)
        except Exception as e:
            _safe_emit(lambda: self.signals.error.emit, f"{type(e).__name__}: {e}")


def _safe_emit(emit_factory: Callable[[], Callable[[T], None]], value: T) -> None:
    try:
        emit = emit_factory()
        emit(value)
    except RuntimeError:
        # Qt may delete the receiving QObject while a QRunnable is still
        # finishing during app shutdown (for example Ctrl-C). In that case the
        # result is no longer useful, and surfacing a traceback is just noise.
        pass
