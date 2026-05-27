from __future__ import annotations

from PyQt6.QtCore import QObject, QUrl, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest


class LogoCache(QObject):
    loaded = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._manager = QNetworkAccessManager(self)
        self._cache: dict[str, QPixmap] = {}
        self._pending: set[str] = set()

    def pixmap(self, url: str | None) -> QPixmap | None:
        if not url:
            return None
        cached = self._cache.get(url)
        if cached is not None:
            return cached
        if url not in self._pending:
            self._fetch(url)
        return None

    def _fetch(self, url: str) -> None:
        self._pending.add(url)
        reply = self._manager.get(QNetworkRequest(QUrl(url)))
        reply.finished.connect(lambda reply=reply, url=url: self._on_finished(url, reply))

    def _on_finished(self, url: str, reply: QNetworkReply) -> None:
        self._pending.discard(url)
        try:
            if reply.error() == QNetworkReply.NetworkError.NoError:
                data = bytes(reply.readAll())
                pixmap = QPixmap()
                if pixmap.loadFromData(data) and not pixmap.isNull():
                    self._cache[url] = pixmap
                    self.loaded.emit(url)
        finally:
            reply.deleteLater()
