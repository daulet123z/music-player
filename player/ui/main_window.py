"""Главное окно в стиле YouTube Music.

    ┌──────────┬────────────────────────────┬──────────────┐
    │ Поиск    │                            │  Очередь     │
    │ ♥ Понрав.│   страница (QStackedWidget)│              │
    │ ПЛЕЙЛИСТЫ│   поиск / лайки / плейлист │              │
    │  …       │                            │              │
    ├──────────┴────────────────────────────┴──────────────┤
    │ ━━━━━━━━━━━━━━━━━━━━ прогресс ━━━━━━━━━━━━━━━━━━━━━━━ │
    │ ⏮ ▶ ⏭ 0:31/3:40   [обложка] Название ♥   🔊 ⇄ ↻ 📁 ☰ │
    └──────────────────────────────────────────────────────┘

Страницы лежат в QStackedWidget — это «стопка» виджетов, из которых виден
один. Боковое меню просто переключает, какой из них сверху. Вкладки
(QTabWidget, как было раньше) — то же самое, только с ярлычками сверху.
"""
from __future__ import annotations

import random
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from typing import Callable

from pathlib import Path

from PySide6.QtCore import QPoint, QSize, QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QDesktopServices, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QApplication,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..engine import Engine
from ..equalizer import EqualizerSettings
from ..history import listened
from ..home import FRESH, HomeCache
from ..library import Library
from ..desktop_lyrics import DesktopLyrics
from ..lyrics import Lyrics, find_lyrics
from ..net import online
from ..queue import PlayQueue, Repeat
from ..sources import (AccountChoice, ArtistPage, BrowseItem, HomePage, LocalFileSource, RemotePlaylist, Source, Stream, Track,
                       split_artist_names)
from ..sources.base import TRACK_KINDS
from ..sources.local import AUDIO_EXTENSIONS
from ..login_transfer import spotify_login_text, ytmusic_login_text
from ..support import JsonStore, Support
from ..vault import Vault
from ..version import app_version
from . import theme
from .bridge import EngineBridge
from .browse import SMALL_COVER, ItemGrid
from .collection import COVER, CollectionHeader, fmt_size, tracks_word
from .connections import ConnectionsPage, LoginDialog, PhoneQrDialog, Platform
from .downloads import DownloadManager
from .labels import ElidedLabel
from .mini_player import MiniPlayer
from .equalizer_dialog import EqualizerDialog, SoundOptions
from .home_view import ChipBar, HomeView
from .icons import blank_cover, icon, liked_cover, offline_cover
from .images import ImageLoader, scaled, sized
from .library_view import LibraryCard, LibraryView
from .lyrics_view import LyricsView
from .media_keys import GlobalMediaKeys
from .now_page import NowPage
from .recording_dialog import RecordingDialog
from .sidebar import PlaylistDelegate, group_item
from .slider import JumpSlider
from .smooth import SmoothScroll
from .support_dialogs import AppCard, ReportDialog, ReportsDialog, UpdateDialog, error_text, open_download
from .switch import SwitchRow
from .system_media import SystemMediaControls
from .tasks import run_in_background
from .video_window import VideoWindow
from .track_list import TrackList, fmt, placeholder
from .tray import TrayIcon

SEEK_STEP = 10         # секунд на одно нажатие ← / →
PREPARE_LIMIT = 2        # одновременных заблаговременных загрузок ссылок
LYRICS_SHIFT_STEP = 0.5  # шаг сдвига текста песни, с
LYRICS_SHIFT_MAX = 30.0
NETWORK_POLL_MS = 5000   # пропал интернет — как часто проверять, не появился ли
NETWORK_WAIT = 600       # с: сколько ждать, чтобы продолжить песню самим
CUT_SHORT = 10         # с: песня «кончилась» раньше настолько — это обрыв связи
SAVE_PLACE_EVERY = 15  # с: как часто записывать место в песне, пока она играет
NARROW = 1200          # точек: уже — прячем панель справа и ползунок громкости
RESTART_AFTER = 3      # «предыдущий» позже 3 с от начала = перемотать текущий в начало
NOW_PLAYING_ICON = 48  # обложка в панели плеера

# Номера страниц в QStackedWidget. У первых пяти это и номер строки в верхнем
# меню (Главная, Поиск, Библиотека...); остальные открываются из других мест.
(PAGE_HOME, PAGE_SEARCH, PAGE_LIBRARY, PAGE_DOWNLOADS, PAGE_CONNECTIONS,
 PAGE_PLAYLIST, PAGE_ARTIST, PAGE_NOW, PAGE_LIKED) = range(9)
ADD_TO_LIBRARY, IN_LIBRARY = "＋ В библиотеку", "✓ В библиотеке"
LIKED_CARD = "liked"   # карточка «Понравившиеся» в библиотеке; у плейлистов — их номер
SYNC_INTERVAL_MS = 3 * 3600 * 1000  # плейлисты аккаунтов обновляем раз в 3 часа (и при запуске)
# Что даёт подключение — подпись на карточке площадки.
PLATFORM_ABOUT = {
    "ytmusic": "Твои плейлисты и «Понравившиеся» из аккаунта.",
    "soundcloud": "Твои лайки, плейлисты и альбомы, а ещё плейлисты, которые ты лайкнул.",
    "spotify": "Твои плейлисты и любимые треки. Premium не нужен: сами песни играют из YouTube Music и SoundCloud.",
}


@dataclass
class BrowseState:
    """Один шаг на странице исполнителя: исполнитель или открытый с неё альбом.
    Шаги лежат стопкой — «Назад» снимает верхний и показывает предыдущий
    без повторной загрузки."""
    kind: str                         # "artist" или "album"
    source: str
    title: str                        # что показать, пока грузится
    artist: ArtistPage | None = None
    playlist: RemotePlaylist | None = None
    item: BrowseItem | None = None    # карточка, из которой открыли альбом
    section: int = 0                  # выбранный раздел исполнителя
    error: str = ""


@dataclass(frozen=True)
class PlaylistRow:
    """Плейлист в меню слева и в «Библиотеке»."""
    id: int
    name: str
    count: int
    source: str      # с какой он площадки; "" — свой
    added: bool      # добавлен руками («В библиотеку», по ссылке), а не из аккаунта
    pinned: bool


def artist_links(track: Track) -> list[tuple[str, str]]:
    """Куда ведут имена исполнителей трека: [(имя, id)]. id "" — искать по имени."""
    if track.artists:
        return list(track.artists)
    return [(name, "") for name in split_artist_names(track.artist)]


class LinkLabel(ElidedLabel):
    """Имя исполнителя в панели плеера: под мышью подчёркивается, клик — clicked."""
    clicked = Signal()

    def __init__(self, text: str = "", **kwargs) -> None:
        super().__init__(text, **kwargs)
        self.link_enabled = False

    def set_link_enabled(self, on: bool) -> None:
        self.link_enabled = on
        self.setCursor(Qt.CursorShape.PointingHandCursor if on else Qt.CursorShape.ArrowCursor)
        self.setToolTip("Открыть страницу исполнителя" if on else "")

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        if self.link_enabled and self.underMouse():
            font = self.font()
            font.setUnderline(True)
            p = QPainter(self)
            p.setFont(font)
            p.setPen(QColor(theme.TEXT))
            text = p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
            p.drawText(self.rect(), int(self.alignment() | Qt.AlignmentFlag.AlignVCenter), text)
            return
        super().paintEvent(event)

    def mousePressEvent(self, event) -> None:
        if self.link_enabled and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        super().mousePressEvent(event)


class NavList(QListWidget):
    """Список бокового меню. Получив фокус (например, закрыли окно клипа), Qt
    сам выбирает первую строку, если не выбрана никакая, — и плеер прыгал бы
    на «Поиск». Фокус — не выбор: оставляем всё как было."""

    def focusInEvent(self, event) -> None:
        row = self.currentRow()
        blocked = self.blockSignals(True)
        super().focusInEvent(event)
        if row < 0:
            self.setCurrentRow(-1)
            self.clearSelection()
        self.blockSignals(blocked)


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
        self._retried_request = -1        # номер запуска, который уже повторяли после ошибки
        self._retried_at = 0.0            # с какого места повторяли
        self._was_paused = False          # прежняя песня стояла на паузе, когда выбрали новую
        self._pause_wanted = False        # паузу нажали, пока песня грузилась
        self._engine_serial = 0           # какой файл mpv мы запустили последним (Engine.serial)
        self._song_length = 0.0           # длина играющей: в конце песни mpv её уже не помнит
        self._last_reason = ""            # чем закончилась играющая: "eof" — доиграла
        self._seek_target: float | None = None  # куда перемотали, пока оттуда не пришло место
        self._saved_position = 0.0        # какое место уже в базе
        self._saved_queue: list[Track] | None = None  # какая очередь уже в базе
        self._last_position = 0.0         # позиция текущего трека — для повтора с того же места
        self._lyrics_track: Track | None = None  # чей текст показан (или грузится) в панели
        self._lyrics_loading: set = set()        # чей текст сейчас ищется в сети
        self.desktop_lyrics = DesktopLyrics()    # строки для виджета на рабочем столе
        self.equalizer = EqualizerSettings()     # настоящие значения — в _restore_state
        self.eq_dialog: EqualizerDialog | None = None
        self.sound = SoundOptions()              # выравнивание и переход — тоже из _restore_state
        self._crossfade_request = -1             # для какого запуска переход уже начат
        self._prefetched: str | None = None
        self._preparing = 0               # сколько «догадок» (_prepare) грузится сейчас
        self._resume_position: float | None = None  # где остановились в прошлый раз
        self._playlist_id: int | None = None        # плейлист, открытый на странице
        self._shown_playlist: int | None = None     # какой сейчас нарисован: у другого — прокрутка с начала
        self._playlist_cover_url = ""
        self._narrow = False                        # окно узкое: панель справа спрятана
        # Страница исполнителя: стопка шагов и откуда пришли.
        self._browse_stack: list[BrowseState] = []
        self._browse_origin = PAGE_SEARCH
        self._browse_cover_url = ""
        self._closing = False
        self.tray: TrayIcon | None = None  # значок в трее — создаётся в _setup_tray
        self.mini: MiniPlayer | None = None  # мини-плеер — создаётся при первом открытии
        # Режим клипа: окно с видео открыто — треки с клипом грузим вместе с картинкой.
        # Не сохраняется между запусками: видео тяжелее звука, включать — осознанно.
        # Где показываем: "" — нигде, "window" — отдельное окно, "page" — большой экран песни.
        self._video_place = ""
        self._video_loaded: Track | None = None  # чей клип сейчас загружен в mpv вместе со звуком
        self._video_adding = -1                  # запуск, к которому сейчас подключаем картинку
        self.video_window: VideoWindow | None = None
        self._noted_request = -1         # какой запуск песни уже записан в историю
        self._offline_since: float | None = None  # с какого момента ждём сеть
        self._login_changes: dict[str, int] = {}  # площадка -> сколько раз меняли вход
        self._queue_source = ""          # откуда список в очереди («Любимые песни», радио…)
        self._queue_shown_row: int | None = None  # к какой песне очередь уже прокрутили
        # Видна ли правая панель: на большом экране песни — своё (по умолчанию видна),
        # на остальных страницах — своё. Скрыли в одном месте — в другом не меняется.
        self._panel_visible = {"now": True, "other": True}
        self._now_origin = PAGE_SEARCH   # откуда открыли большой экран — туда и вернёмся
        # Автоплей: от какого трека уже подбирали похожие (чтобы не спрашивать
        # дважды) и надо ли сразу играть, когда они придут (очередь уже кончилась).
        self._autoplay_seed: str | None = None
        self._autoplay_waiting: str | None = None   # от какого трека ответ ещё не пришёл
        self._autoplay_play_when_ready = False
        # Играет радио: очередь продолжается похожими, даже если автоплей выключен.
        # Сбрасывается, когда очередь заменили чем-то другим (плейлист, очистка).
        self._radio = False
        self._radio_request = 0
        # Иконки рисуются кодом (icons.py) — создаём один раз.
        self._icon_play = icon("play", 36)
        self._icon_pause = icon("pause", 36)

        # Скачанное для офлайна: файлы — в локальной (не перемещаемой) папке
        # данных: на Windows Roaming — для маленьких настроек, не для музыки.
        offline_dir = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation)) / "offline"
        self.downloads = DownloadManager(sources, library, offline_dir)
        self._offline_keys = library.downloaded_keys()  # один набор на все списки (значок «скачано»)
        self._track_lists: list[TrackList] = []

        # Подключённые аккаунты площадок: данные входа — в зашифрованном
        # хранилище (vault.py), рядом с остальными локальными данными.
        self.vault = Vault(Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation)) / "accounts")
        self._syncing: set[str] = set()          # источники, у которых идёт синхронизация
        self._sync_detail: dict[str, str] = {}   # вторая строка статуса на карточке
        for source in self._account_sources():
            # Токены, обновлённые источником сам (SoundCloud — раз в сутки), сразу
            # в хранилище: старые после обновления уже не действуют.
            source.secret_changed = lambda secret, name=source.name: self._save_secret(name, secret)
            secret = self.vault.load(source.name)
            if secret:
                try:
                    source.restore_login(secret)
                except Exception as err:  # испорченная запись — просто «не подключено»
                    print(f"Не удалось восстановить вход {source.name}: {err}")

        # Обращения к автору плеера и новая версия (player/support.py). Файл, а не база:
        # с сервером говорим в фоне, а база работает только в главном потоке.
        store_path = Path(QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation)) / "support.json"
        store = JsonStore(store_path)
        self.support = Support(store.get, store.set, "MusicPlayer-windows.zip" if sys.platform == "win32" else "MusicPlayer-linux.AppImage")
        self.version = app_version()
        # Главная: прошлая страница каждой площадки — тоже файлом, см. player/home.py.
        home_store = JsonStore(store_path.with_name("home.json"))
        self.home_cache = HomeCache(home_store.get, home_store.set)
        self._home_source = ""
        self._home_chip = ""                     # нажатая кнопка настроения
        self._home_chips: dict[str, list[tuple[str, str]]] = {}  # кнопки площадки — от всей её главной
        self._home_request = 0
        self._update: dict | None = None         # найденная новая версия
        self._support_window: QDialog | None = None  # открытое окно с новостью: второе не показываем
        self._my_reports: QDialog | None = None      # открыто «Мои обращения»
        self._support_timer = QTimer(self, interval=60 * 60 * 1000)
        self._support_timer.timeout.connect(self._check_support)

        self.setWindowTitle("Music Player")
        self.resize(1280, 780)
        self.setMinimumSize(900, 560)

        self._build_ui()
        self._connect_engine()
        self._add_shortcuts()
        self._quitting = False            # True — закрыть по-настоящему, а не спрятать в трей
        self._setup_tray()
        self._setup_media_keys()
        self._restore_state()

    # =========================================================================
    # Построение интерфейса
    # =========================================================================

    def _build_ui(self) -> None:
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_home_page())      # PAGE_HOME
        self.pages.addWidget(self._build_search_page())    # PAGE_SEARCH
        self.pages.addWidget(self._build_library_page())   # PAGE_LIBRARY
        self.pages.addWidget(self._build_downloads_page()) # PAGE_DOWNLOADS
        self.pages.addWidget(self._build_connections_page())  # PAGE_CONNECTIONS
        self.pages.addWidget(self._build_playlist_page())  # PAGE_PLAYLIST
        self.pages.addWidget(self._build_artist_page())    # PAGE_ARTIST
        self.now_page = NowPage()
        self.now_page.video_toggled.connect(lambda _: self._sync_page_video())
        self.pages.addWidget(self.now_page)                # PAGE_NOW
        self.pages.addWidget(self._build_liked_page())     # PAGE_LIKED

        self.queue_panel = self._build_queue_panel()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_sidebar())
        splitter.addWidget(self.pages)
        splitter.addWidget(self.queue_panel)
        splitter.setSizes([230, 650, 400])
        splitter.setStretchFactor(1, 1)       # при растяжении окна растёт страница
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(splitter, stretch=1)
        layout.addWidget(self._build_player_bar())
        self.pages.currentChanged.connect(self._on_page_changed)
        central = QWidget()
        central.setLayout(layout)
        self.setCentralWidget(central)
        self.statusBar()  # строка состояния внизу: «Ищу…», ошибки и т.п.
        # Прогресс загрузок — отдельной надписью справа: временные сообщения
        # («Загрузка…», «Автоплей…») его не затирают.
        self.download_label = QLabel()
        self.statusBar().addPermanentWidget(self.download_label)
        self.cancel_downloads_btn = QToolButton(text="Отменить", objectName="CancelDownloads")
        self.cancel_downloads_btn.setToolTip("Остановить скачивание. Уже скачанное останется")
        self.cancel_downloads_btn.clicked.connect(self.cancel_downloads)
        self.cancel_downloads_btn.hide()
        self.statusBar().addPermanentWidget(self.cancel_downloads_btn)
        self.downloads.status.connect(self._on_download_status)
        self.downloads.changed.connect(self._on_downloads_changed)

    # --- Боковое меню -----------------------------------------------------------

    def _build_sidebar(self) -> QWidget:
        # Два списка: разделы (Поиск, Библиотека) и плейлисты. Выделена
        # всегда одна строка из двух списков — это поддерживает _sync_nav.
        self.nav_list = NavList(objectName="NavList")
        for name, text in (("home", "Главная"), ("search", "Поиск"), ("library", "Библиотека"), ("downloaded", "Скачанное"),
                           ("link", "Подключения")):
            self.nav_list.addItem(QListWidgetItem(icon(name, 20), text))
        # Высота — ровно под все разделы. Высоту строки (с отступами из стиля)
        # спрашиваем у самого списка: числом «на глаз» строки не влезали.
        self.nav_list.setFixedHeight(self.nav_list.count() * self.nav_list.sizeHintForRow(0) + 6)
        self.nav_list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav_list.currentRowChanged.connect(lambda row: row >= 0 and self._open_page(row))
        # Из «Понравившихся» обратно в «Библиотеку»: строка та же, currentRowChanged не придёт.
        self.nav_list.itemClicked.connect(lambda item: self._open_page(self.nav_list.row(item)))

        caption = QLabel("ПЛЕЙЛИСТЫ", objectName="SidebarCaption")
        self.playlists_list = NavList(objectName="PlaylistNav")
        self.playlists_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.playlists_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.playlists_list.currentRowChanged.connect(self._on_playlist_selected)
        self.playlists_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.playlists_list.customContextMenuRequested.connect(self._show_playlist_menu)
        self.playlists_list.setIconSize(QSize(14, 14))  # булавка у закреплённых
        self._playlist_delegate = PlaylistDelegate(self.playlists_list)
        self.playlists_list.setItemDelegate(self._playlist_delegate)
        SmoothScroll(self.playlists_list)

        new_btn = QPushButton("+   Новый плейлист", objectName="SidebarButton")
        new_btn.clicked.connect(lambda: self.create_playlist())
        import_btn = QPushButton("⇩   Импорт по ссылке", objectName="SidebarButton")
        import_btn.setToolTip("Загрузить плейлист YouTube Music, SoundCloud или Spotify по ссылке")
        import_btn.clicked.connect(self.import_playlist)
        for btn in (new_btn, import_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        sidebar = QFrame(objectName="Sidebar")
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setSpacing(2)
        layout.addWidget(self.nav_list)
        layout.addWidget(caption)
        layout.addWidget(self.playlists_list, stretch=1)
        for btn in (new_btn, import_btn):
            row = QHBoxLayout()
            row.setContentsMargins(6, 0, 6, 0)
            row.addWidget(btn)
            layout.addLayout(row)
        return sidebar

    def _open_page(self, page: int) -> None:
        self.pages.setCurrentIndex(page)
        self._sync_nav()

    def _sync_nav(self) -> None:
        """Подсветить в меню то, что сейчас открыто. Сигналы глушим: это
        отражение состояния, а не действие пользователя."""
        page = self.pages.currentIndex()
        for lst in (self.nav_list, self.playlists_list):
            lst.blockSignals(True)
            lst.clearSelection()
            lst.setCurrentRow(-1)
        if page == PAGE_PLAYLIST and self._playlist_id is not None:
            for row in range(self.playlists_list.count()):
                if self.playlists_list.item(row).data(Qt.ItemDataRole.UserRole) == self._playlist_id:
                    self.playlists_list.setCurrentRow(row)
        else:
            self.nav_list.setCurrentRow(PAGE_LIBRARY if page == PAGE_LIKED else page)
        for lst in (self.nav_list, self.playlists_list):
            lst.blockSignals(False)

    # --- Страницы -----------------------------------------------------------------

    def _new_track_list(self, actions: list[tuple[str, str | None, Callable]]) -> TrackList:
        """Список треков + его собственные действия (в начале меню по правому клику).

        Остальную часть меню (лайк, «в плейлист») окно добавляет одинаково
        для всех списков — см. _show_track_menu.
        """
        lst = TrackList(self.images)
        lst.offline_keys = self._offline_keys
        lst.link_filter = self._supports_artists
        lst.links_source = artist_links
        lst.artist_clicked.connect(self.open_artist_of)
        lst.track_hinted.connect(self._prepare)
        self._track_lists.append(lst)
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

    def _build_home_page(self) -> QWidget:
        sources = [s for s in self.sources.values() if type(s).get_home is not Source.get_home]
        self.home_view = HomeView(sources, self.images)
        self.home_view.source_picked.connect(self.set_home_source)
        self.home_view.chip_picked.connect(self._pick_home_chip)
        self.home_view.refresh_requested.connect(lambda: self.load_home(force=True))
        self.home_view.login_requested.connect(lambda: self.connect_account(self._home_source))
        self.home_view.opened.connect(self._open_home_item)
        self.home_view.menu_requested.connect(self._home_menu)
        return self.home_view

    # --- Главная ---

    def set_home_source(self, name: str) -> None:
        if name not in self.home_view.source_buttons:
            return
        self._home_source, self._home_chip = name, ""
        self.home_view.set_source(name)
        self.library.set_setting("home_source", name)
        self.load_home()

    def _pick_home_chip(self, chip: str) -> None:
        self._home_chip = chip
        self.load_home()

    def load_home(self, force: bool = False) -> None:
        """Сразу показать прошлую главную, а если она старая — подгрузить свежую."""
        name, chip = self._home_source, self._home_chip
        if not name or not self._home_visible():
            return  # загрузим, когда вкладку откроют (_on_page_changed, showEvent)
        self._home_request += 1  # ответ на прежний запрос уже не нужен
        request = self._home_request
        saved = None if chip else self.home_cache.load(name)
        source = self.sources[name]
        if not chip:
            source.prepare_home(self.library)
        local = None if saved or chip else source.local_home()
        if saved or local:
            self._show_home(saved[0] if saved else local)
        else:
            self.home_view.set_chips(self._home_chips.get(name, []), chip)
            self.home_view.set_note("")
            self.home_view.show_page(None, "Загружаю…")
        if saved and saved[1] < FRESH and not force:
            self.home_view.set_status("")
            return
        self.home_view.set_status("Обновляю…" if saved or local else "", busy=True)
        login = self._login_changes.get(name, 0)

        def fetch() -> HomePage:
            page = source.get_home(chip)
            if not chip and login == self._login_changes.get(name, 0):
                self.home_cache.save(page)
            return page

        def done(page: HomePage) -> None:
            if self._closing:
                return
            self._update_connection_card(name)  # заодно узнали, жив ли вход
            if request != self._home_request:
                return
            self.home_view.set_status("")
            self._show_home(page)

        def failed(error: str) -> None:
            if request != self._home_request or self._closing:
                return
            print(f"Главная {name}: {error}")
            self.home_view.set_status("Не удалось обновить" if saved or local else "")
            if not saved and not local:
                self.home_view.show_page(None, "Не получилось загрузить — нет сети? Нажми «Обновить».")
        run_in_background(fetch, done, failed)

    def _home_visible(self) -> bool:
        return self.isVisible() and self.pages.currentIndex() == PAGE_HOME

    def _show_home(self, page: HomePage) -> None:
        source = self.sources[page.source]
        if not self._home_chip:
            self._home_chips[page.source] = page.chips
        self.home_view.set_chips(self._home_chips.get(page.source, []), self._home_chip)
        if page.personal:
            self.home_view.set_note("")
        elif source.account:
            self.home_view.set_note(f"{source.title} больше не принимает сохранённый вход, поэтому главная общая. "
                                    "Войди заново — появятся твои подборки.", "Войти заново")
        else:
            self.home_view.set_note(f"Это общая главная. Войди в {source.title} — появятся твои подборки.")
        self.home_view.show_page(page, "" if page.rows else "Здесь пока пусто.")

    def _open_home_item(self, item: BrowseItem) -> None:
        if item.track is None:
            self.open_browse_item(item, source_name=self._home_source)
            return
        # Как на сайте: песня играет сразу, дальше — похожие на неё.
        self.play_list([item.track], 0, item.track.title)
        if self._supports_radio(item.track):
            self.start_radio(item.track)

    def _home_menu(self, item: BrowseItem) -> None:
        if item.track is None:
            self._card_menu(item, self._home_source)
            return
        actions = []
        for text, slot in (("Играть следующим", self.queue_insert_next), ("Добавить в конец очереди", self.queue_add)):
            action = QAction(text, self)
            action.triggered.connect(lambda _=False, s=slot: s([item.track]))
            actions.append(action)
        self._track_menu([item.track], actions).exec(QCursor.pos())

    def _build_search_page(self) -> QWidget:
        self.search_edit = QLineEdit(objectName="SearchEdit")
        self.search_edit.setPlaceholderText("Поиск песен, исполнителей, видео…  (Enter)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.returnPressed.connect(self.search)

        # Где искать: кнопки-«таблетки» справа от поля — по одной на площадку с поиском.
        top = QWidget()
        row = QHBoxLayout(top)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.search_edit, stretch=1)
        self.search_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(top)
        group.setExclusive(True)
        for source in self._search_sources():
            btn = QPushButton(source.title, objectName="PillButton", checkable=True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Искать в {source.title}")
            btn.clicked.connect(lambda _=False, n=source.name: self.set_search_source(n))
            group.addButton(btn)
            row.addWidget(btn)
            self.search_buttons[source.name] = btn
        self._search_source = next(iter(self.search_buttons), "")

        self.results_list = self._new_track_list(
            [("Играть сейчас", None, lambda: self.play_now(self.results_list.selected_tracks()))]
            + self._queue_actions(lambda: self.results_list)
        )
        # itemActivated = двойной клик ИЛИ Enter на строке.
        # Трек из поиска встаёт в очередь сразу за текущим — очередь не теряется.
        self.results_list.itemActivated.connect(
            lambda item: self.play_now([self.results_list.tracks()[self.results_list.row(item)]])
        )
        # Над треками — исполнители и альбомы по запросу (если площадка их нашла).
        self.search_cards = ItemGrid(self.images, cover=SMALL_COVER, single_row=True)
        # А с фильтром «Плейлисты», «Альбомы», «Исполнители» — только карточки, на всю страницу.
        self.search_grid = ItemGrid(self.images)
        for grid in (self.search_cards, self.search_grid):
            grid.opened.connect(lambda item: self.open_browse_item(item, source_name=self._search_cards_source))
            grid.menu_requested.connect(lambda item: self._card_menu(item, self._search_cards_source))
        self.search_cards.hide()
        self._search_cards_source = ""
        self._search_request = 0
        self._search_query = ""       # что искали последним; под строкой могли уже начать писать другое
        self._search_kind = ""        # фильтр: "" — всё вместе
        self._search_found: dict[tuple[str, str], list] = {}   # (площадка, фильтр) -> найденное по этому запросу
        self.search_chips = ChipBar()
        self.search_chips.hide()      # появятся вместе с первым поиском
        self.search_message = QLabel(objectName="ConnectionAbout", alignment=Qt.AlignmentFlag.AlignCenter)
        self.search_message.hide()
        mixed = QWidget()
        column = QVBoxLayout(mixed)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        column.addWidget(self.search_cards)
        column.addWidget(self.results_list, stretch=1)
        self.search_body = QStackedWidget()
        self.search_body.addWidget(mixed)
        self.search_body.addWidget(self.search_grid)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        column.addWidget(self.search_chips)
        column.addWidget(self.search_message)
        column.addWidget(self.search_body, stretch=1)
        return self._page(top, body)

    def _build_library_page(self) -> QWidget:
        view = self.library_view = LibraryView(self.images, {LIKED_CARD: liked_cover(300)}, blank_cover(300))
        view.opened.connect(self._open_library_card)
        view.menu_requested.connect(self._library_menu)
        return view

    def _build_liked_page(self) -> QWidget:
        self.liked_header = CollectionHeader()
        self.liked_header.set_cover(liked_cover(COVER * 2))
        self.liked_header.play_btn.clicked.connect(lambda: self.play_list(self.liked_list.tracks(), 0, "Понравившиеся"))
        self.liked_header.shuffle_btn.clicked.connect(lambda: self.play_shuffled(self.liked_list.tracks(), "Понравившиеся"))
        self._download_all_button(self.liked_header, lambda: self.liked_list.tracks())

        self.liked_list = self._new_track_list(
            [("Играть", None, lambda: self.play_list(self.liked_list.tracks(), self.liked_list.currentRow(), "Понравившиеся"))]
            + self._queue_actions(lambda: self.liked_list)
        )
        # Трек из лайков или плейлиста: очередь = весь этот список, начиная с него
        # (как в YouTube Music и Spotify).
        self.liked_list.itemActivated.connect(
            lambda item: self.play_list(self.liked_list.tracks(), self.liked_list.row(item), "Понравившиеся")
        )
        return self._page(self.liked_header, self.liked_list, margins=False)

    def _build_downloads_page(self) -> QWidget:
        header = self.downloads_header = CollectionHeader()
        header.set_cover(offline_cover(COVER * 2))
        header.play_btn.clicked.connect(lambda: self.play_list(self.downloads_list.tracks(), 0, "Скачанное"))
        header.shuffle_btn.clicked.connect(lambda: self.play_shuffled(self.downloads_list.tracks(), "Скачанное"))
        header.add_button("Открыть папку", "Показать скачанные файлы в проводнике").clicked.connect(
            self.open_downloads_folder)
        self.remove_all_downloads_btn = header.add_button("Удалить всё", "Удалить все скачанные файлы")
        self.remove_all_downloads_btn.clicked.connect(self.remove_all_downloads)

        self.downloads_list = self._new_track_list(
            [("Играть", None, lambda: self.play_list(self.downloads_list.tracks(), self.downloads_list.currentRow(), "Скачанное"))]
            + self._queue_actions(lambda: self.downloads_list)
            + [("Удалить скачанное", "Delete", lambda: self.remove_downloads(self.downloads_list.selected_tracks()))]
        )
        self.downloads_list.itemActivated.connect(
            lambda item: self.play_list(self.downloads_list.tracks(), self.downloads_list.row(item), "Скачанное")
        )
        return self._page(header, self.downloads_list, margins=False)

    def _build_connections_page(self) -> QWidget:
        platforms = [Platform(s.name, s.title, PLATFORM_ABOUT.get(s.name, "Твои плейлисты из аккаунта."),
                              several_accounts=s.supports_account_choice)
                     for s in self._account_sources()]
        self.app_card = AppCard(self.version)
        self.app_card.report_btn.clicked.connect(self.report_problem)
        self.app_card.mine_btn.clicked.connect(self.show_my_reports)
        self.app_card.update_btn.clicked.connect(self._update_clicked)
        page = self.connections_page = ConnectionsPage(platforms, self.app_card)
        page.connect_requested.connect(self.connect_account)
        page.sync_requested.connect(self.sync_account)
        page.disconnect_requested.connect(self.disconnect_account)
        page.phone_requested.connect(self.show_phone_qr)
        page.switch_requested.connect(self.switch_account)
        return page

    # --- Обращения к автору плеера и новая версия ---

    def start_support_checks(self) -> None:
        """Вызывает main.py после показа окна: при запуске и потом раз в час."""
        self._support_timer.start()
        self._check_support()

    def _check_support(self) -> None:
        """Тихо: нет сети — ничего не происходит, спросим через час."""
        def found(update: dict | None) -> None:
            self._update = update
            self.app_card.set_update(update)
            self._show_support_news()
        self._apply_reports(self.support.reports())
        run_in_background(self.support.check, self._apply_reports, lambda error: None)
        run_in_background(lambda: self.support.update(self.version), found, lambda error: None)

    def _apply_reports(self, reports: list[dict]) -> None:
        self.app_card.mine_btn.setVisible(bool(reports))
        self._show_support_news()

    def _show_support_news(self) -> None:
        """Окно с ответом или новой версией — по одному и только поверх открытого плеера.
        Спрятан в трей — покажем, когда его откроют (showEvent)."""
        if self._closing or not self.isVisible() or self.isMinimized() or self._support_window is not None:
            return
        reports = self.support.reports()
        if any(r["news"] for r in reports):
            dialog = ReportsDialog(reports, news=True, parent=self)
            dialog.finished.connect(lambda _: self.support.seen())
        elif self._update and self._update["remind"]:
            update = self._update
            dialog = UpdateDialog(update, self)
            dialog.accepted.connect(lambda: open_download(update))
            dialog.finished.connect(lambda _: self._update_later(update))
        else:
            return
        self._support_window = dialog

        def closed(_result: int) -> None:
            self._support_window = None
            dialog.deleteLater()
            QTimer.singleShot(0, self._show_support_news)  # вдруг есть и второе
        dialog.finished.connect(closed)
        dialog.open()  # не exec: музыка и окно продолжают жить

    def _update_later(self, update: dict) -> None:
        update["remind"] = False
        self.support.update_later(update["version"])

    def _update_clicked(self) -> None:
        if self._update:
            self._update_later(self._update)
            open_download(self._update)
            return

        def done(update: dict | None) -> None:
            self._update = update
            self.app_card.set_update(update, "Стоит самая свежая версия")
        self.app_card.set_update(None, busy=True)
        run_in_background(lambda: self.support.update(self.version, force=True), done,
                          lambda error: self.app_card.set_update(None, error_text(error)))

    def report_problem(self) -> None:
        dialog = self._support_window = ReportDialog(self.support, self.version, self)
        sent = dialog.exec()
        self._support_window = None
        if sent:
            self.statusBar().showMessage("Отправлено, спасибо!", 6000)
            self._apply_reports(self.support.reports())

    def show_my_reports(self) -> None:
        dialog = ReportsDialog(self.support.reports(), news=False, parent=self)

        def fresh(reports: list[dict]) -> None:
            if self._my_reports is dialog:
                dialog.show_reports(reports)
        self._my_reports = self._support_window = dialog  # новости видны и здесь — второе окно ни к чему
        run_in_background(lambda: self.support.check(force=True), fresh, lambda error: None)
        dialog.exec()
        self._my_reports = self._support_window = None
        self.support.seen()

    def _build_playlist_page(self) -> QWidget:
        header = self.playlist_header = CollectionHeader()
        header.play_btn.clicked.connect(lambda: self.play_list(self.playlist_tracks.tracks(), 0, self._playlist_name()))
        header.shuffle_btn.clicked.connect(lambda: self.play_shuffled(self.playlist_tracks.tracks(), self._playlist_name()))
        self._download_all_button(header, lambda: self.playlist_tracks.tracks())
        # Редкие действия — значками и в меню «⋯»: иначе на узком окне
        # подписи кнопок обрезаются («Перемеш», «Обнови»).
        self.refresh_playlist_btn = header.add_button("⟳", "Обновить: загрузить свежую версию с площадки")
        self.refresh_playlist_btn.clicked.connect(self.refresh_playlist)
        more_btn = self.playlist_more_btn = header.add_button("⋯", "Ещё")
        more_menu = QMenu(more_btn)
        self.rename_playlist_action = more_menu.addAction("Переименовать", self.rename_playlist)
        self.delete_playlist_action = more_menu.addAction("Удалить плейлист", self.delete_playlist)
        more_btn.setMenu(more_menu)
        self.playlist_title = header.title  # имя для тестов и старого кода

        self.playlist_tracks = self._new_track_list(
            [("Играть", None,
              lambda: self.play_list(self.playlist_tracks.tracks(), self.playlist_tracks.currentRow(), self._playlist_name()))]
            + self._queue_actions(lambda: self.playlist_tracks)
            + [("Удалить из плейлиста", "Delete", self.remove_from_playlist)]
        )
        self.playlist_tracks.itemActivated.connect(
            lambda item: self.play_list(self.playlist_tracks.tracks(), self.playlist_tracks.row(item), self._playlist_name())
        )
        return self._page(header, self.playlist_tracks, margins=False)

    def _build_artist_page(self) -> QWidget:
        """Исполнитель (или альбом, открытый с его страницы): шапка, разделы
        «Популярное / Альбомы / …» кнопками и под ними треки или карточки."""
        back = QPushButton("←  Назад", objectName="PillButton")
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        back.clicked.connect(self.browse_back)
        header = self.artist_header = CollectionHeader()
        header.play_btn.clicked.connect(lambda: self._play_browse(shuffle=False))
        header.shuffle_btn.clicked.connect(lambda: self._play_browse(shuffle=True))
        self.save_album_btn = header.add_button(ADD_TO_LIBRARY, "Плейлист появится в «Библиотеке» и в меню слева")
        self.save_album_btn.clicked.connect(self._save_browse_album)
        self.artist_radio_btn = header.add_button("Радио", "Его песни вперемешку с похожими — без конца")
        self.artist_radio_btn.setIcon(icon("radio", 16))
        self.artist_radio_btn.clicked.connect(self._start_artist_radio)

        self.artist_sections = QHBoxLayout()
        self.artist_sections.setSpacing(8)
        self.artist_section_group = QButtonGroup(self)
        self.artist_section_group.setExclusive(True)
        sections = QWidget()
        sections_row = QHBoxLayout(sections)
        sections_row.setContentsMargins(16, 0, 0, 0)
        sections_row.addLayout(self.artist_sections)
        sections_row.addStretch()
        self.artist_sections_widget = sections

        self.artist_tracks = self._new_track_list(
            [("Играть", None, lambda: self.play_list(self.artist_tracks.tracks(), self.artist_tracks.currentRow(), self._browse_name()))]
            + self._queue_actions(lambda: self.artist_tracks)
        )
        self.artist_tracks.itemActivated.connect(
            lambda item: self.play_list(self.artist_tracks.tracks(), self.artist_tracks.row(item), self._browse_name())
        )
        self.artist_items = ItemGrid(self.images)
        self.artist_items.opened.connect(self.open_browse_item)
        self.artist_items.menu_requested.connect(lambda item: self._card_menu(item, self._browse_stack[-1].source))
        self.artist_body = QStackedWidget()
        self.artist_body.addWidget(self.artist_tracks)
        self.artist_body.addWidget(self.artist_items)

        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(8, 10, 0, 0)
        top_layout.setSpacing(0)
        top_layout.addWidget(back)
        top_layout.addWidget(header)
        top_layout.addWidget(sections)
        return self._page(top, self.artist_body, margins=False)

    @staticmethod
    def _page(top: QWidget, body: QWidget, margins: bool = True) -> QWidget:
        """Страница: сверху поле поиска или шапка плейлиста, под ней список.
        margins=False — у шапки свои отступы."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(16, 16, 8, 0) if margins else layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(12)
        layout.addWidget(top)
        layout.addWidget(body, stretch=1)
        return page

    def _build_queue_panel(self) -> QWidget:
        """Правая панель с двумя вкладками, как «Далее / Текст» на сайте."""
        # Вкладки — обычные кнопки-переключатели: QTabWidget тяжело
        # перекрасить под сайт, а тут хватает двух кнопок и стопки виджетов.
        self.queue_label = QPushButton("Далее", objectName="PanelTab", checkable=True)
        self.lyrics_tab = QPushButton("Текст", objectName="PanelTab", checkable=True)
        for i, tab in enumerate((self.queue_label, self.lyrics_tab)):
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            tab.clicked.connect(lambda _=False, i=i: self._show_panel_tab(i))
        self.clear_queue_btn = QToolButton(text="Очистить")
        self.clear_queue_btn.setToolTip("Убрать всё из очереди (текущий трек доиграет)")
        self.clear_queue_btn.clicked.connect(self.queue_clear)
        # Как переключатель «Автовоспроизведение» внизу очереди на сайте.
        # Внизу, а не в шапке: в узкой панели шапка и так занята вкладками.
        self.autoplay_btn = SwitchRow("Автоплей: похожие после очереди")
        self.autoplay_btn.setToolTip("Когда очередь закончится, YouTube Music подберёт похожие треки\n"
                                     "и добавит их в конец (с повтором очереди не срабатывает)")
        self.autoplay_btn.toggled.connect(self.set_autoplay)

        self.queue_list = self._new_track_list([
            ("Играть", None, lambda: self.play_from_queue(self.queue_list.currentRow())),
            ("Удалить из очереди", "Delete", self.queue_remove_selected),
            ("Переместить выше", "Alt+Up", lambda: self.queue_shift_selected(-1)),
            ("Переместить ниже", "Alt+Down", lambda: self.queue_shift_selected(+1)),
        ])
        # Порядок меняется перетаскиванием строк мышкой.
        self.queue_list.enable_reorder()
        self.queue_list.rows_moved.connect(self.queue_move)
        self.queue_list.itemActivated.connect(lambda item: self.play_from_queue(self.queue_list.row(item)))
        self.lyrics_view = LyricsView()
        self.lyrics_view.seek_requested.connect(self._seek_from_lyrics)
        self.lyrics_shift_bar = self._build_lyrics_shift_bar()
        self.lyrics_view.content_changed.connect(self._update_lyrics_shift_bar)

        # Над списком, как на сайте: откуда он и «Сохранить» — сделать из него плейлист.
        self.queue_source_label = ElidedLabel("", objectName="QueueSource")
        self.save_queue_btn = QPushButton("Сохранить", objectName="PrimaryButton")
        self.save_queue_btn.setToolTip("Сохранить эти песни в новый плейлист")
        self.save_queue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_queue_btn.clicked.connect(lambda: self.create_playlist([e.track for e in self.queue.entries]))
        self.queue_source_caption = QLabel("Источник:", objectName="QueueSourceCaption")
        names = QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(self.queue_source_caption)
        names.addWidget(self.queue_source_label)
        self.queue_source_bar = QWidget()
        source_row = QHBoxLayout(self.queue_source_bar)
        source_row.setContentsMargins(8, 6, 12, 4)
        source_row.addLayout(names, stretch=1)
        source_row.addWidget(self.save_queue_btn)

        self.panel_stack = QStackedWidget()
        self.panel_stack.addWidget(self.queue_list)   # 0
        self.panel_stack.addWidget(self.lyrics_view)  # 1

        panel = QFrame(objectName="QueuePanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 10, 4, 0)
        header = QHBoxLayout()
        header.setContentsMargins(8, 0, 8, 0)
        header.setSpacing(0)
        header.addWidget(self.queue_label)
        header.addWidget(self.lyrics_tab)
        header.addStretch()
        header.addWidget(self.clear_queue_btn)
        layout.addLayout(header)
        layout.addWidget(self.queue_source_bar)
        layout.addWidget(self.panel_stack, stretch=1)
        layout.addWidget(self.autoplay_btn)
        layout.addWidget(self.lyrics_shift_bar)
        self._show_panel_tab(0)
        return panel

    def _build_lyrics_shift_bar(self) -> QWidget:
        """Под текстом: «Раньше −0,5 / сдвиг / Позже +0,5». Текст из базы иногда
        спешит или отстаёт от записи — тут его можно подогнать."""
        earlier = QToolButton(text="−0,5 с", objectName="ShiftButton")
        earlier.setToolTip("Текст отстаёт — показывать строки раньше (Alt+←)")
        earlier.clicked.connect(lambda: self.shift_lyrics(-LYRICS_SHIFT_STEP))
        later = QToolButton(text="+0,5 с", objectName="ShiftButton")
        later.setToolTip("Текст спешит — показывать строки позже (Alt+→)")
        later.clicked.connect(lambda: self.shift_lyrics(+LYRICS_SHIFT_STEP))
        self.lyrics_shift_label = QToolButton(objectName="ShiftLabel")
        self.lyrics_shift_label.setToolTip("Сбросить сдвиг")
        self.lyrics_shift_label.clicked.connect(lambda: self.shift_lyrics(None))
        for btn in (earlier, later, self.lyrics_shift_label):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 4, 8, 8)
        row.addWidget(earlier)
        row.addStretch()
        row.addWidget(self.lyrics_shift_label)
        row.addStretch()
        row.addWidget(later)
        bar.hide()
        return bar

    def shift_lyrics(self, step: float | None) -> None:
        """Сдвинуть текст текущей песни на step секунд (None — сбросить) и запомнить."""
        track = self._lyrics_track
        if track is None or not self.lyrics_view.synced:
            return
        shift = 0.0 if step is None else round(self.library.lyrics_shift(track) + step, 1)
        shift = max(-LYRICS_SHIFT_MAX, min(LYRICS_SHIFT_MAX, shift))
        self.library.set_lyrics_shift(track, shift)
        self._apply_lyrics_shift(shift)
        if track == self.track:
            self.desktop_lyrics.set_shift(shift)

    def _apply_lyrics_shift(self, shift: float) -> None:
        self.lyrics_view.set_shift(shift)
        if abs(shift) < 0.05:
            text = "Текст: синхронно"
        else:
            text = f"Текст: на {abs(shift):.1f} с {'позже' if shift > 0 else 'раньше'}".replace(".", ",")
        self.lyrics_shift_label.setText(text)

    def _update_lyrics_shift_bar(self) -> None:
        """Кнопки сдвига — только на вкладке «Текст» и только у синхронного текста."""
        self.lyrics_shift_bar.setVisible(self.panel_stack.currentIndex() == 1 and self.lyrics_view.synced)

    def _show_panel_tab(self, index: int) -> None:
        self.panel_stack.setCurrentIndex(index)
        self.queue_label.setChecked(index == 0)
        self.lyrics_tab.setChecked(index == 1)
        self.clear_queue_btn.setVisible(index == 0)
        self.autoplay_btn.setVisible(index == 0)
        self.queue_source_bar.setVisible(index == 0 and len(self.queue) > 0)
        if index == 1:
            self._ensure_lyrics()
        self._update_lyrics_shift_bar()

    def _lyrics_visible(self) -> bool:
        return not self.queue_panel.isHidden() and self.panel_stack.currentIndex() == 1

    def toggle_lyrics(self) -> None:
        """Кнопка «Текст» внизу / Ctrl+T: открыть текст, повторно — вернуться к очереди."""
        if self._lyrics_visible():
            self._show_panel_tab(0)
        else:
            self._set_panel_visible(True)
            self._show_panel_tab(1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        narrow = self.width() < NARROW
        if narrow == self._narrow or not hasattr(self, "queue_panel"):
            return
        # В узком окне страница важнее панели справа, а название песни — громкости (её меняют Ctrl+↑/↓).
        # Выбор человека не трогаем: станет широким — всё вернётся.
        self._narrow = narrow
        self.queue_panel.setHidden(narrow or not self._panel_visible[self._panel_place()])
        for widget in (self.volume_icon, self.volume_slider, self.open_btn):
            widget.setHidden(narrow)
        if not self.queue_panel.isHidden():   # пока её не было, песня могла смениться
            self._ensure_lyrics()
            self._scroll_queue_to_current()

    def _panel_place(self) -> str:
        return "now" if self.pages.currentIndex() == PAGE_NOW else "other"

    def _set_panel_visible(self, on: bool) -> None:
        """Показать или скрыть правую панель и запомнить это для текущего места."""
        if not self._narrow:   # в узком окне её открывают на минуту — выбор для широкого не меняем
            self._panel_visible[self._panel_place()] = on
        self.queue_panel.setHidden(not on)
        if on:
            self._ensure_lyrics()
            self._scroll_queue_to_current()

    def _scroll_queue_to_current(self) -> None:
        """Играющая песня — посередине списка. После раскладки: пока панель
        только появляется, её высота ещё не известна."""
        def scroll() -> None:
            item = self.queue_list.item(self.queue.current_row) if self.queue.current_row is not None else None
            if item is not None and not self._closing:
                self.queue_list.scrollToItem(item, QListWidget.ScrollHint.PositionAtCenter)
        QTimer.singleShot(0, scroll)

    # --- Панель плеера ------------------------------------------------------------

    def _build_player_bar(self) -> QWidget:
        # Прогресс — тонкая полоса во всю ширину над панелью, как на сайте.
        # Работает в миллисекундах: QSlider умеет только int, секунды — слишком грубо.
        self.position_slider = JumpSlider(Qt.Orientation.Horizontal)  # клик = прыжок в точку
        self.position_slider.setObjectName("Progress")
        self.position_slider.setEnabled(False)
        self.position_slider.setFixedHeight(14)
        self.position_slider.setCursor(Qt.CursorShape.PointingHandCursor)

        # Слева: кнопки и время.
        self.prev_btn = self._tool_button(icon("prev"), "Предыдущий (Ctrl+←)")
        self.play_btn = self._tool_button(self._icon_play, "Play / Pause (пробел)", size=36)
        self.next_btn = self._tool_button(icon("next"), "Следующий (Ctrl+→)")
        self.time_label = QLabel("00:00", objectName="TimeLabel")
        self.duration_label = QLabel("00:00", objectName="TimeLabel")
        left = self._row(self.prev_btn, self.play_btn, self.next_btn, 12, self.time_label,
                         QLabel("/", objectName="TimeLabel"), self.duration_label)

        # Посередине: обложка, название, исполнитель, ♥.
        self.cover_label = QLabel()
        self.cover_label.setFixedSize(NOW_PLAYING_ICON, NOW_PLAYING_ICON)
        self.cover_label.setPixmap(placeholder(NOW_PLAYING_ICON))
        self.cover_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cover_label.setToolTip("Открыть песню на весь экран плеера")
        self.cover_label.mousePressEvent = lambda event: self.toggle_now_page()
        self.title_label = ElidedLabel("Ничего не играет", objectName="NowTitle")
        self.artist_label = LinkLabel("", objectName="NowArtist")
        self.artist_label.clicked.connect(self._open_current_artist)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addStretch()
        titles.addWidget(self.title_label)
        titles.addWidget(self.artist_label)
        titles.addStretch()
        self.like_btn = QToolButton(text="♡", checkable=True, objectName="LikeButton")
        self.like_btn.setToolTip("Нравится (Ctrl+L)")
        self.like_btn.clicked.connect(self.toggle_like_current)
        center = QHBoxLayout()
        center.setSpacing(12)
        center.addWidget(self.cover_label)
        center.addLayout(titles, stretch=1)
        center.addWidget(self.like_btn)

        # Справа: громкость, режимы очереди, файл, показать/скрыть очередь.
        self.volume_icon = QLabel()
        self.volume_icon.setPixmap(icon("volume", 22).pixmap(22, 22))
        self.volume_slider = JumpSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setObjectName("Volume")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(100)
        self.volume_slider.setToolTip("Громкость (Ctrl+↑ / Ctrl+↓)")
        # Текстовые переключатели: не эмодзи — на Windows они цветные,
        # и не видно, включён режим или нет. Цвета — в теме (#Toggle).
        self.shuffle_btn = QToolButton(text="⇄", checkable=True, objectName="Toggle")
        self.shuffle_btn.setToolTip("Перемешать (Ctrl+S)")
        self.shuffle_btn.toggled.connect(self.set_shuffle)
        self.repeat_btn = QToolButton(text="↻", checkable=True, objectName="Toggle")
        self.repeat_btn.clicked.connect(self.cycle_repeat)
        self.open_btn = self._tool_button(icon("folder", 22, "#aaaaaa"), "Открыть файл с диска (Ctrl+O)", size=22)
        self.queue_btn = self._tool_button(icon("queue", 22, "#aaaaaa"), "Показать/скрыть очередь (Ctrl+Q)", size=22)
        self.mini_btn = self._tool_button(icon("mini", 22, "#aaaaaa"), "Мини-плеер поверх окон (Ctrl+M)", size=22)
        self.mini_btn.clicked.connect(self.show_mini_player)
        self.queue_btn.clicked.connect(self.toggle_queue_panel)
        self.lyrics_btn = self._tool_button(icon("lyrics", 22, "#aaaaaa"), "Текст песни (Ctrl+T)", size=22)
        self.lyrics_btn.clicked.connect(self.toggle_lyrics)
        # Кнопка эквалайзера подсвечена, когда он включён (checked = включён).
        self.eq_btn = self._tool_button(icon("eq", 22, "#aaaaaa"), "Звук: эквалайзер, выравнивание громкости, плавный переход (Ctrl+E)", size=22)
        self.eq_btn.setCheckable(True)
        self.eq_btn.clicked.connect(self.show_equalizer)
        # Клип: кнопка подсвечена, пока открыто окно видео.
        self.video_btn = self._tool_button(icon("video", 22, "#aaaaaa"), "Смотреть клип в отдельном окне (Ctrl+Shift+V)", size=22)
        self.video_btn.setCheckable(True)
        self.video_btn.setEnabled(False)
        self.video_btn.toggled.connect(self.set_video_mode)
        # Большой экран песни — крайняя справа, как на сайте YouTube Music.
        self.now_btn = self._tool_button(icon("up", 22), "Открыть песню", size=22)
        self.now_btn.clicked.connect(self.toggle_now_page)
        self.now_btn.setEnabled(False)
        right = self._row(self.volume_icon, self.volume_slider, 12, self.shuffle_btn, self.repeat_btn,
                          self.eq_btn, self.video_btn, self.open_btn, self.lyrics_btn, self.queue_btn,
                          self.mini_btn, self.now_btn)

        row = QHBoxLayout()
        row.setContentsMargins(12, 2, 16, 8)
        row.setSpacing(24)
        row.addLayout(left)
        row.addLayout(center, stretch=1)
        row.addLayout(right)

        bar = QFrame(objectName="PlayerBar")
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.position_slider)
        layout.addLayout(row)

        self.open_btn.clicked.connect(self.open_file_dialog)
        self.prev_btn.clicked.connect(self.previous_track)
        self.play_btn.clicked.connect(self.toggle_pause)
        self.next_btn.clicked.connect(self.next_track)
        self.volume_slider.valueChanged.connect(self._on_volume_slider)
        # Перематываем, только когда ползунок отпустили, а не на каждый пиксель
        # перетаскивания — иначе mpv завалит запросами seek.
        self.position_slider.sliderReleased.connect(self._on_position_released)
        self.position_slider.sliderMoved.connect(lambda ms: self.time_label.setText(fmt(ms / 1000)))
        return bar

    # --- Мелкие помощники для раскладки ------------------------------------

    @staticmethod
    def _row(*items: QWidget | int) -> QHBoxLayout:
        """Ряд виджетов; число — отступ в пикселях."""
        layout = QHBoxLayout()
        layout.setSpacing(4)
        for item in items:
            if isinstance(item, int):
                layout.addSpacing(item)
            else:
                layout.addWidget(item)
        return layout

    def _tool_button(self, btn_icon, tooltip: str, size: int = 24) -> QToolButton:
        btn = QToolButton()
        btn.setIcon(btn_icon)
        btn.setIconSize(QSize(size, size))
        btn.setToolTip(tooltip)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def show_equalizer(self) -> None:
        # Окно создаём один раз и потом только показываем: так оно помнит,
        # где его оставили на экране.
        if self.eq_dialog is None:
            self.eq_dialog = EqualizerDialog(self.equalizer, self._apply_equalizer,
                                             self.sound, self._apply_sound, self)
        self.eq_dialog.show()
        self.eq_dialog.raise_()
        self.eq_dialog.activateWindow()
        self.eq_btn.setChecked(self.equalizer.enabled)  # клик сам переключил checked — возвращаем правду

    def _apply_equalizer(self, settings: EqualizerSettings) -> None:
        self.engine.set_equalizer(settings)
        self.library.set_setting("equalizer", settings.to_dict())
        self.eq_btn.setChecked(settings.enabled)

    def _apply_sound(self, options: SoundOptions) -> None:
        self.engine.set_normalize(options.normalize)
        self.library.set_setting("normalize", options.normalize)
        self.library.set_setting("crossfade", options.crossfade)

    # --- Клип ------------------------------------------------------------------

    def _has_video(self, track: Track | None) -> bool:
        return track is not None and self.sources[track.source].has_video(track)

    @property
    def _video_mode(self) -> bool:
        return bool(self._video_place)

    def _wants_video(self, track: Track) -> bool:
        """Грузить ли трек вместе с картинкой."""
        return self._video_mode and self._has_video(track)

    def _shortcut_video(self) -> None:
        if self.video_btn.isEnabled():
            self.video_btn.toggle()

    def _update_video_button(self) -> None:
        # Кнопка доступна, если у трека есть клип — или режим уже включён
        # (чтобы его можно было выключить на треке без клипа).
        self.video_btn.setEnabled(self._video_place == "window" or self._has_video(self.track))

    def set_video_mode(self, on: bool) -> None:
        """Кнопка «клип в отдельном окне»."""
        if on == (self._video_place == "window") or self._closing:
            return
        if on:
            self.now_page.video_on = False  # клип один: из большого экрана он уходит в окно
        self._set_video_place("window" if on else "")
        self._sync_page_video()

    def _set_video_place(self, place: str) -> None:
        """Включить картинку в окне или на большом экране, перенести или выключить."""
        if place == self._video_place:
            return
        self._video_place = place
        if place == "window":
            if self.video_window is None:
                self.video_window = VideoWindow(self)
                self.video_window.closed.connect(lambda: self.video_btn.setChecked(False))
                self.video_window.pause_requested.connect(self.toggle_pause)
            self.video_window.show()
            self.video_window.raise_()
        elif self.video_window is not None and self.video_window.isVisible():
            self.video_window.hide()
        if self.video_btn.isChecked() != (place == "window"):
            self.video_btn.setChecked(place == "window")
        if not place:
            self.engine.hide_video()  # звук не прерываем
        else:
            target = self._video_target()
            if self._video_loaded is not None:  # клип уже играет (или спрятан) — только показать здесь
                self.engine.show_video(target.surface_id())
            else:
                self.engine.set_video_window(target.surface_id())
                self._add_video()
        self._show_video_state()
        self._update_video_button()

    def _add_video(self) -> None:
        """Трек уже играет одним звуком — подключить к нему картинку. Пока она
        грузится, песня играет дальше."""
        track, request = self.track, self._play_request
        if not self._has_video(track) or self._loading or self._resume_position is not None \
                or self.engine.finished or self._video_adding == request:
            return
        self._video_adding = request
        source = self.sources[track.source]

        def current() -> bool:
            return request == self._play_request and not self._closing

        def resolved(stream: Stream) -> None:
            if current() and self._video_mode and stream.video:
                place = self._video_place
                run_in_background(lambda: self.engine.add_video(stream), lambda _: added(place), failed)
            else:
                stop()

        def added(place: str) -> None:
            stop()
            if not current():
                return
            self._video_loaded = track
            # Пока грузилось, видео могли выключить или перенести в другое окно.
            if not self._video_mode:
                self.engine.hide_video()
            elif self._video_place != place:
                self.engine.show_video(self._video_target().surface_id())
            self._show_video_state()

        def failed(error: str) -> None:
            stop()
            if current():
                self.statusBar().showMessage(f"Видео не загрузилось: {error}", 6000)

        def stop() -> None:
            if self._video_adding == request:
                self._video_adding = -1
                if not self._closing:
                    self._show_video_state()
        run_in_background(lambda: source.resolve(track, video=True), resolved, failed)

    def _video_target(self) -> VideoWindow | NowPage:
        return self.video_window if self._video_place == "window" else self.now_page

    # --- Большой экран песни --------------------------------------------------------

    def toggle_now_page(self) -> None:
        """Стрелка справа внизу / клик по обложке: открыть песню на всю середину
        окна, ещё раз — вернуться туда, где были."""
        if self.pages.currentIndex() != PAGE_NOW:
            if self.track is not None:
                self._now_origin = self.pages.currentIndex()
                self._open_page(PAGE_NOW)
            return
        origin = self._now_origin
        if origin == PAGE_PLAYLIST and self._playlist_id is None:
            origin = PAGE_LIBRARY  # плейлист тем временем удалили
        self._open_page(origin)

    def _on_page_changed(self, page: int) -> None:
        opened = page == PAGE_NOW
        self.now_btn.setIcon(icon("down" if opened else "up", 22))
        self.now_btn.setToolTip("Свернуть песню (Esc)" if opened else "Открыть песню")
        # На большом экране рядом с песней — список «Далее», даже если на
        # других страницах панель скрыта.
        if opened and self.queue_panel.isHidden():
            self._show_panel_tab(0)
        self._set_panel_visible(self._panel_visible[self._panel_place()])
        if self._narrow:
            self.queue_panel.hide()
        self._sync_page_video()
        if page == PAGE_HOME:
            self.load_home()
        elif page == PAGE_LIBRARY:
            self._refresh_library()

    def _sync_page_video(self) -> None:
        """Клип на большом экране идёт, только пока его видно: ушли на другую
        страницу или спрятали окно в трей — остаётся один звук."""
        if self._closing:
            return
        visible = self.pages.currentIndex() == PAGE_NOW and self.isVisible()
        if self.now_page.video_on and visible:
            self._set_video_place("page")
        elif self._video_place == "page":
            self._set_video_place("")
        self._show_video_state()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_page_video()
        QTimer.singleShot(0, self._show_support_news)  # пришло, пока плеер был в трее
        QTimer.singleShot(0, self.load_home)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._sync_page_video()

    def _show_video_state(self) -> None:
        """Что показать в окне клипа и на большом экране для текущего трека."""
        track = self.track
        loaded = track is not None and track == self._video_loaded and not self._loading
        waiting = self._video_place == "page" and self._has_video(track) and not loaded \
            and (self._loading or self._video_adding == self._play_request)
        self.now_page.set_state(self._has_video(track), self._video_place == "page" and loaded,
                                "Загружаю видео…" if waiting else "")
        window = self.video_window
        if window is None or self._video_place != "window":
            return
        if track is None:
            window.show_message("Ничего не играет.")
        elif not self._has_video(track):
            window.show_message("У этого трека нет клипа — играет только звук.\n"
                                "Клипы есть у результатов с пометкой «Видео».", track.title)
        elif not loaded:
            window.show_message("Загружаю клип…", track.title)
        else:
            window.show_video(track.title)

    def toggle_queue_panel(self) -> None:
        """Кнопка очереди / Ctrl+Q: показать очередь; если она уже видна — скрыть панель."""
        if self.queue_panel.isHidden():
            self._set_panel_visible(True)
            self._show_panel_tab(0)
        elif self.panel_stack.currentIndex() != 0:
            self._show_panel_tab(0)  # открыт текст — переключаемся на очередь
        else:
            self._set_panel_visible(False)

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
            "Ctrl+Q": self.toggle_queue_panel,
            "Ctrl+T": self.toggle_lyrics,
            "Ctrl+M": self.toggle_mini_player,  # если глобально Ctrl+M занят — хотя бы в окне
            "Alt+Left": lambda: self._lyrics_visible() and self.shift_lyrics(-LYRICS_SHIFT_STEP),
            "Alt+Right": lambda: self._lyrics_visible() and self.shift_lyrics(+LYRICS_SHIFT_STEP),
            "Ctrl+E": self.show_equalizer,
            # Не Ctrl+V: он нужен полю поиска для вставки.
            "Ctrl+Shift+V": self._shortcut_video,
            # Мультимедийные клавиши клавиатуры (пока — когда окно в фокусе)
            "Media Play": self.toggle_pause,
            "Toggle Media Play/Pause": self.toggle_pause,
            "Media Next": self.next_track,
            "Media Previous": self.previous_track,
        }
        for key, action in shortcuts.items():
            QShortcut(QKeySequence(key), self, activated=action)
        # Esc сворачивает большой экран песни; на остальных страницах он ничего не значит.
        QShortcut(QKeySequence("Escape"), self,
                  activated=lambda: self.pages.currentIndex() == PAGE_NOW and self.toggle_now_page())

    def focus_search(self) -> None:
        self._open_page(PAGE_SEARCH)
        self.search_edit.setFocus()
        self.search_edit.selectAll()

    # =========================================================================
    # Меню по правому клику на треках
    # =========================================================================

    def _show_track_menu(self, lst: TrackList, pos: QPoint) -> None:
        tracks = lst.selected_tracks()
        if tracks:
            # действия конкретного списка («Играть», «Удалить»...) — первыми
            self._track_menu(tracks, lst.actions(), lst).exec(lst.viewport().mapToGlobal(pos))

    def _track_menu(self, tracks: list[Track], actions: list[QAction], lst: TrackList | None = None) -> QMenu:
        menu = QMenu(self)
        menu.addActions(actions)
        menu.addSeparator()

        liked = all(self.library.is_liked(t) for t in tracks)
        menu.addAction("Убрать из понравившихся" if liked else "♥ Нравится",
                       lambda: self.set_liked(tracks, not liked))

        downloadable = [t for t in tracks if self.downloads.can_download(t)]
        downloaded = [t for t in downloadable if (t.source, t.id) in self._offline_keys]
        if len(downloaded) < len(downloadable):
            count = len(downloadable) - len(downloaded)
            menu.addAction(icon("download", 16), "Скачать" + (f" ({count})" if count > 1 else ""),
                           lambda: self.download_tracks(downloadable))
        if downloaded and lst is not self.downloads_list:  # там это уже есть среди действий списка
            menu.addAction("Удалить скачанное" + (f" ({len(downloaded)})" if len(downloaded) > 1 else ""),
                           lambda: self.remove_downloads(downloaded))

        if self._supports_radio(tracks[0]):
            menu.addAction(icon("radio", 16), "Радио по треку", lambda: self.start_radio(tracks[0]))
        self._add_artist_actions(menu, tracks[0])

        if len(tracks) == 1 and tracks[0].source == "spotify":
            menu.addAction("Выбрать другую запись…", lambda: self.choose_recording(tracks[0]))
        if len(tracks) == 1 and tracks[0].source == "soundcloud":
            # Плейлисты SoundCloud плееру менять не даёт сам SoundCloud (капча).
            menu.addAction("Открыть в SoundCloud", lambda: self.open_on_platform(tracks[0]))

        # Подменю строим каждый раз заново — список плейлистов мог измениться.
        submenu = menu.addMenu("Добавить в плейлист")
        # Плейлисты аккаунтов — только те, что можно менять (чужие нельзя), и
        # только для треков той же площадки.
        playlists = []
        for playlist_id, name, _count in self.library.playlists():
            synced = self.library.playlist_synced(playlist_id)
            if synced:
                if (not self.library.playlist_editable(playlist_id) or synced == "soundcloud"
                        or any(t.source != synced for t in tracks)):
                    continue
                name = f"{name}  •  {self._source_title(synced)}"
            playlists.append((playlist_id, name))
        for playlist_id, name in playlists:
            # pid=playlist_id: «замораживаем» значение для каждой лямбды. Без этого
            # все пункты добавляли бы в ПОСЛЕДНИЙ плейлист цикла — классическая
            # ловушка замыканий в Python.
            submenu.addAction(name, lambda pid=playlist_id: self.add_to_playlist(pid, tracks))
        if playlists:
            submenu.addSeparator()
        submenu.addAction("Новый плейлист…", lambda: self.create_playlist(tracks))
        return menu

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
        self.bridge.track_ended.connect(self._on_engine_ended)

    def _on_position(self, seconds: float, serial: int | None = None) -> None:
        if serial is not None and serial != self._engine_serial:
            return  # место прежней песни, застрявшее в очереди сигналов
        if not self._loading:
            self._last_position = seconds
            if self._seek_target is not None and abs(seconds - self._seek_target) <= 2:
                self._seek_target = None   # перемотка дошла; до того приходят места, посланные раньше неё
            if abs(seconds - self._saved_position) > SAVE_PLACE_EVERY:
                self._save_place()   # выключат компьютер — песня продолжится почти отсюда
            if self._retried_request == self._play_request and seconds > self._retried_at + 30:
                self._retried_request = -1   # после повтора играет уже полминуты: следующий сбой — новый
            self._note_listened(seconds)
            if self._lyrics_track is not None and self._lyrics_track == self.track:
                self.lyrics_view.set_position(seconds)
            self.desktop_lyrics.set_position(seconds)
            self._maybe_crossfade(seconds)
        if self.mini is not None:
            self.mini.set_position(seconds)
        # Пока пользователь тянет ручку, не дёргаем её обратно.
        if not self.position_slider.isSliderDown():
            self.position_slider.setValue(int(seconds * 1000))
            self.time_label.setText(fmt(seconds))

    def _note_listened(self, seconds: float) -> None:
        """Послушали, а не пролистнули — в историю (один раз за запуск песни)."""
        if self._noted_request != self._play_request and self.track is not None \
                and listened(seconds, self.engine.duration or self.track.duration):
            self._noted_request = self._play_request
            self.library.add_play(self.track)

    def _on_duration(self, seconds: float) -> None:
        self.position_slider.setRange(0, int(seconds * 1000))
        self.position_slider.setPageStep(SEEK_STEP * 1000)
        self.position_slider.setEnabled(seconds > 0)
        self.duration_label.setText(fmt(seconds))
        if self.mini is not None:
            self.mini.set_duration(seconds)
        if seconds > 0:
            if not self._loading:
                self._song_length = seconds
            self._errors_in_row = 0  # трек реально заиграл
            self._offline_since = None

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

    def _on_engine_ended(self, reason: str) -> None:
        if not self._loading:   # песня открылась, и правду о паузе знает только движок
            self._pause_wanted = self.engine.paused
        self._on_track_ended(reason)

    def _on_track_ended(self, reason: str) -> None:
        if self._loading:
            # Старый трек доиграл, пока грузился выбранный пользователем новый.
            # Если сейчас переключиться дальше по очереди — перебьём его выбор.
            return
        if reason == "audio":
            # Играть некуда — песня ни при чём: остаёмся на ней, иначе пролистали бы всю очередь.
            self._resume_position = self._last_position
            self._update_play_icon(True)
            self.statusBar().showMessage("Нет устройства для звука. Подключи наушники или колонки и нажми Play.")
            return
        if reason == "eof" and self.track is not None and self.track.source != "local" \
                and self._song_length - max(self._last_position, self._seek_target or 0) > CUT_SHORT \
                and not (self._retried_request == self._play_request and abs(self._last_position - self._retried_at) < 2):
            # Оборвалась связь: для mpv это тоже «файл кончился». А если и повтор кончился тут же —
            # значит, песня и правда короче, чем заявлено.
            reason = "error"
        if reason == "error" and self.track is not None and self._retried_request != self._play_request:
            # Первая ошибка этого трека: часто виноват сам поток (ссылка протухла,
            # YouTube отклонил именно её). Берём свежую ссылку и пробуем ещё раз
            # с того же места. Вторая ошибка того же запуска — пропускаем трек.
            self._retry_current()
            return
        if reason == "error" and self.track is not None and self.track.source != "local":
            # Виноват трек или пропала сеть? Без сети пропускать бессмысленно:
            # так пролистали бы всю очередь.
            request = self._play_request
            run_in_background(online, lambda ok: self._on_network_checked(request, ok),
                              lambda _: self._on_network_checked(request, True))
            return
        self._advance(reason)

    def _on_network_checked(self, request: int, ok: bool) -> None:
        if request != self._play_request or self._closing:
            return  # пока проверяли, включили другое
        if ok:
            self._advance("error")
            return
        # Остаёмся на этой песне и на этом месте; Play тоже продолжит отсюда.
        self._resume_position = self._last_position
        self.position_slider.setValue(int(self._last_position * 1000))
        self._update_play_icon(True)
        if self._pause_wanted:
            self.statusBar().showMessage("Нет интернета. Появится — нажми Play, песня продолжится с этого места.")
            return
        if self._offline_since is None:
            self._offline_since = time.monotonic()
        if time.monotonic() - self._offline_since > NETWORK_WAIT:
            self._offline_since = None  # музыка не должна внезапно заиграть через час
            self.statusBar().showMessage("Нет интернета. Появится — нажми Play, песня продолжится с этого места.")
            return
        self.statusBar().showMessage("Нет интернета — жду сеть, песня продолжится сама…")
        QTimer.singleShot(NETWORK_POLL_MS, lambda: self._poll_network(request))

    def _poll_network(self, request: int) -> None:
        if request != self._play_request or self._closing:
            return

        def checked(ok: bool) -> None:
            if not ok or request != self._play_request or self._closing:
                self._on_network_checked(request, False)
            else:
                self._offline_since = None
                position = self._resume_position or 0
                self.play_track(self.track, start=position if position > 1 else None, again=True)
        run_in_background(online, checked, lambda _: checked(False))

    def _advance(self, reason: str) -> None:
        """Дальше по очереди: трек доиграл (eof) или не открылся (error)."""
        self._last_reason = reason
        if reason == "error":
            self._errors_in_row += 1
            if self._errors_in_row >= max(len(self.queue), 1):
                self._update_play_icon(True)
                self.statusBar().showMessage("Не удалось воспроизвести ни один трек подряд — остановлено.")
                return
            if self._pause_wanted:   # нажали паузу, пока песня грузилась, — следующую сами не включаем
                self._update_play_icon(True)
                self.statusBar().showMessage("Песня не открылась.")
                return
            self.statusBar().showMessage("Ошибка воспроизведения, пропускаю трек…", 5000)
        track = self.queue.next(auto=reason == "eof")   # не открылась — «повтор одной» её не повторяет
        if track is None:
            self._update_play_icon(True)
            if reason == "eof" and self._autoplay_fetch(play_when_ready=True):
                self.statusBar().showMessage("Подбираю похожие треки…")
                return
            self.statusBar().showMessage("Очередь закончилась.", 5000)
            self._refresh_queue()
        else:
            self.play_track(track)

    def _maybe_crossfade(self, seconds: float) -> None:
        """До конца трека осталось столько, сколько длится переход, — запускаем
        следующий заранее, чтобы он нарастал, пока этот затихает."""
        fade = self.sound.crossfade
        duration = self.engine.duration or 0
        if (not fade or self._crossfade_request == self._play_request or self._video_mode
                or duration < fade * 3 or duration - seconds > fade or self.engine.paused):
            return
        self._crossfade_request = self._play_request  # одна попытка на запуск
        nxt = self.queue.peek_next(auto=True)
        if nxt is None or nxt == self.track:
            return  # конец очереди или повтор трека — обычный переход по концу
        source = self.sources[nxt.source]
        ready = getattr(source, "is_ready", None)
        if ready is not None and not ready(nxt) and self.library.download_path(nxt) is None:
            return  # ссылки ещё нет: ждать её ~5 с — переход не успеет
        track = self.queue.next(auto=True)
        self.play_track(track, crossfade=True)

    def _retry_current(self) -> None:
        track = self.track
        position = self._last_position  # где этот трек играл до ошибки
        self.sources[track.source].forget(track)
        self.play_track(track, start=position if position > 1 else None, offline=False, again=True)
        # Запоминаем номер ЭТОГО запуска: если и он упадёт — повтора не будет.
        self._retried_request, self._retried_at = self._play_request, position
        self.statusBar().showMessage("Поток не открылся — пробую ещё раз со свежей ссылкой…")

    def _update_play_icon(self, show_play: bool) -> None:
        if self._loading:   # выбранная сейчас заиграет, что бы ни было с прежней
            show_play = self._pause_wanted
        self.play_btn.setIcon(self._icon_play if show_play else self._icon_pause)
        if self.mini is not None:
            self.mini.set_playing(not show_play)
        if self.tray is not None:
            self.tray.set_playing(not show_play)
        if getattr(self, "system_media", None) is not None:
            if not show_play:
                self._system_stopped = False
            self.system_media.set_state(
                "stopped" if self.track is None or self._system_stopped
                else "paused" if show_play else "playing")

    # =========================================================================
    # Трей и глобальные медиаклавиши
    # =========================================================================

    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return  # трея нет (бывает в урезанных оболочках) — крестик просто закрывает
        app_icon = QApplication.windowIcon()
        if app_icon.isNull():
            app_icon = icon("play", 32, "#ff0000")
        self.tray = TrayIcon(
            app_icon, self,
            toggle_window=self.toggle_window, show_window=self.show_window,
            play_pause=self.toggle_pause, next_track=self.next_track, previous_track=self.previous_track,
            set_close_to_tray=lambda on: self.library.set_setting("close_to_tray", on),
            quit_app=self.quit_app, mini_player=self.show_mini_player,
            toggle_mini=self.toggle_mini_player,
        )
        self.tray.close_to_tray_action.setChecked(self.library.get_setting("close_to_tray", True))
        self.tray.show()
        # Иначе Qt завершит программу, когда закроется последнее ВИДИМОЕ окно —
        # например, окно клипа при спрятанном главном, и очередь не сохранится.
        # Теперь выходим только сами, в closeEvent.
        QApplication.instance().setQuitOnLastWindowClosed(False)

    def _setup_media_keys(self) -> None:
        def stop() -> None:  # «Стоп» = пауза: останавливать совсем незачем
            if self._loading:
                self._pause_loading(True)
            elif self.track is not None and self.engine.finished:
                self._pause_wanted = True   # ждали сеть — появится, и песня откроется, но не заиграет
                self._autoplay_play_when_ready = False   # и то, что ещё подбирается, — тоже
            elif self.track is not None and not self.engine.paused:
                self.engine.toggle_pause()
        self.media_keys = GlobalMediaKeys({
            "play_pause": self.toggle_pause, "next": self.next_track,
            "previous": self.previous_track, "stop": stop, "mini": self.toggle_mini_player,
        })
        # Карточка «Сейчас играет» в Windows: название/исполнитель для окошка
        # громкости и виджетов рабочего стола, и их кнопки.
        def play() -> None:
            if self._loading:
                if self._pause_wanted:
                    self._pause_loading(False)
            elif self.track is None or self.engine.paused or self.engine.finished or self._resume_position is not None:
                self.toggle_pause()

        def pause() -> None:
            if self._loading:
                self._pause_loading(True)
            elif self.track is not None and self.engine.finished:
                self._pause_wanted = True
                self._autoplay_play_when_ready = False   # и то, что ещё подбирается, — тоже
            elif self.track is not None and not self.engine.paused:
                self.engine.toggle_pause()

        def system_stop() -> None:  # «Стоп» из Windows/виджета: пауза и в начало трека
            pause()
            if self.track is not None and not self._loading and not self.engine.finished:
                self._seek_to(0)
            self._system_stopped = True
            self.system_media.set_state("stopped")

        self._system_stopped = False
        self.system_media = SystemMediaControls({
            "play": play, "pause": pause, "stop": system_stop,
            "next": self.next_track, "previous": self.previous_track,
        })
        # winId() создаёт окну его HWND — сообщения о клавишах приходят ему.
        busy = self.media_keys.register(int(self.winId()))
        if busy:
            self.statusBar().showMessage(
                f"Клавиши ({', '.join(busy)}) заняты другой программой — работают только в окне плеера.", 10000)

    def nativeEvent(self, event_type, message):
        # Сюда Qt отдаёт «сырые» сообщения Windows, которые сам не понимает.
        if event_type == b"windows_generic_MSG" and self.media_keys.handle(int(message)):
            return True, 0
        return super().nativeEvent(event_type, message)

    # --- Мини-плеер -----------------------------------------------------------

    def toggle_mini_player(self) -> None:
        """Ctrl+M и клик по значку в трее: открыт мини-плеер — спрятать, нет — показать."""
        if self.mini is not None and self.mini.isVisible():
            self._hide_mini()
        else:
            self.show_mini_player()

    def show_mini_player(self) -> None:
        """Спрятать большое окно и показать маленькое поверх всех окон."""
        if self.mini is None:
            self.mini = MiniPlayer(self._icon_play, self._icon_pause)
            self.mini.play_pause.connect(self.toggle_pause)
            self.mini.next_track.connect(self.next_track)
            self.mini.previous_track.connect(self.previous_track)
            self.mini.expand.connect(self.show_window)
            self.mini.closed.connect(self._on_mini_closed)
            self.mini.seek.connect(self._mini_seek)
            self._sync_mini()
        pos = self.library.get_setting("mini_pos")
        self.mini.adjustSize()   # до первого показа Qt считает его высоким, и он «не помещался» бы внизу
        if pos:
            self.mini.move(*pos)
        else:  # первый раз — в правый нижний угол экрана, над панелью задач
            area = self.screen().availableGeometry()
            self.mini.move(area.right() - self.mini.width() - 24, area.bottom() - self.mini.height() - 24)
        self._keep_on_screen(self.mini)
        self.mini.show()
        self.mini.raise_()
        self.hide()

    def _sync_mini(self) -> None:
        """Показать в мини-плеере то же, что сейчас в панели большого окна."""
        mini = self.mini
        if self.track is not None:
            mini.set_track(self.track.title, self.track.artist)
            self._load_mini_cover(self.track)
        mini.set_playing(not self._pause_wanted if self._loading else
                         self.track is not None and not self.engine.paused and not self.engine.finished)
        mini.set_duration(self.position_slider.maximum() / 1000 if self.position_slider.isEnabled() else 0)
        mini.set_position(self.position_slider.value() / 1000)

    def _load_mini_cover(self, track: Track) -> None:
        if self.mini is None or not track.thumbnail:
            return
        def apply(pixmap: QPixmap) -> None:
            if self.track is track and self.mini is not None:
                self.mini.set_cover(pixmap)
        self.images.load(sized(track.thumbnail, 226), apply)

    @staticmethod
    def _keep_on_screen(widget: QWidget) -> None:
        """Окно могло остаться за краем (сняли второй монитор) — вернуть на экран."""
        screen = QApplication.screenAt(widget.geometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        x = min(max(widget.x(), area.left()), area.right() - widget.width())
        y = min(max(widget.y(), area.top()), area.bottom() - widget.height())
        widget.move(x, y)

    def _hide_mini(self) -> None:
        if self.mini is not None and self.mini.isVisible():
            self.library.set_setting("mini_pos", [self.mini.x(), self.mini.y()])
            self.mini.hide()

    def _on_mini_closed(self) -> None:
        self.library.set_setting("mini_pos", [self.mini.x(), self.mini.y()])
        if self.tray is None:
            self.show_window()  # без трея вернуть плеер было бы неоткуда

    def _mini_seek(self, seconds: float) -> None:
        if self.track is not None and not self._loading and not self.engine.finished:
            self._seek_to(seconds)

    def show_window(self) -> None:
        self._hide_mini()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)   # showNormal снял бы и «развёрнуто»
        self.show()
        self.raise_()
        self.activateWindow()

    def toggle_window(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_window()

    def quit_app(self) -> None:
        self._quitting = True
        self.close()

    # =========================================================================
    # Поиск
    # =========================================================================

    def search(self) -> None:
        query = self.search_edit.text().strip()
        if not query:
            return
        source = self.sources.get(self._search_source)
        if source is None:
            return
        self._search_query, self._search_found = query, {}
        self._run_search()

    def _run_search(self) -> None:
        """Показать найденное по _search_query с нынешними площадкой и фильтром."""
        source, query = self.sources[self._search_source], self._search_query
        if self._search_kind not in dict(source.search_kinds):
            self._search_kind = ""    # у этой площадки такого фильтра нет (видео в SoundCloud)
        kind = self._search_kind
        self._show_search_chips(source)
        self._search_request += 1     # ответы на прежние запросы уже не нужны
        request = self._search_request
        self.search_cards.clear()
        self.search_cards.hide()
        self.search_message.hide()
        self.search_body.setCurrentIndex(0 if kind in ("", *TRACK_KINDS) else 1)
        key = (source.name, kind)
        if key in self._search_found:  # уже искали: вернулись к прежнему фильтру
            self._on_search_done(request, key, self._search_found[key])
        else:
            self.results_list.set_tracks([])
            self.search_grid.set_items([])
            self.search_message.setText("Ищу…")
            self.search_message.show()
            self.statusBar().showMessage(f"Ищу «{query}» в {source.title}…")
            run_in_background(lambda: source.search_kind(query, kind) if kind else source.search(query),
                              lambda found: self._on_search_done(request, key, found),
                              lambda error: self._on_search_failed(request, error))
        # Исполнители и альбомы — отдельным запросом: треки не ждут карточек.
        if not kind and type(source).search_collections is not Source.search_collections:
            run_in_background(lambda: source.search_collections(query),
                              lambda items: self._on_search_cards(request, source.name, items),
                              lambda error: print(f"Поиск исполнителей/альбомов: {error}"))

    def _on_search_cards(self, request: int, source_name: str, items: list[BrowseItem]) -> None:
        if request != self._search_request or self._closing:
            return  # пришёл ответ на старый запрос — уже ищем другое
        self._search_cards_source = source_name
        self.search_cards.set_items(items)
        self.search_cards.setVisible(bool(items))

    def _search_sources(self) -> list[Source]:
        """Площадки, где можно искать (у кого есть название — то есть онлайн)."""
        return [s for s in self.sources.values() if s.title and type(s).search is not Source.search]

    def set_search_source(self, name: str) -> None:
        if name not in self.search_buttons:
            return
        changed = name != self._search_source
        self._search_source = name
        self.search_buttons[name].setChecked(True)
        self.library.set_setting("search_source", name)
        if changed and self._search_query:
            self._run_search()  # тот же запрос — уже на другой площадке

    def _show_search_chips(self, source: Source) -> None:
        kinds = [("", "Все"), *source.search_kinds]
        if self.search_chips.property("source") != source.name:
            self.search_chips.setProperty("source", source.name)
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            for kind, title in kinds:
                btn = QPushButton(title, objectName="ChoiceButton", checkable=True)
                btn.setProperty("kind", kind)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _on, k=kind: self.set_search_kind(k))
                layout.addWidget(btn)
            layout.addStretch(1)
            self.search_chips.setWidget(row)
            self.search_chips.setFixedHeight(row.sizeHint().height() + 2)
        for btn in self.search_chips.widget().findChildren(QPushButton):
            btn.setChecked(btn.property("kind") == self._search_kind)
        self.search_chips.setVisible(len(kinds) > 1)

    def set_search_kind(self, kind: str) -> None:
        self._search_kind = kind
        self._run_search()

    def _on_search_done(self, request: int, key: tuple[str, str], found: list) -> None:
        if request != self._search_request or self._closing:
            return
        self._search_found[key] = found
        self.search_message.setText("Ничего не нашлось. Попробуй написать иначе.")
        self.search_message.setVisible(not found)
        if self.search_body.currentIndex() == 1:
            self._search_cards_source = key[0]
            self.search_grid.set_items(found)
            self.search_grid.scrollToTop()
            self.statusBar().showMessage(f"Найдено: {len(found)}. Правый клик по карточке — добавить в библиотеку.", 8000)
            return
        tracks = found
        self.results_list.set_tracks(tracks)
        self.results_list.scrollToTop()
        self.statusBar().showMessage(
            f"Найдено: {len(tracks)}. Двойной клик — играть, Ctrl+Enter — в очередь, правый клик — меню.", 8000
        )
        if tracks:
            if self.search_edit.text().strip() == self._search_query:   # уже печатают следующий запрос — не мешаем
                self.results_list.setFocus()
            self.results_list.setCurrentRow(0)

    def _on_search_failed(self, request: int, error: str) -> None:
        if request != self._search_request or self._closing:
            return
        self.search_message.setText("Не получилось найти — нет сети? Нажми Enter, чтобы попробовать ещё раз.")
        self.search_message.show()
        self.statusBar().showMessage(f"Ошибка поиска: {error}")

    # =========================================================================
    # Библиотека: лайки и плейлисты
    # =========================================================================

    def set_liked(self, tracks: list[Track], liked: bool) -> None:
        self.library.set_liked_many(tracks, liked)
        self._refresh_liked()
        word = "Добавлено в понравившиеся" if liked else "Убрано из понравившихся"
        self.statusBar().showMessage(f"{word}: {len(tracks)} тр.", 3000)

    def toggle_like_current(self) -> None:
        if self.track is not None:
            self.set_liked([self.track], not self.library.is_liked(self.track))

    def _refresh_liked(self) -> None:
        tracks = self.library.liked_tracks()
        self.liked_list.set_tracks(tracks)
        self.liked_header.set_info("Автоплейлист", "Понравившиеся", tracks)
        self._update_like_button()
        self._refresh_library()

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
        if not tracks:
            self._playlist_id = playlist_id
            # Создали кнопкой в меню — сразу открываем. Из меню трека — остаёмся,
            # где были (например, в результатах поиска).
            self.pages.setCurrentIndex(PAGE_PLAYLIST)
        self._refresh_playlists(reload_open=not tracks)
        self.statusBar().showMessage(f"Создан плейлист «{name.strip()}»", 3000)

    def open_on_platform(self, track: Track) -> None:
        """Страница трека в браузере: там его можно добавить в плейлист площадки."""
        def opened(url: str) -> None:
            if url:
                QDesktopServices.openUrl(QUrl(url))
        run_in_background(lambda: self.sources[track.source].track_url(track), opened,
                          lambda error: self.statusBar().showMessage(
                              f"Не удалось открыть трек: {error.split(': ', 1)[-1]}", 8000))

    def choose_recording(self, track: Track) -> None:
        """Песня Spotify играет не той записью (или не нашлась) — выбрать самому."""
        source = self.sources[track.source]
        dialog = RecordingDialog(source, track, self)
        if dialog.exec() != RecordingDialog.DialogCode.Accepted or dialog.chosen is None:
            return
        source.set_match(track, dialog.chosen)
        self.library.forget_lyrics(track)
        if (track.source, track.id) in self._offline_keys:
            self.downloads.remove([track])   # скачана была прежняя запись
        if track == self.track:
            self.play_track(track)
        self.statusBar().showMessage(f"«{track.title}» теперь играет так: {dialog.chosen.artist} — {dialog.chosen.title}", 8000)

    def add_to_playlist(self, playlist_id: int, tracks: list[Track]) -> None:
        """В свой плейлист — сразу в базу. В плейлист аккаунта — сначала на
        площадку (иначе ближайшая синхронизация стёрла бы песню), потом в базу."""
        synced = self.library.playlist_synced(playlist_id)
        if not synced:
            self._added_to_playlist(playlist_id, tracks)
            return
        source = self.sources[synced]
        _, remote_id = self.library.playlist_remote(playlist_id)
        before = self.library.playlist_tracks(playlist_id)
        self.statusBar().showMessage(f"Добавляю в {source.title}…")
        run_in_background(
            lambda: source.add_to_account_playlist(remote_id, tracks),
            lambda _: self._added_to_playlist(playlist_id, tracks, before),
            lambda error: self.statusBar().showMessage(error.split(": ", 1)[-1], 10000))

    def _added_to_playlist(self, playlist_id: int, tracks: list[Track], before: list[Track] | None = None) -> None:
        """before — плейлист аккаунта до добавления (None — свой плейлист)."""
        name = next((n for pid, n, _ in self.library.playlists() if pid == playlist_id), None)
        if name is None:  # пока добавляли на площадку, плейлист здесь удалили
            return
        if before is None:
            self.library.add_to_playlist(playlist_id, tracks)
        else:
            self.library.finish_account_add(playlist_id, before, tracks)
        self._refresh_playlists()
        self.statusBar().showMessage(f"В плейлист «{name}» добавлено: {len(tracks)} тр.", 3000)

    def rename_playlist(self) -> None:
        playlist_id = self._playlist_id   # пока окно открыто, фоновый ответ может открыть другой плейлист
        if playlist_id is None:
            return
        current = next(n for pid, n, _ in self.library.playlists() if pid == playlist_id)
        name, ok = QInputDialog.getText(self, "Переименовать плейлист", "Название:", text=current)
        if ok and name.strip():
            self.library.rename_playlist(playlist_id, name.strip())
            self._refresh_playlists()

    def delete_playlist(self) -> None:
        playlist_id = self._playlist_id   # см. rename_playlist
        if playlist_id is None:
            return
        name = next(n for pid, n, _ in self.library.playlists() if pid == playlist_id)
        answer = QMessageBox.question(self, "Удалить плейлист", f"Удалить плейлист «{name}»?")
        if answer == QMessageBox.StandardButton.Yes:
            self.library.delete_playlist(playlist_id)
            self._refresh_playlists()   # открытого больше нет — выберет другой сам

    def remove_from_playlist(self) -> None:
        if self._playlist_id is not None and self._readonly_playlist_hint():
            return
        if self._playlist_id is not None:
            rows = self.playlist_tracks.selected_rows()
            self.playlist_tracks.clearSelection()   # иначе выделились бы такие же песни в других строках
            self.library.remove_from_playlist(self._playlist_id, rows)
            self._refresh_playlists()

    def _refresh_playlists(self, reload_open: bool = True) -> None:
        """Перестроить меню плейлистов. reload_open=False — открытый плейлист не
        поменялся, перерисовывать его не нужно (если он вообще ещё есть)."""
        playlists = self.library.playlists()
        if self._playlist_id not in {pid for pid, _, _ in playlists}:
            self._playlist_id = playlists[0][0] if playlists else None
            reload_open = True
        # blockSignals: заполнение списка дёргает currentRowChanged на каждой строке.
        self.playlists_list.blockSignals(True)
        self.playlists_list.clear()
        def add(row: PlaylistRow) -> None:
            item = QListWidgetItem(row.name)
            item.setData(Qt.ItemDataRole.UserRole, row.id)
            hint = f"{row.name}\n{row.count} {tracks_word(row.count)}"
            if row.source:
                hint += f" • {'добавлен тобой из' if row.added else 'из аккаунта'} {self._source_title(row.source)}"
            if row.pinned:
                item.setIcon(icon("pin", 14, "#aaaaaa"))
                hint += " • закреплён"
            item.setToolTip(hint)
            self.playlists_list.addItem(item)
        top, groups = self._grouped_playlists()
        for row in top:
            add(row)
        for source_name, rows in groups.items():
            if rows:
                self.playlists_list.addItem(group_item(source_name, self._source_title(source_name), len(rows)))
            for row in rows:
                add(row)
        self.playlists_list.blockSignals(False)
        if self._playlist_id is None and self.pages.currentIndex() == PAGE_PLAYLIST:
            self.pages.setCurrentIndex(PAGE_LIBRARY)  # удалили последний плейлист
        if reload_open:
            self._show_playlist()
        self._sync_nav()
        self._refresh_library()

    def _grouped_playlists(self) -> tuple[list[PlaylistRow], dict[str, list[PlaylistRow]]]:
        """Порядок плейлистов в меню и в «Библиотеке»: (верх, {площадка: её плейлисты}).

        Наверху закреплённые и свои. Плейлист с площадки — у неё, даже если его добавили
        сами, а не взяли из аккаунта; добавленные — первыми, последний — выше всех."""
        pinned = self.library.pinned_playlists()
        top: list[PlaylistRow] = []
        added: dict[str, list[PlaylistRow]] = {}
        synced: dict[str, list[PlaylistRow]] = {}
        for pid, name, count in self.library.playlists():
            account, remote = self.library.playlist_synced(pid), self.library.playlist_remote(pid)
            source = account or (remote[0] if remote else "")
            row = PlaylistRow(pid, name, count, source, bool(source and not account), pid in pinned)
            if source:   # и для закреплённого: кнопка площадки в «Библиотеке» нужна
                added.setdefault(source, [])
                synced.setdefault(source, [])
            if row.pinned or not source:
                top.append(row)
            elif row.added:
                added[source].insert(0, row)
            else:
                synced[source].append(row)
        return top, {source: added[source] + synced[source] for source in synced}

    # --- Библиотека ---

    def _refresh_library(self) -> None:
        """Карточки библиотеки — в том же порядке, что плейлисты в меню слева."""
        if self.pages.currentIndex() != PAGE_LIBRARY:
            return   # соберём, когда откроют
        liked = len(self.library.liked_tracks())
        cards = [LibraryCard(LIKED_CARD, "Понравившиеся", f"В плеере • {liked} {tracks_word(liked)}")]
        covers = self.library.playlist_covers()
        top, groups = self._grouped_playlists()
        for row in [*top, *(row for rows in groups.values() for row in rows)]:
            amount = f"{row.count} {tracks_word(row.count)}"
            cards.append(LibraryCard(str(row.id), row.name, f"{self._source_title(row.source)} • {amount}" if row.source else amount,
                                     row.source, covers.get(row.id, ""), row.pinned))
        self.library_view.set_cards(cards, [*((name, self._source_title(name)) for name in groups), ("", "Свои")])

    def _open_library_card(self, card: str) -> None:
        if card == LIKED_CARD:
            self._open_page(PAGE_LIKED)
            return
        self._playlist_id = int(card)
        self._show_playlist()
        self._open_page(PAGE_PLAYLIST)

    def _library_menu(self, card: str) -> None:
        """Правый клик по карточке: включить, не открывая, или закрепить."""
        menu = QMenu(self)
        if card == LIKED_CARD:
            tracks, name = self.library.liked_tracks(), "Понравившиеся"
        else:
            tracks = self.library.playlist_tracks(int(card))
            name = next((n for pid, n, _ in self.library.playlists() if pid == int(card)), "")
        if tracks:
            menu.addAction("Играть", lambda: self.play_list(tracks, 0, name))
            menu.addAction("Перемешать", lambda: self.play_shuffled(tracks, name))
        if card != LIKED_CARD:
            pinned = int(card) in self.library.pinned_playlists()
            menu.addAction("Открепить" if pinned else "Закрепить", lambda: self.pin_playlist(int(card), not pinned))
        if menu.actions():
            menu.exec(QCursor.pos())

    def _show_playlist_menu(self, pos: QPoint) -> None:
        """Правый клик по плейлисту в боковом меню."""
        item = self.playlists_list.itemAt(pos)
        pid = item.data(Qt.ItemDataRole.UserRole) if item else None
        if pid is None:  # пустое место или заголовок группы
            return
        pinned = pid in self.library.pinned_playlists()
        menu = QMenu(self)
        menu.addAction("Открепить" if pinned else "Закрепить", lambda: self.pin_playlist(pid, not pinned))
        menu.exec(self.playlists_list.viewport().mapToGlobal(pos))

    def pin_playlist(self, playlist_id: int, pinned: bool) -> None:
        self.library.set_playlist_pinned(playlist_id, pinned)
        self._refresh_playlists(reload_open=False)

    def _on_playlist_selected(self, row: int) -> None:
        item = self.playlists_list.item(row)
        if item is None or item.data(Qt.ItemDataRole.UserRole) is None:  # нет строки или заголовок группы
            return
        self._playlist_id = item.data(Qt.ItemDataRole.UserRole)
        self._show_playlist()
        self._open_page(PAGE_PLAYLIST)

    def _show_playlist(self) -> None:
        if self._playlist_id is None:
            self.playlist_header.set_info("Плейлист", "", [])
            self.playlist_tracks.set_tracks([])
            return
        name = next(n for pid, n, _ in self.library.playlists() if pid == self._playlist_id)
        remote = self.library.playlist_remote(self._playlist_id)
        synced = self.library.playlist_synced(self._playlist_id)
        tracks = self.library.playlist_tracks(self._playlist_id)
        if synced:
            kind = f"Плейлист • из аккаунта {self._source_title(synced)}"
        else:
            kind = f"Плейлист • {self._source_title(remote[0])} • добавлен тобой" if remote else "Плейлист"
        self.playlist_header.set_info(kind, name, tracks)
        self.playlist_tracks.set_tracks(tracks, keep_selection=self._playlist_id == self._shown_playlist)
        if self._playlist_id != self._shown_playlist:   # другой плейлист — с начала, а не с места прежнего
            self._shown_playlist = self._playlist_id
            self.playlist_tracks.clearSelection()
            self.playlist_tracks.scrollToTop()
        # «Обновить» имеет смысл только для плейлистов с площадки. Свой состав и
        # название синхронизированного ведёт площадка — менять их здесь нельзя.
        self.refresh_playlist_btn.setVisible(remote is not None)
        self.playlist_more_btn.setVisible(not synced)
        self._show_playlist_cover(tracks)

    def _show_playlist_cover(self, tracks: list[Track]) -> None:
        """Обложка плейлиста = обложка первого трека с картинкой."""
        url = next((sized(t.thumbnail, 544) for t in tracks if t.thumbnail), "")
        if url == self._playlist_cover_url:
            return  # та же картинка уже стоит (или грузится)
        self._playlist_cover_url = url
        self.playlist_header.set_cover(None)

        def apply(pixmap: QPixmap) -> None:
            if self._playlist_cover_url == url:  # пока грузилось, могли открыть другой
                self.playlist_header.set_cover(pixmap)
        self.images.load(url, apply)

    # --- Импорт плейлиста по ссылке -----------------------------------------

    def import_playlist(self) -> None:
        text, ok = QInputDialog.getText(
            self, "Импорт плейлиста",
            "Ссылка на плейлист YouTube Music, SoundCloud или Spotify\n"
            "(music.youtube.com/playlist?list=…, soundcloud.com/…/sets/…, open.spotify.com/playlist/…):",
        )
        if ok and text.strip():
            source = next((name for name in ("soundcloud", "spotify") if name in self.sources
                           and (f"{name}.com" in text or text.strip().startswith(f"{name}:"))), "ytmusic")
            self._load_remote_playlist(source, text.strip())

    def refresh_playlist(self) -> None:
        playlist_id = self._playlist_id
        remote = playlist_id is not None and self.library.playlist_remote(playlist_id)
        if remote == ("spotify", "liked"):   # у «Любимых треков» нет ссылки: их приносит синхронизация
            if "spotify" in self._syncing:
                self.statusBar().showMessage("Spotify уже синхронизируется…", 5000)
            self.sync_account("spotify")
        elif remote:
            mark = self.library.sync_mark()
            self._load_remote_playlist(*remote, lambda loaded: self._on_playlist_refreshed(playlist_id, mark, loaded))

    def _on_playlist_refreshed(self, playlist_id: int, mark: int, remote: RemotePlaylist) -> None:
        """Обновлённый — на место, а человека не дёргаем: он мог открыть другой, удалить этот или поменять его."""
        if self._closing or all(pid != playlist_id for pid, _, _ in self.library.playlists()):
            return
        if self.library.playlist_synced(playlist_id) and self.library.edited_since(playlist_id, mark):
            self.statusBar().showMessage(f"«{remote.title}» изменился, пока обновлялся, — попробуй ещё раз", 8000)
            return
        _, message = self._store_remote_playlist(remote)
        self._refresh_playlists(reload_open=self._playlist_id == playlist_id)
        self.statusBar().showMessage(message, 8000)

    def _load_remote_playlist(self, source_name: str, ref: str,
                              on_done: Callable[[RemotePlaylist], None] | None = None) -> None:
        self.statusBar().showMessage("Загружаю плейлист…")
        source = self.sources[source_name]
        run_in_background(
            lambda: source.get_playlist(ref),
            on_done or self._on_remote_playlist_loaded,
            lambda error: self.statusBar().showMessage(f"Не удалось загрузить плейлист: {error}"),
        )

    def _on_remote_playlist_loaded(self, remote: RemotePlaylist) -> None:
        self._playlist_id, message = self._store_remote_playlist(remote)
        self.pages.setCurrentIndex(PAGE_PLAYLIST)
        self._refresh_playlists()
        self.statusBar().showMessage(message, 8000)

    def _store_remote_playlist(self, remote: RemotePlaylist) -> tuple[int, str]:
        """Плейлист или альбом с площадки — в базу. Ответ: (номер, что сказать человеку)."""
        # Если этот плейлист уже импортировали — обновляем его, а не плодим копии.
        # Название при обновлении не трогаем: вдруг пользователь его переименовал.
        playlist_id = self.library.find_remote_playlist(remote.source, remote.id)
        verb = "Обновлён"
        if playlist_id is None:
            playlist_id = self.library.create_playlist(remote.title, remote=(remote.source, remote.id))
            verb = "Добавлен в библиотеку"
        self.library.replace_playlist_tracks(playlist_id, remote.tracks + self._own_additions(playlist_id, remote))
        message = f"{verb}: «{remote.title}», {len(remote.tracks)} {tracks_word(len(remote.tracks))}"
        if remote.skipped:
            message += f" (недоступных пропущено: {remote.skipped})"
        return playlist_id, message

    def _own_additions(self, playlist_id: int, remote: RemotePlaylist) -> list[Track]:
        """Песни, которых на площадке нет: добавил сам или их убрал автор. Что с ними делать, знает только человек."""
        if self.library.playlist_synced(playlist_id):
            return []   # плейлист аккаунта ведёт площадка
        there = {(t.source, t.id) for t in remote.tracks}
        extra = [t for t in self.library.playlist_tracks(playlist_id) if (t.source, t.id) not in there]
        if not extra:
            return []
        answer = QMessageBox.question(
            self, "Обновить плейлист",
            f"В плейлисте «{remote.title}» есть песни, которых на площадке нет: {len(extra)}.\n\n"
            "Оставить их в конце списка?")
        return extra if answer == QMessageBox.StandardButton.Yes else []

    def _add_to_library(self, remote: RemotePlaylist) -> None:
        """Добавить и остаться на той же странице: дальше, может, смотрят другие плейлисты."""
        if self.library.find_remote_playlist(remote.source, remote.id) is not None:
            self.statusBar().showMessage(f"«{remote.title}» уже в библиотеке", 5000)
            return   # не обновляем: в нём могли что-то поменять
        _, message = self._store_remote_playlist(remote)
        self._refresh_playlists(reload_open=False)
        self.statusBar().showMessage(message, 8000)

    def _card_menu(self, item: BrowseItem, source_name: str) -> None:
        """Правый клик по карточке чужого плейлиста или альбома."""
        if item.kind not in ("playlist", "album"):
            return
        menu = QMenu(self)
        menu.addAction("Открыть", lambda: self.open_browse_item(item, source_name=source_name))
        menu.addAction("Добавить в библиотеку", lambda: self._add_card_to_library(item, source_name))
        menu.exec(QCursor.pos())

    def _add_card_to_library(self, item: BrowseItem, source_name: str) -> None:
        self.statusBar().showMessage(f"Добавляю «{item.title}»…")
        source = self.sources[source_name]
        run_in_background(lambda: source.get_playlist(item.id), self._add_to_library,
                          lambda error: self.statusBar().showMessage(f"Не получилось добавить: {error.split(': ', 1)[-1]}", 8000))

    # =========================================================================
    # Страница исполнителя
    # =========================================================================

    def _open_current_artist(self) -> None:
        """Клик по исполнителю в панели плеера: один — сразу, несколько — меню."""
        track = self.track
        if track is None:
            return
        links = artist_links(track)
        if len(links) == 1:
            self.open_artist(track.source, links[0][1], links[0][0])
        elif links:
            menu = QMenu(self)
            for name, aid in links:
                menu.addAction(name, lambda n=name, a=aid: self.open_artist(track.source, a, n))
            menu.exec(self.artist_label.mapToGlobal(QPoint(0, self.artist_label.height())))

    def _supports_artists(self, track: Track) -> bool:
        source = self.sources.get(track.source)
        return bool(source and source.supports_artists)

    def _add_artist_actions(self, menu: QMenu, track: Track) -> None:
        """«Перейти к исполнителю» — одним пунктом или подменю, если их несколько."""
        if not self._supports_artists(track):
            return
        links = artist_links(track)
        if len(links) == 1:
            name, aid = links[0]
            menu.addAction(f"Перейти к исполнителю: {name}",
                           lambda: self.open_artist(track.source, aid, name))
        elif links:
            sub = menu.addMenu("Перейти к исполнителю")
            for name, aid in links:
                sub.addAction(name, lambda n=name, a=aid: self.open_artist(track.source, a, n))

    def open_artist_of(self, track: Track, name: str, artist_id: str) -> None:
        """Клик по имени исполнителя (в списке или в панели плеера)."""
        if self._supports_artists(track):
            self.open_artist(track.source, artist_id, name)

    def _begin_browse(self) -> None:
        page = self.pages.currentIndex()
        if page == PAGE_NOW:   # большой экран песни — поверх страницы, с которой его открыли
            page = self._now_origin
        if page != PAGE_ARTIST:
            # Пришли с обычной страницы — новая «стопка», «Назад» вернёт туда.
            self._browse_origin = page
            self._browse_stack = []

    def open_artist(self, source_name: str, artist_id: str, name: str) -> None:
        elsewhere = self.sources[source_name].artist_source
        if elsewhere:   # своих страниц у площадки нет — ищем исполнителя по имени там
            source_name, artist_id = elsewhere, ""
        self._begin_browse()
        top = self._browse_stack[-1] if self._browse_stack else None
        if top and top.kind == "artist" and top.artist and top.source == source_name \
                and artist_id and top.artist.id == artist_id:
            self._open_page(PAGE_ARTIST)   # уже на его странице (или под большим экраном песни)
            return
        state = BrowseState("artist", source_name, name)
        self._browse_stack.append(state)
        self._open_page(PAGE_ARTIST)
        self._render_browse()
        source = self.sources[source_name]

        def load() -> ArtistPage:
            aid = artist_id or source.find_artist(name)
            if not aid:
                raise LookupError(f"Не нашёл исполнителя «{name}»")
            return source.get_artist(aid, name)
        self._browse_load(state, load, lambda page: setattr(state, "artist", page))

    def open_browse_item(self, item: BrowseItem, source_name: str = "") -> None:
        """Открыть карточку. source_name — откуда она (карточки из поиска);
        без него — с той же площадки, что и открытая сейчас страница."""
        if not source_name:
            current = self._browse_stack[-1] if self._browse_stack else None
            if current is None or self.pages.currentIndex() != PAGE_ARTIST:
                return
            source_name = current.source
        if item.kind == "artist":
            self.open_artist(source_name, item.id, item.title)
            return
        self._begin_browse()
        state = BrowseState("album", source_name, item.title, item=item)
        self._browse_stack.append(state)
        self._open_page(PAGE_ARTIST)
        self._render_browse()
        source = self.sources[source_name]
        self._browse_load(state, lambda: source.get_playlist(item.id),
                          lambda playlist: setattr(state, "playlist", playlist))

    def _browse_load(self, state: BrowseState, fn: Callable, store: Callable) -> None:
        def shown() -> bool:   # пока грузилось, могли уйти дальше или вернуться
            return bool(self._browse_stack) and self._browse_stack[-1] is state

        def done(result) -> None:
            store(result)
            if shown():
                self._render_browse()

        def failed(error: str) -> None:
            state.error = error.split(": ", 1)[-1] if error.startswith(("LookupError", "Exception")) else error
            if shown():
                self._render_browse()
        run_in_background(fn, done, failed)

    def browse_back(self) -> None:
        if self._browse_stack:
            self._browse_stack.pop()
        if self._browse_stack:
            self._render_browse()
            self.artist_tracks.scrollToTop()
        else:
            self._open_page(self._browse_origin)

    def _render_browse(self) -> None:
        state = self._browse_stack[-1]
        header = self.artist_header
        title = self._source_title(state.source)
        while self.artist_sections.count():  # кнопки разделов — заново под исполнителя
            btn = self.artist_sections.takeAt(0).widget()
            if btn is not None:
                self.artist_section_group.removeButton(btn)
                btn.hide()          # deleteLater удалит позже — а не видно должно быть сразу
                btn.deleteLater()
        if state.kind == "artist":
            page = state.artist
            header.set_info(f"{page.kind if page else 'Исполнитель'} • {title}", page.name if page else state.title, [])
            header.meta.setText(state.error or (page.about if page else "Загружаю…"))
            self.save_album_btn.hide()
            self._show_browse_cover(page.thumbnail if page else "")
            sections = page.sections if page else []
            if page and not sections and not state.error:
                header.meta.setText((page.about + " • " if page.about else "") + "Здесь пока пусто")
            for i, section in enumerate(sections):
                btn = QPushButton(section.title, objectName="PillButton", checkable=True)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn.clicked.connect(lambda _=False, i=i: self._show_browse_section(i))
                self.artist_section_group.addButton(btn)
                self.artist_sections.addWidget(btn)
            self.artist_sections_widget.setVisible(bool(sections))
            if sections:
                self._show_browse_section(min(state.section, len(sections) - 1))
            else:
                self.artist_tracks.set_tracks([])
                self.artist_body.setCurrentWidget(self.artist_tracks)
            playable = any(s.tracks for s in sections)
        else:
            playlist = state.playlist
            kind = "Альбом" if state.item and state.item.kind == "album" else "Плейлист"
            header.set_info(f"{kind} • {title}", playlist.title if playlist else state.title,
                            playlist.tracks if playlist else [])
            if not playlist:
                header.meta.setText(state.error or "Загружаю…")
            self.save_album_btn.setVisible(playlist is not None)
            saved = playlist and self.library.find_remote_playlist(playlist.source, playlist.id) is not None
            self.save_album_btn.setText(IN_LIBRARY if saved else ADD_TO_LIBRARY)
            self.artist_sections_widget.hide()
            self.artist_tracks.set_tracks(playlist.tracks if playlist else [])
            self.artist_body.setCurrentWidget(self.artist_tracks)
            cover = (state.item.thumbnail if state.item else "") or \
                next((t.thumbnail for t in (playlist.tracks if playlist else []) if t.thumbnail), "")
            self._show_browse_cover(cover)
            playable = bool(playlist and playlist.tracks)
        for btn in (header.play_btn, header.shuffle_btn):
            btn.setEnabled(playable)
        page = state.artist if state.kind == "artist" else None
        self.artist_radio_btn.setVisible(page is not None)
        self.artist_radio_btn.setEnabled(bool(page and (page.radio_id or playable)))

    def _show_browse_section(self, index: int) -> None:
        state = self._browse_stack[-1]
        state.section = index
        section = state.artist.sections[index]
        buttons = self.artist_section_group.buttons()
        if index < len(buttons):
            buttons[index].setChecked(True)
        if section.items:
            self.artist_items.set_items(section.items)
            self.artist_body.setCurrentWidget(self.artist_items)
        else:
            self.artist_tracks.set_tracks(section.tracks)
            self.artist_tracks.scrollToTop()
            self.artist_body.setCurrentWidget(self.artist_tracks)

    def _show_browse_cover(self, url: str) -> None:
        url = sized(url, 544) if url else ""
        if url == self._browse_cover_url:
            return
        self._browse_cover_url = url
        self.artist_header.set_cover(None)

        def apply(pixmap: QPixmap) -> None:
            if self._browse_cover_url == url:
                self.artist_header.set_cover(pixmap)
        self.images.load(url, apply)

    def _play_browse(self, shuffle: bool) -> None:
        """«Играть» на странице исполнителя: открытый раздел треков, а если
        открыты карточки — первый раздел с треками (обычно «Популярное»)."""
        tracks = self.artist_tracks.tracks() if self.artist_body.currentWidget() is self.artist_tracks else []
        state = self._browse_stack[-1] if self._browse_stack else None
        if not tracks and state and state.artist:
            tracks = next((s.tracks for s in state.artist.sections if s.tracks), [])
        if tracks:
            name = self._browse_name()
            self.play_shuffled(tracks, name) if shuffle else self.play_list(tracks, 0, name)

    def _save_browse_album(self) -> None:
        state = self._browse_stack[-1] if self._browse_stack else None
        if not state or not state.playlist:
            return
        saved = self.library.find_remote_playlist(state.playlist.source, state.playlist.id)
        if saved is not None:   # уже есть — показать его в библиотеке
            self._open_library_card(str(saved))
            return
        self._add_to_library(state.playlist)
        self.save_album_btn.setText(IN_LIBRARY)

    # =========================================================================
    # Подключения: аккаунты площадок и синхронизация их плейлистов
    # =========================================================================

    def _account_sources(self) -> list[Source]:
        return [s for s in self.sources.values() if s.supports_account]

    def _source_title(self, name: str) -> str:
        source = self.sources.get(name)
        return source.title if source and source.title else name

    def _readonly_playlist_hint(self) -> bool:
        """Открыт синхронизированный плейлист? Тогда подсказать, где его менять."""
        synced = self.library.playlist_synced(self._playlist_id)
        if synced:
            where = "там" if synced == "spotify" else "там или в приложении на телефоне"
            self.statusBar().showMessage(f"Этот плейлист — из аккаунта {self._source_title(synced)}: убрать песню "
                                         f"можно {where}, здесь он обновится сам", 6000)
        return bool(synced)

    def _update_connection_card(self, name: str) -> None:
        source = self.sources[name]
        detail = "\n".join(filter(None, [self._sync_detail.get(name, ""), source.account_warning()]))
        self.connections_page.set_state(name, source.account, detail, busy=name in self._syncing, dead=source.login_dead)

    def _start_account_sync(self) -> None:
        """Синхронизация при запуске и потом по таймеру."""
        for source in self._account_sources():
            last = self.library.get_setting(f"last_sync_{source.name}")
            if last:
                self._sync_detail[source.name] = f"Обновлено: {time.strftime('%d.%m %H:%M', time.localtime(last))}"
            self._update_connection_card(source.name)
        self._sync_timer = QTimer(self, interval=SYNC_INTERVAL_MS)
        self._sync_timer.timeout.connect(self._sync_all)
        self._sync_timer.start()
        QTimer.singleShot(3000, self._sync_all)  # дать окну спокойно открыться

    def _sync_all(self) -> None:
        for source in self._account_sources():
            last = self.library.get_setting(f"last_sync_{source.name}") or 0
            if source.account and not 0 <= time.time() - last < source.sync_pause - 60:
                self.sync_account(source.name, quiet=True)

    def connect_account(self, name: str) -> None:
        source = self.sources[name]
        dialog = LoginDialog(source, self)
        if dialog.exec() != LoginDialog.DialogCode.Accepted or not dialog.secret:
            return
        self._login_changed(name)
        saved = self._save_secret(name, dialog.secret)
        self._sync_detail[name] = ""
        self._update_connection_card(name)
        self.statusBar().showMessage(f"{source.title}: вход выполнен ({source.account})", 5000)
        if not saved:
            QMessageBox.warning(self, "Вход не сохранится",
                                "Вход выполнен, но записать его зашифрованным не получилось, а открытым текстом "
                                "плеер его не хранит. После перезапуска придётся войти снова.\n\n"
                                "Проверь, что в системе есть связка ключей (GNOME Keyring или KWallet) и свободное место.")
        self.sync_account(name)

    def switch_account(self, name: str) -> None:
        """«Сменить аккаунт»: в одном входе (cookie браузера) бывает несколько."""
        if name in self._syncing:
            return
        self._syncing.add(name)  # пока выбираем, синхронизация не начнётся со старым аккаунтом
        self._update_connection_card(name)
        self.statusBar().showMessage("Смотрю, какие аккаунты есть в этом входе…")
        run_in_background(self.sources[name].account_choices,
                          lambda choices: self._pick_account(name, choices),
                          lambda error: self._switch_finished(name, error.split(": ", 1)[-1]))

    def _switch_finished(self, name: str, message: str = "") -> None:
        self._syncing.discard(name)
        self._update_connection_card(name)
        if message:
            self.statusBar().showMessage(message, 8000)
        else:
            self.statusBar().clearMessage()

    def _pick_account(self, name: str, choices: list[AccountChoice]) -> None:
        source = self.sources[name]
        if len(choices) < 2:
            self._switch_finished(name, "В этом входе только один аккаунт")
            return
        labels = [c.label for c in choices]
        current = next((i for i, c in enumerate(choices) if c.current), 0)
        label, ok = QInputDialog.getItem(self, f"{source.title}: аккаунт", "Чьи плейлисты показывать:",
                                         labels, current, False)
        choice = choices[labels.index(label)] if ok else None
        if choice is None or choice.current or not source.account:
            self._switch_finished(name)
            return
        run_in_background(lambda: source.choose_account(choice.id),
                          lambda secret: self._account_switched(name, secret),
                          lambda error: self._switch_finished(name, error.split(": ", 1)[-1]))

    def _save_secret(self, name: str, secret: dict) -> bool:
        """Записать вход. Зовут и из фона (площадка обновила токен), поэтому без окон."""
        try:
            self.vault.save(name, secret)
            return True
        except Exception as err:   # нет связки ключей (Linux), нет места на диске
            print(f"Вход {name} не сохранён: {type(err).__name__}: {err}")
            return False

    def _account_switched(self, name: str, secret: dict) -> None:
        self._login_changed(name)
        self._save_secret(name, secret)
        self.library.remove_synced_playlists(name)  # это были плейлисты прежнего аккаунта
        self._sync_detail[name] = ""
        self._switch_finished(name)
        self._refresh_playlists()
        self.sync_account(name)

    def show_phone_qr(self, name: str) -> None:
        """QR со входом для приложения на телефоне (player/login_transfer.py)."""
        source = self.sources[name]
        text = None  # SoundCloud: телефону нужен свой вход — окно попросит токены
        texts = {"ytmusic": ytmusic_login_text, "spotify": spotify_login_text}
        if name in texts:
            secret = self.vault.load(name)
            if not secret:
                return
            text = texts[name](secret)
        PhoneQrDialog(source, text, self).exec()

    def disconnect_account(self, name: str) -> None:
        source = self.sources[name]
        answer = QMessageBox.question(
            self, "Отключить площадку",
            f"Отключить {source.title} ({source.account})?\n\n"
            "Данные входа будут удалены с этого компьютера, а плейлисты аккаунта "
            "уберутся из меню. Скачанные треки останутся.")
        if answer != QMessageBox.StandardButton.Yes:
            return

        def done(_=None) -> None:
            if self._closing:
                return
            self._login_changed(name)
            self.vault.delete(name)
            self.library.remove_synced_playlists(name)
            self.library.set_setting(f"last_sync_{name}", None)
            self._sync_detail[name] = ""
            self._update_connection_card(name)
            self._refresh_playlists()
        # Выход может ждать, пока обновится токен. Остальное — после него: иначе обновлённый вход записался бы обратно.
        run_in_background(source.logout, done, done)

    def _login_changed(self, name: str) -> None:
        """Вошли или вышли: синхронизация, которая сейчас идёт, — уже не про этот вход."""
        self._login_changes[name] = self._login_changes.get(name, 0) + 1
        self.home_cache.drop(name)  # главная была для прежнего входа
        if name == self._home_source:
            self._home_chip = ""
            QTimer.singleShot(0, self.load_home)

    def _sync_outdated(self, name: str, login: int) -> bool:
        """Пока плейлисты грузились, вход сменили: ответ выбросить, для нового входа — начать заново."""
        if login == self._login_changes.get(name, 0):
            return False
        self._update_connection_card(name)
        self.sync_account(name)  # без входа ничего не сделает
        return True

    def sync_account(self, name: str, quiet: bool = False) -> None:
        source = self.sources[name]
        if name in self._syncing or not source.account:
            return
        self._syncing.add(name)
        self._update_connection_card(name)
        if not quiet:
            self.statusBar().showMessage(f"{source.title}: синхронизирую плейлисты…")
        login, mark = self._login_changes.get(name, 0), self.library.sync_mark()

        def load() -> tuple:
            remotes, failed = source.get_account_playlists()
            if failed and not remotes:   # SoundCloud без сети не ругается, а просто ничего не отдаёт
                raise RuntimeError("площадка не ответила — проверь интернет")
            return remotes, failed
        run_in_background(load,
                          lambda result: self._on_account_synced(name, *result, login, mark),
                          lambda error: self._on_account_sync_failed(name, error, login))

    def _on_account_synced(self, name: str, playlists: list[RemotePlaylist], failed: int,
                           login: int, mark: int) -> None:
        self._syncing.discard(name)
        if self._sync_outdated(name, login):
            return
        source = self.sources[name]
        result = self.library.sync_playlists(name, playlists, complete=failed == 0, since=mark)
        created, deleted = result.created, result.deleted
        now = time.time()
        self.library.set_setting(f"last_sync_{name}", now)
        detail = f"Обновлено: {time.strftime('%d.%m %H:%M', time.localtime(now))} • плейлистов: {len(playlists)}"
        if failed:
            detail += f" • не загрузилось: {failed}"
        self._sync_detail[name] = detail
        self._update_connection_card(name)
        # Ничего не поменялось — ничего и не перерисовываем: открытый плейлист
        # остаётся как был (прокрутка, выделение), меню слева не мигает.
        if result.changed or deleted:
            self._refresh_playlists(reload_open=self._playlist_id in result.changed)
        changes = [f"новых: {created}"] if created else []
        if result.updated:
            changes.append(f"изменилось: {result.updated}")
        if deleted:
            changes.append(f"удалено: {deleted}")
        self.statusBar().showMessage(
            f"{source.title}: плейлисты обновлены" + (f" ({', '.join(changes)})" if changes else ""), 6000)

    def _on_account_sync_failed(self, name: str, error: str, login: int) -> None:
        self._syncing.discard(name)
        if self._sync_outdated(name, login):
            return
        source = self.sources[name]
        self._sync_detail[name] = f"Не удалось обновить: {error.split(': ', 1)[-1][:160]}"
        self._update_connection_card(name)
        self.statusBar().showMessage(f"{source.title}: синхронизация не удалась — подробности в «Подключениях»", 8000)

    # =========================================================================
    # Очередь
    # =========================================================================

    def play_now(self, tracks: list[Track]) -> None:
        """Вставить после текущего и сразу играть первый (для поиска)."""
        if not tracks:
            return
        self._radio_request += 1   # радио, которое ещё подбирается, этот выбор уже не перебьёт
        new = self.queue.insert_next(tracks)
        self.play_track(self.queue.jump(self.queue.entries.index(new[0])))

    def play_list(self, tracks: list[Track], start_row: int, source: str = "") -> None:
        """Заменить очередь списком (лайки, плейлист) и играть с start_row.
        source — откуда список, для строки «Источник» над очередью."""
        if tracks and 0 <= start_row < len(tracks):
            self._radio = False
            self._radio_request += 1
            self._autoplay_play_when_ready = False
            self._queue_source = source
            self.play_track(self.queue.replace(tracks, start_row))

    def _playlist_name(self) -> str:
        return next((n for pid, n, _ in self.library.playlists() if pid == self._playlist_id), "")

    def _browse_name(self) -> str:
        """Исполнитель или альбом, открытый на его странице."""
        return self._browse_stack[-1].title if self._browse_stack else ""

    def play_shuffled(self, tracks: list[Track], source: str = "") -> None:
        """Кнопка «Перемешать» у плейлиста: включить shuffle и начать со случайного."""
        if not tracks:
            return
        self.shuffle_btn.setChecked(True)  # -> set_shuffle(True); если уже включён — ничего
        self.play_list(tracks, random.randrange(len(tracks)), source)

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
            self._radio_request += 1
            self.play_track(self.queue.jump(row))

    def queue_remove_selected(self) -> None:
        for row in reversed(self.queue_list.selected_rows()):  # с конца — номера не сдвигаются
            self.queue.remove(row)
        self._refresh_queue()

    def queue_move(self, rows: list[int], to_row: int) -> None:
        new_rows = self.queue.move(rows, to_row)
        self._refresh_queue()   # перерисует список и заранее загрузит новый «следующий»
        self.queue_list.select_rows(new_rows)

    def queue_shift_selected(self, step: int) -> None:
        """Alt+↑ / Alt+↓: сдвинуть выделенные строки на одну."""
        rows = self.queue_list.selected_rows()
        if not rows:
            return
        if step < 0 and rows[0] > 0:
            self.queue_move(rows, rows[0] - 1)
        elif step > 0 and rows[-1] < len(self.queue) - 1:
            self.queue_move(rows, rows[-1] + 2)

    def queue_clear(self) -> None:
        self.queue.clear()  # текущий трек доиграет, но дальше ничего не будет
        self._queue_source = ""
        self._radio = False
        self._radio_request += 1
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
        scroll = self.queue_list.verticalScrollBar().value()
        changed = self.queue_list.set_tracks([e.track for e in self.queue.entries], self.queue.current_row, markers=True)
        if changed and self.queue_list.count():
            self.queue_list.setCurrentRow(min(max(selected, 0), self.queue_list.count() - 1))
            self.queue_list.clearSelection()
            self.queue_list.verticalScrollBar().setValue(scroll)  # setCurrentRow прокрутил к выделенной
        if self.queue.current_row != self._queue_shown_row:  # заиграла другая — показать её
            self._queue_shown_row = self.queue.current_row
            self._scroll_queue_to_current()

        self.queue_label.setText(f"Далее • {len(self.queue)}" if len(self.queue) else "Далее")
        self.queue_source_label.setText(self._queue_source or "Очередь")
        self.queue_source_bar.setVisible(self.panel_stack.currentIndex() == 0 and len(self.queue) > 0)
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
        if nxt is None:
            # Играет последний трек — подбираем продолжение заранее, пока он
            # звучит: к его концу и список, и ссылка на следующий будут готовы.
            self._autoplay_fetch()
            return
        if nxt.id == self._prefetched or nxt == self.track:
            return
        self._prefetched = nxt.id
        self._warm_up(nxt)

    # --- Скачивание для офлайна ---------------------------------------------------

    def _download_all_button(self, header: CollectionHeader, tracks: Callable[[], list[Track]]) -> None:
        # Иконка нарисована кодом: символ ⬇ Windows рисует цветным эмодзи.
        btn = header.add_button("Скачать всё", "Скачать для прослушивания без интернета")
        btn.setIcon(icon("download", 16))
        btn.clicked.connect(lambda: self.download_tracks(tracks()))

    def download_tracks(self, tracks: list[Track]) -> None:
        added = self.downloads.enqueue(tracks)
        if not added:
            self.statusBar().showMessage("Уже скачано (или уже в очереди на скачивание).", 4000)

    def remove_downloads(self, tracks: list[Track]) -> None:
        removed = self.downloads.remove(tracks)
        self.statusBar().showMessage(f"Удалено скачанных: {removed}.", 4000)

    def cancel_downloads(self) -> None:
        left = self.downloads.cancel_all()
        self.statusBar().showMessage(f"Скачивание остановлено, осталось нескачанных: {left}.", 5000)

    def _on_download_status(self, text: str) -> None:
        self.download_label.setText(text)
        self.cancel_downloads_btn.setVisible(self.downloads.busy)
        self.download_label.setToolTip("\n".join(self.downloads.last_errors))
        if text and not self.downloads.busy:
            # Итог пачки («Скачано: 20») висит 10 с, потом исчезает.
            QTimer.singleShot(10000, lambda: self.download_label.text() == text and self.download_label.clear())

    def _on_downloads_changed(self) -> None:
        # Набор общий для всех списков — меняем его на месте и перерисовываем.
        self._offline_keys.clear()
        self._offline_keys.update(self.library.downloaded_keys())
        for lst in self._track_lists:
            lst.viewport().update()
        self._refresh_downloads()

    def _refresh_downloads(self) -> None:
        tracks = self.library.downloaded_tracks()  # свежескачанные — сверху
        self.downloads_list.set_tracks(tracks, keep_selection=True)
        header = self.downloads_header
        header.set_info("Офлайн", "Скачанное", tracks)
        if tracks:
            header.meta.setText(f"{header.meta.text()} • {fmt_size(self.library.downloads_size())} на диске")
        else:
            header.meta.setText("Пусто. Скачать: «Скачать всё» на странице плейлиста или правый клик → «Скачать».")
        self.remove_all_downloads_btn.setEnabled(bool(tracks))

    def open_downloads_folder(self) -> None:
        folder = self.downloads.folder
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def remove_all_downloads(self) -> None:
        tracks = self.library.downloaded_tracks()
        if not tracks:
            return
        answer = QMessageBox.question(
            self, "Удалить скачанное",
            f"Удалить все скачанные треки ({len(tracks)}, {fmt_size(self.library.downloads_size())})?\n\n"
            "Из лайков и плейлистов они не пропадут — просто снова будут играть через интернет.",
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.downloads.cancel_all()   # иначе то, что ещё качается, появилось бы снова
            self.downloads.delete_parts()
            self.remove_downloads(self.library.downloaded_tracks())

    # --- Радио -------------------------------------------------------------------

    def _supports_radio(self, track: Track) -> bool:
        source = type(self.sources[track.source])
        return source.get_radio is not Source.get_radio or source.get_related is not Source.get_related

    def start_radio(self, track: Track) -> None:
        """Очередь = этот трек и похожие на него; закончатся — подберутся ещё."""
        source = self.sources[track.source]
        self._run_radio(lambda: source.get_radio(track), f"Радио «{track.title}»", keep=track)

    def _start_artist_radio(self) -> None:
        state = self._browse_stack[-1] if self._browse_stack else None
        if state is None or state.artist is None:
            return
        page, source = state.artist, self.sources[state.source]
        self._run_radio(lambda: source.get_artist_radio(page), f"Радио: {page.name}")

    def _run_radio(self, fetch: Callable[[], list[Track]], title: str, keep: Track | None = None) -> None:
        self._radio_request += 1
        request = self._radio_request
        self.statusBar().showMessage(f"{title}: подбираю треки…")

        def done(tracks: list[Track]) -> None:
            if request != self._radio_request or self._closing:
                return  # пока подбирали, включили другое радио
            if not tracks:
                self.statusBar().showMessage(f"{title}: похожих треков не нашлось.", 6000)
                return
            playing = keep is not None and keep == self.track and not self.engine.finished
            if playing:
                # Этот трек уже играет — не перезапускаем его, только меняем всё, что после.
                self.queue.replace(tracks, 0)
                self._queue_source = title
                self._refresh_queue()
            else:
                self.play_list(tracks, 0, title)
            self._radio = True  # play_list сбросил — радио включаем после него
            self._autoplay_seed = None
            self.statusBar().showMessage(f"{title}: {len(tracks)} треков, дальше — без конца.", 6000)

        def failed(error: str) -> None:
            if request == self._radio_request and not self._closing:
                self.statusBar().showMessage(f"{title}: не удалось подобрать ({error}).", 8000)
        run_in_background(fetch, done, failed)

    # --- Автоплей ---------------------------------------------------------------

    def set_autoplay(self, on: bool) -> None:
        self.library.set_setting("autoplay", on)
        if on:
            self._prefetch_next()  # если уже играет последний — подобрать сразу

    def _autoplay_fetch(self, play_when_ready: bool = False) -> bool:
        """Подобрать похожие на текущий трек и дописать в конец очереди.
        True — подбор идёт (или уже шёл): ответ придёт в _on_related."""
        seed = self.track
        if not (self.autoplay_btn.isChecked() or self._radio) or seed is None or self.queue.repeat is not Repeat.OFF:
            return False  # с повтором очередь и так не кончается
        if self.queue.current is None:
            return False  # очередь очистили: к песне вне её похожие не нужны
        if self._autoplay_seed == seed.id:
            waiting = self._autoplay_waiting == seed.id   # уже спросили: ждём или ответ был и ничего не дал
            self._autoplay_play_when_ready = waiting and (play_when_ready or self._autoplay_play_when_ready)
            return waiting
        if play_when_ready:
            self._autoplay_play_when_ready = True
        self._autoplay_seed = self._autoplay_waiting = seed.id
        source = self.sources[seed.source]
        run_in_background(lambda: source.get_related(seed),
                          lambda tracks: self._on_related(seed, tracks),
                          lambda error: self._on_related_failed(seed, error))
        return True

    def _on_related(self, seed: Track, tracks: list[Track]) -> None:
        if self._closing:
            return
        mine = self._autoplay_waiting == seed.id
        if mine:
            self._autoplay_waiting = None
        silent = mine and self._autoplay_play_when_ready and self.engine.finished and not self._loading
        if all(e.track != seed for e in self.queue.entries):
            # Пока подбирали, очередь заменили (включили плейлист, поиск…) —
            # похожие на старый трек в новую очередь не нужны.
            if silent:
                self._autoplay_play_when_ready = False
                self.statusBar().showMessage("Очередь закончилась.", 5000)
            return
        known = {e.track.id for e in self.queue.entries}  # уже было в очереди — не повторяем
        fresh = [t for t in tracks if t.id not in known]
        if not fresh:
            self._autoplay_play_when_ready = False
            if tracks:  # пустой ответ — источник не умеет (локальные файлы): молчим
                self.statusBar().showMessage("Автоплей: новых похожих треков не нашлось.", 5000)
            elif silent:
                self.statusBar().showMessage("Очередь закончилась.", 5000)
            return
        self.queue.add(fresh)
        self.statusBar().showMessage(f"Автоплей: добавлено {len(fresh)} похожих на «{seed.title}».", 6000)
        if self._autoplay_play_when_ready and self.engine.finished and not self._loading:
            # Очередь успела закончиться, пока подбирали, — играем сразу.
            self._autoplay_play_when_ready = False
            self.play_track(self.queue.next(auto=True))
            return
        self._autoplay_play_when_ready = False
        self._refresh_queue()  # покажет новые треки и заранее загрузит следующий

    def _on_related_failed(self, seed: Track, error: str) -> None:
        if self._closing:
            return
        if self._autoplay_waiting != seed.id:
            return  # это был вопрос к прежней очереди
        self._autoplay_seed = self._autoplay_waiting = None  # в следующий раз попробуем снова
        self._autoplay_play_when_ready = False
        self.statusBar().showMessage(f"Автоплей: не удалось подобрать похожие ({error}).", 6000)

    def _prepare(self, track: Track) -> None:
        """Догадка, что трек сейчас включат (мышь над строкой, выделили, первый
        в поиске): заранее получить ссылку. У YouTube это ~5 с — к клику она
        чаще всего уже готова. Не больше двух догадок одновременно и только по
        трекам, ссылки на которые ещё нет, — чтобы не заваливать YouTube запросами."""
        if track == self.track or (track.source, track.id) in self._offline_keys:
            return
        source = self.sources.get(track.source)
        is_ready = getattr(source, "is_ready", None)
        video = self._wants_video(track)
        if source is None or is_ready is None or is_ready(track, video) or self._preparing >= PREPARE_LIMIT:
            return
        self._preparing += 1

        def finished(_=None) -> None:
            self._preparing -= 1
        run_in_background(lambda: source.resolve(track, video=video), finished, finished)

    def _warm_up(self, track: Track) -> None:
        if (track.source, track.id) in self._offline_keys:
            return  # скачан — ссылка не нужна
        source = self.sources[track.source]
        video = self._wants_video(track)
        run_in_background(lambda: source.resolve(track, video=video), lambda _: None, lambda _: None)

    # =========================================================================
    # Сохранение и восстановление состояния
    # =========================================================================

    def _save_queue(self) -> None:
        try:
            tracks = [e.track for e in self.queue.entries]
            if tracks != self._saved_queue:   # сменилась только играющая — тысячи песен заново не пишем
                self.library.save_queue(tracks)
                self._saved_queue = tracks
            self.library.set_setting("queue_state", {
                "current_row": self.queue.current_row,
                "shuffle": self.queue.shuffle,
                "repeat": self.queue.repeat.value,
                "source": self._queue_source,
            })
            self._save_place()   # вместе с номером песни: место от другой песни хуже, чем никакого
        except sqlite3.Error as err:   # место на диске кончилось — играть это не мешает
            print(f"Очередь не сохранена: {err}")
            self.statusBar().showMessage("На диске нет места — очередь не сохранена", 8000)

    def _save_place(self) -> None:
        if self._resume_position is not None:
            position = self._resume_position          # трек так и не запускали после старта
        elif self.engine.finished and not self._loading:
            position = 0.0                            # доиграл — в следующий раз сначала
        else:
            position = self._last_position
        self._saved_position = position
        try:
            self.library.set_setting("position", round(position, 2))
        except sqlite3.Error as err:
            print(f"Место в песне не сохранено: {err}")

    def _save_state(self) -> None:
        """При закрытии: очередь + где остановились + громкость."""
        self._save_queue()
        self.library.set_setting("volume", self.volume_slider.value())
        self.library.set_setting("queue_visible", self._panel_visible["other"])
        self.library.set_setting("queue_visible_now", self._panel_visible["now"])
        self.library.set_setting("panel_tab", self.panel_stack.currentIndex())

    def _restore_state(self) -> None:
        # Через ползунок, а не engine.volume: ползунок сразу покажет значение
        # и сам передаст его в mpv (valueChanged -> _on_volume_slider).
        self.volume_slider.setValue(self.library.get_setting("volume", 70))
        # Ползунок и так стоял на нуле — о «новом» нуле он не сообщит, и mpv играл бы на полную.
        self.engine.volume = self.volume_slider.value()
        self.equalizer = EqualizerSettings.from_dict(self.library.get_setting("equalizer"))
        self.engine.set_equalizer(self.equalizer)
        self.eq_btn.setChecked(self.equalizer.enabled)
        self.sound = SoundOptions(normalize=bool(self.library.get_setting("normalize", False)),
                                  crossfade=int(self.library.get_setting("crossfade", 0) or 0))
        self.engine.set_normalize(self.sound.normalize)
        # setHidden, а не setVisible(True): до показа окна «видимых» виджетов нет.
        self._panel_visible = {"now": bool(self.library.get_setting("queue_visible_now", True)),
                               "other": bool(self.library.get_setting("queue_visible", True))}
        self.queue_panel.setHidden(self._narrow or not self._panel_visible["other"])
        self.autoplay_btn.blockSignals(True)  # восстановление — не повод сразу подбирать
        self.autoplay_btn.setChecked(self.library.get_setting("autoplay", True))
        self.autoplay_btn.blockSignals(False)
        state = self.library.get_setting("queue_state", {})
        self._queue_source = state.get("source", "")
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
            if listened(self._resume_position or 0, self.track.duration):
                self._noted_request = self._play_request   # уже записана в прошлый раз
            self._show_track_info(self.track)
            self.time_label.setText(fmt(self._resume_position or 0))
            self.duration_label.setText(fmt(self.track.duration or 0))
            self._warm_up(self.track)  # ссылка будет готова к моменту нажатия Play
        self._refresh_queue()
        self._refresh_liked()
        self._refresh_downloads()
        self._refresh_playlists()
        self._update_like_button()
        self._show_panel_tab(self.library.get_setting("panel_tab", 0))  # текст или очередь — как было
        self.set_search_source(self.library.get_setting("search_source", self._search_source))
        home_sources = list(self.home_view.source_buttons)
        home_source = self.library.get_setting("home_source", "")
        if home_sources:
            self.set_home_source(home_source if home_source in home_sources else home_sources[0])
        self._start_account_sync()
        QTimer.singleShot(5000, self.downloads.resume)   # что не успело скачаться в прошлый раз
        # Windows выключают: closeEvent при этом не приходит.
        QApplication.instance().commitDataRequest.connect(lambda _: self._closing or self._save_state())

    # =========================================================================
    # Текст песни
    # =========================================================================

    def _ensure_lyrics(self) -> None:
        """Показать текст текущего трека. Лениво: только когда панель текста
        видна — незачем ходить в сеть за текстом, который никто не смотрит."""
        track = self.track
        if not self._lyrics_visible():
            return
        if track is None:
            self._lyrics_track = None
            self.lyrics_view.show_message("Ничего не играет")
            return
        if track == self._lyrics_track:
            return  # текст этого трека уже показан или грузится
        self._lyrics_track = track
        hit, data = self.library.cached_lyrics(track)
        if hit:
            self._show_lyrics(track, Lyrics.from_json(data) if data else None)
            return
        self.lyrics_view.show_message("Ищу текст…")
        self._fetch_lyrics(track)

    def _fetch_lyrics(self, track: Track) -> None:
        """Найти текст в сети; панель и виджет рабочего стола ждут один запрос."""
        if track in self._lyrics_loading:
            return
        self._lyrics_loading.add(track)
        source = self.sources[track.source]
        run_in_background(
            lambda: find_lyrics(track, source),
            lambda found: self._on_lyrics_found(track, found),
            lambda error: self._on_lyrics_failed(track, error),
        )

    def _ensure_desktop_lyrics(self, track: Track) -> None:
        """Текст для виджета на рабочем столе — ищем всегда, даже без панели."""
        hit, data = self.library.cached_lyrics(track)
        lyrics = Lyrics.from_json(data) if hit and data else None
        self.desktop_lyrics.set_track(track.title, track.artist, lyrics, self.library.lyrics_shift(track))
        if not hit:
            self._fetch_lyrics(track)

    def _on_lyrics_found(self, track: Track, lyrics: Lyrics | None) -> None:
        self._lyrics_loading.discard(track)
        if self._closing:
            return
        # В кэш — даже если трек уже переключили: пригодится, когда вернутся.
        self.library.save_lyrics(track, lyrics.to_json() if lyrics else None)
        if track == self._lyrics_track:
            self._show_lyrics(track, lyrics)
        if track == self.track:
            self.desktop_lyrics.set_track(track.title, track.artist, lyrics, self.library.lyrics_shift(track))
            self.desktop_lyrics.set_position(self._last_position)

    def _on_lyrics_failed(self, track: Track, error: str) -> None:
        self._lyrics_loading.discard(track)
        if track == self._lyrics_track and not self._closing:
            self.lyrics_view.show_message(f"Не удалось загрузить текст:\n{error}")
            self._lyrics_track = None  # в следующий раз попробуем снова

    def _show_lyrics(self, track: Track, lyrics: Lyrics | None) -> None:
        if lyrics is None:
            self.lyrics_view.show_message("Текст для этой песни не найден")
            return
        self.lyrics_view.set_lyrics(lyrics)
        self._apply_lyrics_shift(self.library.lyrics_shift(track))
        if track == self.track:
            self.lyrics_view.set_position(self._resume_position or self._last_position)

    def _seek_from_lyrics(self, seconds: float) -> None:
        """Клик по строке текста — перемотка к ней (как на сайте)."""
        if self.track is None or self._loading:
            return
        if self._resume_position is not None or self.engine.finished:
            self.play_track(self.track, start=seconds)  # ещё не играл после запуска / доиграл
        else:
            self._seek_to(seconds)

    # =========================================================================
    # Воспроизведение
    # =========================================================================

    def _show_track_info(self, track: Track) -> None:
        self.title_label.setText(track.title)
        self.artist_label.setText(track.artist)
        self.artist_label.set_link_enabled(bool(track.artist) and self._supports_artists(track))
        self.setWindowTitle(f"{track.title} — Music Player")
        self._ensure_lyrics()
        self._ensure_desktop_lyrics(track)
        self._show_now_playing_cover(track)
        self._show_large_cover(track)
        self.now_btn.setEnabled(True)
        self._update_video_button()
        self._show_video_state()
        if self.tray is not None:
            self.tray.set_track(track.title, track.artist)
        if self.mini is not None:
            self.mini.set_track(track.title, track.artist)
            self._load_mini_cover(track)
        self.system_media.set_track(track.title, track.artist, track.album, track.thumbnail)

    def _show_now_playing_cover(self, track: Track) -> None:
        self.cover_label.setPixmap(placeholder(NOW_PLAYING_ICON))
        if not track.thumbnail:
            return
        url = sized(track.thumbnail, 226)  # крупнее 48 точек — для чёткости на больших экранах

        def apply(pixmap: QPixmap) -> None:
            if self.track is track:  # пока грузилось, могли переключить трек
                ratio = self.devicePixelRatioF()
                pm = scaled(pixmap, round(NOW_PLAYING_ICON * ratio))
                pm.setDevicePixelRatio(ratio)
                self.cover_label.setPixmap(pm)
        self.images.load(url, apply)

    def _show_large_cover(self, track: Track) -> None:
        self.now_page.cover.set_pixmap(None)

        def apply(pixmap: QPixmap) -> None:
            if self.track is track:
                self.now_page.cover.set_pixmap(pixmap)
        self.images.load_large(track.thumbnail, apply)

    def play_track(self, track: Track, start: float | None = None, offline: bool = True,
                   crossfade: bool = False, again: bool = False) -> None:
        """Получить поток (в фоне — это может идти в сеть) и начать играть.
        offline=False — не брать скачанный файл (повтор после ошибки: вдруг он битый).
        again — та же песня ещё раз после сбоя: нажатая тем временем пауза остаётся в силе."""
        # Продолжение той же песни (сбой, пропал звук, перезапуск) — не новое прослушивание.
        noted = self._noted_request == self._play_request and track == self.track \
            and (again or self._resume_position is not None)
        if not again:
            self._pause_wanted = False
            self._autoplay_seed = None   # ту же последнюю песню включили снова — подберём похожие снова
        self.track = track
        self._song_length = 0.0
        self._resume_position = None
        self._last_position = start or 0.0
        self._seek_target = None
        if not self._loading:
            self._was_paused = self.engine.paused
        self._play_request += 1
        self._last_reason = ""
        if noted:
            self._noted_request = self._play_request
        request = self._play_request
        self._loading = True
        self._update_play_icon(False)
        self._video_loaded = None

        self._show_track_info(track)
        self._update_like_button()
        self.statusBar().showMessage("Загрузка…")
        self._refresh_queue()

        self._show_video_state()
        source = self.sources[track.source]
        video = self._wants_video(track)
        # Скачан — играем с диска: без сети и без ~5 с ожидания ссылки. Клип —
        # всё равно из сети: скачиваем только звук.
        path = self.library.download_path(track) if offline and not video else None

        def load() -> Stream | None:
            if request != self._play_request:
                return None   # пока ждали свободный поток, выбрали другую: эта уже не нужна
            return Stream(uri=str(path)) if path else source.resolve(track, video=video)
        run_in_background(
            load,
            lambda stream: self._on_resolved(request, stream, start, crossfade),
            lambda error: self._on_resolve_failed(request, error),
        )

    def _on_resolved(self, request: int, stream: Stream, start: float | None, crossfade: bool = False) -> None:
        if request != self._play_request or self._closing:
            return  # пользователь уже выбрал другой трек (или закрыл окно)
        self._loading = False
        if stream.video and not self._video_mode:
            # Клип выключили, пока он грузился: играем из того же ответа только звук.
            stream = Stream(uri=stream.audio_uri or stream.uri, headers=stream.headers)
        if self._pause_wanted:
            self.engine.set_paused(True)   # до запуска: чтобы не прозвучало ни мгновения
        if crossfade:
            self.engine.crossfade(stream, self.sound.crossfade)  # сам сыграет обычно, если старый уже доиграл
        else:
            self.engine.play(stream, start=start)
        self._engine_serial = self.engine.serial
        self._video_loaded = self.track if stream.video else None
        self._show_video_state()
        if self.engine.paused and not self._pause_wanted:
            self.engine.toggle_pause()
        self.statusBar().clearMessage()
        if self._video_mode and not stream.video:
            self._add_video()  # видео включили, пока грузился один звук

    def _on_resolve_failed(self, request: int, error: str) -> None:
        if request != self._play_request or self._closing:
            return
        self.engine.stop()   # прежняя песня ещё звучит, а на экране уже эта
        self._loading = False
        self._show_video_state()
        if error.startswith("NotFound: "):   # сеть есть, песни нет: повторять незачем
            self._advance("error")
            self.statusBar().showMessage(error.split(": ", 1)[1], 10000)
            return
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
        if self.track and not self._loading and not self.engine.finished and position and position > RESTART_AFTER:
            self._seek_to(0)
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
            self._pause_loading(not self._pause_wanted)
        elif self._resume_position is not None:
            self.play_track(self.track, start=self._resume_position)  # продолжить после перезапуска
        elif self.engine.finished:
            self.play_track(self.track)  # доиграл — начинаем заново
        else:
            self.engine.toggle_pause()

    def _pause_loading(self, on: bool) -> None:
        """Пауза, пока песня грузится: прежняя замолкает сразу, новая откроется, но не заиграет."""
        self._pause_wanted = on
        if not self.engine.finished and (on or not self._was_paused):   # прежнюю, стоявшую на паузе, не включаем
            self.engine.set_paused(on)
        self._update_play_icon(on)

    def _seek_to(self, seconds: float) -> None:
        self._last_position = self._seek_target = seconds   # перемотали к самому концу — это не обрыв связи
        self.engine.seek_to(seconds)

    def seek_relative(self, seconds: float) -> None:
        if self.track is not None and not self.engine.finished:
            if not self._loading:
                self._last_position = self._seek_target = max(0.0, self._last_position + seconds)
            self.engine.seek(seconds)

    def _on_position_released(self) -> None:
        # Срабатывает и после перетаскивания ручки, и после простого клика:
        # JumpSlider ставит ручку в точку клика и ведёт себя как «нажал-отпустил».
        seconds = self.position_slider.value() / 1000
        if self._loading:
            self.engine.seek_to(seconds)
        elif self._resume_position is not None or self.engine.finished:
            # Ничего не играет: ждём сеть, нет звука, очередь кончилась. Play начнёт отсюда.
            if self._resume_position is None and self._last_reason == "eof":
                self._noted_request = -1   # доиграла и запускается снова — новое прослушивание
            self._resume_position = self._last_position = seconds
            self.time_label.setText(fmt(seconds))
        else:
            self._seek_to(seconds)

    def _on_volume_slider(self, value: int) -> None:
        self.engine.volume = value

    def closeEvent(self, event) -> None:
        if self.tray is not None and not self._quitting and self.tray.close_to_tray_action.isChecked():
            # Крестик — прячем в трей, музыка играет дальше.
            event.ignore()
            self.hide()
            if not self.library.get_setting("tray_hint_shown", False):
                self.tray.showMessage("Music Player", "Плеер продолжает играть здесь. "
                                      "Выйти совсем — правый клик по значку → «Выход».")
                self.library.set_setting("tray_hint_shown", True)
            return
        # Сначала сохраняем (нужна позиция из ещё живого mpv), потом гасим mpv,
        # чтобы его поток не слал сигналы в удалённое окно. Запоздалые фоновые
        # ответы игнорируются по флагу _closing.
        try:
            self._save_state()
            self._hide_mini()  # заодно запомнит, где стоял мини-плеер
        except sqlite3.Error as err:   # нет места на диске — это не повод не закрыться
            print(f"Состояние не сохранено: {err}")
        self._closing = True
        self.downloads.close()
        self.media_keys.unregister()
        self.system_media.close()
        self.desktop_lyrics.clear()
        if self.tray is not None:
            self.tray.hide()  # иначе значок «висит» у часов, пока на него не наведут мышь
        self.engine.close()
        super().closeEvent(event)
        QApplication.instance().quit()  # см. setQuitOnLastWindowClosed в _setup_tray
