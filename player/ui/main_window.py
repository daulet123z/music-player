"""Главное окно: слева вкладки (поиск, лайки, плейлисты), справа очередь, внизу плеер."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAction, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStyle,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..engine import Engine
from ..library import Library
from ..queue import PlayQueue, Repeat
from ..sources import LocalFileSource, RemotePlaylist, Source, Stream, Track
from ..sources.local import AUDIO_EXTENSIONS
from .bridge import EngineBridge
from .images import ImageLoader, scaled, sized
from .slider import JumpSlider
from .tasks import run_in_background
from .track_list import TrackList, fmt, placeholder

SEEK_STEP = 10         # секунд на одно нажатие ← / →
RESTART_AFTER = 3      # «предыдущий» позже 3 с от начала = перемотать текущий в начало
NOW_PLAYING_ICON = 72  # обложка в панели плеера
TOGGLE_STYLE = (       # кнопки-переключатели: серые — выключено, цветные — включено
    "QToolButton {{ font-size: 18px; color: gray; min-width: 28px; }}"
    "QToolButton:checked {{ color: {color}; font-weight: bold; }}"
)


class MainWindow(QMainWindow):
    def __init__(self, engine: Engine, sources: dict[str, Source], library: Library) -> None:
        super().__init__()
        self.engine = engine
        self.sources = sources            # имя источника -> Source
        self.library = library
        self.queue = PlayQueue()
        self.images = ImageLoader()
        self.track: Track | None = None   # что играет (или грузится) сейчас
        # Номер последнего запроса на воспроизведение. Если пользователь успел
        # выбрать другой трек, пока грузился первый, ответ для первого устарел.
        self._play_request = 0
        self._loading = False             # идёт resolve — конец старого трека игнорируем
        self._errors_in_row = 0           # защита от бесконечного пропуска битых треков
        self._prefetched: str | None = None
        self._resume_position: float | None = None  # где остановились в прошлый раз
        self._playlist_id: int | None = None        # открытый плейлист во вкладке
        self._closing = False

        self.setWindowTitle("Music Player")
        self.resize(1040, 640)

        self._build_ui()
        self._connect_engine()
        self._add_shortcuts()
        self._restore_state()

    # =========================================================================
    # Построение интерфейса
    # =========================================================================

    def _build_ui(self) -> None:
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_search_tab(), "Поиск")
        self.tabs.addTab(self._build_liked_tab(), "♥ Понравившиеся")
        self.tabs.addTab(self._build_playlists_tab(), "Плейлисты")

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self.tabs)
        splitter.addWidget(self._build_queue_panel())
        splitter.setSizes([600, 440])

        layout = QVBoxLayout()
        layout.addWidget(splitter, stretch=1)
        layout.addWidget(self._build_player_panel())
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.statusBar()  # строка состояния внизу: «Ищу…», ошибки и т.п.

    def _new_track_list(self, actions: list[tuple[str, str | None, Callable]]) -> TrackList:
        """Список треков + его собственные действия (в начале меню по правому клику).

        Остальную часть меню (лайк, «в плейлист») окно добавляет одинаково
        для всех списков — см. _show_track_menu.
        """
        lst = TrackList(self.images)
        for text, shortcut, slot in actions:
            action = QAction(text, lst)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
                # Сочетание работает, только когда фокус на ЭТОМ списке:
                # Delete в поле поиска должен стирать буквы, а не треки.
                action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
            action.triggered.connect(slot)
            lst.addAction(action)
        lst.customContextMenuRequested.connect(lambda pos, lst=lst: self._show_track_menu(lst, pos))
        return lst

    def _queue_actions(self, get_list: Callable[[], TrackList]) -> list:
        """Действия «в очередь», общие для поиска, лайков и плейлистов."""
        return [
            ("Играть следующим", None, lambda: self.queue_insert_next(get_list().selected_tracks())),
            ("Добавить в конец очереди", "Ctrl+Return", lambda: self.queue_add(get_list().selected_tracks())),
        ]

    def _build_search_tab(self) -> QWidget:
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Поиск в YouTube Music…  (Enter)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self.search)

        self.results_list = self._new_track_list(
            [("Играть сейчас", None, lambda: self.play_now(self.results_list.selected_tracks()))]
            + self._queue_actions(lambda: self.results_list)
        )
        # itemActivated = двойной клик ИЛИ Enter на строке.
        # Трек из поиска встаёт в очередь сразу за текущим — очередь не теряется.
        self.results_list.itemActivated.connect(
            lambda item: self.play_now([self.results_list.tracks()[self.results_list.row(item)]])
        )
        return self._vbox(self.search_edit, self.results_list)

    def _build_liked_tab(self) -> QWidget:
        self.liked_label = QLabel()
        play_all = QToolButton(text="▶ Играть всё", autoRaise=True)
        play_all.clicked.connect(lambda: self.play_list(self.liked_list.tracks(), 0))

        self.liked_list = self._new_track_list(
            [("Играть", None, lambda: self.play_list(self.liked_list.tracks(), self.liked_list.currentRow()))]
            + self._queue_actions(lambda: self.liked_list)
        )
        # Трек из лайков или плейлиста: очередь = весь этот список, начиная с него
        # (как в YouTube Music и Spotify).
        self.liked_list.itemActivated.connect(
            lambda item: self.play_list(self.liked_list.tracks(), self.liked_list.row(item))
        )
        return self._vbox(self._hbox(self.liked_label, None, play_all), self.liked_list)

    def _build_playlists_tab(self) -> QWidget:
        # Слева — список плейлистов, справа — треки выбранного.
        self.playlists_list = QListWidget()
        self.playlists_list.currentRowChanged.connect(self._on_playlist_selected)
        new_btn = QToolButton(text="+ Новый", autoRaise=True)
        new_btn.clicked.connect(self.create_playlist)
        import_btn = QToolButton(text="⇩ Импорт по ссылке", autoRaise=True)
        import_btn.setToolTip("Загрузить публичный плейлист YouTube Music по ссылке")
        import_btn.clicked.connect(self.import_playlist)
        left = self._vbox(self.playlists_list, self._hbox(new_btn, import_btn, None))

        self.playlist_title = QLabel()
        self.playlist_title.setStyleSheet("font-weight: 600;")
        # Ignored: ширину метки задаёт раскладка, а не длина текста. Иначе
        # длинное название (у импортированных бывает на полэкрана) вытолкнет
        # кнопки за край окна. Полное название — во всплывающей подсказке.
        self.playlist_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        play_all = QToolButton(text="▶ Играть всё", autoRaise=True)
        play_all.clicked.connect(lambda: self.play_list(self.playlist_tracks.tracks(), 0))
        rename_btn = QToolButton(text="Переименовать", autoRaise=True)
        rename_btn.clicked.connect(self.rename_playlist)
        delete_btn = QToolButton(text="Удалить", autoRaise=True)
        delete_btn.clicked.connect(self.delete_playlist)
        self.refresh_playlist_btn = QToolButton(text="⟳ Обновить", autoRaise=True)
        self.refresh_playlist_btn.setToolTip("Загрузить свежую версию плейлиста из YouTube Music")
        self.refresh_playlist_btn.clicked.connect(self.refresh_playlist)
        self._playlist_buttons = (play_all, rename_btn, delete_btn)

        self.playlist_tracks = self._new_track_list(
            [("Играть", None,
              lambda: self.play_list(self.playlist_tracks.tracks(), self.playlist_tracks.currentRow()))]
            + self._queue_actions(lambda: self.playlist_tracks)
            + [("Удалить из плейлиста", "Delete", self.remove_from_playlist)]
        )
        self.playlist_tracks.itemActivated.connect(
            lambda item: self.play_list(self.playlist_tracks.tracks(), self.playlist_tracks.row(item))
        )
        right = self._vbox(
            self._hbox(self.playlist_title, None, play_all, self.refresh_playlist_btn, rename_btn, delete_btn),
            self.playlist_tracks,
        )

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([170, 430])
        return splitter

    def _build_queue_panel(self) -> QWidget:
        self.queue_label = QLabel()
        self.queue_label.setStyleSheet("font-weight: 600;")

        # Текстовые кнопки-переключатели: стандартных иконок shuffle/repeat в Qt нет.
        # Не эмодзи: на Windows они цветные, и не видно, включён режим или нет.
        self.shuffle_btn = QToolButton(text="⇄", checkable=True, autoRaise=True)
        self.shuffle_btn.setToolTip("Перемешать (Ctrl+S)")
        self.shuffle_btn.toggled.connect(self.set_shuffle)
        self.repeat_btn = QToolButton(text="↻", checkable=True, autoRaise=True)
        self.repeat_btn.clicked.connect(self.cycle_repeat)
        for btn in (self.shuffle_btn, self.repeat_btn):
            btn.setStyleSheet(TOGGLE_STYLE.format(color="#0a64d6"))
        clear_btn = QToolButton(text="Очистить", autoRaise=True)
        clear_btn.clicked.connect(self.queue_clear)

        self.queue_list = self._new_track_list([
            ("Играть", None, lambda: self.play_from_queue(self.queue_list.currentRow())),
            ("Удалить из очереди", "Delete", self.queue_remove_selected),
        ])
        self.queue_list.itemActivated.connect(lambda item: self.play_from_queue(self.queue_list.row(item)))
        header = self._hbox(self.queue_label, None, self.shuffle_btn, self.repeat_btn, clear_btn)
        return self._vbox(header, self.queue_list)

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
        self.like_btn = QToolButton(text="♡", checkable=True, autoRaise=True)
        self.like_btn.setStyleSheet(TOGGLE_STYLE.format(color="#e0245e"))
        self.like_btn.setToolTip("Нравится (Ctrl+L)")
        self.like_btn.clicked.connect(self.toggle_like_current)

        # Ползунок позиции работает в миллисекундах: QSlider умеет только int,
        # а секунды дали бы слишком грубый шаг.
        self.position_slider = JumpSlider(Qt.Orientation.Horizontal)  # клик = прыжок в точку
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
        self.volume_slider = JumpSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(110)
        self.volume_slider.setToolTip("Громкость (Ctrl+↑ / Ctrl+↓)")

        # Обложка слева, справа от неё — название и исполнитель, потом ♥.
        titles = QVBoxLayout()
        titles.addStretch()
        titles.addWidget(self.title_label)
        titles.addWidget(self.artist_label)
        titles.addStretch()
        now_playing_row = QHBoxLayout()
        now_playing_row.addWidget(self.cover_label)
        now_playing_row.addLayout(titles)
        now_playing_row.addWidget(self.like_btn)
        now_playing_row.addStretch()

        position_row = self._hbox(self.time_label, self.position_slider, self.duration_label, stretch_index=1)
        controls_row = self._hbox(
            self.open_btn, self.prev_btn, self.back_btn, self.play_btn, self.fwd_btn, self.next_btn,
            None, self.volume_icon, self.volume_slider,
        )
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(now_playing_row)
        layout.addWidget(position_row)
        layout.addWidget(controls_row)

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
        return panel

    # --- Мелкие помощники для раскладки ------------------------------------

    @staticmethod
    def _vbox(*widgets: QWidget) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        for w in widgets:
            layout.addWidget(w)
        return panel

    @staticmethod
    def _hbox(*widgets: QWidget | None, stretch_index: int | None = None) -> QWidget:
        """Ряд виджетов; None — растяжка (прижимает следующие вправо)."""
        panel = QWidget()
        layout = QHBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        for i, w in enumerate(widgets):
            if w is None:
                layout.addStretch()
            else:
                layout.addWidget(w, stretch=1 if i == stretch_index else 0)
        return panel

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
            "Ctrl+L": self.toggle_like_current,
            "Ctrl+F": self.focus_search,
            "Ctrl+O": self.open_file_dialog,
            # Мультимедийные клавиши клавиатуры (пока — когда окно в фокусе)
            "Media Play": self.toggle_pause,
            "Toggle Media Play/Pause": self.toggle_pause,
            "Media Next": self.next_track,
            "Media Previous": self.previous_track,
        }
        for key, action in shortcuts.items():
            QShortcut(QKeySequence(key), self, activated=action)

    def focus_search(self) -> None:
        self.tabs.setCurrentIndex(0)
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    # =========================================================================
    # Меню по правому клику на треках
    # =========================================================================

    def _show_track_menu(self, lst: TrackList, pos: QPoint) -> None:
        tracks = lst.selected_tracks()
        if not tracks:
            return
        menu = QMenu(self)
        menu.addActions(lst.actions())  # действия конкретного списка («Играть», «Удалить»...)
        menu.addSeparator()

        liked = all(self.library.is_liked(t) for t in tracks)
        menu.addAction("Убрать из понравившихся" if liked else "♥ Нравится",
                       lambda: self.set_liked(tracks, not liked))

        # Подменю строим каждый раз заново — список плейлистов мог измениться.
        submenu = menu.addMenu("Добавить в плейлист")
        playlists = self.library.playlists()
        for playlist_id, name, _count in playlists:
            # pid=playlist_id: «замораживаем» значение для каждой лямбды. Без этого
            # все пункты добавляли бы в ПОСЛЕДНИЙ плейлист цикла — классическая
            # ловушка замыканий в Python.
            submenu.addAction(name, lambda pid=playlist_id: self.add_to_playlist(pid, tracks))
        if playlists:
            submenu.addSeparator()
        submenu.addAction("Новый плейлист…", lambda: self.create_playlist(tracks))

        menu.exec(lst.viewport().mapToGlobal(pos))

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
        if idle and self.track is not None and not self._loading and self._resume_position is None:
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
        self.results_list.set_tracks(tracks)
        self.results_list.scrollToTop()
        self.statusBar().showMessage(
            f"Найдено: {len(tracks)}. Двойной клик — играть, Ctrl+Enter — в очередь, правый клик — меню.", 8000
        )
        if tracks:
            self.results_list.setFocus()
            self.results_list.setCurrentRow(0)

    def _on_search_failed(self, error: str) -> None:
        self.search_edit.setEnabled(True)
        self.statusBar().showMessage(f"Ошибка поиска: {error}")

    # =========================================================================
    # Библиотека: лайки и плейлисты
    # =========================================================================

    def set_liked(self, tracks: list[Track], liked: bool) -> None:
        for track in tracks:
            self.library.set_liked(track, liked)
        self._refresh_liked()
        word = "Добавлено в понравившиеся" if liked else "Убрано из понравившихся"
        self.statusBar().showMessage(f"{word}: {len(tracks)} тр.", 3000)

    def toggle_like_current(self) -> None:
        if self.track is not None:
            self.set_liked([self.track], not self.library.is_liked(self.track))

    def _refresh_liked(self) -> None:
        tracks = self.library.liked_tracks()
        self.liked_list.set_tracks(tracks)
        self.liked_label.setText(f"Понравившиеся: {len(tracks)}")
        self._update_like_button()

    def _update_like_button(self) -> None:
        liked = self.track is not None and self.library.is_liked(self.track)
        self.like_btn.setChecked(liked)
        self.like_btn.setText("♥" if liked else "♡")
        self.like_btn.setEnabled(self.track is not None)

    def create_playlist(self, tracks: list[Track] | None = None) -> None:
        name, ok = QInputDialog.getText(self, "Новый плейлист", "Название:")
        if not ok or not name.strip():
            return
        playlist_id = self.library.create_playlist(name.strip())
        if tracks:
            self.library.add_to_playlist(playlist_id, tracks)
        self._playlist_id = playlist_id
        self._refresh_playlists()
        self.statusBar().showMessage(f"Создан плейлист «{name.strip()}»", 3000)

    def add_to_playlist(self, playlist_id: int, tracks: list[Track]) -> None:
        self.library.add_to_playlist(playlist_id, tracks)
        self._refresh_playlists()
        name = next(n for pid, n, _ in self.library.playlists() if pid == playlist_id)
        self.statusBar().showMessage(f"В плейлист «{name}» добавлено: {len(tracks)} тр.", 3000)

    def rename_playlist(self) -> None:
        if self._playlist_id is None:
            return
        current = next(n for pid, n, _ in self.library.playlists() if pid == self._playlist_id)
        name, ok = QInputDialog.getText(self, "Переименовать плейлист", "Название:", text=current)
        if ok and name.strip():
            self.library.rename_playlist(self._playlist_id, name.strip())
            self._refresh_playlists()

    def delete_playlist(self) -> None:
        if self._playlist_id is None:
            return
        name = next(n for pid, n, _ in self.library.playlists() if pid == self._playlist_id)
        answer = QMessageBox.question(self, "Удалить плейлист", f"Удалить плейлист «{name}»?")
        if answer == QMessageBox.StandardButton.Yes:
            self.library.delete_playlist(self._playlist_id)
            self._playlist_id = None
            self._refresh_playlists()

    def remove_from_playlist(self) -> None:
        if self._playlist_id is not None:
            self.library.remove_from_playlist(self._playlist_id, self.playlist_tracks.selected_rows())
            self._refresh_playlists()

    def _refresh_playlists(self) -> None:
        playlists = self.library.playlists()
        if self._playlist_id not in {pid for pid, _, _ in playlists}:
            self._playlist_id = playlists[0][0] if playlists else None
        # blockSignals: заполнение списка дёргает currentRowChanged на каждой строке.
        self.playlists_list.blockSignals(True)
        self.playlists_list.clear()
        for pid, name, count in playlists:
            imported = self.library.playlist_remote(pid) is not None
            item = QListWidgetItem(("☁ " if imported else "") + f"{name}  ({count})")
            item.setData(Qt.ItemDataRole.UserRole, pid)
            if imported:
                item.setToolTip("Импортирован из YouTube Music — можно обновить кнопкой «⟳ Обновить»")
            self.playlists_list.addItem(item)
            if pid == self._playlist_id:
                self.playlists_list.setCurrentItem(item)
        self.playlists_list.blockSignals(False)
        self._show_playlist()

    def _on_playlist_selected(self, row: int) -> None:
        item = self.playlists_list.item(row)
        self._playlist_id = item.data(Qt.ItemDataRole.UserRole) if item else None
        self._show_playlist()

    def _show_playlist(self) -> None:
        if self._playlist_id is None:
            self.playlist_title.setText("Плейлистов пока нет — создайте кнопкой «+ Новый» "
                                        "или через правый клик по треку")
            self.playlist_tracks.set_tracks([])
        else:
            name = next(n for pid, n, _ in self.library.playlists() if pid == self._playlist_id)
            self.playlist_title.setText(name)
            self.playlist_title.setToolTip(name)
            self.playlist_tracks.set_tracks(self.library.playlist_tracks(self._playlist_id))
        for btn in self._playlist_buttons:
            btn.setEnabled(self._playlist_id is not None)
        # «Обновить» имеет смысл только для импортированных плейлистов.
        self.refresh_playlist_btn.setVisible(
            self._playlist_id is not None and self.library.playlist_remote(self._playlist_id) is not None
        )

    # --- Импорт плейлиста по ссылке -----------------------------------------

    def import_playlist(self) -> None:
        text, ok = QInputDialog.getText(
            self, "Импорт плейлиста",
            "Ссылка на публичный плейлист YouTube Music\n(например, music.youtube.com/playlist?list=…):",
        )
        if ok and text.strip():
            self._load_remote_playlist("ytmusic", text.strip())

    def refresh_playlist(self) -> None:
        remote = self._playlist_id is not None and self.library.playlist_remote(self._playlist_id)
        if remote:
            self._load_remote_playlist(*remote)

    def _load_remote_playlist(self, source_name: str, ref: str) -> None:
        self.statusBar().showMessage("Загружаю плейлист…")
        source = self.sources[source_name]
        run_in_background(
            lambda: source.get_playlist(ref),
            self._on_remote_playlist_loaded,
            lambda error: self.statusBar().showMessage(f"Не удалось загрузить плейлист: {error}"),
        )

    def _on_remote_playlist_loaded(self, remote: RemotePlaylist) -> None:
        # Если этот плейлист уже импортировали — обновляем его, а не плодим копии.
        # Название при обновлении не трогаем: вдруг пользователь его переименовал.
        playlist_id = self.library.find_remote_playlist(remote.source, remote.id)
        if playlist_id is None:
            playlist_id = self.library.create_playlist(remote.title, remote=(remote.source, remote.id))
            verb = "Импортирован"
        else:
            verb = "Обновлён"
        self.library.replace_playlist_tracks(playlist_id, remote.tracks)
        self._playlist_id = playlist_id
        self._refresh_playlists()
        self.tabs.setCurrentIndex(2)
        message = f"{verb} плейлист «{remote.title}»: {len(remote.tracks)} тр."
        if remote.skipped:
            message += f" (пропущено недоступных: {remote.skipped})"
        self.statusBar().showMessage(message, 8000)

    # =========================================================================
    # Очередь
    # =========================================================================

    def play_now(self, tracks: list[Track]) -> None:
        """Вставить после текущего и сразу играть первый (для поиска)."""
        if not tracks:
            return
        new = self.queue.insert_next(tracks)
        self.play_track(self.queue.jump(self.queue.entries.index(new[0])))

    def play_list(self, tracks: list[Track], start_row: int) -> None:
        """Заменить очередь списком (лайки, плейлист) и играть с start_row."""
        if tracks and 0 <= start_row < len(tracks):
            self.play_track(self.queue.replace(tracks, start_row))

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
        for row in reversed(self.queue_list.selected_rows()):  # с конца — номера не сдвигаются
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
        """Перерисовать очередь и сохранить её (чтобы пережила даже падение)."""
        selected = self.queue_list.currentRow()
        self.queue_list.set_tracks([e.track for e in self.queue.entries], self.queue.current_row, markers=True)
        if self.queue_list.count():
            self.queue_list.setCurrentRow(min(max(selected, 0), self.queue_list.count() - 1))
            self.queue_list.clearSelection()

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
        self._save_queue()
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
        self._warm_up(nxt)

    def _warm_up(self, track: Track) -> None:
        source = self.sources[track.source]
        run_in_background(lambda: source.resolve(track), lambda _: None, lambda _: None)

    # =========================================================================
    # Сохранение и восстановление состояния
    # =========================================================================

    def _save_queue(self) -> None:
        self.library.save_queue([e.track for e in self.queue.entries])
        self.library.set_setting("queue_state", {
            "current_row": self.queue.current_row,
            "shuffle": self.queue.shuffle,
            "repeat": self.queue.repeat.value,
        })

    def _save_state(self) -> None:
        """При закрытии: очередь + где остановились + громкость."""
        self._save_queue()
        if self._resume_position is not None:
            position = self._resume_position          # трек так и не запускали после старта
        elif self.engine.finished:
            position = 0.0                            # доиграл — в следующий раз сначала
        else:
            position = self.engine.position or 0.0
        self.library.set_setting("position", round(position, 2))
        self.library.set_setting("volume", self.volume_slider.value())

    def _restore_state(self) -> None:
        # Через ползунок, а не engine.volume: ползунок сразу покажет значение
        # и сам передаст его в mpv (valueChanged -> _on_volume_slider).
        self.volume_slider.setValue(self.library.get_setting("volume", 70))
        state = self.library.get_setting("queue_state", {})
        self.queue.restore(
            self.library.load_queue(),
            current_row=state.get("current_row"),
            shuffle=state.get("shuffle", False),
            repeat=Repeat(state.get("repeat", "off")),
        )
        current = self.queue.current
        if current is not None:
            # Показываем трек, на котором остановились, но не играем сразу:
            # по пробелу/Play он продолжит с того же места.
            self.track = current.track
            self._resume_position = self.library.get_setting("position", 0.0) or None
            self._show_track_info(self.track)
            self.time_label.setText(fmt(self._resume_position or 0))
            self.duration_label.setText(fmt(self.track.duration or 0))
            self._warm_up(self.track)  # ссылка будет готова к моменту нажатия Play
        self._refresh_queue()
        self._refresh_liked()
        self._refresh_playlists()
        self._update_like_button()

    # =========================================================================
    # Воспроизведение
    # =========================================================================

    def _show_track_info(self, track: Track) -> None:
        self.title_label.setText(track.title)
        self.artist_label.setText(track.artist)
        self.setWindowTitle(f"{track.title} — Music Player")
        self._show_now_playing_cover(track)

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

    def play_track(self, track: Track, start: float | None = None) -> None:
        """Получить поток (в фоне — это может идти в сеть) и начать играть."""
        self.track = track
        self._resume_position = None
        self._play_request += 1
        request = self._play_request
        self._loading = True

        self._show_track_info(track)
        self._update_like_button()
        self.statusBar().showMessage("Загрузка…")
        self._refresh_queue()

        source = self.sources[track.source]
        run_in_background(
            lambda: source.resolve(track),
            lambda stream: self._on_resolved(request, stream, start),
            lambda error: self._on_resolve_failed(request, error),
        )

    def _on_resolved(self, request: int, stream: Stream, start: float | None) -> None:
        if request != self._play_request or self._closing:
            return  # пользователь уже выбрал другой трек (или закрыл окно)
        self._loading = False
        self.engine.play(stream, start=start)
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
                self.focus_search()      # нечего играть — предлагаем поискать
        elif self._loading:
            return  # трек ещё грузится — пауза подождёт
        elif self._resume_position is not None:
            self.play_track(self.track, start=self._resume_position)  # продолжить после перезапуска
        elif self.engine.finished:
            self.play_track(self.track)  # доиграл — начинаем заново
        else:
            self.engine.toggle_pause()

    def seek_relative(self, seconds: float) -> None:
        if self.track is not None and not self.engine.finished:
            self.engine.seek(seconds)

    def _on_position_released(self) -> None:
        # Срабатывает и после перетаскивания ручки, и после простого клика:
        # JumpSlider ставит ручку в точку клика и ведёт себя как «нажал-отпустил».
        self.engine.seek_to(self.position_slider.value() / 1000)

    def _on_volume_slider(self, value: int) -> None:
        self.engine.volume = value

    def closeEvent(self, event) -> None:
        # Сначала сохраняем (нужна позиция из ещё живого mpv), потом гасим mpv,
        # чтобы его поток не слал сигналы в удалённое окно. Запоздалые фоновые
        # ответы игнорируются по флагу _closing.
        self._save_state()
        self._closing = True
        self.engine.close()
        super().closeEvent(event)
