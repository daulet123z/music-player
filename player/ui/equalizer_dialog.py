"""Окно эквалайзера: включатель, пресеты и 10 вертикальных ползунков.

Окно немодальное: можно двигать ползунки и тут же слушать, не закрывая его.
Изменения применяются не на каждый пиксель движения, а через 120 мс после
последнего — замена цепочки фильтров в mpv дешёвая, но не бесплатная.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from ..equalizer import BANDS, CUSTOM, MAX_GAIN, PRESETS, EqualizerSettings
from .slider import JumpSlider

STEPS_PER_DB = 2      # ползунок шагает по 0.5 дБ (QSlider умеет только целые)
APPLY_DELAY_MS = 120


def band_name(freq: int) -> str:
    return f"{freq // 1000}к" if freq >= 1000 else str(freq)


class EqualizerDialog(QDialog):
    def __init__(self, settings: EqualizerSettings, on_change: Callable[[EqualizerSettings], None], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Эквалайзер")
        self.setObjectName("EqualizerDialog")
        self._settings = settings
        self._on_change = on_change
        self._apply_timer = QTimer(self, singleShot=True, interval=APPLY_DELAY_MS)
        self._apply_timer.timeout.connect(lambda: self._on_change(self._settings))

        self.enabled_box = QCheckBox("Включить эквалайзер")
        self.enabled_box.toggled.connect(self._on_enabled)
        self.preset_box = QComboBox()
        self.preset_box.addItems(list(PRESETS) + [CUSTOM])
        self.preset_box.textActivated.connect(self._on_preset)  # только выбор пользователем
        reset_btn = QPushButton("Сбросить", objectName="PillButton")
        reset_btn.clicked.connect(lambda: self._on_preset("Ровно"))

        top = QHBoxLayout()
        top.addWidget(self.enabled_box)
        top.addStretch()
        top.addWidget(QLabel("Пресет:"))
        top.addWidget(self.preset_box)
        top.addWidget(reset_btn)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        self.sliders: list[JumpSlider] = []
        self.value_labels: list[QLabel] = []
        for i, freq in enumerate(BANDS):
            value = QLabel(objectName="EqValue", alignment=Qt.AlignmentFlag.AlignCenter)
            slider = JumpSlider(Qt.Orientation.Vertical)
            slider.setObjectName("EqSlider")
            slider.setRange(int(-MAX_GAIN * STEPS_PER_DB), int(MAX_GAIN * STEPS_PER_DB))
            slider.setPageStep(2 * STEPS_PER_DB)
            slider.setMinimumHeight(200)
            slider.setToolTip(f"{freq} Гц. Двойной клик по подписи частоты — в ноль")
            slider.valueChanged.connect(lambda v, i=i: self._on_slider(i, v))
            name = QLabel(band_name(freq), objectName="EqBand", alignment=Qt.AlignmentFlag.AlignCenter)
            name.mouseDoubleClickEvent = lambda _e, s=slider: s.setValue(0)
            grid.addWidget(value, 0, i)
            grid.addWidget(slider, 1, i, alignment=Qt.AlignmentFlag.AlignHCenter)
            grid.addWidget(name, 2, i)
            self.sliders.append(slider)
            self.value_labels.append(value)

        hint = QLabel("Если поднять полосы, общая громкость сама немного опустится — чтобы звук не хрипел.",
                      objectName="EqHint")
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(14)
        layout.addLayout(top)
        layout.addLayout(grid)
        layout.addWidget(hint)
        self._load()

    # --- Настройки -> виджеты ---------------------------------------------------

    def _load(self) -> None:
        """Показать текущие настройки. Сигналы глушим: это не действия пользователя."""
        for widget in (self.enabled_box, self.preset_box, *self.sliders):
            widget.blockSignals(True)
        self.enabled_box.setChecked(self._settings.enabled)
        self.preset_box.setCurrentText(self._settings.preset)
        for i, gain in enumerate(self._settings.gains):
            self.sliders[i].setValue(round(gain * STEPS_PER_DB))
            self._show_value(i, gain)
        for widget in (self.enabled_box, self.preset_box, *self.sliders):
            widget.blockSignals(False)

    def _show_value(self, band: int, gain: float) -> None:
        self.value_labels[band].setText(f"{gain:+.1f}" if gain else "0")

    # --- Действия пользователя ---------------------------------------------------

    def _changed(self) -> None:
        self._apply_timer.start()  # перезапуск таймера = «применить, когда перестанут двигать»

    def _on_enabled(self, on: bool) -> None:
        self._settings.enabled = on
        self._changed()

    def _on_preset(self, name: str) -> None:
        if name == CUSTOM:
            return  # «Свой» — это просто состояние, а не набор значений
        self._settings.apply_preset(name)
        self._settings.enabled = True  # выбрал пресет — значит, хочет слышать
        self._load()
        self._changed()

    def _on_slider(self, band: int, value: int) -> None:
        gain = value / STEPS_PER_DB
        self._settings.set_gain(band, gain)
        self._settings.enabled = True
        self._show_value(band, gain)
        for widget in (self.enabled_box, self.preset_box):
            widget.blockSignals(True)
        self.enabled_box.setChecked(True)
        self.preset_box.setCurrentText(self._settings.preset)
        for widget in (self.enabled_box, self.preset_box):
            widget.blockSignals(False)
        self._changed()

    def closeEvent(self, event) -> None:
        if self._apply_timer.isActive():  # закрыли раньше, чем истекли 120 мс
            self._apply_timer.stop()
            self._on_change(self._settings)
        super().closeEvent(event)
