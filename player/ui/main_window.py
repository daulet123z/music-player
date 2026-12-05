"""Главное окно: поиск слева, очередь справа, управление внизу."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QSlider,
    QSplitter,
    QStyle,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..engine import Engine
from ..queue import PlayQueue, Repeat
from ..sources import LocalFileSource, Source, Stream, Track
from ..sources.local import AUDIO_EXTENSIONS
from .bridge import EngineBridge
from .images import ImageLoader, scaled, sized
from .tasks import run_in_background

SEEK_STEP = 10         # секунд на одно нажатие ← / →
RESTART_AFTER = 3      # «предыдущий» позже 3 с от начала = перемотать текущий в начало
LIST_ICON = 44         # размер обложки в списках, px
NOW_PLAYING_ICON = 72  # обложка в панели плеера
# У элемента списка есть «слоты» для своих данных (roles). В UserRole лежит Track,
# в следующем — URL обложки: по нему находим строки, когда картинка докачалась.
COVER_ROLE = Qt.ItemDataRole.UserRole + 1


def placeholder(px: int) -> QPixmap:
    """Серый квадрат, пока обложка грузится (или если её нет) — чтобы текст
    в списке не прыгал, когда появится картинка."""
    pm = QPixmap(px, px)
    pm.fill(QColor(220, 220, 220))
    return pm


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


class MainWindow(QMainWindow):
    def __init__(self, engine: Engine, sources: dict[str, Source]) -> None:
        super().__init__()
        self.engine = engine
        self.sources = sources            # имя источника -> Source
        self.queue = PlayQueue()
        self.images = ImageLoader()
        self._placeholder_list = placeholder(LIST_ICON)
        self.track: Track | None = None   # что играет (или грузится) сейчас
        # Номер последнего запроса на воспроизведение. Если пользователь успел
        # выбрать другой трек, пока грузился первый, ответ для первого устарел.
        self._play_request = 0
        self._loading = False             # идёт resolve — конец старого трека игнорируем
        self._errors_in_row = 0           # защита от бесконечного пропуска битых треков
        self._prefetched: str | None = None
        self._closing = False

        self.setWindowTitle("Music Player")
        self.resize(980, 600)

        self._build_ui()
        self._connect_engine()
        self._add_shortcuts()

        self.engine.volume = 70
        self._refresh_queue()

    # =========================================================================
    # Построение интерфейса
    # =========================================================================

    def _build_ui(self) -> None:
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_search_panel())
        splitter.addWidget(self._build_queue_panel())
        splitter.setSizes([560, 420])

        layout = QVBoxLayout()
        layout.addWidget(splitter, stretch=1)
        layout.addWidget(self._build_player_panel())
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.statusBar()  # строка состояния внизу: «Ищу…», ошибки и т.п.

    def _build_search_panel(self) -> QWidget:
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск в YouTube Music…  (Enter)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self.search)

        self.results_list = self._make_list()
        # itemActivated = двойной клик ИЛИ Enter на строке
        self.results_list.itemActivated.connect(lambda item: self.play_now([self._track_of(item)]))
        # Правый клик — меню с действиями. ActionsContextMenu сам собирает
        # меню из QAction'ов, добавленных к виджету.
        self._add_actions(self.results_list, [
            ("Играть сейчас", None, lambda: self.play_now(self._selected_tracks())),
            ("Играть следующим", None, lambda: self.queue_insert_next(self._selected_tracks())),
            ("Добавить в конец очереди", "Ctrl+Return", lambda: self.queue_add(self._selected_tracks())),
        ])

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.search_edit)
        layout.addWidget(self.results_list)
        panel = QWidget()
        panel.setLayout(layout)
        return panel

    def _build_queue_panel(self) -> QWidget:
        self.queue_label = QLabel()
        self.queue_label.setStyleSheet("font-weight: 600;")

        # Текстовые кнопки-переключатели: стандартных иконок shuffle/repeat в Qt нет.
        # Не эмодзи: на Windows они цветные, и не видно, включён режим или нет.
        # Обычные символы + стиль: серый — выключено, цвет акцента — включено.
        self.shuffle_btn = QToolButton(text="⇄", checkable=True, autoRaise=True)
        self.shuffle_btn.setToolTip("Перемешать (Ctrl+S)")
        self.shuffle_btn.toggled.connect(self.set_shuffle)
        self.repeat_btn = QToolButton(text="↻", checkable=True, autoRaise=True)
        self.repeat_btn.clicked.connect(self.cycle_repeat)
        self.clear_btn = QToolButton(text="Очистить", autoRaise=True)
        self.clear_btn.clicked.connect(self.queue_clear)
        for btn in (self.shuffle_btn, self.repeat_btn):
            btn.setStyleSheet(
                "QToolButton { font-size: 18px; color: gray; min-width: 28px; }"
                "QToolButton:checked { color: #0a64d6; font-weight: bold; }"
            )

        self.queue_list = self._make_list()
        self.queue_list.itemActivated.connect(lambda item: self.play_from_queue(self.queue_list.row(item)))
        self._add_actions(self.queue_list, [
            ("Играть", None, lambda: self.play_from_queue(self.queue_list.currentRow())),
            ("Удалить из очереди", "Delete", self.queue_remove_selected),
        ])

        header = QHBoxLayout()
        header.addWidget(self.queue_label)
        header.addStretch()
        for w in (self.shuffle_btn, self.repeat_btn, self.clear_btn):
            header.addWidget(w)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(self.queue_list)
        panel = QWidget()
        panel.setLayout(layout)
        return panel

    def _build_player_panel(self) -> QWidget:
        icon = self.style().standardIcon  # системные иконки, без своих картинок
        SP = QStyle.StandardPixmap

        self.title_label = QLabel("Ничего не играет")
        self.title_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.artist_label = QLabel("")
        self.artist_label.setStyleSheet("color: gray;")
        self.cover_label = QLabel()
        self.cover_label.setFixedSize(NOW_PLAYING_ICON, NOW_PLAYING_ICON)
        self.cover_label.setPixmap(placeholder(NOW_PLAYING_ICON))

        # Ползунок позиции работает в миллисекундах: QSlider умеет только int,
        # а секунды дали бы слишком грубый шаг.
        self.position_slider = QSlider(Qt.Orientation.Horizontal)
        self.position_slider.setEnabled(False)
        self.time_label = QLabel("00:00")
        self.duration_label = QLabel("00:00")

        self.open_btn = self._tool_button(icon(SP.SP_DirOpenIcon), "Открыть файл с диска (Ctrl+O)")
        self.prev_btn = self._tool_button(icon(SP.SP_MediaSkipBackward), "Предыдущий (Ctrl+←)")
        self.back_btn = self._tool_button(icon(SP.SP_MediaSeekBackward), f"Назад {SEEK_STEP} с (←)")
        self.play_btn = self._tool_button(icon(SP.SP_MediaPlay), "Play / Pause (пробел)")
        self.fwd_btn = self._tool_button(icon(SP.SP_MediaSeekForward), f"Вперёд {SEEK_STEP} с (→)")
        self.next_btn = self._tool_button(icon(SP.SP_MediaSkipForward), "Следующий (Ctrl+→)")
        self.play_btn.setIconSize(self.play_btn.iconSize() * 1.5)

        self.volume_icon = QLabel()
        self.volume_icon.setPixmap(icon(SP.SP_MediaVolume).pixmap(18, 18))
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(110)
        self.volume_slider.setToolTip("Громкость (Ctrl+↑ / Ctrl+↓)")

        position_row = QHBoxLayout()
        position_row.addWidget(self.time_label)
        position_row.addWidget(self.position_slider, stretch=1)
        position_row.addWidget(self.duration_label)

        controls_row = QHBoxLayout()
        for w in (self.open_btn, self.prev_btn, self.back_btn, self.play_btn, self.fwd_btn, self.next_btn):
            controls_row.addWidget(w)
        controls_row.addStretch()
        controls_row.addWidget(self.volume_icon)
        controls_row.addWidget(self.volume_slider)

        # Обложка слева, справа от неё — название и исполнитель.
        titles = QVBoxLayout()
        titles.addStretch()
        titles.addWidget(self.title_label)
        titles.addWidget(self.artist_label)
        titles.addStretch()
        now_playing_row = QHBoxLayout()
        now_playing_row.addWidget(self.cover_label)
        now_playing_row.addLayout(titles, stretch=1)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(now_playing_row)
        layout.addLayout(position_row)
        layout.addLayout(controls_row)
        panel = QWidget()
        panel.setLayout(layout)

        self.open_btn.clicked.connect(self.open_file_dialog)
        self.prev_btn.clicked.connect(self.previous_track)
        self.back_btn.clicked.connect(lambda: self.seek_relative(-SEEK_STEP))
        self.play_btn.clicked.connect(self.toggle_pause)
        self.fwd_btn.clicked.connect(lambda: self.seek_relative(SEEK_STEP))
        self.next_btn.clicked.connect(self.next_track)
        self.volume_slider.valueChanged.connect(self._on_volume_slider)
        # Перематываем, только когда ползунок отпустили, а не на каждый пиксель
        # перетаскивания — иначе mpv завалит запросами seek.
        self.position_slider.sliderReleased.connect(self._on_position_released)
        self.position_slider.sliderMoved.connect(lambda ms: self.time_label.setText(fmt(ms / 1000)))
        # Клик по полосе (не по ручке) — тоже перемотка, см. _on_slider_action.
        self.position_slider.actionTriggered.connect(self._on_slider_action)
        return panel

    def _make_list(self) -> QListWidget:
        lst = QListWidget()
        lst.setAlternatingRowColors(True)
        # Выделение нескольких строк через Ctrl/Shift — чтобы добавлять пачкой.
        lst.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        lst.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        lst.setIconSize(QSize(LIST_ICON, LIST_ICON))
        return lst

    # --- Обложки ---------------------------------------------------------------

    def _set_cover(self, item: QListWidgetItem, track: Track) -> None:
        """Поставить обложку строке списка: из кэша сразу или после загрузки."""
        url = sized(track.thumbnail, 120)  # 120px хватает для 44px, в т.ч. на HiDPI
        item.setData(COVER_ROLE, url)
        cached = self.images.cached(url)
        item.setIcon(QIcon(cached if cached else self._placeholder_list))
        if url and not cached:
            self.images.load(url, lambda pm, url=url: self._on_cover_loaded(url, pm))

    def _on_cover_loaded(self, url: str, pixmap: QPixmap) -> None:
        # Сам элемент в callback не держим: к моменту ответа список могли
        # очистить (новый поиск), и элемент был бы уже удалён. Вместо этого
        # ищем строки с этим URL среди тех, что есть СЕЙЧАС.
        icon = QIcon(pixmap)
        for lst in (self.results_list, self.queue_list):
            for row in range(lst.count()):
                item = lst.item(row)
                if item.data(COVER_ROLE) == url:
                    item.setIcon(icon)

    def _show_now_playing_cover(self, track: Track) -> None:
        self.cover_label.setPixmap(placeholder(NOW_PLAYING_ICON))
        if not track.thumbnail:
            return
        url = sized(track.thumbnail, 544)  # крупнее — для чёткости на больших экранах

        def apply(pixmap: QPixmap) -> None:
            if self.track is track:  # пока грузилось, могли переключить трек
                ratio = self.devicePixelRatioF()
                pm = scaled(pixmap, round(NOW_PLAYING_ICON * ratio))
                pm.setDevicePixelRatio(ratio)
                self.cover_label.setPixmap(pm)
        self.images.load(url, apply)

    def _add_actions(self, widget: QWidget, actions: list[tuple[str, str | None, callable]]) -> None:
        for text, shortcut, slot in actions:
            action = QAction(text, widget)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
                # Сочетание работает, только когда фокус на ЭТОМ списке:
                # Delete в поле поиска должен стирать буквы, а не треки.
                action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(slot)
            widget.addAction(action)

    def _tool_button(self, icon, tooltip: str) -> QToolButton:
        btn = QToolButton()
        btn.setIcon(icon)
        btn.setToolTip(tooltip)
        btn.setAutoRaise(True)
        return btn

    def _add_shortcuts(self) -> None:
        # Громкость и переключение треков — с Ctrl: голые ↑/↓ нужны спискам
        # (ходить по строкам), а Ctrl+←/→ в поле поиска само поле перехватит
        # для прыжков по словам — это и правильно.
        vol = lambda d: lambda: self.volume_slider.setValue(self.volume_slider.value() + d)  # noqa: E731
        shortcuts = {
            "Space": self.toggle_pause,
            "Left": lambda: self.seek_relative(-SEEK_STEP),
            "Right": lambda: self.seek_relative(SEEK_STEP),
            "Ctrl+Left": self.previous_track,
            "Ctrl+Right": self.next_track,
            "Ctrl+Up": vol(5),
            "Ctrl+Down": vol(-5),
            "Ctrl+S": self.shuffle_btn.toggle,
            "Ctrl+R": self.cycle_repeat,
            "Ctrl+F": self.search_edit.setFocus,
            "Ctrl+O": self.open_file_dialog,
            # Мультимедийные клавиши клавиатуры (пока — когда окно в фокусе)
            "Media Play": self.toggle_pause,
            "Toggle Media Play/Pause": self.toggle_pause,
            "Media Next": self.next_track,
            "Media Previous": self.previous_track,
        }
        for key, action in shortcuts.items():
            QShortcut(QKeySequence(key), self, activated=action)

    # =========================================================================
    # Движок -> интерфейс
    # =========================================================================

    def _connect_engine(self) -> None:
        self.bridge = EngineBridge(self.engine)
        self.bridge.position_changed.connect(self._on_position)
        self.bridge.duration_changed.connect(self._on_duration)
        self.bridge.pause_changed.connect(self._on_pause)
        self.bridge.volume_changed.connect(self._on_volume)
        self.bridge.idle_changed.connect(self._on_idle)
        self.bridge.track_ended.connect(self._on_track_ended)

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
        if seconds > 0:
            self._errors_in_row = 0  # трек реально заиграл

    def _on_pause(self, paused: bool) -> None:
        self._update_play_icon(paused or self.engine.finished)

    def _on_idle(self, idle: bool) -> None:
        self._update_play_icon(idle or self.engine.paused)
        if idle and self.track is not None and not self._loading:
            # Трек доиграл: оставляем название, ползунок в конец.
            self.position_slider.setValue(self.position_slider.maximum())
            self.time_label.setText(self.duration_label.text())

    def _on_volume(self, volume: float) -> None:
        # blockSignals: иначе setValue снова вызовет _on_volume_slider -> цикл.
        self.volume_slider.blockSignals(True)
        self.volume_slider.setValue(round(volume))
        self.volume_slider.blockSignals(False)

    def _on_track_ended(self, reason: str) -> None:
        if self._loading:
            # Старый трек доиграл, пока грузился выбранный пользователем новый.
            # Если сейчас переключиться дальше по очереди — перебьём его выбор.
            return
        if reason == "error":
            self._errors_in_row += 1
            if self._errors_in_row >= max(len(self.queue), 1):
                self.statusBar().showMessage("Не удалось воспроизвести ни один трек подряд — остановлено.")
                return
            self.statusBar().showMessage("Ошибка воспроизведения, пропускаю трек…", 5000)
        track = self.queue.next(auto=True)
        if track is None:
            self.statusBar().showMessage("Очередь закончилась.", 5000)
            self._refresh_queue()
        else:
            self.play_track(track)

    def _update_play_icon(self, show_play: bool) -> None:
        pixmap = QStyle.StandardPixmap.SP_MediaPlay if show_play else QStyle.StandardPixmap.SP_MediaPause
        self.play_btn.setIcon(self.style().standardIcon(pixmap))

    # =========================================================================
    # Поиск
    # =========================================================================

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
            item = QListWidgetItem(track_text(track))
            # Сам объект Track прячем в элемент списка — достанем при клике.
            item.setData(Qt.ItemDataRole.UserRole, track)
            if track.album:
                item.setToolTip(f"Альбом: {track.album}")
            self.results_list.addItem(item)
            self._set_cover(item, track)
        self.statusBar().showMessage(
            f"Найдено: {len(tracks)}. Двойной клик — играть, Ctrl+Enter или правый клик — в очередь.", 8000
        )
        if tracks:
            self.results_list.setFocus()
            self.results_list.setCurrentRow(0)

    def _on_search_failed(self, error: str) -> None:
        self.search_edit.setEnabled(True)
        self.statusBar().showMessage(f"Ошибка поиска: {error}")

    def _track_of(self, item: QListWidgetItem) -> Track:
        return item.data(Qt.ItemDataRole.UserRole)

    def _selected_tracks(self) -> list[Track]:
        # selectedItems() отдаёт в порядке клика — сортируем по строкам.
        items = sorted(self.results_list.selectedItems(), key=self.results_list.row)
        return [self._track_of(i) for i in items]

    # =========================================================================
    # Очередь
    # =========================================================================

    def play_now(self, tracks: list[Track]) -> None:
        """Вставить после текущего и сразу играть первый."""
        if not tracks:
            return
        new = self.queue.insert_next(tracks)
        self.play_track(self.queue.jump(self.queue.entries.index(new[0])))

    def queue_insert_next(self, tracks: list[Track]) -> None:
        if tracks:
            self.queue.insert_next(tracks)
            self.statusBar().showMessage(f"Сыграет следующим: {len(tracks)} тр.", 3000)
            self._refresh_queue()

    def queue_add(self, tracks: list[Track]) -> None:
        if tracks:
            self.queue.add(tracks)
            self.statusBar().showMessage(f"Добавлено в очередь: {len(tracks)} тр.", 3000)
            self._refresh_queue()

    def play_from_queue(self, row: int) -> None:
        if 0 <= row < len(self.queue):
            self.play_track(self.queue.jump(row))

    def queue_remove_selected(self) -> None:
        rows = sorted((self.queue_list.row(i) for i in self.queue_list.selectedItems()), reverse=True)
        for row in rows:  # с конца — чтобы номера ещё не удалённых строк не сдвигались
            self.queue.remove(row)
        self._refresh_queue()

    def queue_clear(self) -> None:
        self.queue.clear()  # текущий трек доиграет, но дальше ничего не будет
        self._refresh_queue()

    def set_shuffle(self, on: bool) -> None:
        self.queue.set_shuffle(on)
        self._refresh_queue()

    def cycle_repeat(self) -> None:
        self.queue.cycle_repeat()
        self._refresh_queue()

    def _refresh_queue(self) -> None:
        """Перерисовать список очереди целиком.

        Проще, чем точечно обновлять строки, и для сотен треков быстро.
        Позицию прокрутки и выделенную строку сохраняем, чтобы список не прыгал.
        """
        lst = self.queue_list
        scroll = lst.verticalScrollBar().value()
        selected = lst.currentRow()
        lst.clear()
        current_row = self.queue.current_row
        for row, entry in enumerate(self.queue.entries):
            is_current = row == current_row
            item = QListWidgetItem(("▶  " if is_current else "     ") + track_text(entry.track))
            if is_current:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            lst.addItem(item)
            self._set_cover(item, entry.track)  # из кэша в памяти — мгновенно
        if lst.count():
            lst.setCurrentRow(min(max(selected, 0), lst.count() - 1))
            lst.clearSelection()
        lst.verticalScrollBar().setValue(scroll)

        self.queue_label.setText(f"Очередь ({len(self.queue)})")
        self.shuffle_btn.blockSignals(True)
        self.shuffle_btn.setChecked(self.queue.shuffle)
        self.shuffle_btn.blockSignals(False)
        repeat = self.queue.repeat
        self.repeat_btn.setChecked(repeat is not Repeat.OFF)
        self.repeat_btn.setText("↻¹" if repeat is Repeat.ONE else "↻")
        self.repeat_btn.setToolTip({
            Repeat.OFF: "Повтор выключен (Ctrl+R)",
            Repeat.ALL: "Повтор очереди (Ctrl+R)",
            Repeat.ONE: "Повтор трека (Ctrl+R)",
        }[repeat])
        self._prefetch_next()

    def _prefetch_next(self) -> None:
        """Заранее получить ссылку на следующий трек.

        Источник кэширует результат, так что когда до трека дойдёт очередь,
        resolve вернётся мгновенно вместо ~5 секунд ожидания yt-dlp.
        """
        nxt = self.queue.peek_next(auto=True)
        if nxt is None or nxt.id == self._prefetched or nxt == self.track:
            return
        self._prefetched = nxt.id
        source = self.sources[nxt.source]
        run_in_background(lambda: source.resolve(nxt), lambda _: None, lambda _: None)

    # =========================================================================
    # Воспроизведение
    # =========================================================================

    def play_track(self, track: Track) -> None:
        """Получить поток (в фоне — это может идти в сеть) и начать играть."""
        self.track = track
        self._play_request += 1
        request = self._play_request
        self._loading = True

        self.title_label.setText(track.title)
        self.artist_label.setText(track.artist)
        self._show_now_playing_cover(track)
        self.setWindowTitle(f"{track.title} — Music Player")
        self.statusBar().showMessage("Загрузка…")
        self._refresh_queue()

        source = self.sources[track.source]
        run_in_background(
            lambda: source.resolve(track),
            lambda stream: self._on_resolved(request, stream),
            lambda error: self._on_resolve_failed(request, error),
        )

    def _on_resolved(self, request: int, stream: Stream) -> None:
        if request != self._play_request or self._closing:
            return  # пользователь уже выбрал другой трек (или закрыл окно)
        self._loading = False
        self.engine.play(stream)
        if self.engine.paused:
            self.engine.toggle_pause()
        self.statusBar().clearMessage()

    def _on_resolve_failed(self, request: int, error: str) -> None:
        if request != self._play_request or self._closing:
            return
        self._loading = False
        self.statusBar().showMessage(f"Не удалось загрузить: {error}")
        self._on_track_ended("error")  # ведём себя как при ошибке воспроизведения — дальше по очереди

    def next_track(self) -> None:
        track = self.queue.next()
        if track is not None:
            self.play_track(track)

    def previous_track(self) -> None:
        # Как в большинстве плееров: если трек играет больше 3 с, «назад»
        # сначала возвращает в его начало, и только повторное нажатие — к предыдущему.
        position = self.engine.position
        if self.track and not self.engine.finished and position and position > RESTART_AFTER:
            self.engine.seek_to(0)
            return
        track = self.queue.previous()
        if track is not None:
            self.play_track(track)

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
        self.play_now([track])

    def toggle_pause(self) -> None:
        if self.track is None:
            if len(self.queue):
                self.play_from_queue(0)  # есть очередь, но ничего не играло — начинаем
            else:
                self.search_edit.setFocus()  # нечего играть — предлагаем поискать
        elif self._loading:
            return  # трек ещё грузится — пауза подождёт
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
