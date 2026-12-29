"""Панель текста песни, как на YouTube Music.

Синхронный текст: звучащая строка белая, остальные серые, панель сама
прокручивается так, чтобы текущая строка была посередине. Клик по строке —
перемотка к ней. Если пользователь сам крутит колесом, автопрокрутка на
несколько секунд замолкает — иначе текст «вырывался» бы из-под мыши.

Обычный текст (без таймингов) просто показывается целиком.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QPropertyAnimation, QRect, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem

from ..lyrics import Lyrics
from . import theme

USER_SCROLL_PAUSE = 4.0  # секунд без автопрокрутки после ручной прокрутки
SCROLL_MS = 550          # плавная прокрутка к новой строке
FADE_MS = 350            # строка плавно загорается / гаснет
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
        # Прокрутка — анимацией значения полосы прокрутки: текст «плывёт» к
        # центру, а не прыгает. Мягкое торможение в конце (OutCubic).
        self._scroll_anim = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self._scroll_anim.setDuration(SCROLL_MS)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fades: dict[int, QVariantAnimation] = {}  # строка -> её анимация цвета

    # --- Что показывать --------------------------------------------------------

    def _stop_animations(self) -> None:
        self._scroll_anim.stop()
        for anim in self._fades.values():
            anim.stop()
        self._fades.clear()

    def show_message(self, text: str) -> None:
        """«Загружаю текст…», «Текст не найден» — вместо самого текста."""
        self._stop_animations()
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
        self._stop_animations()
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
            self._fade(self._current, QColor(theme.TEXT_3))
        self._current = index
        if index < 0:
            return
        self._fade(index, QColor(theme.TEXT))
        if time.monotonic() - self._user_scrolled_at > USER_SCROLL_PAUSE:
            self._scroll_to_center(self.item(index))

    def _fade(self, row: int, color: QColor) -> None:
        """Плавно перекрасить строку row в color (от её нынешнего цвета)."""
        old = self._fades.pop(row, None)
        if old is not None:
            old.stop()
        item = self.item(row)
        anim = QVariantAnimation(self)
        anim.setDuration(FADE_MS)
        anim.setEasingCurve(QEasingCurve.Type.InOutQuad)
        anim.setStartValue(item.foreground().color())
        anim.setEndValue(color)
        # Строку ищем по номеру при каждом шаге: если текст успели сменить,
        # анимации уже остановлены (_stop_animations), и сюда не попадём.
        anim.valueChanged.connect(lambda c, row=row: self.item(row) and self.item(row).setForeground(c))
        anim.finished.connect(lambda row=row, a=anim: self._fades.get(row) is a and self._fades.pop(row))
        self._fades[row] = anim
        anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)   # иначе копились бы с каждой строкой

    def _scroll_to_center(self, item: QListWidgetItem) -> None:
        bar = self.verticalScrollBar()
        rect = self.visualItemRect(item)
        target = bar.value() + rect.center().y() - self.viewport().height() // 2
        target = max(bar.minimum(), min(bar.maximum(), target))
        if abs(target - bar.value()) > self.viewport().height() * 3:
            self._scroll_anim.stop()
            bar.setValue(target)  # перемотали далеко — не катим через весь текст
            return
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(bar.value())
        self._scroll_anim.setEndValue(target)
        self._scroll_anim.start()

    def wheelEvent(self, event) -> None:
        self._user_scrolled_at = time.monotonic()
        self._scroll_anim.stop()  # крутят сами — не перебиваем анимацией
        super().wheelEvent(event)

    def _on_click(self, item: QListWidgetItem) -> None:
        seconds = item.data(TIME_ROLE)
        if self._lyrics is not None and self._lyrics.synced and seconds is not None:
            self._user_scrolled_at = 0.0  # после клика снова следим за текстом
            self.seek_requested.emit(max(0.0, float(seconds) + self._shift))
