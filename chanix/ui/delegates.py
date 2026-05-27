from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QStyle, QStyleOptionViewItem, QStyledItemDelegate, QWidget

from .logo_cache import LogoCache
from .models import CategoryRoles, ChannelRoles


def _paint_hidden_marker(painter: QPainter, rect: QRect, *, color: QColor) -> None:
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(QPen(color, 1.3))
    painter.drawEllipse(rect.adjusted(1, 2, -1, -2))
    painter.drawLine(rect.left() + 1, rect.bottom() - 2, rect.right() - 1, rect.top() + 1)
    painter.restore()


class CategoryItemDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # type: ignore[no-untyped-def]
        return QSize(0, 26)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # type: ignore[no-untyped-def]
        painter.save()
        rect = option.rect.adjusted(4, 3, -4, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        hidden = bool(index.data(CategoryRoles.HIDDEN))

        bg = QColor(110, 168, 254, 18) if selected else QColor(255, 255, 255, 6) if hovered else QColor("transparent")
        if bg.isValid() and bg.alpha() != 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 7, 7)

        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        font = painter.font()
        font.setPointSize(max(9, font.pointSize()))
        font.setBold(True)
        painter.setFont(font)

        text_left = rect.left() + 10
        if hidden:
            _paint_hidden_marker(painter, QRect(rect.left() + 8, rect.top() + 5, 12, 12), color=QColor("#8f9baa"))
            text_left = rect.left() + 28

        text_rect = QRect(text_left, rect.top() + 2, rect.width() - (text_left - rect.left()) - 8, rect.height() - 4)
        text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.setPen(QColor("#f4f7fb") if selected and not hidden else QColor("#e6edf3") if not hidden else QColor(233, 238, 244, 205) if selected else QColor(196, 204, 216, 185))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

        painter.restore()


class ChannelItemDelegate(QStyledItemDelegate):
    def __init__(self, logo_cache: LogoCache, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._logo_cache = logo_cache

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # type: ignore[no-untyped-def]
        return QSize(0, 72)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # type: ignore[no-untyped-def]
        painter.save()
        rect = option.rect.adjusted(6, 5, -6, -5)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        playing = bool(index.data(ChannelRoles.IS_PLAYING))
        hidden = bool(index.data(ChannelRoles.IS_HIDDEN))

        bg = QColor(110, 168, 254, 18) if selected else QColor(255, 255, 255, 6) if hovered else QColor("transparent")
        if bg.isValid() and bg.alpha() != 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 10, 10)

        if playing:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(124, 240, 200, 180))
            painter.drawRoundedRect(QRect(rect.left() + 6, rect.top() + 14, 3, rect.height() - 28), 1, 1)

        logo_rect = QRect(rect.left() + 12, rect.top() + 13, 38, 38)
        self._paint_logo(painter, logo_rect, index.data(ChannelRoles.LOGO_URL))

        number = str(index.data(ChannelRoles.CHANNEL_NUMBER) or "")
        name = str(index.data(ChannelRoles.CHANNEL_NAME) or "")
        subtitle = str(index.data(ChannelRoles.CURRENT_PROGRAM_TEXT) or "")

        text_left = logo_rect.right() + 12
        number_rect = QRect(text_left, rect.top() + 12, 40, 15)
        name_rect = QRect(text_left, rect.top() + 8, rect.right() - text_left - 88, 22)
        subtitle_rect = QRect(text_left, rect.top() + 35, rect.right() - text_left - 88, 15)
        meta_rect = QRect(rect.right() - 72, rect.top() + 11, 60, 18)

        painter.setPen(QColor("#8994a2") if not hidden else QColor(137, 148, 162, 180))
        painter.drawText(number_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, number)

        font = painter.font()
        font.setBold(True)
        font.setPointSize(max(10, font.pointSize()))
        painter.setFont(font)
        painter.setPen(QColor("#ffffff") if selected else QColor("#f4f7fb") if not hidden else QColor(233, 238, 244, 185))
        name_text = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, name_rect.width())
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name_text)

        font.setBold(False)
        font.setPointSize(max(8, font.pointSize() - 2))
        painter.setFont(font)
        painter.setPen(QColor("#788493") if not hidden else QColor(120, 132, 147, 160))
        subtitle_text = painter.fontMetrics().elidedText(
            subtitle,
            Qt.TextElideMode.ElideRight,
            subtitle_rect.width(),
        )
        painter.drawText(subtitle_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, subtitle_text)

        if hidden:
            _paint_hidden_marker(painter, QRect(rect.left() + 8, rect.top() + 24, 10, 10), color=QColor(143, 155, 170, 185))

        if playing:
            pill_rect = meta_rect
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(124, 240, 200, 24))
            painter.drawRoundedRect(pill_rect, 10, 10)
            painter.setPen(QColor("#7cf0c8"))
            painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, "PLAYING")

        painter.restore()

    def _paint_logo(self, painter: QPainter, rect: QRect, url: str | None) -> None:
        painter.save()
        path = QPainterPath()
        path.addRoundedRect(rect.toRectF(), 6, 6)
        painter.setClipPath(path)
        pixmap = self._logo_cache.pixmap(url)
        if pixmap is not None:
            painter.drawPixmap(rect, pixmap.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            ))
        else:
            painter.fillRect(rect, QColor("#273041"))
            painter.setPen(QPen(QColor("#9aa4b2")))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "TV")
        painter.restore()


class EpgItemDelegate(QStyledItemDelegate):
    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # type: ignore[no-untyped-def]
        return QSize(0, 48)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # type: ignore[no-untyped-def]
        painter.save()
        rect = option.rect.adjusted(5, 4, -5, -4)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        bg = QColor(110, 168, 254, 18) if selected else QColor(255, 255, 255, 6) if hovered else QColor("transparent")
        if bg.isValid() and bg.alpha() != 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg)
            painter.drawRoundedRect(rect, 8, 8)

        raw = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
        if not raw:
            painter.restore()
            return

        if "  " in raw:
            time_text, title_text = raw.split("  ", 1)
        else:
            time_text, title_text = "", raw

        time_rect = QRect(rect.left() + 10, rect.top() + 8, 78, rect.height() - 16)
        title_rect = QRect(time_rect.right() + 10, rect.top() + 7, rect.width() - time_rect.width() - 26, rect.height() - 14)

        font = painter.font()
        font.setPointSize(max(8, font.pointSize() - 1))
        painter.setFont(font)
        painter.setPen(QColor("#788493"))
        painter.drawText(time_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, time_text)

        font.setBold(True)
        font.setPointSize(max(9, font.pointSize() + 1))
        painter.setFont(font)
        painter.setPen(QColor("#f4f7fb") if selected else QColor("#e7ecf2"))
        title_text = painter.fontMetrics().elidedText(title_text, Qt.TextElideMode.ElideRight, title_rect.width())
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title_text)

        painter.restore()
