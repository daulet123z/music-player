"""Заголовки площадок в списке плейлистов слева: цветная метка, название крупно и сколько плейлистов.

Меток-логотипов нет — только цвет площадки: его и ищешь глазами, когда листаешь.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QListWidgetItem, QStyledItemDelegate

from . import theme

GROUP_ROLE = Qt.ItemDataRole.UserRole + 1   # (название, цвет, сколько плейлистов) — у строк-заголовков
GROUP_HEIGHT = 52
PLATFORM_COLORS = {"ytmusic": "#ff0033", "soundcloud": "#ff5500", "spotify": "#1ed760"}


def group_item(source: str, title: str, count: int) -> QListWidgetItem:
    item = QListWidgetItem()
    item.setFlags(Qt.ItemFlag.NoItemFlags)   # заголовок: не выбирается
    item.setData(GROUP_ROLE, (title, PLATFORM_COLORS.get(source, theme.TEXT_2), count))
    item.setData(Qt.ItemDataRole.AccessibleTextRole, title)
    return item


class PlaylistDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        size = super().sizeHint(option, index)
        return QSize(size.width(), GROUP_HEIGHT) if index.data(GROUP_ROLE) else size

    def paint(self, painter: QPainter, option, index) -> None:
        group = index.data(GROUP_ROLE)
        if not group:
            super().paint(painter, option, index)
            return
        title, color, count = group
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(16, 0, -14, 0)
        if index.row():   # черта отделяет площадку от той, что выше
            painter.setPen(QColor("#333333"))
            painter.drawLine(QPointF(rect.left(), rect.top() + 9), QPointF(rect.right(), rect.top() + 9))
        line = rect.adjusted(0, 14, 0, 0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawRoundedRect(QRectF(line.left(), line.center().y() - 8, 4, 16), 2, 2)
        font = QFont(option.font)
        font.setPixelSize(12)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT_2))
        painter.drawText(line, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(count))
        used = painter.fontMetrics().horizontalAdvance(str(count)) + 8
        font.setPixelSize(16)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT))
        text = line.adjusted(13, 0, -used, 0)
        painter.drawText(text, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(text.width())))
        painter.restore()
