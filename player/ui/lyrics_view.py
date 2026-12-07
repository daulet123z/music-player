"""Панель текста песни, как на YouTube Music.

Синхронный текст: звучащая строка белая, остальные серые, панель сама
прокручивается так, чтобы текущая строка была посередине. Клик по строке —
перемотка к ней. Если пользователь сам крутит колесом, автопрокрутка на
несколько секунд замолкает — иначе текст «вырывался» бы из-под мыши.

Обычный текст (без таймингов) просто показывается целиком.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem

from ..lyrics import Lyrics
from . import theme

USER_SCROLL_PAUSE = 4.0  # секунд без автопрокрутки после ручной прокрутки
TIME_ROLE = Qt.ItemDataRole.UserRole
PAD_X, PAD_Y = 14, 7     # отступы строки; те же, что #LyricsView::item в теме


class LyricsView(QListWidget):
    seek_requested = Signal(float)  # клик по строке синхронного текста
    content_changed = Signal()      # показали текст или сообщение — окно обновит кнопки сдвига

    def __init__(self) -> None:
        super().__init__(objectName="LyricsView")
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWordWrap(True)                              # длинные строки переносятся
        self.setTextElideMode(Qt.TextElideMode.ElideNone)   # …а не обрезаются «…»
        self.setResizeMode(QListView.ResizeMode.Adjust)     # и перепереносятся при смене ширины
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self._lyrics: Lyrics | None = None
        self._current = -1
        self._shift = 0.0          # сдвиг текста, с: + — строки загораются позже
        self._position = 0.0       # последняя позиция — чтобы сразу применить новый сдвиг
        self._user_scrolled_at = 0.0
        self._font = QFont(self.font())
        self._font.setPixelSize(19)
        self._font.setWeight(QFont.Weight.DemiBold)
        self.itemClicked.connect(self._on_click)

    # --- Что показывать --------------------------------------------------------

    def show_message(self, text: str) -> None:
        """«Загружаю текст…», «Текст не найден» — вместо самого текста."""
        self._lyrics = None
        self._current = -1
        self.clear()
        item = QListWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        item.setForeground(QColor(theme.TEXT_2))
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self.addItem(item)
        self.content_changed.emit()

    def set_lyrics(self, lyrics: Lyrics) -> None:
        self._lyrics = lyrics
        self._current = -1
        self.clear()
        idle = QColor(theme.TEXT_3 if lyrics.synced else theme.TEXT)
        for line in lyrics.lines:
            item = QListWidgetItem(line.text or "♪")
            item.setFont(self._font)
            item.setForeground(idle)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)
            item.setData(TIME_ROLE, line.time)
            if lyrics.synced:
                item.setToolTip("Перейти к этой строке")
            self.addItem(item)
        if lyrics.source:
            footer = QListWidgetItem(f"Источник: {lyrics.source}")
            footer.setForeground(QColor(theme.TEXT_3))
            footer.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            footer.setFlags(Qt.ItemFlag.NoItemFlags)
            self.addItem(footer)
        self._fit_rows()
        self.scrollToTop()
        self.content_changed.emit()

    def _fit_rows(self) -> None:
        """Высота каждой строки — под её текст с переносами при ТЕКУЩЕЙ ширине.

        Сам QListWidget с переносом слов иногда считает высоту под одну строку
        и обрезает хвост «…». Поэтому считаем сами и пересчитываем при
        изменении ширины панели (resizeEvent).
        """
        width = self.viewport().width() - 2 * PAD_X - 4
        if width <= 0:
            return
        flags = int(Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap)
        for row in range(self.count()):
            item = self.item(row)
            metrics = QFontMetrics(item.font())
            rect = metrics.boundingRect(QRect(0, 0, width, 10_000), flags, item.text())
            item.setSizeHint(QSize(width, rect.height() + 2 * PAD_Y))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_rows()

    # --- Следим за позицией ----------------------------------------------------

    @property
    def synced(self) -> bool:
        return self._lyrics is not None and self._lyrics.synced

    def set_shift(self, shift: float) -> None:
        self._shift = shift
        self.set_position(self._position)

    def set_position(self, seconds: float) -> None:
        self._position = seconds
        if self._lyrics is None or not self._lyrics.synced:
            return
        index = self._lyrics.line_at(seconds - self._shift)
        if index == self._current:
            return  # строка не сменилась — ничего не перерисовываем
        if 0 <= self._current < self.count():
            self.item(self._current).setForeground(QColor(theme.TEXT_3))
        self._current = index
        if index < 0:
            return
        item = self.item(index)
        item.setForeground(QColor(theme.TEXT))
        if time.monotonic() - self._user_scrolled_at > USER_SCROLL_PAUSE:
            self.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)

    def wheelEvent(self, event) -> None:
        self._user_scrolled_at = time.monotonic()
        super().wheelEvent(event)

    def _on_click(self, item: QListWidgetItem) -> None:
        seconds = item.data(TIME_ROLE)
        if self._lyrics is not None and self._lyrics.synced and seconds is not None:
            self._user_scrolled_at = 0.0  # после клика снова следим за текстом
            self.seek_requested.emit(max(0.0, float(seconds) + self._shift))
