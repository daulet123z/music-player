"""Карточки: альбомы, плейлисты, исполнители — на странице исполнителя
(сетка), над результатами поиска и на главной (одна строка с прокруткой вбок).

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
from .icons import icon
from .images import ImageLoader, sized
from .smooth import SmoothScroll

CARD_COVER = 150
SMALL_COVER = 112   # карточки в поиске — помельче, чтобы осталось место трекам
ITEM_ROLE = Qt.ItemDataRole.UserRole
PIXMAP_ROLE = Qt.ItemDataRole.UserRole + 1
PIN_ROLE = Qt.ItemDataRole.UserRole + 2     # закреплён: в углу обложки — булавка


def card_size(cover: int) -> QSize:
    return QSize(cover + 20, cover + 62)


class CardDelegate(QStyledItemDelegate):
    def __init__(self, parent, cover: int = CARD_COVER) -> None:
        super().__init__(parent)
        self.cover = cover

    def sizeHint(self, option, index) -> QSize:
        return card_size(self.cover)

    def paint(self, painter: QPainter, option, index) -> None:
        item: BrowseItem = index.data(ITEM_ROLE)
        if item is None:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = option.rect
        size = self.cover
        cover = QRect(rect.left() + (rect.width() - size) // 2, rect.top() + 4, size, size)
        clip = QPainterPath()
        if item.kind == "artist":
            clip.addEllipse(cover)
        else:
            clip.addRoundedRect(cover, 6, 6)
        painter.setClipPath(clip)
        pixmap: QPixmap | None = index.data(PIXMAP_ROLE)
        if pixmap is not None and not pixmap.isNull():
            # У клипов кадр широкий: берём середину, а не сплющиваем.
            side = min(pixmap.width(), pixmap.height())
            painter.drawPixmap(cover, pixmap, QRect((pixmap.width() - side) // 2, (pixmap.height() - side) // 2, side, side))
        else:
            painter.fillRect(cover, QColor("#2a2a2a"))
        if option.state & QStyle.StateFlag.State_MouseOver:  # подсветка под мышью
            painter.fillRect(cover, QColor(255, 255, 255, 25))
        painter.setClipping(False)
        if item.kind == "track":  # песня заиграет сразу, а не откроется — это видно по значку
            badge = QRect(cover.right() - 34, cover.bottom() - 34, 28, 28)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 170))
            painter.drawEllipse(badge)
            icon("play", 16).paint(painter, badge.adjusted(6, 6, -6, -6))

        if index.data(PIN_ROLE):
            badge = QRect(cover.right() - 32, cover.top() + 6, 26, 26)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 170))
            painter.drawEllipse(badge)
            icon("pin", 14).paint(painter, badge.adjusted(6, 6, -6, -6))

        text = QRect(cover.left(), cover.bottom() + 6, size, 20)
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
    menu_requested = Signal(object)  # BrowseItem: правый клик по карточке

    def __init__(self, images: ImageLoader, cover: int = CARD_COVER, single_row: bool = False,
                 wheel_sideways: bool = True) -> None:
        super().__init__(objectName="ItemGrid")
        self._images = images
        self._delegate = CardDelegate(self, cover)
        self.setItemDelegate(self._delegate)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)   # перестраивать сетку при смене ширины
        self.setMovement(QListView.Movement.Static)       # карточки не таскаются мышкой
        self.setWrapping(not single_row)
        if single_row:
            # Одна строка карточек: высота ровно под неё (+ полоса прокрутки вбок).
            self.setFlow(QListView.Flow.LeftToRight)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
            self.setFixedHeight(card_size(cover).height() + 2 * 8 + 12)
        self._single_row = single_row
        self._wheel_sideways = wheel_sideways  # False — колёсико крутит страницу, на которой лежит строка
        self.setUniformItemSizes(True)
        self.setSpacing(8)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        SmoothScroll(self)
        self.itemClicked.connect(lambda it: self.opened.emit(it.data(ITEM_ROLE)))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def _menu(self, pos) -> None:
        item = self.itemAt(pos)
        if item is not None:
            self.menu_requested.emit(item.data(ITEM_ROLE))

    def wheelEvent(self, event) -> None:
        # В одной строке колёсико крутит вбок: вертикальной прокрутки тут нет.
        delta = event.angleDelta()
        if self._single_row and abs(delta.y()) > abs(delta.x()):
            if not self._wheel_sideways:
                event.ignore()
                return
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - delta.y())
            event.accept()
            return
        super().wheelEvent(event)

    def set_items(self, items: list[BrowseItem], pictures: dict[str, QPixmap] | None = None,
                  pinned: set[str] | None = None) -> None:
        """pictures — готовые картинки (id карточки -> картинка), их из сети не грузим."""
        self.clear()
        for browse in items:
            item = QListWidgetItem()
            item.setData(ITEM_ROLE, browse)
            item.setData(PIN_ROLE, browse.id in (pinned or ()))
            item.setToolTip(f"{browse.title}\n{browse.subtitle}" if browse.subtitle else browse.title)
            self.addItem(item)
            if pictures and browse.id in pictures:
                item.setData(PIXMAP_ROLE, pictures[browse.id])
                continue
            url = sized(browse.thumbnail, 300) if browse.thumbnail else ""
            if url:
                # Карточек немного (до пары десятков) — грузим все сразу.
                self._images.load(url, lambda pm, it=item: self._set_pixmap(it, pm))

    def _set_pixmap(self, item: QListWidgetItem, pixmap: QPixmap) -> None:
        try:
            item.setData(PIXMAP_ROLE, pixmap)
        except RuntimeError:
            pass  # список успели очистить — карточки уже нет
