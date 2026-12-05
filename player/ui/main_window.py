"""Главное окно плеера (этап 2): открыть файл, play/pause, позиция, громкость."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..engine import Engine
from ..sources import LocalFileSource, Track
from ..sources.local import AUDIO_EXTENSIONS
from .bridge import EngineBridge

SEEK_STEP = 10  # секунд на одно нажатие ← / →


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


class MainWindow(QMainWindow):
    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.source = LocalFileSource()
        self.track: Track | None = None

        self.setWindowTitle("Music Player")
        self.resize(520, 150)

        self._build_ui()
        self._connect_engine()
        self._add_shortcuts()

        self.engine.volume = 70

    # --- Построение интерфейса --------------------------------------------

    def _build_ui(self) -> None:
        icon = self.style().standardIcon  # системные иконки, без своих картинок

        self.title_label = QLabel("Ничего не играет")
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600;")

        # Ползунок позиции работает в миллисекундах: QSlider умеет только int,
        # а секунды дали бы слишком грубый шаг.
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setEnabled(False)
        self.time_label = QLabel("00:00")
        self.duration_label = QLabel("00:00")

        self.open_btn = self._tool_button(icon(QStyle.StandardPixmap.SP_DirOpenIcon), "Открыть файл (Ctrl+O)")
        self.back_btn = self._tool_button(icon(QStyle.StandardPixmap.SP_MediaSeekBackward), f"Назад {SEEK_STEP} с (←)")
        self.play_btn = self._tool_button(icon(QStyle.StandardPixmap.SP_MediaPlay), "Play / Pause (пробел)")
        self.fwd_btn = self._tool_button(icon(QStyle.StandardPixmap.SP_MediaSeekForward), f"Вперёд {SEEK_STEP} с (→)")
        self.play_btn.setIconSize(self.play_btn.iconSize() * 1.5)

        self.volume_icon = QLabel()
        self.volume_icon.setPixmap(icon(QStyle.StandardPixmap.SP_MediaVolume).pixmap(18, 18))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(110)
        self.volume_slider.setToolTip("Громкость (↑ / ↓)")

        position_row = QHBoxLayout()
        position_row.addWidget(self.time_label)
        position_row.addWidget(self.position_slider, stretch=1)
        position_row.addWidget(self.duration_label)

        controls_row = QHBoxLayout()
        for w in (self.open_btn, self.back_btn, self.play_btn, self.fwd_btn):
            controls_row.addWidget(w)
        controls_row.addStretch()
        controls_row.addWidget(self.volume_icon)
        controls_row.addWidget(self.volume_slider)

        layout = QVBoxLayout()
        layout.addWidget(self.title_label)
        layout.addLayout(position_row)
        layout.addLayout(controls_row)

        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)

        # Действия пользователя -> движок
        self.open_btn.clicked.connect(self.open_file_dialog)
        self.play_btn.clicked.connect(self.toggle_pause)
        self.back_btn.clicked.connect(lambda: self.seek_relative(-SEEK_STEP))
        self.fwd_btn.clicked.connect(lambda: self.seek_relative(SEEK_STEP))
        self.volume_slider.valueChanged.connect(self._on_volume_slider)
        # Перематываем, только когда ползунок отпустили, а не на каждый пиксель
        # перетаскивания — иначе mpv завалит запросами seek.
        self.position_slider.sliderReleased.connect(self._on_position_released)
        self.position_slider.sliderMoved.connect(lambda ms: self.time_label.setText(fmt(ms / 1000)))
        # Клик по полосе (не по ручке) — тоже перемотка, см. _on_slider_action.
        self.position_slider.actionTriggered.connect(self._on_slider_action)

    def _tool_button(self, icon, tooltip: str) -> QToolButton:
        btn = QToolButton()
        btn.setIcon(icon)
        btn.setToolTip(tooltip)
        btn.setAutoRaise(True)
        return btn

    def _add_shortcuts(self) -> None:
        shortcuts = {
            Qt.Key.Key_Space: self.toggle_pause,
            Qt.Key.Key_Left: lambda: self.seek_relative(-SEEK_STEP),
            Qt.Key.Key_Right: lambda: self.seek_relative(SEEK_STEP),
            Qt.Key.Key_Up: lambda: self.volume_slider.setValue(self.volume_slider.value() + 5),
            Qt.Key.Key_Down: lambda: self.volume_slider.setValue(self.volume_slider.value() - 5),
        }
        for key, action in shortcuts.items():
            QShortcut(QKeySequence(key), self, activated=action)
        QShortcut(QKeySequence.StandardKey.Open, self, activated=self.open_file_dialog)

    # --- Движок -> интерфейс ----------------------------------------------

    def _connect_engine(self) -> None:
        self.bridge = EngineBridge(self.engine)
        self.bridge.position_changed.connect(self._on_position)
        self.bridge.duration_changed.connect(self._on_duration)
        self.bridge.pause_changed.connect(self._on_pause)
        self.bridge.volume_changed.connect(self._on_volume)
        self.bridge.idle_changed.connect(self._on_idle)

    def _on_position(self, seconds: float) -> None:
        # Пока пользователь тянет ручку, не дёргаем её обратно.
        if not self.position_slider.isSliderDown():
            self.position_slider.setValue(int(seconds * 1000))
            self.time_label.setText(fmt(seconds))

    def _on_duration(self, seconds: float) -> None:
        self.position_slider.setRange(0, int(seconds * 1000))
        self.position_slider.setPageStep(SEEK_STEP * 1000)
        self.position_slider.setEnabled(seconds > 0)
        self.duration_label.setText(fmt(seconds))

    def _on_pause(self, paused: bool) -> None:
        self._update_play_icon(paused or self.engine.finished)

    def _on_idle(self, idle: bool) -> None:
        self._update_play_icon(idle or self.engine.paused)
        if idle and self.track is not None:
            # Трек доиграл: оставляем название, ползунок в конец.
            self.position_slider.setValue(self.position_slider.maximum())
            self.time_label.setText(self.duration_label.text())

    def _on_volume(self, volume: float) -> None:
        # blockSignals: иначе setValue снова вызовет _on_volume_slider -> цикл.
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(round(volume))
        self.volume_slider.blockSignals(False)

    def _update_play_icon(self, show_play: bool) -> None:
        pixmap = QStyle.StandardPixmap.SP_MediaPlay if show_play else QStyle.StandardPixmap.SP_MediaPause
        self.play_btn.setIcon(self.style().standardIcon(pixmap))

    # --- Действия -----------------------------------------------------------

    def open_file_dialog(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(AUDIO_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(self, "Открыть трек", "", f"Аудио ({patterns});;Все файлы (*)")
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        try:
            track = self.source.get_track(path)
        except (FileNotFoundError, ValueError) as err:
            QMessageBox.warning(self, "Не удалось открыть", str(err))
            return
        self.track = track
        self.title_label.setText(track.title)
        self.setWindowTitle(f"{track.title} — Music Player")
        self.engine.play(track)
        if self.engine.paused:
            self.engine.toggle_pause()

    def toggle_pause(self) -> None:
        if self.track is None:
            self.open_file_dialog()
        elif self.engine.finished:
            self.engine.play(self.track)  # доиграл — начинаем заново
        else:
            self.engine.toggle_pause()

    def seek_relative(self, seconds: float) -> None:
        if self.track is not None and not self.engine.finished:
            self.engine.seek(seconds)

    def _on_position_released(self) -> None:
        self.engine.seek_to(self.position_slider.value() / 1000)

    def _on_slider_action(self, action: int) -> None:
        # PageStep = клик по полосе мимо ручки. QSlider уже сдвинул значение,
        # но сам mpv об этом не знает — сообщаем ему.
        if action in (QSlider.SliderAction.SliderPageStepAdd, QSlider.SliderAction.SliderPageStepSub):
            self.engine.seek_to(self.position_slider.sliderPosition() / 1000)

    def _on_volume_slider(self, value: int) -> None:
        self.engine.volume = value

    def closeEvent(self, event) -> None:
        # Сначала гасим mpv, чтобы его поток не слал сигналы в удалённое окно.
        self.engine.close()
        super().closeEvent(event)
