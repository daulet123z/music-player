"""Общий интерфейс источника музыки.

Плеер не знает, откуда берутся треки (диск, YouTube Music, ...).
Он работает только с Track, Stream и Source. Новый источник = новый
класс-наследник Source, плеер при этом не меняется.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterable

if TYPE_CHECKING:  # только для подсказок типов: lyrics сам импортирует sources
    from ..lyrics import Lyrics


@dataclass(frozen=True)
class Track:
    """Описание трека — лёгкое и долговечное, его можно хранить в очереди.

    source — имя источника ("local", "ytmusic"), чтобы знать, кого просить сыграть.
    id     — идентификатор внутри источника: путь к файлу, videoId и т.п.
    Ссылки на поток здесь НЕТ: у онлайн-источников она протухает через несколько
    часов, поэтому её получают прямо перед игрой (Source.resolve).
    """
    source: str
    id: str
    title: str
    artist: str = ""
    album: str = ""
    duration: float | None = None  # секунды, если источник знает заранее
    kind: str = "song"             # "song" или "video" (загруженное видео: ремиксы, каверы...)
    thumbnail: str = ""            # URL обложки (самой крупной из доступных), "" — нет
    # Исполнители со ссылкой на их страницу: ((имя, id в источнике), ...).
    # artist выше — то, что показываем; здесь — куда вести по клику на имя.
    # Пусто — источник не знает id (старые записи, локальные файлы): тогда
    # исполнителя ищем по имени. В сравнении треков не участвует: трек из
    # поиска и тот же трек из базы — один и тот же трек.
    artists: tuple[tuple[str, str], ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class BrowseItem:
    """Карточка: альбом, плейлист, исполнитель, а на главной — ещё и песня."""
    kind: str        # "album", "playlist", "artist" или "track" (тогда сама песня — в поле track)
    id: str          # для album/playlist — то, что понимает Source.get_playlist; для artist — Source.get_artist
    title: str
    subtitle: str = ""
    thumbnail: str = ""
    track: Track | None = None


@dataclass(frozen=True)
class HomeRow:
    """Ряд главной страницы: «Послушать ещё раз» и карточки."""
    title: str
    items: list[BrowseItem] = field(default_factory=list)


def unique_items(items: Iterable[BrowseItem | None]) -> list[BrowseItem]:
    """Без пустых и без повторов: площадки бывает присылают одну карточку много раз."""
    found: dict[tuple[str, str], BrowseItem] = {}
    for item in items:
        if item:
            found.setdefault((item.kind, item.id), item)   # первая — обычно самая полная
    return list(found.values())


@dataclass(frozen=True)
class HomePage:
    """Главная страница площадки — та же, что на её сайте."""
    source: str
    rows: list[HomeRow] = field(default_factory=list)
    chips: list[tuple[str, str]] = field(default_factory=list)  # («Тренировка», параметр для get_home)
    personal: bool = False   # для вошедшего аккаунта; False — общая, как у гостя


@dataclass(frozen=True)
class ArtistSection:
    """Раздел страницы исполнителя: либо треки, либо карточки."""
    title: str                              # «Популярное», «Альбомы»...
    tracks: list[Track] = field(default_factory=list)
    items: list[BrowseItem] = field(default_factory=list)


@dataclass(frozen=True)
class ArtistPage:
    source: str
    id: str
    name: str
    thumbnail: str = ""
    about: str = ""       # «190K подписчиков» и т.п.
    kind: str = "Исполнитель"  # или «Канал» — у YouTube загрузивший видео не всегда исполнитель
    sections: list[ArtistSection] = field(default_factory=list)
    radio_id: str = ""    # готовое радио исполнителя у площадки (YouTube Music: RDEM…), "" — нет


def split_artist_names(text: str) -> list[str]:
    """«YASMI, MACAN feat. Скриптонит» -> три имени — для старых записей без id."""
    parts = re.split(r",\s*|\s+&\s+|\s+(?:feat\.?|ft\.?|x)\s+", text, flags=re.IGNORECASE)
    return [p.strip() for p in parts if p.strip()]


@dataclass(frozen=True)
class Stream:
    """То, что можно отдать движку: адрес + HTTP-заголовки (для онлайн-потоков).

    video=True — в uri есть картинка. У YouTube картинка и звук отдаются
    раздельно: тогда звук лежит в audio_uri, и mpv играет их вместе.
    """
    uri: str
    headers: dict[str, str] = field(default_factory=dict)
    video: bool = False
    audio_uri: str = ""


@dataclass(frozen=True)
class RemotePlaylist:
    """Плейлист, загруженный из источника (например, с YouTube Music)."""
    source: str
    id: str
    title: str
    tracks: list[Track]
    skipped: int = 0  # сколько треков пропущено (удалены, недоступны в регионе...)
    # Плейлист аккаунта: можно ли менять его состав. В библиотеке аккаунта лежат
    # и чужие плейлисты (сохранённые, лайкнутые) — в них площадка писать не даст.
    editable: bool = True
    owner: str = ""   # id владельца на площадке, если источник его знает


@dataclass(frozen=True)
class AccountChoice:
    """Один из аккаунтов, доступных с тем же входом (в браузере их может быть несколько)."""
    id: str
    label: str        # «Даулет (@handle) — плейлистов: 21»
    current: bool = False


@dataclass(frozen=True)
class Link:
    """Что открыть по ссылке (кнопка «Поделиться» в приложении площадки)."""
    kind: str                  # "track" | "playlist" | "artist"
    source: str
    id: str                    # id трека / плейлиста (как для get_playlist) / исполнителя
    title: str = ""
    track: Track | None = None  # для kind == "track" — сам трек, сразу можно играть


def tracks_word(n: int) -> str:
    """1 трек, 2 трека, 5 треков — русские окончания."""
    if n % 10 == 1 and n % 100 != 11:
        return "трек"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "трека"
    return "треков"


# Как yt-dlp качать, если сеть моргнула. Сам он без этого не повторяет ни разу, а без пауз
# сжёг бы все попытки за полсекунды.
def _pause(attempt: int) -> int:
    return min(attempt + 1, 5)


RETRIES = {"retries": 10, "fragment_retries": 10, "retry_sleep_functions": {"http": _pause, "fragment": _pause}}

TRACK_KINDS = ("songs", "videos")   # виды поиска, которые находят песни, а не карточки


class Source(ABC):
    name: str  # совпадает с Track.source

    @abstractmethod
    def resolve(self, track: Track, video: bool = False) -> Stream:
        """Получить поток для трека. Может идти в сеть и занимать секунды —
        поэтому в GUI вызывается только из фонового потока.

        video=True — нужен поток с картинкой (если у трека она есть). Источник
        без видео может просто вернуть звук: окно поймёт по Stream.video."""

    def has_video(self, track: Track) -> bool:
        """Есть ли у трека клип, который стоит показывать."""
        return False

    def track_url(self, track: Track) -> str:
        """Страница трека на сайте площадки — открыть в её приложении или в браузере.
        Сеть — только из фона. "" — такой страницы нет."""
        return ""

    def forget(self, track: Track) -> None:
        """Забыть закэшированный поток трека (если источник кэширует): он
        оказался нерабочим, следующий resolve должен получить свежий.
        По умолчанию кэша нет — и забывать нечего."""

    def get_lyrics(self, track: Track) -> Lyrics | None:
        """Текст песни от самого источника (если умеет). Сеть — только из фона.
        По умолчанию нет: тогда текст ищется только во внешней базе (LRCLIB)."""
        return None

    def can_download(self, track: Track) -> bool:
        """Можно ли скачать трек для офлайна. Локальные файлы и так на диске."""
        return False

    def download(self, track: Track, folder: Path, progress: Callable[[float], None]) -> Path:
        """Скачать звук трека в folder и вернуть путь к файлу. progress(0..1)
        вызывается по ходу — из того же фонового потока. Долго — только из фона."""
        raise NotImplementedError(f"Источник {self.name} не умеет скачивать")

    def get_related(self, track: Track, limit: int = 20) -> list[Track]:
        """Похожие треки — для автоплея, когда очередь закончилась.
        Сам track в ответ не входит. Сеть — только из фона. По умолчанию — нет."""
        return []

    def get_radio(self, track: Track, limit: int = 50) -> list[Track]:
        """Радио по треку: сам трек первым, за ним похожие. Сеть — только из фона.
        По умолчанию — из тех же похожих, что и автоплей."""
        return [track] + self.get_related(track, limit)

    def get_artist_radio(self, page: ArtistPage, limit: int = 100) -> list[Track]:
        """Радио исполнителя: его песни вперемешку с похожими. Сеть — только из фона.
        По умолчанию — радио по его самому популярному треку."""
        top = next((s.tracks[0] for s in page.sections if s.tracks), None)
        return self.get_radio(top, limit) if top else []

    def search(self, query: str, limit: int = 20) -> list[Track]:
        """Поиск. Не все источники умеют искать — по умолчанию нет."""
        raise NotImplementedError(f"Источник {self.name} не поддерживает поиск")

    # Фильтры поиска: (вид, название кнопки). Виды из TRACK_KINDS дают песни, остальные — карточки.
    search_kinds: tuple[tuple[str, str], ...] = ()

    def search_kind(self, query: str, kind: str) -> list[Track] | list[BrowseItem]:
        """Поиск с фильтром: только композиции, только плейлисты… Сеть — только из фона."""
        raise NotImplementedError(f"Источник {self.name} не умеет искать по виду")

    def search_collections(self, query: str) -> list[BrowseItem]:
        """Исполнители и альбомы по запросу — карточки над найденными треками.
        Сеть — только из фона. По умолчанию — нет."""
        return []

    def get_playlist(self, ref: str) -> RemotePlaylist:
        """Загрузить плейлист (или альбом) по ссылке или id. Медленно (сеть) — только из фона."""
        raise NotImplementedError(f"Источник {self.name} не поддерживает плейлисты")

    def open_link(self, url: str) -> Link | None:
        """Ссылка этой площадки -> что по ней открыть; None — ссылка не наша.
        Ссылка наша, но непонятная или недоступная — исключение с понятным текстом.
        Может ходить в сеть — только из фона."""
        return None

    # --- Главная ---------------------------------------------------------------------

    def get_home(self, chip: str = "") -> HomePage:
        """Главная площадки. chip — параметр одной из кнопок HomePage.chips. Сеть — только из фона."""
        raise NotImplementedError(f"У источника {self.name} нет главной страницы")

    def prepare_home(self, library: Any) -> None:
        """Взять из библиотеки то, что нужно для своих рядов главной. Зовут перед local_home
        и get_home из потока базы: в другом к ней обращаться нельзя."""

    def local_home(self) -> HomePage | None:
        """То, что можно показать до ответа сети; None — нечего."""
        return None

    # --- Исполнители ---------------------------------------------------------------

    supports_artists = False
    # Страницы исполнителей берём у другой площадки (Spotify — у YouTube Music):
    # её имя. Там исполнителя ищем по имени — id у каждой площадки свои.
    artist_source = ""

    def get_artist(self, artist_id: str, name: str = "") -> ArtistPage:
        """Страница исполнителя: популярное, альбомы, похожие... Сеть — только из фона.
        name — имя, по которому кликнули (подсказка, если id ведёт не туда)."""
        raise NotImplementedError(f"Источник {self.name} не умеет показывать исполнителей")

    def find_artist(self, name: str) -> str | None:
        """id исполнителя по имени (для треков, у которых id не сохранён)."""
        return None

    # --- Аккаунт (страница «Подключения») ---------------------------------------
    # Источник с аккаунтом умеет войти по данным из браузера и отдать плейлисты
    # пользователя. Сами данные входа хранит не источник, а окно — в
    # зашифрованном хранилище (vault.py): источник лишь превращает введённый
    # текст в словарь `secret` и умеет восстановиться из него при запуске.

    supports_account = False
    # Сколько секунд после обновления не обновлять плейлисты самим (0 — можно всегда).
    sync_pause = 0
    title = ""                     # название площадки для людей: «YouTube Music»
    # Данные входа поменялись сами (например, обновился токен) — их надо
    # пересохранить. Окно подставляет сюда запись в хранилище. Вызывается из фона.
    secret_changed: Callable[[dict], None] | None = None

    @property
    def account(self) -> str:
        """Имя вошедшего аккаунта; "" — вход не выполнен."""
        return ""

    def login(self, text: str) -> dict:
        """Войти по тексту, вставленному пользователем (заголовки запроса / cookie).
        Проверяет вход запросом в сеть — только из фона. Вернуть secret для
        хранилища; при неудаче — исключение с понятным текстом."""
        raise NotImplementedError(f"Источник {self.name} не поддерживает вход")

    def restore_login(self, secret: dict) -> None:
        """Восстановить вход из сохранённого secret (без сети)."""

    def account_warning(self) -> str:
        """Что-то не так со входом (скоро истечёт, устарел) — строка для карточки."""
        return ""

    @property
    def login_dead(self) -> bool:
        """Вход сохранён, но площадка его больше не принимает — надо войти заново.
        Узнаём по ответам на запросы: сразу после запуска ещё неизвестно (False)."""
        return False

    def logout(self) -> None:
        """Забыть вход (сам secret удаляет окно)."""

    supports_account_choice = False  # с одним входом доступны несколько аккаунтов

    def account_choices(self) -> list[AccountChoice]:
        """Аккаунты, доступные с текущим входом. Сеть — только из фона."""
        return []

    def choose_account(self, choice_id: str) -> dict:
        """Перейти на другой аккаунт того же входа. Вернуть новый secret для
        хранилища. Сеть — только из фона."""
        raise NotImplementedError(f"В {self.title or self.name} выбирать аккаунт нельзя")

    def add_to_account_playlist(self, remote_id: str, tracks: list[Track]) -> None:
        """Добавить треки в плейлист аккаунта НА ПЛОЩАДКЕ (remote_id — как при
        синхронизации; «Понравившиеся» — лайк). Иначе следующая синхронизация
        стёрла бы песню, добавленную только у нас. Сеть — только из фона."""
        raise NotImplementedError(f"В плейлисты {self.title or self.name} добавлять пока нельзя")

    def remove_from_account_playlist(self, remote_id: str, items: list[tuple[Track, int]]) -> None:
        """Убрать треки из плейлиста аккаунта НА ПЛОЩАДКЕ. items — (трек, какое
        это по счёту вхождение этого трека в плейлисте, с нуля): одна песня
        может стоять дважды, убрать надо именно ту. «Понравившиеся» — снять лайк."""
        raise NotImplementedError(f"Из плейлистов {self.title or self.name} убирать пока нельзя")

    def get_account_playlists(self) -> tuple[list[RemotePlaylist], int]:
        """Все плейлисты аккаунта вместе с треками + сколько не удалось загрузить.
        Долго (сеть) — только из фона."""
        return [], 0
