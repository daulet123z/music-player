"""Главное окно плеера: поиск в YouTube Music, локальные файлы, управление."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSlider,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..engine import Engine
from ..sources import LocalFileSource, Source, Stream, Track
from ..sources.local import AUDIO_EXTENSIONS
from .bridge import EngineBridge
from .tasks import run_in_background

SEEK_STEP = 10  # секунд на одно нажатие ← / →


def fmt(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


class MainWindow(QMainWindow):
    def __init__(self, engine: Engine, sources: dict[str, Source]) -> None:
        super().__init__()
        self.engine = engine
        self.sources = sources            # имя источника -> Source
        self.track: Track | None = None   # что играет (или грузится) сейчас
        # Номер последнего запроса на воспроизведение. Если пользователь успел
        # выбрать другой трек, пока грузился первый, ответ для первого устарел.
        self._play_request = 0
        self._closing = False

        self.setWindowTitle("Music Player")
        self.resize(600, 520)

        self._build_ui()
        self._connect_engine()
        self._add_shortcuts()

        self.engine.volume = 70

    # --- Построение интерфейса --------------------------------------------

    def _build_ui(self) -> None:
        icon = self.style().standardIcon  # системные иконки, без своих картинок

        # Поиск
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск в YouTube Music…  (Enter)")
        self.search_edit.setClearButtonEnabled(True)
        self.results_list = QListWidget()
        self.results_list.setAlternatingRowColors(True)

        # Сейчас играет
        self.title_label = QLabel("Ничего не играет")
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.artist_label = QLabel("")
        self.artist_label.setStyleSheet("color: gray;")

        # Ползунок позиции работает в миллисекундах: QSlider умеет только int,
        # а секунды дали бы слишком грубый шаг.
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setEnabled(False)
        self.time_label = QLabel("00:00")
        self.duration_label = QLabel("00:00")

        self.open_btn = self._tool_button(icon(QStyle.StandardPixmap.SP_DirOpenIcon), "Открыть файл с диска (Ctrl+O)")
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
        layout.addWidget(self.search_edit)
        layout.addWidget(self.results_list, stretch=1)
        layout.addWidget(self.title_label)
        layout.addWidget(self.artist_label)
        layout.addLayout(position_row)
        layout.addLayout(controls_row)

        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.statusBar()  # строка состояния внизу: «Ищу…», ошибки и т.п.

        # Действия пользователя -> плеер
        self.search_edit.returnPressed.connect(self.search)
        # itemActivated = двойной клик ИЛИ Enter на выделенной строке
        self.results_list.itemActivated.connect(
            lambda item: self.play_track(item.data(Qt.ItemDataRole.UserRole))
        )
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
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.search_edit.setFocus)  # Ctrl+F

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

    # --- Поиск -------------------------------------------------------------

    def search(self) -> None:
        query = self.search_edit.text().strip()
        if not query:
            return
        self.statusBar().showMessage(f"Ищу «{query}»…")
        self.search_edit.setEnabled(False)  # не даём запустить второй поиск параллельно
        source = self.sources["ytmusic"]
        run_in_background(lambda: source.search(query), self._on_search_done, self._on_search_failed)

    def _on_search_done(self, tracks: list[Track]) -> None:
        self.search_edit.setEnabled(True)
        self.results_list.clear()
        for track in tracks:
            text = track.title + (f" — {track.artist}" if track.artist else "")
            if track.kind == "video":
                text = "🎬 " + text  # видео: ремиксы, каверы, лайвы
            if track.duration:
                text += f"   [{fmt(track.duration)}]"
            item = QListWidgetItem(text)
            # Сам объект Track прячем в элемент списка — достанем при двойном клике.
            item.setData(Qt.ItemDataRole.UserRole, track)
            if track.album:
                item.setToolTip(f"Альбом: {track.album}")
            self.results_list.addItem(item)
        self.statusBar().showMessage(f"Найдено: {len(tracks)}. Двойной клик или Enter — играть.", 5000)
        if tracks:
            self.results_list.setFocus()
            self.results_list.setCurrentRow(0)

    def _on_search_failed(self, error: str) -> None:
        self.search_edit.setEnabled(True)
        self.statusBar().showMessage(f"Ошибка поиска: {error}")

    # --- Воспроизведение ----------------------------------------------------

    def play_track(self, track: Track) -> None:
        """Получить поток (в фоне — это может идти в сеть) и начать играть."""
        self.track = track
        self._play_request += 1
        request = self._play_request

        self.title_label.setText(track.title)
        self.artist_label.setText(track.artist)
        self.setWindowTitle(f"{track.title} — Music Player")
        self.statusBar().showMessage("Загрузка…")

        source = self.sources[track.source]
        run_in_background(
            lambda: source.resolve(track),
            lambda stream: self._on_resolved(request, stream),
            lambda error: self._on_resolve_failed(request, error),
        )

    def _on_resolved(self, request: int, stream: Stream) -> None:
        if request != self._play_request or self._closing:
            return  # пользователь уже выбрал другой трек (или закрыл окно)
        self.engine.play(stream)
        if self.engine.paused:
            self.engine.toggle_pause()
        self.statusBar().clearMessage()

    def _on_resolve_failed(self, request: int, error: str) -> None:
        if request == self._play_request:
            self.statusBar().showMessage(f"Не удалось воспроизвести: {error}")

    def open_file_dialog(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(AUDIO_EXTENSIONS))
        path, _ = QFileDialog.getOpenFileName(self, "Открыть трек", "", f"Аудио ({patterns});;Все файлы (*)")
        if path:
            self.open_path(path)

    def open_path(self, path: str) -> None:
        local: LocalFileSource = self.sources["local"]
        try:
            track = local.get_track(path)
        except (FileNotFoundError, ValueError) as err:
            self.statusBar().showMessage(str(err))
            return
        self.play_track(track)

    def toggle_pause(self) -> None:
        if self.track is None:
            self.search_edit.setFocus()  # нечего играть — предлагаем поискать
        elif self.engine.finished:
            self.play_track(self.track)  # доиграл — начинаем заново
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
        # Сначала гасим mpv, чтобы его поток не слал сигналы в удалённое окно,
        # и помечаем окно закрытым — запоздалые фоновые ответы игнорируются.
        self._closing = True
        self.engine.close()
        super().closeEvent(event)
