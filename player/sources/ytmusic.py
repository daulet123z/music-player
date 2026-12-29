"""Источник: YouTube Music (поиск — без входа; плейлисты аккаунта — со входом).

Две неофициальные библиотеки, у каждой своя роль:
  ytmusicapi — поиск и метаданные (название, исполнитель, длительность);
  yt-dlp     — по videoId достаёт прямую ссылку на аудиопоток.
yt-dlp для YouTube нужен JS-движок Deno (libs/deno.exe) — он решает
JS-«задачки», которыми YouTube защищает ссылки. Отсюда ~3–5 с на resolve.
"""
from __future__ import annotations

import locale
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

import requests
from ytmusicapi import YTMusic
from ytmusicapi.helpers import initialize_headers

from ..lyrics import LyricLine, Lyrics, plain_lines
from .base import AccountChoice, ArtistPage, ArtistSection, BrowseItem, HomePage, HomeRow, Link, RETRIES, RemotePlaylist, \
    Source, Stream, TRACK_KINDS, Track, tracks_word, unique_items

WATCH_URL = "https://music.youtube.com/watch?v={}"
# Видео не выше 720p (экономим трафик: окно клипа обычно небольшое). H.264
# (avc1) — первым: его декодирует видеокарта почти любого компьютера.
VIDEO_FORMAT = ("bestvideo[height<=720][vcodec^=avc1]+bestaudio/"
                "bestvideo[height<=720]+bestaudio/best[height<=720]/best")


# YouTube случайно отказывает целым «сеансам» yt-dlp: в таком сеансе на все
# ссылки отвечает 403 (особенно без JS-движка, то есть на телефоне, — примерно
# каждому третьему). Лечится новым сеансом; столько сеансов пробуем подряд.
LINK_ATTEMPTS = 4


def parse_playlist_id(text: str) -> str:
    """Достать id плейлиста из того, что вставил пользователь.

    Подходят: ссылка music.youtube.com/playlist?list=..., ссылка youtube.com
    (в том числе watch?v=...&list=...), «голый» id. Префикс VL (так id выглядит
    внутри YouTube Music) отрезаем — ytmusicapi добавит его сам.
    """
    text = text.strip()
    if "://" in text or text.startswith(("music.youtube", "youtube", "www.", "youtu.be")):
        url = urlparse(text if "://" in text else "https://" + text)
        ids = parse_qs(url.query).get("list")
        if not ids:
            raise ValueError("В ссылке нет id плейлиста (параметра list=)")
        text = ids[0]
    if text.startswith("VL"):
        text = text[2:]
    if not text or not all(c.isalnum() or c in "-_" for c in text):
        raise ValueError(f"Не похоже на id плейлиста: {text!r}")
    return text


def artist_refs(item: dict) -> tuple[tuple[str, str], ...]:
    """Исполнители из ответа ytmusicapi со ссылками: ((имя, channelId), ...).
    У части записей id нет (просто подпись) — такие пропускаем."""
    return tuple((a["name"].strip(), a["id"]) for a in item.get("artists") or []
                 if a.get("id") and (a.get("name") or "").strip())


ALBUM_TYPES = {"Album": "Альбом", "Single": "Сингл", "EP": "EP"}


def album_subtitle(item: dict) -> str:
    """«Альбом • 2024 • MACAN» — подпись карточки альбома в поиске."""
    names = ", ".join(a.get("name", "") for a in item.get("artists") or [] if a.get("name"))
    parts = (ALBUM_TYPES.get(item.get("type") or "", item.get("type") or "Альбом"), str(item.get("year") or ""), names)
    return " • ".join(p for p in parts if p)


def count_words(text: str, word: str) -> str:
    """«190K» -> «190K подписчиков»; пусто — пусто."""
    return f"{text} {word}" if text else ""


def clean_author(name: str) -> str:
    """Каналы-«песни» YouTube называются «Исполнитель - Topic» — хвост убираем."""
    name = name.strip()
    return name[: -len(" - Topic")].strip() if name.endswith(" - Topic") else name


def parse_length(text: str) -> float | None:
    """"2:37" -> 157.0, "1:02:03" -> 3723.0; непонятное -> None."""
    try:
        parts = [int(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    if not 1 <= len(parts) <= 3:
        return None
    seconds = 0
    for p in parts:
        seconds = seconds * 60 + p
    return float(seconds)


HOME_ROWS = 12   # рядов на главной: дальше их всё равно не листают
LIKED_ID = "LM"  # «Понравившаяся музыка» аккаунта — тоже плейлист, со своим id
# Служебные «плейлисты» библиотеки, которые нечем играть: эпизоды подкастов «на потом».
SKIP_LIBRARY_IDS = {"SE"}
MAX_LOGINS = 10  # больше аккаунтов сразу браузер и не держит


class LoginError(Exception):
    """Вход не удался — текст можно показывать пользователю как есть."""


@dataclass(frozen=True)
class _Login:
    """Один из аккаунтов Google, в которые вошли в браузере. Cookie у них общие,
    отличаются номером (заголовок x-goog-authuser: 0 — первый)."""
    index: str
    name: str
    handle: str
    channel: str      # id канала — по нему видно, чей плейлист
    client: YTMusic

    @property
    def label(self) -> str:
        return f"{self.name} ({self.handle})" if self.handle else self.name


# Из скопированного берём только то, что относится ко входу. Остальное
# (User-Agent, версия клиента...) — стандартное от ytmusicapi: например,
# User-Agent из DevTools с эмуляцией телефона заставил бы YouTube отвечать
# мобильной разметкой, которую ytmusicapi не разбирает.
_KEEP_HEADERS = {"cookie", "x-goog-authuser", "x-goog-visitor-id", "x-goog-pageid"}
_HEADER_NAME = re.compile(r":?[A-Za-z][A-Za-z0-9-]*")


def _headers_from_curl(text: str) -> dict[str, str]:
    """Chrome «Копировать как cURL»: bash (-H 'имя: значение') или cmd (-H ^"…^").
    Cookie Chrome кладёт отдельно: -b '…'."""
    headers: dict[str, str] = {}
    pattern = re.compile(r"""(-H|--header|-b|--cookie)\s+(?:\$?'((?:[^'\\]|\\.)*)'|\^"(.*?)\^"(?=\s|$))""", re.S)
    for flag, bash_value, cmd_value in pattern.findall(text):
        value = bash_value if bash_value else re.sub(r"\^(.)", r"\1", cmd_value)
        if flag in ("-b", "--cookie"):
            headers["cookie"] = value
        elif ":" in value:
            name, _, val = value.partition(":")
            headers[name.strip().lower()] = val.strip()
    return headers


def _headers_from_lines(lines: list[str]) -> dict[str, str]:
    """Заголовки, скопированные как текст. Понимает:
    - «имя: значение» (Firefox Raw, «Copy request headers»);
    - «имя<Tab>значение»;
    - имя и значение на соседних строках (выделение мышью в DevTools Chrome);
    - перенос длинного значения на следующую строку (Authorization и т.п.)."""
    headers: dict[str, str] = {}
    pending = ""   # прочитали имя — следующая строка его значение
    last = ""
    for line in lines:
        if pending:
            headers[pending] = line
            last, pending = pending, ""
            continue
        if "\t" in line:
            name, _, value = line.partition("\t")
        elif ": " in line and _HEADER_NAME.fullmatch(line.split(": ", 1)[0]):
            name, _, value = line.partition(": ")
        elif _HEADER_NAME.fullmatch(line.rstrip(":")):
            pending = line.rstrip(":").lower()
            continue
        elif last:
            headers[last] += " " + line  # продолжение длинного значения
            continue
        else:
            continue
        last = name.strip().lower()
        headers[last] = value.strip()
    return headers


def parse_login_text(text: str) -> dict[str, str]:
    """Превратить вставленное пользователем в заголовки для ytmusicapi.

    Принимает заголовки запроса к music.youtube.com в любом виде, в каком их
    отдаёт DevTools (cURL, «имя: значение», выделенный мышью блок), или
    только значение cookie («a=1; b=2; ...»).

    Главное в cookie — __Secure-3PAPISID: из него ytmusicapi на каждый запрос
    сам вычисляет подпись (заголовок authorization: SAPISIDHASH ...).
    """
    text = text.strip()
    if not text:
        raise LoginError("Вставь заголовки запроса или cookie")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if text.lower().startswith("curl"):
        parsed = _headers_from_curl(text)
    elif len(lines) > 1:
        parsed = _headers_from_lines(lines)
    else:
        parsed = {"cookie": text.strip("'\"").removeprefix("cookie:").removeprefix("Cookie:").strip()}
    if "cookie" not in parsed:
        raise LoginError("В скопированном нет cookie. Похоже, Chrome показал «предварительные "
                         "заголовки» — нажми на сайте «Библиотека» при открытой панели и возьми новый запрос browse")

    headers = dict(initialize_headers())
    headers = {k.lower(): v for k, v in headers.items()}
    headers.update({k: v for k, v in parsed.items() if k in _KEEP_HEADERS})
    # Номер аккаунта в браузере (0 — первый). Без него ytmusicapi не работает.
    headers.setdefault("x-goog-authuser", "0")
    if "__Secure-3PAPISID=" not in headers["cookie"]:
        raise LoginError("В cookie нет __Secure-3PAPISID. Скопируй запрос со страницы "
                         "music.youtube.com, на которой ты вошёл в аккаунт")
    headers.setdefault("origin", "https://music.youtube.com")
    # ytmusicapi узнаёт вход «через браузер» по слову SAPISIDHASH в authorization.
    # Значение не важно — настоящую подпись он сам считает на каждый запрос.
    headers["authorization"] = "SAPISIDHASH 0_0"
    return headers


def reset_numeric_locale() -> None:
    """libmpv требует LC_NUMERIC="C" (точка как разделитель дробей).
    YTMusic() при создании переключает локаль всего процесса — возвращаем."""
    locale.setlocale(locale.LC_NUMERIC, "C")


def _logged_in(response: dict) -> bool | None:
    """Считает ли YouTube запрос сделанным со входом. С умершими cookie он не
    отвечает ошибкой, а молча отдаёт страницу гостя: библиотека «пустая»,
    главная — общая. None — в этом ответе не сказано."""
    if not isinstance(response, dict):
        return None
    for group in (response.get("responseContext") or {}).get("serviceTrackingParams") or []:
        for param in group.get("params") or []:
            if param.get("key") == "logged_in":
                return param.get("value") == "1"
    return None


class _AccountYT(YTMusic):
    """Клиент со входом: по каждому ответу замечает, жив ли ещё вход."""
    signed_out = False

    def _send_request(self, endpoint, body, additionalParams="", **kwargs):  # noqa: N803 — имя из ytmusicapi
        try:
            response = super()._send_request(endpoint, body, additionalParams, **kwargs)
        except requests.RequestException as err:
            raise requests.ConnectionError(NO_CONNECTION) from err
        logged_in = _logged_in(response)
        if logged_in is not None:
            self.signed_out = not logged_in
        return response


NO_CONNECTION = "Нет связи с YouTube Music — попробуй ещё раз"
DEAD_LOGIN = "Вход в YouTube Music больше не действует — войди заново"
# В подписи карточки рядом с исполнителем стоит «4 млн просмотров» — это не исполнитель.
_VIEWS = re.compile(r"^\d.*(просмотр|прослушив|views|plays)", re.IGNORECASE)


class YouTubeMusicSource(Source):
    name = "ytmusic"
    title = "YouTube Music"
    supports_account = True
    supports_account_choice = True

    def __init__(self) -> None:
        # Язык оставляем английским: ytmusicapi разбирает ответы по служебным
        # словам интерфейса, и с английским он работает надёжнее всего.
        self._yt = YTMusic()
        reset_numeric_locale()
        # Кэш ссылок: videoId -> (Stream, когда протухнет). Повторное
        # воспроизведение того же трека не ждёт yt-dlp ещё 5 секунд.
        self._cache: dict[tuple[str, bool], tuple[Stream, float]] = {}
        self._inflight: dict[tuple[str, bool], Future] = {}  # (videoId, видео?) -> «результат, который ещё грузится»
        self._lock = threading.Lock()  # resolve может идти из нескольких потоков
        # Свободные сеансы yt-dlp — для звука (False) и для клипа (True): создавать новый
        # на каждый трек — лишние ~2 с (он заново готовит JS-плеер YouTube). Один на все
        # потоки нельзя: YoutubeDL не рассчитан на параллельные вызовы, — поэтому берём
        # свободный и возвращаем. Хранить их в потоке не выходит: на телефонах Python
        # забывает всё своё, как только вызов из приложения закончился.
        self._sessions: dict[bool, list] = {False: [], True: []}
        # Второй клиент — с входом в аккаунт. Поиск и автоплей остаются на
        # анонимном: так выдача не зависит от истории аккаунта, а сбой входа
        # (cookie устарели) не ломает основное.
        self._account_yt: YTMusic | None = None
        self._account_headers: dict | None = None  # из хранилища; клиент создаётся по первому запросу
        self._home_yt: tuple[dict | None, YTMusic] | None = None  # (с какими заголовками создан, клиент)
        self._account = ""
        self._logins: list[_Login] | None = None  # все аккаунты этого входа — узнаём, когда понадобятся
        self._owners: dict[str, str] = {}         # id плейлиста -> номер аккаунта-владельца

    audio_format = "bestaudio/best"   # какой звук просить у yt-dlp; на iPhone — только AAC (ios/python/bridge.py)

    def search(self, query: str, limit: int = 20) -> list[Track]:
        """Поиск как на сайте YouTube Music, но только то, что можно сыграть.

        Почему три запроса, а не один:
        - без фильтра — порядок «как на сайте», главное — правильный «лучший
          результат» (часто это видео: ремиксы, slowed, каверы); но песен и
          видео там всего по 3–5 штук и почти без длительностей;
        - "songs" и "videos" — добирают список и дают длительности.
        Запросы идут параллельно, так что по времени это как один.
        """
        with ThreadPoolExecutor(max_workers=3) as pool:
            top, songs, videos = pool.map(
                lambda f: self._yt.search(query, filter=f, limit=limit),
                (None, "songs", "videos"),
            )

        # Из отфильтрованных выдач берём полные данные (длительность и т.п.).
        detailed = {t.id: t for t in self._to_tracks(songs) + self._to_tracks(videos)}

        result: dict[str, Track] = {}  # dict сохраняет порядок и убирает дубли
        for t in self._to_tracks(top):
            result[t.id] = detailed.get(t.id, t)
        for t in detailed.values():
            result.setdefault(t.id, t)
        return self._fill_missing_artists(list(result.values()))

    def find(self, query: str, kind: str) -> list[Track]:
        """Быстрый поиск только среди "songs" или "videos" — чтобы подобрать запись (источник Spotify)."""
        return self._to_tracks(self._yt.search(query, filter=kind, limit=10))

    def _fill_missing_artists(self, tracks: list[Track], max_lookups: int = 40) -> list[Track]:
        """Дозапросить исполнителя у треков, где YouTube его не прислал.

        В «лучших результатах» и части видео поля artists в ответе просто нет
        (YouTube меняет разметку, ytmusicapi не всегда успевает). Название и
        длительность при этом есть. get_song(videoId) — лёгкий запрос (~0.25 с),
        в ответе есть author. Делаем их параллельно и только для тех, кому надо.
        """
        missing = [i for i, t in enumerate(tracks) if not t.artist][:max_lookups]
        if not missing:
            return tracks

        def author(video_id: str) -> tuple[str, str]:
            try:
                details = self._yt.get_song(video_id).get("videoDetails") or {}
            except Exception:
                return "", ""  # не вышло — оставим без исполнителя, это не повод ронять поиск
            return clean_author(details.get("author") or ""), details.get("channelId") or ""

        with ThreadPoolExecutor(max_workers=8) as pool:
            found = list(pool.map(author, [tracks[i].id for i in missing]))
        tracks = list(tracks)
        for i, (name, channel) in zip(missing, found):
            if name:
                # Track неизменяемый — делаем копию.
                tracks[i] = replace(tracks[i], artist=name, artists=((name, channel),) if channel else ())
        return tracks

    def get_playlist(self, ref: str) -> RemotePlaylist:
        if ref.startswith("MPREb"):  # альбом со страницы исполнителя
            return self._get_album(ref)
        playlist_id = parse_playlist_id(ref)
        # limit=None — все треки. Для больших плейлистов ytmusicapi сам
        # догружает их порциями по 100 (так же листает и сайт).
        # Со входом — через аккаунт: так открываются и приватные плейлисты.
        data = (self._account_client() or self._yt).get_playlist(playlist_id, limit=None)
        # Строки приходят по 100. Следующая порция не пришла — ytmusicapi молча отдаёт то, что есть, и
        # синхронизация обрезала бы плейлист. Небольшая разница — скрытые песни, это не обрыв.
        rows, count = len(data.get("tracks") or []), data.get("trackCount") or 0
        if rows and rows % 100 == 0 and count > rows + 5:
            raise ValueError("YouTube Music отдал плейлист не целиком — попробуй позже")
        tracks, skipped = [], 0
        for item in data.get("tracks") or []:
            # Удалённые и недоступные в регионе треки остаются в плейлисте
            # «призраками» без videoId или с isAvailable=False — их не сыграть.
            if not item.get("videoId") or item.get("isAvailable") is False:
                skipped += 1
                continue
            tracks.append(Track(
                source=self.name,
                id=item["videoId"],
                title=item.get("title") or "?",
                artist=", ".join(a["name"] for a in item.get("artists") or []),
                artists=artist_refs(item),
                album=(item.get("album") or {}).get("name", ""),
                duration=item.get("duration_seconds"),
                # ATV (Audio Track Video) — песня с обложкой альбома;
                # OMV — официальный клип, UGC — загруженное пользователем видео.
                kind="song" if item.get("videoType") == "MUSIC_VIDEO_TYPE_ATV" else "video",
                thumbnail=self._best_thumbnail(item),
            ))
        tracks = self._fill_missing_artists(tracks)
        return RemotePlaylist(self.name, playlist_id, data.get("title") or "Плейлист", tracks, skipped,
                              editable=bool(data.get("owned")), owner=(data.get("author") or {}).get("id") or "")

    def open_link(self, url: str) -> Link | None:
        """music.youtube.com / youtube.com / youtu.be: песня, плейлист, альбом, исполнитель."""
        parsed = urlparse(url)
        host = parsed.netloc.lower().removeprefix("www.").removeprefix("m.").removeprefix("music.")
        if host not in ("youtube.com", "youtu.be"):
            return None
        query = parse_qs(parsed.query)
        path = parsed.path
        video_id = path.strip("/").split("/")[0] if host == "youtu.be" else (query.get("v") or [""])[0]
        if not video_id and path.startswith("/shorts/"):
            video_id = path.split("/")[2]
        if video_id:  # песня (даже если открыта из плейлиста — играем её)
            track = self.get_track(video_id)
            return Link("track", self.name, track.id, track.title, track)
        if query.get("list"):
            return Link("playlist", self.name, parse_playlist_id(url))
        if path.startswith("/browse/MPREb"):  # альбом
            return Link("playlist", self.name, path.split("/")[2])
        if path.startswith("/channel/"):
            return Link("artist", self.name, path.split("/")[2])
        raise ValueError("Не понял ссылку YouTube Music: открыть можно песню, плейлист, альбом или исполнителя")

    def get_track(self, video_id: str) -> Track:
        """Песня по videoId (ссылка «Поделиться»)."""
        data = self._yt.get_song(video_id)
        status = data.get("playabilityStatus") or {}
        details = data.get("videoDetails") or {}
        if status.get("status") not in (None, "OK") or not details.get("title"):
            raise ValueError(status.get("reason") or "Эта песня недоступна")
        author, channel = details.get("author") or "", details.get("channelId") or ""
        return Track(
            source=self.name,
            id=details.get("videoId") or video_id,
            title=details["title"],
            artist=author,
            artists=((author, channel),) if author and channel else (),
            duration=int(details["lengthSeconds"]) if str(details.get("lengthSeconds", "")).isdigit() else None,
            kind="song" if details.get("musicVideoType") == "MUSIC_VIDEO_TYPE_ATV" else "video",
            thumbnail=self._best_thumbnail(details.get("thumbnail") or {}),
        )

    def _get_album(self, browse_id: str) -> RemotePlaylist:
        data = self._yt.get_album(browse_id)
        cover = self._best_thumbnail(data)
        album_artists = artist_refs(data)
        tracks, skipped = [], 0
        for item in data.get("tracks") or []:
            if not item.get("videoId") or item.get("isAvailable") is False:
                skipped += 1
                continue
            refs = artist_refs(item) or album_artists
            tracks.append(Track(
                source=self.name,
                id=item["videoId"],
                title=item.get("title") or "?",
                artist=", ".join(name for name, _ in refs) or ", ".join(a["name"] for a in item.get("artists") or []),
                album=data.get("title") or "",
                duration=item.get("duration_seconds"),
                kind="song",  # трек альбома — песня, даже если у неё есть клип
                thumbnail=self._best_thumbnail(item) or cover,  # у треков альбома своих обложек нет
                artists=refs,
            ))
        return RemotePlaylist(self.name, browse_id, data.get("title") or "Альбом", tracks, skipped)

    # --- Исполнители --------------------------------------------------------------

    supports_artists = True

    def get_artist(self, artist_id: str, name: str = "") -> ArtistPage:
        """Страница исполнителя как на сайте. Если это не исполнитель, а просто
        канал (автор загруженного видео), — страница канала с его видео.

        name — имя, по которому кликнули. У некоторых песен YouTube ссылается
        на обычный канал исполнителя, а не на его музыкальную страницу; тогда
        ищем исполнителя с ТОЧНО таким именем и показываем его страницу."""
        try:
            data = self._yt.get_artist(artist_id)
        except Exception:
            other = self._find_artist(name, exact=True) if name else None
            if other and other != artist_id:
                try:
                    return self.get_artist(other)
                except Exception:
                    pass
            return self._get_channel(artist_id)
        sections = []
        songs = data.get("songs") or {}
        popular = self._to_tracks([{**r, "resultType": "song"} for r in songs.get("results") or []])
        if songs.get("browseId"):
            # Полный список песен исполнителя — это плейлист; берём первые 100.
            try:
                full = self._yt.get_playlist(parse_playlist_id(songs["browseId"]), limit=100)
                more = [self._playlist_item(i) for i in full.get("tracks") or []]
                popular = [t for t in more if t is not None] or popular
            except Exception:
                pass  # не вышло — останутся 5 самых популярных
        if popular:
            sections.append(ArtistSection("Популярное", tracks=popular))
        for key, title in (("albums", "Альбомы"), ("singles", "Синглы и EP")):
            items = [BrowseItem("album", r["browseId"], r.get("title") or "?", str(r.get("year") or ""),
                                self._best_thumbnail(r))
                     for r in (data.get(key) or {}).get("results") or [] if r.get("browseId")]
            if items:
                sections.append(ArtistSection(title, items=items))
        videos = self._to_tracks([{**r, "resultType": "video"} for r in (data.get("videos") or {}).get("results") or []])
        if videos:
            sections.append(ArtistSection("Клипы и видео", tracks=videos))
        related = [BrowseItem("artist", r["browseId"], r.get("title") or "?",
                              count_words(r.get("subscribers") or "", "подписчиков"), self._best_thumbnail(r))
                   for r in (data.get("related") or {}).get("results") or [] if r.get("browseId")]
        if related:
            sections.append(ArtistSection("Похожие исполнители", items=related))
        return ArtistPage(self.name, artist_id, data.get("name") or "?",
                          thumbnail=self._best_thumbnail(data),
                          about=count_words(data.get("subscribers") or "", "подписчиков"),
                          sections=sections, radio_id=data.get("radioId") or "")

    def _get_channel(self, channel_id: str) -> ArtistPage:
        data = self._yt.get_user(channel_id)
        videos = data.get("videos") or {}
        results = videos.get("results") or []
        if videos.get("browseId") and videos.get("params"):
            try:  # на странице — только первые 10; полный список отдельным запросом
                results = self._yt.get_user_videos(videos["browseId"], videos["params"]) or results
            except Exception:
                pass
        tracks = self._to_tracks([{**r, "resultType": "video", "artists": r.get("artists") or
                                   [{"name": data.get("name") or "", "id": channel_id}]} for r in results])
        cover = next((t.thumbnail for t in tracks if t.thumbnail), "")
        return ArtistPage(self.name, channel_id, (data.get("name") or "?").strip(), thumbnail=cover,
                          kind="Канал", sections=[ArtistSection("Видео", tracks=tracks)] if tracks else [])

    def _playlist_item(self, item: dict) -> Track | None:
        if not item.get("videoId") or item.get("isAvailable") is False:
            return None
        return Track(
            source=self.name,
            id=item["videoId"],
            title=item.get("title") or "?",
            artist=", ".join(a["name"] for a in item.get("artists") or []),
            album=(item.get("album") or {}).get("name", ""),
            duration=item.get("duration_seconds"),
            kind="song" if item.get("videoType") == "MUSIC_VIDEO_TYPE_ATV" else "video",
            thumbnail=self._best_thumbnail(item),
            artists=artist_refs(item),
        )

    # --- Главная ---------------------------------------------------------------------

    def _home_client(self) -> YTMusic:
        """Отдельный клиент на русском: названия рядов и кнопок показываем как есть."""
        account = self._account_client()
        with self._lock:
            headers = self._account_headers
            if self._home_yt and self._home_yt[0] == headers:
                return self._home_yt[1]
        if account is None:
            client = YTMusic(language="ru")
            reset_numeric_locale()
        else:
            client = self._make_account_client(headers, "ru")
        with self._lock:
            self._home_yt = (headers, client)
        return client

    def get_home(self, chip: str = "") -> HomePage:
        from ytmusicapi.continuations import get_continuations
        client, account = self._home_client(), self._account_client()
        body = {"browseId": "FEmusic_home", **({"params": chip} if chip else {})}
        response = client._send_request("browse", body)
        tab = response["contents"]["singleColumnBrowseResultsRenderer"]["tabs"][0]["tabRenderer"]
        content = tab["content"]["sectionListRenderer"]
        rows = self._home_rows(content.get("contents") or [])
        if "continuations" in content:
            try:
                rows += get_continuations(content, "sectionListContinuation", HOME_ROWS - len(rows),
                                          lambda extra: client._send_request("browse", body, extra), self._home_rows)
            except Exception as err:  # первые ряды уже есть — их и покажем
                print(f"Главная YouTube Music, продолжение: {type(err).__name__}: {err}")
        chips = []
        for button in ((content.get("header") or {}).get("chipCloudRenderer") or {}).get("chips") or []:
            data = button.get("chipCloudChipRenderer") or {}
            text = "".join(r.get("text", "") for r in (data.get("text") or {}).get("runs") or [])
            endpoint = (data.get("navigationEndpoint") or {}).get("browseEndpoint") or {}
            if text and endpoint.get("params") and endpoint.get("browseId") == "FEmusic_home":
                chips.append((text, endpoint["params"]))
        signed_out = account is None or getattr(client, "signed_out", False)
        if account is not None and hasattr(account, "signed_out"):
            account.signed_out = signed_out  # один вход на двоих — одно и состояние
        return HomePage(self.name, rows, chips, personal=not signed_out)

    def _home_rows(self, sections: list[dict]) -> list[HomeRow]:
        from ytmusicapi.parsers.browsing import parse_mixed_content
        rows = []
        for section in sections:
            try:  # по одному: незнакомый ряд не должен прятать остальные
                parsed = parse_mixed_content([section])
            except Exception as err:
                print(f"Главная YouTube Music: ряд не разобран ({type(err).__name__}: {err})")
                continue
            for row in parsed:
                if isinstance(row.get("contents"), list):
                    items = unique_items(map(self._home_item, row["contents"]))
                    if items:
                        rows.append(HomeRow(row.get("title") or "Ещё", items))
        return rows

    def _home_item(self, data: dict | None) -> BrowseItem | None:
        if not data or not data.get("title"):
            return None
        title, cover = data["title"], self._best_thumbnail(data)
        if data.get("videoId"):
            if "podcast" in data or "date" in data:
                return None  # выпуск подкаста — не песня
            artists = [a for a in data.get("artists") or [] if a.get("id") or not _VIEWS.match(a.get("name") or "")]
            views = next((a["name"] for a in data.get("artists") or [] if a not in artists), "")
            best = max(data.get("thumbnails") or [{}], key=lambda t: t.get("width", 0))
            song = data.get("videoType") == "MUSIC_VIDEO_TYPE_ATV" or (
                not data.get("videoType") and best.get("width", 0) == best.get("height", 1))  # у клипа кадр широкий
            names = ", ".join((a.get("name") or "").strip() for a in artists)
            track = Track(source=self.name, id=data["videoId"], title=title, artist=names,
                          artists=artist_refs({"artists": artists}), album=(data.get("album") or {}).get("name", ""),
                          duration=data.get("duration_seconds"), kind="song" if song else "video", thumbnail=cover)
            return BrowseItem("track", track.id, title, " • ".join(p for p in (names, views) if p), cover, track)
        if data.get("playlistId"):
            return BrowseItem("playlist", data["playlistId"], title, data.get("description") or "", cover)
        browse_id = data.get("browseId") or ""
        if browse_id.startswith("MPREb"):
            return BrowseItem("album", browse_id, title, album_subtitle(data), cover)
        if browse_id.startswith("UC"):
            return BrowseItem("artist", browse_id, title, "Исполнитель", cover)
        return None

    def find_artist(self, name: str) -> str | None:
        return self._find_artist(name, exact=False)

    search_kinds = (("songs", "Композиции"), ("videos", "Видео"), ("playlists", "Плейлисты"), ("albums", "Альбомы"),
                    ("artists", "Исполнители"))

    def search_kind(self, query: str, kind: str) -> list[Track] | list[BrowseItem]:
        if kind in TRACK_KINDS:
            return self._to_tracks(self._yt.search(query, filter=kind, limit=40))
        if kind == "playlists":   # сначала подборки самого YouTube Music, потом плейлисты людей
            with ThreadPoolExecutor(max_workers=2) as pool:
                ours, people = pool.map(lambda f: self._yt.search(query, filter=f, limit=40),
                                        ("featured_playlists", "community_playlists"))
            found = [self._playlist_card(r) for r in ours[:6] + people]
        elif kind == "albums":
            found = [self._album_card(r) for r in self._yt.search(query, filter=kind, limit=40)]
        else:
            found = [self._artist_card(r) for r in self._yt.search(query, filter="artists", limit=30)]
        return unique_items(found)

    def _playlist_card(self, r: dict) -> BrowseItem | None:
        ref = (r.get("browseId") or "").removeprefix("VL")
        if not ref:
            return None
        count = r.get("itemCount")   # бывает числом, бывает «1,2K», а бывает и пусто
        word = tracks_word(int(count)) if str(count).isdigit() else "треков"
        parts = (r.get("author") or "", f"{count} {word}" if count else "")
        return BrowseItem("playlist", ref, r.get("title") or "?", " • ".join(p for p in parts if p), self._best_thumbnail(r))

    def _album_card(self, r: dict) -> BrowseItem | None:
        return BrowseItem("album", r["browseId"], r.get("title") or "?", album_subtitle(r),
                          self._best_thumbnail(r)) if r.get("browseId") else None

    def _artist_card(self, r: dict) -> BrowseItem | None:
        return BrowseItem("artist", r["browseId"], r.get("artist") or r.get("title") or "?", "Исполнитель",
                          self._best_thumbnail(r)) if r.get("browseId") else None

    def search_collections(self, query: str) -> list[BrowseItem]:
        """Исполнители (до 4) и альбомы (до 8). Два запроса параллельно."""
        with ThreadPoolExecutor(max_workers=2) as pool:
            artists, albums = pool.map(lambda f: self._yt.search(query, filter=f, limit=10),
                                       ("artists", "albums"))
        return [i for i in map(self._artist_card, artists) if i][:4] + [i for i in map(self._album_card, albums) if i][:8]

    def artist_face(self, name: str) -> str:
        """Фото исполнителя с точно таким именем; "" — не нашлось."""
        same = [r for r in self._yt.search(name, filter="artists", limit=3)
                if (r.get("artist") or "").strip().casefold() == name.strip().casefold()]
        return self._best_thumbnail(same[0]) if same else ""

    def _find_artist(self, name: str, exact: bool) -> str | None:
        results = self._yt.search(name, filter="artists", limit=5)
        same = [r for r in results if (r.get("artist") or "").strip().lower() == name.strip().lower()]
        best = (same or ([] if exact else results) or [{}])[0]
        return best.get("browseId")

    # --- Аккаунт ------------------------------------------------------------------

    @property
    def account(self) -> str:
        return self._account

    def login(self, text: str) -> dict:
        headers = parse_login_text(text)
        client = self._make_account_client(headers)
        try:
            info = client.get_account_info()
        except Exception as err:
            # Устаревшие cookie Google не отвергает явно, а отдаёт страницу
            # «без входа» — ytmusicapi тогда не находит в ней имя и падает.
            print(f"Вход в YouTube Music не удался: {type(err).__name__}: {err}")  # подробности — в лог
            raise LoginError("YouTube Music не пустил с этими данными: cookie устарели "
                             "или скопированы не со страницы, где выполнен вход") from err
        name = info.get("accountName") or info.get("channelHandle") or "аккаунт"
        with self._lock:
            self._account_yt, self._account_headers, self._account = client, headers, name
            self._logins, self._owners = None, {}
        return {"headers": headers, "account": name}

    def restore_login(self, secret: dict) -> None:
        # Без сети: сам клиент создаётся при первом запросе (_account_client) —
        # ytmusicapi при создании ходит в сеть за «visitor id», а restore
        # вызывается при запуске, в главном потоке.
        with self._lock:
            self._account_yt, self._account_headers = None, dict(secret["headers"])
            self._account = secret.get("account") or "аккаунт"
            self._logins, self._owners = None, {}

    # --- Несколько аккаунтов в одном входе ---

    def _all_logins(self) -> list[_Login]:
        """Все аккаунты Google, доступные с этими cookie; текущий — среди них.
        Первый раз — по 2 запроса на аккаунт, дальше из памяти."""
        with self._lock:
            if self._logins is not None:
                return self._logins
            headers = dict(self._account_headers or {})
        current_client = self._account_client()
        if current_client is None:
            raise LoginError("Вход в YouTube Music не выполнен")
        current = headers.get("x-goog-authuser", "0")
        logins = []
        for number in range(MAX_LOGINS):
            index = str(number)
            if index == current:
                client = current_client
            else:
                # Номер «канала бренда» относится только к своему аккаунту.
                other = {k: v for k, v in headers.items() if k != "x-goog-pageid"} | {"x-goog-authuser": index}
                client = self._make_account_client(other)
            try:
                info = client.get_account_info()
            except requests.RequestException:
                raise  # нет сети — это не «аккаунты кончились»
            except Exception:  # noqa: BLE001 — страница «без входа»: такого номера нет
                if number < int(current):
                    continue
                break
            try:  # владелец «Понравившейся музыки» — сам аккаунт: так узнаём id его канала
                channel = ((client.get_playlist(LIKED_ID, limit=1).get("author") or {}).get("id")) or ""
            except requests.RequestException:
                raise
            except Exception:  # noqa: BLE001 — аккаунт без канала YouTube
                channel = ""
            logins.append(_Login(index, info.get("accountName") or "аккаунт",
                                 info.get("channelHandle") or "", channel, client))
        with self._lock:
            if (self._account_headers or {}).get("x-goog-authuser", "0") == current:
                self._logins = logins
        return logins

    def account_choices(self) -> list[AccountChoice]:
        with self._lock:
            current = (self._account_headers or {}).get("x-goog-authuser", "0")
        choices = []
        for login in self._all_logins():
            try:
                items = login.client.get_library_playlists(limit=None)
                count = sum(1 for i in items if i.get("playlistId") not in SKIP_LIBRARY_IDS | {LIKED_ID, None})
            except requests.RequestException:
                raise
            except Exception:  # noqa: BLE001 — библиотеки нет
                count = 0
            choices.append(AccountChoice(login.index, f"{login.label} — плейлистов: {count}", login.index == current))
        return choices

    def choose_account(self, choice_id: str) -> dict:
        login = next((x for x in self._all_logins() if x.index == choice_id), None)
        if login is None:
            raise LoginError("Этого аккаунта больше нет в сохранённом входе")
        with self._lock:
            headers = dict(self._account_headers or {})
            if headers.get("x-goog-authuser", "0") != login.index:
                headers.pop("x-goog-pageid", None)
                headers["x-goog-authuser"] = login.index
            self._account_yt, self._account_headers, self._account = login.client, headers, login.label
        return {"headers": headers, "account": login.label}

    def _owner_client(self, playlist_id: str) -> YTMusic:
        """Клиент того из твоих аккаунтов, которому принадлежит плейлист: менять
        его YouTube даёт только владельцу, а в библиотеке одного аккаунта часто
        лежит плейлист другого."""
        current = self._account_client()
        if current is None:
            raise LoginError("Вход в YouTube Music не выполнен")
        with self._lock:
            index = (self._account_headers or {}).get("x-goog-authuser", "0")
            owner = self._owners.get(playlist_id)
        error: Exception | None = None
        seen = False
        # Сначала текущий: обычно владелец он, и остальных спрашивать незачем.
        if owner in (None, index):
            try:
                if current.get_playlist(playlist_id, limit=1).get("owned"):
                    return self._remember_owner(playlist_id, index, current)
                seen = True
            except Exception as err:  # noqa: BLE001 — например, приватный плейлист другого аккаунта
                error = err
        for login in sorted(self._all_logins(), key=lambda x: x.index != owner):
            if login.index == index:
                continue
            try:
                if login.client.get_playlist(playlist_id, limit=1).get("owned"):
                    return self._remember_owner(playlist_id, login.index, login.client)
                seen = True
            except Exception as err:  # noqa: BLE001
                error = error or err
        if not seen and error is not None:
            raise error
        raise ValueError("Это чужой плейлист YouTube Music — менять его может только автор")

    def _remember_owner(self, playlist_id: str, index: str, client: YTMusic) -> YTMusic:
        with self._lock:
            self._owners[playlist_id] = index
        return client

    @staticmethod
    def _write_error(action: str, err: Exception) -> Exception:
        """Настоящая причина отказа — понятными словами (подробности — в журнал)."""
        if type(err) in (LoginError, ValueError):  # наш текст; наследники ValueError — чужие (разбор JSON)
            return err
        print(f"YouTube Music: {action} не удалось: {type(err).__name__}: {err}")
        if isinstance(err, requests.RequestException):
            return ValueError("Нет связи с YouTube Music — попробуй ещё раз")
        code = re.search(r"HTTP (\d{3})", str(err))
        if code and code.group(1) == "401":
            return LoginError("Вход в YouTube Music устарел — подключись заново на странице «Подключения»")
        reason = f"ошибка {code.group(1)}" if code else type(err).__name__
        return ValueError(f"YouTube Music не дал {action} ({reason})")

    @property
    def login_dead(self) -> bool:
        with self._lock:
            return bool(self._account) and getattr(self._account_yt, "signed_out", False)

    def logout(self) -> None:
        with self._lock:
            self._account_yt, self._account_headers, self._account = None, None, ""
            self._logins, self._owners = None, {}

    def add_to_account_playlist(self, remote_id: str, tracks: list[Track]) -> None:
        client = self._account_client()
        if client is None:
            raise LoginError("Вход в YouTube Music не выполнен")
        ids = [t.id for t in tracks if t.source == self.name]
        if not ids:
            raise ValueError("В плейлист YouTube Music можно добавить только песню с YouTube Music")
        if remote_id == LIKED_ID:  # «Понравившаяся музыка» — это лайки
            for video_id in ids:
                client.rate_song(video_id, "LIKE")
            return
        try:
            result = self._owner_client(remote_id).add_playlist_items(remote_id, ids, duplicates=True)
        except Exception as err:  # noqa: BLE001 — ytmusicapi бросает что угодно
            raise self._write_error("добавить песню", err) from err
        status = str((result or {}).get("status", ""))
        if "SUCCEEDED" not in status:
            raise ValueError(f"YouTube Music не дал добавить песню ({status or 'без объяснения'})")

    def remove_from_account_playlist(self, remote_id: str, items: list[tuple[Track, int]]) -> None:
        client = self._account_client()
        if client is None:
            raise LoginError("Вход в YouTube Music не выполнен")
        if remote_id == LIKED_ID:
            for track, _ in items:
                client.rate_song(track.id, "INDIFFERENT")
            return
        try:
            client = self._owner_client(remote_id)
        except Exception as err:  # noqa: BLE001
            raise self._write_error("убрать песню", err) from err
        # Убрать из плейлиста можно только по setVideoId — id строки плейлиста.
        wanted = {(t.id, n) for t, n in items}
        seen: dict[str, int] = {}
        targets = []
        for item in client.get_playlist(remote_id, limit=None).get("tracks") or []:
            video_id = item.get("videoId")
            if not video_id:
                continue
            n = seen.get(video_id, 0)
            seen[video_id] = n + 1
            if (video_id, n) in wanted and item.get("setVideoId"):
                targets.append({"videoId": video_id, "setVideoId": item["setVideoId"]})
        if len(targets) != len(wanted):
            raise ValueError("Не нашёл песню в плейлисте на YouTube Music — нажми «Обновить» в библиотеке")
        try:
            result = client.remove_playlist_items(remote_id, targets)
        except Exception as err:  # noqa: BLE001
            raise self._write_error("убрать песню", err) from err
        if "SUCCEEDED" not in str(result):
            raise ValueError("YouTube Music не дал убрать песню")

    def _account_client(self) -> YTMusic | None:
        """Клиент со входом (None — входа нет). Сеть при первом вызове — только из фона."""
        with self._lock:
            client, headers = self._account_yt, self._account_headers
        if client is not None or not headers:
            return client
        # Клиент сразу идёт в сеть (до 30 с, если связь плохая), а замок нужен и тем, кто сеть не ждёт, —
        # поэтому создаём без него. Создали вдвоём — не беда.
        client = self._make_account_client(headers)
        with self._lock:
            if self._account_headers is headers and self._account_yt is None:
                self._account_yt = client
            return self._account_yt

    @staticmethod
    def _make_account_client(headers: dict, language: str = "en") -> YTMusic:
        try:
            return _AccountYT(auth=dict(headers), language=language)
        except requests.RequestException as err:   # вход ни при чём
            raise requests.ConnectionError(NO_CONNECTION) from err
        except Exception as err:
            raise LoginError(f"Данные входа не подошли: {err}") from err
        finally:
            reset_numeric_locale()

    def get_account_playlists(self) -> tuple[list[RemotePlaylist], int]:
        """«Понравившаяся музыка» + все плейлисты библиотеки аккаунта (свои и
        добавленные чужие). Плейлисты — по одному: 1000 треков это ~10
        запросов, а параллельные запросы с одного входа YouTube не любит."""
        client = self._account_client()
        if client is None:
            raise LoginError("Вход в YouTube Music не выполнен")
        items = client.get_library_playlists(limit=None)
        if getattr(client, "signed_out", False):  # иначе выглядело бы как «плейлистов: 0, обновлено»
            raise LoginError(DEAD_LOGIN)
        ids = [LIKED_ID] + [i["playlistId"] for i in items
                            if i.get("playlistId") and i["playlistId"] not in SKIP_LIBRARY_IDS | {LIKED_ID}]
        # Пустой список — скорее незнакомый ответ, чем пустая библиотека: считаем неудачей, чтобы ничего не удалить.
        playlists, failed = [], 0 if items else 1
        for playlist_id in ids:
            try:
                remote = self.get_playlist(playlist_id)
            except Exception:
                failed += 1
                continue
            if playlist_id == LIKED_ID:
                # В меню он и так под заголовком площадки — длинное имя не нужно.
                remote = replace(remote, title="Понравившиеся", editable=True)  # менять = ставить лайки
            playlists.append(remote)
        if any(not p.editable for p in playlists):
            playlists = self._mark_own(playlists)
        return playlists, failed

    def _mark_own(self, playlists: list[RemotePlaylist]) -> list[RemotePlaylist]:
        """Плейлисты других твоих аккаунтов того же входа тоже можно менять."""
        try:
            channels = {x.channel: x.index for x in self._all_logins() if x.channel}
        except Exception as err:  # noqa: BLE001 — не узнали: синхронизации это не мешает
            print(f"YouTube Music: список аккаунтов не получен: {type(err).__name__}")
            return playlists
        result = []
        for p in playlists:
            if not p.editable and p.owner in channels:
                p = replace(p, editable=True)
                with self._lock:
                    self._owners[p.id] = channels[p.owner]
            result.append(p)
        return result

    def get_related(self, track: Track, limit: int = 20) -> list[Track]:
        """Похожие: очередь «Далее», которую YouTube Music строит после трека
        (микс RDAMVM…, ~50 треков, первый — сам трек). Это то же, что сайт
        включает в автовоспроизведении."""
        data = self._yt.get_watch_playlist(videoId=track.id, limit=limit + 1)
        tracks = [self._watch_item_to_track(item) for item in data.get("tracks") or []]
        return [t for t in tracks if t is not None and t.id != track.id][:limit]

    def get_radio(self, track: Track, limit: int = 50) -> list[Track]:
        """Радио YouTube Music (RDAMVM…): тот же трек первым, дальше похожие."""
        data = self._yt.get_watch_playlist(videoId=track.id, radio=True, limit=limit)
        tracks = [t for t in map(self._watch_item_to_track, data.get("tracks") or []) if t]
        rest = [t for t in tracks if t.id != track.id]
        return [track] + rest  # наш трек — с нашими данными (обложка, id исполнителей)

    def get_artist_radio(self, page: ArtistPage, limit: int = 100) -> list[Track]:
        if not page.radio_id:
            return super().get_artist_radio(page, limit)
        data = self._yt.get_watch_playlist(playlistId=page.radio_id, limit=limit)
        return [t for t in map(self._watch_item_to_track, data.get("tracks") or []) if t]

    def _watch_item_to_track(self, item: dict) -> Track | None:
        # Разметка тут своя: длительность строкой "2:37" (поле length), обложки —
        # в thumbnail, а не thumbnails; у имён исполнителей бывают хвостовые пробелы.
        if not item.get("videoId"):
            return None
        return Track(
            source=self.name,
            id=item["videoId"],
            title=item.get("title") or "?",
            artist=", ".join(a["name"].strip() for a in item.get("artists") or []),
            artists=artist_refs(item),
            album=(item.get("album") or {}).get("name", ""),
            duration=parse_length(item.get("length") or ""),
            kind="song" if item.get("videoType") == "MUSIC_VIDEO_TYPE_ATV" else "video",
            thumbnail=self._best_thumbnail({"thumbnails": item.get("thumbnail") or []}),
        )

    @staticmethod
    def _best_thumbnail(item: dict) -> str:
        return max(item.get("thumbnails") or [{}], key=lambda t: t.get("width", 0)).get("url", "")

    def _to_tracks(self, results: list[dict]) -> list[Track]:
        tracks = []
        for r in results:
            # Оставляем только песни и видео: плейлисты, альбомы, исполнители
            # и подкасты одним треком не сыграть.
            if r.get("resultType") not in ("song", "video") or not r.get("videoId"):
                continue
            tracks.append(Track(
                source=self.name,
                id=r["videoId"],
                title=r.get("title") or "?",
                artist=", ".join(a["name"] for a in r.get("artists") or []),
                artists=artist_refs(r),
                album=(r.get("album") or {}).get("name", ""),
                duration=r.get("duration_seconds"),
                kind=r["resultType"],
                thumbnail=self._best_thumbnail(r),
            ))
        return tracks

    def has_video(self, track: Track) -> bool:
        # У «песен» (ATV) вместо клипа статичная обложка — качать её как видео незачем.
        return track.kind == "video"

    def resolve(self, track: Track, video: bool = False) -> Stream:
        video = video and self.has_video(track)
        key = (track.id, video)  # звук и видео одного трека — разные ссылки
        with self._lock:
            cached = self._cache.get(key)
            if cached and cached[1] > time.time() + 60:  # минута запаса
                return cached[0]
            # Тот же поток уже грузится в другом потоке (обычно — предзагрузка
            # следующего, а пользователь как раз нажал «следующий»)? Не запускаем
            # второй yt-dlp, а ждём результат первого.
            future = self._inflight.get(key)
            owner = future is None
            if owner:
                future = self._inflight[key] = Future()

        if not owner:
            return future.result()

        try:
            stream, expires = self._fetch(track.id, video)
        except Exception as err:
            future.set_exception(err)
            raise
        else:
            future.set_result(stream)
            with self._lock:
                self._cache[key] = (stream, expires)
            return stream
        finally:
            with self._lock:
                del self._inflight[key]

    def get_lyrics(self, track: Track) -> Lyrics | None:
        # Два шага, как на сайте: «следующие треки» для этого id содержат
        # ссылку (browseId) на вкладку «Текст», по ней — сам текст.
        browse_id = self._yt.get_watch_playlist(track.id, limit=1).get("lyrics")
        if not browse_id:
            return None
        data = self._yt.get_lyrics(browse_id, timestamps=True)
        if not data or not data.get("lyrics"):
            return None
        source = (data.get("source") or "").removeprefix("Source:").strip()
        if data.get("hasTimestamps"):
            lines = [LyricLine(line.start_time / 1000, line.text) for line in data["lyrics"]]
            return Lyrics(lines, True, source)
        return Lyrics(plain_lines(data["lyrics"]), False, source)

    def can_download(self, track: Track) -> bool:
        return True

    def download(self, track: Track, folder: Path, progress: Callable[[float], None]) -> Path:
        """Скачать лучший звук как есть, без перекодирования: обычно это Opus
        ~160 кбит/с (≈3–4 МБ за трек). В mp3 пришлось бы гнать через ffmpeg —
        это ещё ~100 МБ к сборке и потеря качества, а mpv Opus и так играет.

        yt-dlp сначала пишет «<id>.webm.part» и переименовывает только в самом
        конце, так что недокачанный файл никогда не выдаст себя за готовый.
        Оборвалось — следующая попытка докачает с того же места."""
        folder.mkdir(parents=True, exist_ok=True)

        def hook(d: dict) -> None:
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if d.get("status") == "downloading" and total:
                progress(min(d.get("downloaded_bytes", 0) / total, 1.0))

        opts = {
            "format": self.audio_format,
            "outtmpl": str(folder / f"{track.id}.%(ext)s"),
            "progress_hooks": [hook],
            "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
            "fixup": "never",  # «починки» контейнера требуют ffmpeg, которого нет
            **RETRIES,
        }
        from yt_dlp import YoutubeDL  # лениво: импорт yt-dlp — 1–4 с, при запуске он не нужен
        for attempt in range(1, LINK_ATTEMPTS + 1):
            with YoutubeDL(opts) as ydl:  # каждый раз новый сеанс — см. LINK_ATTEMPTS
                try:
                    info = ydl.extract_info(WATCH_URL.format(track.id), download=True)
                    break
                except Exception as err:
                    if attempt == LINK_ATTEMPTS or "403" not in str(err):
                        raise
        downloads = info.get("requested_downloads") or [{}]
        path = Path(downloads[0].get("filepath") or ydl.prepare_filename(info))
        if not path.is_file():
            raise RuntimeError(f"yt-dlp не сохранил файл ({path.name})")
        return path

    def forget(self, track: Track) -> None:
        with self._lock:
            for video in (False, True):
                self._cache.pop((track.id, video), None)

    def _fetch(self, video_id: str, video: bool) -> tuple[Stream, float]:
        """Ссылка, которую сервер точно отдаёт. Проверка — ~0,1 с, а без неё
        плеер узнавал бы об отказе сам и терял на этом несколько секунд."""
        for attempt in range(1, LINK_ATTEMPTS + 1):
            session = self._session(video)
            stream, expires = self._extract(session, video_id, video)
            if attempt == LINK_ATTEMPTS:
                break
            if not self._refused(stream):
                with self._lock:
                    self._sessions[video].append(session)
                break
            # Сеанс, которому отказали, бросаем — вместе с остальными и с клипом, который он нашёл.
            with self._lock:
                self._sessions = {False: [], True: []}
                self._cache.pop((video_id, True), None)
        return stream, expires

    @staticmethod
    def _refused(stream: Stream) -> bool:
        try:
            with requests.get(stream.uri, headers={**stream.headers, "Accept-Encoding": "identity"},
                              stream=True, timeout=5) as response:
                return response.status_code == 403
        except requests.RequestException:
            return False  # сеть моргнула — это не отказ, пусть решает плеер

    def _extract(self, session: Any, video_id: str, video: bool) -> tuple[Stream, float]:
        info = session.extract_info(WATCH_URL.format(video_id), download=False)
        # Видео и звук раздельно (DASH) -> requested_formats из двух частей;
        # один готовый поток с картинкой и звуком -> просто url.
        parts = info.get("requested_formats") or [info]
        main = parts[0]
        # Без этих заголовков (User-Agent и т.п.) сервер может ответить 403.
        stream = Stream(
            uri=main["url"],
            headers=dict(main.get("http_headers") or info.get("http_headers") or {}),
            video=video and (main.get("vcodec") or "none") != "none",
            audio_uri=parts[1]["url"] if len(parts) > 1 else "",
        )
        if not video:
            self._remember_video(video_id, info, main["url"])
        return stream, self._expires_at(main["url"])

    def _remember_video(self, video_id: str, info: dict, audio_url: str) -> None:
        """В ответе на запрос звука YouTube перечисляет и видеодорожки. Запоминаем
        подходящую (как в VIDEO_FORMAT: до 720p, H.264) — тогда включение клипа
        не ждёт второго запроса (7–11 с). Не нашлась — клип запросим как обычно."""
        found = [f for f in info.get("formats") or []
                 if f.get("url") and f.get("protocol") == "https" and (f.get("vcodec") or "").startswith("avc1")
                 and (f.get("acodec") or "none") == "none" and (f.get("height") or 9999) <= 720]
        if not found:
            return
        best = max(found, key=lambda f: (f["height"], f.get("fps") or 0, f.get("tbr") or 0))
        stream = Stream(uri=best["url"], headers=dict(best.get("http_headers") or {}), video=True, audio_uri=audio_url)
        with self._lock:
            self._cache[(video_id, True)] = (stream, min(self._expires_at(best["url"]), self._expires_at(audio_url)))

    def _session(self, video: bool) -> Any:
        """Свободный сеанс или новый. Кто взял, тот и вернёт — если сеанс оказался удачным."""
        from yt_dlp import YoutubeDL  # лениво: импорт yt-dlp — 1–4 с, при запуске он не нужен
        with self._lock:
            while self._sessions[video]:
                session = self._sessions[video].pop()
                if type(session) is YoutubeDL:   # иначе он от прежнего движка: его тем временем обновили
                    return session
        return YoutubeDL({"format": VIDEO_FORMAT if video else self.audio_format,
                          "quiet": True, "no_warnings": True, "noplaylist": True})

    def is_ready(self, track: Track, video: bool = False) -> bool:
        """Ссылка уже есть в кэше или грузится — готовить заранее не нужно."""
        key = (track.id, video and self.has_video(track))
        with self._lock:
            cached = self._cache.get(key)
            return key in self._inflight or bool(cached and cached[1] > time.time() + 60)

    @staticmethod
    def _expires_at(url: str) -> float:
        # Ссылки googlevideo содержат параметр expire=<unix-время>.
        expire = parse_qs(urlparse(url).query).get("expire", [""])[0]
        return float(expire) if expire.isdigit() else time.time() + 3600
