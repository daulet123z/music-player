"""Список треков с обложками — общий виджет для поиска, лайков, плейлистов и очереди.

Наследуемся от QListWidget и добавляем то, что нужно всем четырём спискам:
хранить Track в строке, показывать обложку, отдавать выделенные треки.
Так логика не копируется в четыре места, а окно занимается только тем,
ЧТО делать с треками, а не тем, как их рисовать.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem

from ..sources import Track
from .images import ImageLoader, sized

LIST_ICON = 44  # размер обложки в списках, px

# У строки списка есть «слоты» для своих данных (roles).
TRACK_ROLE = Qt.ItemDataRole.UserRole       # сам Track
COVER_ROLE = Qt.ItemDataRole.UserRole + 1   # URL обложки: по нему находим строки, когда картинка докачалась


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


def track_text(track: Track) -> str:
    text = track.title + (f" — {track.artist}" if track.artist else "")
    if track.kind == "video":
        text = "🎬 " + text  # видео: ремиксы, каверы, лайвы
    if track.duration:
        text += f"   [{fmt(track.duration)}]"
    return text


def placeholder(px: int) -> QPixmap:
    """Серый квадрат, пока обложка грузится (или если её нет) — чтобы текст
    в списке не прыгал, когда появится картинка."""
    pm = QPixmap(px, px)
    pm.fill(QColor(220, 220, 220))
    return pm


class TrackList(QListWidget):
    def __init__(self, images: ImageLoader) -> None:
        super().__init__()
        self._images = images
        self._placeholder = QIcon(placeholder(LIST_ICON))
        self.setAlternatingRowColors(True)
        # Выделение нескольких строк через Ctrl/Shift — чтобы действовать пачкой.
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setIconSize(QSize(LIST_ICON, LIST_ICON))
        # Меню по правому клику строит окно (оно знает про плейлисты и лайки).
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def set_tracks(self, tracks: list[Track], marked_row: int | None = None, markers: bool = False) -> None:
        """Заполнить список заново. markers=True — оставить место под «▶» у
        текущего трека (marked_row), чтобы остальные строки не съезжали."""
        scroll = self.verticalScrollBar().value()
        self.clear()
        for row, track in enumerate(tracks):
            text = track_text(track)
            if markers:
                text = ("▶  " if row == marked_row else "     ") + text
            item = QListWidgetItem(text)
            item.setData(TRACK_ROLE, track)
            if track.album:
                item.setToolTip(f"Альбом: {track.album}")
            if row == marked_row:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.addItem(item)
            self._set_cover(item, track)
        self.verticalScrollBar().setValue(scroll)  # чтобы список не прыгал наверх

    def tracks(self) -> list[Track]:
        return [self.item(row).data(TRACK_ROLE) for row in range(self.count())]

    def selected_rows(self) -> list[int]:
        # selectedItems() отдаёт в порядке клика — сортируем по строкам.
        return sorted(self.row(item) for item in self.selectedItems())

    def selected_tracks(self) -> list[Track]:
        return [self.item(row).data(TRACK_ROLE) for row in self.selected_rows()]

    # --- Обложки ---------------------------------------------------------------

    def _set_cover(self, item: QListWidgetItem, track: Track) -> None:
        """Обложка строки: из кэша сразу или после загрузки."""
        url = sized(track.thumbnail, 120)  # 120px хватает для 44px, в т.ч. на HiDPI
        item.setData(COVER_ROLE, url)
        cached = self._images.cached(url)
        item.setIcon(QIcon(cached) if cached else self._placeholder)
        if url and not cached:
            self._images.load(url, lambda pm, url=url: self._on_cover_loaded(url, pm))

    def _on_cover_loaded(self, url: str, pixmap: QPixmap) -> None:
        # Сам элемент в callback не держим: к моменту ответа список могли
        # очистить (новый поиск), и элемент был бы уже удалён. Вместо этого
        # ищем строки с этим URL среди тех, что есть СЕЙЧАС.
        icon = QIcon(pixmap)
        for row in range(self.count()):
            item = self.item(row)
            if item.data(COVER_ROLE) == url:
                item.setIcon(icon)
