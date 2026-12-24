"""Плавная прокрутка колёсиком.

Сам Qt по щелчку колёсика сразу переставляет список на новое место — глаз
теряет строку. Здесь список доезжает до него за долю секунды, а несколько
щелчков подряд складываются в одно движение. Тачпад не трогаем: он и так
присылает мелкие шаги.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt
from PySide6.QtWidgets import QAbstractItemView, QAbstractScrollArea, QApplication

NOTCH = 120          # один щелчок обычной мыши
STEP = 105           # пикселей на щелчок при обычных трёх строках в настройках Windows
DURATION = 190


class SmoothScroll(QObject):
    """SmoothScroll(список) — и больше ничего: живёт вместе со списком."""

    def __init__(self, area: QAbstractScrollArea) -> None:
        super().__init__(area)
        if isinstance(area, QAbstractItemView):   # иначе списки прыгают целыми строками
            area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._bar = area.verticalScrollBar()
        self._move = QPropertyAnimation(self._bar, b"value", self, duration=DURATION,
                                        easingCurve=QEasingCurve.Type.OutCubic)
        self._bar.valueChanged.connect(self._on_value)
        self._bar.sliderPressed.connect(self._move.stop)
        area.viewport().installEventFilter(self)

    def _running(self) -> bool:
        return self._move.state() == QPropertyAnimation.State.Running

    def _on_value(self, value: int) -> None:
        # Список прокрутил кто-то другой (открыли другой плейлист, стрелки) — не спорим.
        if self._running() and value != self._move.currentValue():
            self._move.stop()

    def eventFilter(self, _obj, event) -> bool:
        if event.type() != QEvent.Type.Wheel:
            return False
        delta = event.angleDelta().y()
        if abs(delta) < NOTCH or event.phase() != Qt.ScrollPhase.NoScrollPhase or event.modifiers():
            self._move.stop()
            return False
        now = self._bar.value()
        start = self._move.endValue() if self._running() else now
        step = STEP * max(1, QApplication.wheelScrollLines()) / 3
        target = max(self._bar.minimum(), min(self._bar.maximum(), round(start - delta / NOTCH * step)))
        if target == now and not self._running():
            return False   # край: пусть крутится то, внутри чего лежит список
        self._move.stop()
        self._move.setStartValue(now)
        self._move.setEndValue(target)
        self._move.start()
        event.accept()
        return True
