"""Окно «Звук»: эквалайзер (включатель, пресеты, 10 ползунков), выравнивание
громкости и плавный переход между треками.

Окно немодальное: можно двигать ползунки и тут же слушать, не закрывая его.
Изменения применяются не на каждый пиксель движения, а через 120 мс после
последнего — замена цепочки фильтров в mpv дешёвая, но не бесплатная.
"""
from __future__ import annotations

from dataclasses import dataclass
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


CROSSFADE_CHOICES = (0, 2, 3, 5, 8, 12)  # секунды; 0 — выключено


@dataclass
class SoundOptions:
    """Настройки звука помимо эквалайзера."""
    normalize: bool = False
    crossfade: int = 0  # секунды плавного перехода, 0 — без него


def crossfade_label(seconds: int) -> str:
    return "Выкл." if not seconds else f"{seconds} с"


def band_name(freq: int) -> str:
    return f"{freq // 1000}к" if freq >= 1000 else str(freq)


class EqualizerDialog(QDialog):
    def __init__(self, settings: EqualizerSettings, on_change: Callable[[EqualizerSettings], None],
                 options: SoundOptions | None = None,
                 on_options: Callable[[SoundOptions], None] | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Звук")
        self._options = options or SoundOptions()
        self._on_options = on_options or (lambda _o: None)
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

        # --- Выравнивание и переход: применяются сразу, ползунков тут нет.
        self.normalize_box = QCheckBox("Выравнивать громкость треков")
        self.normalize_box.setToolTip("Тихие треки станут громче, громкие — тише,\n"
                                      "чтобы не крутить громкость между песнями")
        self.normalize_box.setChecked(self._options.normalize)
        self.normalize_box.toggled.connect(self._on_normalize)
        self.crossfade_box = QComboBox()
        for seconds in CROSSFADE_CHOICES:
            self.crossfade_box.addItem(crossfade_label(seconds), seconds)
        if self._options.crossfade not in CROSSFADE_CHOICES:
            self.crossfade_box.addItem(crossfade_label(self._options.crossfade), self._options.crossfade)
        self.crossfade_box.setCurrentIndex(self.crossfade_box.findData(self._options.crossfade))
        self.crossfade_box.setToolTip("Конец трека плавно затихает, следующий плавно нарастает.\n"
                                      "С клипами переход не работает")
        self.crossfade_box.currentIndexChanged.connect(self._on_crossfade)
        extra = QHBoxLayout()
        extra.addWidget(self.normalize_box)
        extra.addStretch()
        extra.addWidget(QLabel("Плавный переход:"))
        extra.addWidget(self.crossfade_box)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(14)
        layout.addLayout(top)
        layout.addLayout(grid)
        layout.addWidget(hint)
        layout.addLayout(extra)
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

    def _on_normalize(self, on: bool) -> None:
        self._options.normalize = on
        self._on_options(self._options)

    def _on_crossfade(self, _index: int) -> None:
        self._options.crossfade = int(self.crossfade_box.currentData())
        self._on_options(self._options)

    def closeEvent(self, event) -> None:
        if self._apply_timer.isActive():  # закрыли раньше, чем истекли 120 мс
            self._apply_timer.stop()
            self._on_change(self._settings)
        super().closeEvent(event)
