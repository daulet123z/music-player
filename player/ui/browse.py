"""Карточки на странице исполнителя: альбомы, плейлисты, похожие исполнители.

Сетка как на сайте: крупная обложка, под ней название и серая подпись.
У исполнителей обложка круглая — так их сразу отличаешь от альбомов.
Нажатие на карточку — сигнал opened(BrowseItem); что открыть, решает окно.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QListView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

from ..sources import BrowseItem
from . import theme
from .images import ImageLoader, sized

CARD_COVER = 150
CARD_W, CARD_H = CARD_COVER + 20, CARD_COVER + 62
ITEM_ROLE = Qt.ItemDataRole.UserRole
PIXMAP_ROLE = Qt.ItemDataRole.UserRole + 1


class CardDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index) -> QSize:
        return QSize(CARD_W, CARD_H)

    def paint(self, painter: QPainter, option, index) -> None:
        item: BrowseItem = index.data(ITEM_ROLE)
        if item is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = option.rect
        cover = QRect(rect.left() + (rect.width() - CARD_COVER) // 2, rect.top() + 4, CARD_COVER, CARD_COVER)
        clip = QPainterPath()
        if item.kind == "artist":
            clip.addEllipse(cover)
        else:
            clip.addRoundedRect(cover, 6, 6)
        painter.setClipPath(clip)
        pixmap: QPixmap | None = index.data(PIXMAP_ROLE)
        if pixmap is not None and not pixmap.isNull():
            painter.drawPixmap(cover, pixmap)
        else:
            painter.fillRect(cover, QColor("#2a2a2a"))
        if option.state & QStyle.StateFlag.State_MouseOver:  # подсветка под мышью
            painter.fillRect(cover, QColor(255, 255, 255, 25))
        painter.setClipping(False)

        text = QRect(cover.left(), cover.bottom() + 6, CARD_COVER, 20)
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT))
        align = Qt.AlignmentFlag.AlignHCenter if item.kind == "artist" else Qt.AlignmentFlag.AlignLeft
        painter.drawText(text, align | Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(item.title, Qt.TextElideMode.ElideRight, text.width()))
        if item.subtitle:
            painter.setFont(option.font)
            painter.setPen(QColor(theme.TEXT_2))
            sub = text.translated(0, 20)
            painter.drawText(sub, align | Qt.AlignmentFlag.AlignVCenter,
                             painter.fontMetrics().elidedText(item.subtitle, Qt.TextElideMode.ElideRight, sub.width()))
        painter.restore()


class ItemGrid(QListWidget):
    opened = Signal(object)  # BrowseItem

    def __init__(self, images: ImageLoader) -> None:
        super().__init__(objectName="ItemGrid")
        self._images = images
        self._delegate = CardDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)   # перестраивать сетку при смене ширины
        self.setMovement(QListView.Movement.Static)       # карточки не таскаются мышкой
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setSpacing(8)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.itemClicked.connect(lambda it: self.opened.emit(it.data(ITEM_ROLE)))

    def set_items(self, items: list[BrowseItem]) -> None:
        self.clear()
        for browse in items:
            item = QListWidgetItem()
            item.setData(ITEM_ROLE, browse)
            item.setToolTip(browse.title)
            self.addItem(item)
            url = sized(browse.thumbnail, 300) if browse.thumbnail else ""
            if url:
                # Карточек немного (до пары десятков) — грузим все сразу.
                self._images.load(url, lambda pm, it=item: self._set_pixmap(it, pm))

    def _set_pixmap(self, item: QListWidgetItem, pixmap: QPixmap) -> None:
        try:
            item.setData(PIXMAP_ROLE, pixmap)
        except RuntimeError:
            pass  # список успели очистить — карточки уже нет
