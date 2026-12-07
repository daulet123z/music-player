"""Строка с переключателем-«таблеткой», как «Автовоспроизведение» на сайте.

Почему не QCheckBox: его галочку Fusion рисует тёмно-серой, на чёрном фоне
её почти не видно, а QSS умеет только заменить её картинкой-файлом.
Свой виджет на QAbstractButton — это ~40 строк: кнопка уже умеет быть
checkable, ловить клики и Пробел, а мы только рисуем. Кликается вся строка.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QAbstractButton, QWidget

from .theme import TEXT, TEXT_2, TEXT_3

TRACK_W, TRACK_H = 34, 18
PAD_X, PAD_Y = 12, 10


class SwitchRow(QAbstractButton):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(fm.horizontalAdvance(self.text()) + TRACK_W + 3 * PAD_X,
                     max(fm.height(), TRACK_H) + 2 * PAD_Y)

    def minimumSizeHint(self) -> QSize:
        return QSize(TRACK_W + 2 * PAD_X + 60, self.sizeHint().height())

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        # Тонкая линия сверху — отделяет от списка очереди.
        p.fillRect(0, 0, self.width(), 1, QColor("#212121"))

        track = QRectF(self.width() - PAD_X - TRACK_W, (self.height() - TRACK_H) / 2, TRACK_W, TRACK_H)
        text_rect = self.rect().adjusted(PAD_X, 0, -(TRACK_W + 2 * PAD_X), 0)
        p.setPen(QColor(TEXT if on else TEXT_2))
        elided = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, text_rect.width())
        p.drawText(text_rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), elided)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#3ea6ff" if on else "#3a3a3a"))  # включено — синий, как на сайте
        p.drawRoundedRect(track, TRACK_H / 2, TRACK_H / 2)
        knob = TRACK_H - 4
        x = track.right() - knob - 2 if on else track.left() + 2
        p.setBrush(QColor(TEXT if on else TEXT_3))
        p.drawEllipse(QRectF(x, track.top() + 2, knob, knob))
        p.end()
