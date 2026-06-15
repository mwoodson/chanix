from __future__ import annotations

from PyQt6.QtCore import QObject, QUrl, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest


class LogoCache(QObject):
    loaded = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._network = QNetworkAccessManager(self)
        self._pixmaps: dict[str, QPixmap] = {}
        self._pending: set[str] = set()
        self._failed: set[str] = set()

    def pixmap(self, url: str | None) -> QPixmap | None:
        if not url:
            return None

        cached = self._pixmaps.get(url)
        if cached is not None:
            return cached

        if url not in self._pending and url not in self._failed:
            self._fetch(url)

        return None

    def _fetch(self, url: str) -> None:
        qurl = QUrl(url)
        if not qurl.isValid() or qurl.scheme() not in {"http", "https"}:
            self._failed.add(url)
            return

        self._pending.add(url)
        reply = self._network.get(QNetworkRequest(qurl))
        reply.finished.connect(lambda reply=reply, url=url: self._on_finished(url, reply))

    def _on_finished(self, url: str, reply: QNetworkReply) -> None:
        self._pending.discard(url)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self._failed.add(url)
                return

            pixmap = QPixmap()
            if not pixmap.loadFromData(reply.readAll()) or pixmap.isNull():
                self._failed.add(url)
                return

            self._pixmaps[url] = pixmap
            self.loaded.emit(url)
        finally:
            reply.deleteLater()
