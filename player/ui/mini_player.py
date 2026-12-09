"""Мини-плеер: маленькое окошко поверх всех окон.

Обложка, название, исполнитель, три кнопки и тонкая полоска прогресса —
чтобы управлять музыкой, не открывая большое окно. Рамки у окна нет:
двигать его можно, схватив за любое место, кроме кнопок. Кнопки
«развернуть» и «закрыть» — справа сверху.

Окно само ничего не играет и ничего не решает: только сигналы наружу
(play_pause, next, ...) и методы set_* для показа состояния. Всё
подключает главное окно.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from .icons import icon
from .images import scaled
from .labels import ElidedLabel
from .slider import JumpSlider
from .track_list import placeholder

COVER = 72
WIDTH = 380


class MiniPlayer(QWidget):
    play_pause = Signal()
    next_track = Signal()
    previous_track = Signal()
    expand = Signal()           # вернуться в большое окно
    closed = Signal()           # мини-плеер закрыли крестиком
    seek = Signal(float)        # секунды

    def __init__(self, icon_play: QIcon, icon_pause: QIcon) -> None:
        # Tool — без кнопки на панели задач; StaysOnTop — поверх остальных окон.
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("Music Player — мини")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)  # скруглённые углы
        self._icon_play, self._icon_pause = icon_play, icon_pause
        self._drag_from: QPoint | None = None

        frame = QFrame(objectName="MiniPlayer")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

        self.cover = QLabel()
        self.cover.setFixedSize(COVER, COVER)
        self.cover.setPixmap(placeholder(COVER))
        self.title = ElidedLabel("Ничего не играет", objectName="MiniTitle")
        self.artist = ElidedLabel("", objectName="MiniArtist")

        self.prev_btn = self._button(icon("prev", 20), "Предыдущий", self.previous_track)
        self.play_btn = self._button(icon_play, "Играть / пауза", self.play_pause, size=30)
        self.next_btn = self._button(icon("next", 20), "Следующий", self.next_track)
        controls = QHBoxLayout()
        controls.setSpacing(2)
        for btn in (self.prev_btn, self.play_btn, self.next_btn):
            controls.addWidget(btn)
        controls.addStretch()

        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addWidget(self.title)
        texts.addWidget(self.artist)
        texts.addLayout(controls)

        self.expand_btn = self._button(icon("expand", 14, "#aaaaaa"), "Развернуть плеер (двойной клик по окошку)", self.expand, size=14)
        self.close_btn = self._button(icon("close", 14, "#aaaaaa"), "Закрыть мини-плеер", self._close, size=14)
        corner = QVBoxLayout()
        corner.setSpacing(2)
        corner.addWidget(self.expand_btn)
        corner.addWidget(self.close_btn)
        corner.addStretch()

        row = QHBoxLayout()
        row.setContentsMargins(10, 10, 6, 4)
        row.setSpacing(12)
        row.addWidget(self.cover)
        row.addLayout(texts, stretch=1)
        row.addLayout(corner)

        self.progress = JumpSlider(Qt.Orientation.Horizontal)
        self.progress.setObjectName("Progress")  # тот же вид, что у полосы в большом окне
        self.progress.setEnabled(False)
        self.progress.setFixedHeight(12)
        self.progress.setCursor(Qt.CursorShape.PointingHandCursor)
        self.progress.sliderReleased.connect(lambda: self.seek.emit(self.progress.value() / 1000))

        column = QVBoxLayout(frame)
        column.setContentsMargins(8, 0, 8, 6)
        column.setSpacing(0)
        column.addLayout(row)
        column.addWidget(self.progress)
        self.setFixedWidth(WIDTH)

    def _button(self, ico: QIcon, tip: str, signal, size: int = 20) -> QToolButton:
        btn = QToolButton(objectName="MiniButton")
        btn.setIcon(ico)
        btn.setIconSize(QSize(size, size))
        btn.setToolTip(tip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(signal.emit if hasattr(signal, "emit") else signal)
        return btn

    def _close(self) -> None:
        self.hide()
        self.closed.emit()

    # --- Состояние (вызывает главное окно) -------------------------------------

    def set_track(self, title: str, artist: str) -> None:
        self.title.setText(title)
        self.artist.setText(artist)
        self.title.setToolTip(title)
        self.cover.setPixmap(placeholder(COVER))

    def set_cover(self, pixmap: QPixmap) -> None:
        ratio = self.devicePixelRatioF()
        pm = scaled(pixmap, round(COVER * ratio))
        pm.setDevicePixelRatio(ratio)
        self.cover.setPixmap(pm)

    def set_playing(self, playing: bool) -> None:
        self.play_btn.setIcon(self._icon_pause if playing else self._icon_play)

    def set_duration(self, seconds: float) -> None:
        self.progress.setRange(0, int(seconds * 1000))
        self.progress.setEnabled(seconds > 0)

    def set_position(self, seconds: float) -> None:
        if not self.progress.isSliderDown():  # пока тянут ручку — не дёргаем её
            self.progress.setValue(int(seconds * 1000))

    # --- Перетаскивание окна за любое место -------------------------------------

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_from is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_from)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_from = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.expand.emit()  # двойной клик по окошку — назад в большое окно
