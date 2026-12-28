"""Источник: SoundCloud.

Как и сторонние плееры (yt-dlp, scdl и др.), ходим в тот же API, что и сам
сайт (api-v2.soundcloud.com). Официальные ключи SoundCloud новым приложениям
не выдаёт, поэтому ключ (client_id) берём из скриптов страницы soundcloud.com —
он публичный, одинаковый для всех посетителей и время от времени меняется:
на ответ 401/403 просто достаём свежий.

Вход в аккаунт — токен из cookie браузера (oauth_token): с ним API отдаёт
твои лайки и плейлисты, в том числе приватные.

Звук SoundCloud отдаёт только кусочками (HLS): AAC 160 кбит/с или MP3 128.
mpv играет HLS сам; скачивание — через yt-dlp, он склеивает кусочки в .m4a
без ffmpeg.
"""
from __future__ import annotations

import base64
import gc
import json
import re
import threading
import time
from dataclasses import replace
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

import requests

from .base import ArtistPage, ArtistSection, BrowseItem, HomePage, HomeRow, Link, RemotePlaylist, Source, Stream, Track, \
    tracks_word, unique_items

API = "https://api-v2.soundcloud.com"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
LIKES_ID = "likes"  # «Понравившиеся» аккаунта: в SoundCloud это не плейлист, id наш
TOKEN_URL = "https://secure.soundcloud.com/oauth/token"
REFRESH_BEFORE = 300  # обновлять токен за 5 минут до истечения
# Токены доступа (cookie oauth_token, заголовок «Authorization: OAuth …»):
# с 2026 года — JWT («eyJ…», живёт меньше суток), раньше — «2-123-456-AbC…» (долгий).
_JWT = re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+")
_LEGACY_TOKEN = re.compile(r"\b(2-\d+-\d+-[A-Za-z0-9]+)\b")
_REFRESH_COOKIE = re.compile(r"oauth_refresh_token=([\w-]+)")
_BARE_WORD = re.compile(r"[\w-]{20,200}")
_ARTWORK_SIZE = re.compile(r"-(large|t\d+x\d+|crop|original|mini|tiny|small|badge)\.(jpg|png)")


class LoginError(Exception):
    """Вход не удался — текст можно показывать пользователю как есть."""


def parse_credentials(text: str) -> tuple[str, str]:
    """Достать (токен доступа, токен обновления) из того, что вставил пользователь.

    Подходит: значение cookie oauth_refresh_token и/или oauth_token (через
    пробел или с новой строки), строка cookie «oauth_token=…; oauth_refresh_token=…»,
    или целиком cURL-запрос к api-v2.soundcloud.com (там есть и то и другое).
    Любой из двух может отсутствовать: тогда вернётся "".
    """
    access = ""
    if match := _JWT.search(text):
        access = match.group(0)
    elif match := _LEGACY_TOKEN.search(text):
        access = match.group(1)
    refresh = ""
    if match := _REFRESH_COOKIE.search(text):
        refresh = match.group(1)
    else:
        # Голые значения: всё, что похоже на токен и не является токеном доступа.
        rest = text.replace(access, " ") if access else text
        words = [w for w in re.split(r"[\s;,'\"]+", rest) if w]
        candidates = [w for w in words if _BARE_WORD.fullmatch(w) and "=" not in w]
        if len(candidates) == 1 and len(words) <= 3:
            refresh = candidates[0]
    if not access and not refresh:
        raise LoginError("Не нашёл токен. Нужно значение cookie oauth_refresh_token "
                         "(или oauth_token) с сайта soundcloud.com")
    return access, refresh


def token_claims(token: str) -> dict:
    """Данные внутри JWT (без проверки подписи — нам нужны только срок и client_id).
    Для старых токенов «2-…» — {}: они не истекают так быстро."""
    parts = token.split(".")
    if len(parts) != 3:
        return {}
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except ValueError:
        return {}


def artwork(url: str, px: int = 500) -> str:
    """Обложки SoundCloud: размер — в имени файла (-large = 100px, -t500x500...)."""
    size = "t500x500" if px > 300 else "t300x300" if px > 67 else "t67x67"
    return _ARTWORK_SIZE.sub(lambda m: f"-{size}.{m.group(2)}", url, count=1) if url else ""


def to_track(data: dict) -> Track | None:
    """JSON трека API -> Track. None — его не сыграть (заблокирован или
    доступен только отрывок по подписке Go+)."""
    if not data.get("title") or data.get("policy") in ("BLOCK", "SNIP"):
        return None
    meta = data.get("publisher_metadata") or {}
    user = data.get("user") or {}
    return Track(
        source="soundcloud",
        id=str(data["id"]),
        title=data["title"],
        artist=meta.get("artist") or user.get("username") or "",
        album=meta.get("album_title") or "",
        duration=(data.get("full_duration") or data.get("duration") or 0) / 1000 or None,
        kind="song",
        thumbnail=artwork(data.get("artwork_url") or user.get("avatar_url") or ""),
        # Ссылка — на того, кто загрузил: в SoundCloud страница есть у него.
        artists=((user["username"], str(user["id"])),) if user.get("id") and user.get("username") else (),
    )


def followers(n: int | None) -> str:
    """12345 -> «12,3K подписчиков» — коротко, как на сайте."""
    if not n:
        return ""
    if n >= 1_000_000:
        short = f"{n / 1_000_000:.1f}M"
    elif n >= 1000:
        short = f"{n / 1000:.1f}K"
    else:
        short = str(n)
    return short.replace(".0", "").replace(".", ",") + " подписчиков"


# Ряды главной SoundCloud приходят по-английски. Незнакомый оставляем как есть.
HOME_TITLES = {
    "More of what you like": "Ещё в твоём вкусе", "Recently Played": "Недавно играло",
    "Albums for you": "Альбомы для тебя", "Made for you": "Собрано для тебя",
    "Discover with Stations": "Новое по станциям", "Curated by SoundCloud": "Подборки SoundCloud",
    "Play it back": "Послушать ещё раз", "Trending by genre": "В тренде по жанрам",
    "Artists to watch out for": "На кого обратить внимание",
}
SYSTEM_PLAYLIST = "soundcloud:system-playlists:"  # подборки, собранные самим SoundCloud: своё место в API


def home_title(title: str) -> str:
    if title.startswith("Mixed for "):
        return "Миксы для " + title.removeprefix("Mixed for ")
    return HOME_TITLES.get(title, title)


def home_item(data: dict) -> BrowseItem | None:
    kind = data.get("kind")
    if kind == "user" and data.get("id"):
        return BrowseItem("artist", str(data["id"]), data.get("username") or "?",
                          followers(data.get("followers_count")) or "Автор", artwork(data.get("avatar_url") or ""))
    if kind == "system-playlist" and str(data.get("urn") or "").startswith(SYSTEM_PLAYLIST):
        return BrowseItem("playlist", data["urn"], data.get("short_title") or data.get("title") or "?",
                          data.get("short_description") or data.get("description") or "",
                          artwork(data.get("artwork_url") or data.get("calculated_artwork_url") or ""))
    if kind == "playlist":
        item = to_item(data)
        owner = (data.get("user") or {}).get("username") or ""
        return replace(item, subtitle=owner or item.subtitle) if item else None
    return None


def to_item(data: dict) -> BrowseItem | None:
    """Плейлист/альбом из API -> карточка страницы исполнителя."""
    if not data.get("id"):
        return None
    kind = "album" if data.get("is_album") or data.get("set_type") in ("album", "ep", "single") else "playlist"
    count = data.get("track_count")
    return BrowseItem(kind, str(data["id"]), data.get("title") or "?",
                      f"{count} {tracks_word(count)}" if count else "", artwork(data.get("artwork_url") or ""))


def found_card(data: dict) -> BrowseItem | None:
    """Альбом или плейлист из поиска: подпись — чей он; своей обложки нет — берём у песни внутри."""
    item = to_item(data)
    if item is None:
        return None
    owner = (data.get("user") or {}).get("username") or ""
    kind = "Альбом" if item.kind == "album" else ""
    cover = item.thumbnail or next((artwork(t["artwork_url"]) for t in data.get("tracks") or [] if t.get("artwork_url")), "")
    return BrowseItem(item.kind, item.id, item.title,
                      " • ".join(p for p in (kind, owner, "" if kind else item.subtitle) if p), cover)


class SoundCloudAPI:
    """Тонкий клиент api-v2: client_id со страницы сайта + (необязательно) токен."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        # Откуда брать токен входа для запросов ("" — без входа). Задаёт источник:
        # перед выдачей он сам обновит истекающий токен.
        self.auth: Callable[[], str] = lambda: ""
        self._client_id = ""
        self._lock = threading.Lock()
        # Запасной ключ, если со страницы не достали (сеть моргнула): ключ из
        # токена входа. Задаёт источник; "" — нет входа.
        self.fallback_client_id: Callable[[], str] = lambda: ""

    def client_id(self, fresh: bool = False) -> str:
        with self._lock:
            if fresh or not self._client_id:
                try:
                    self._client_id = self._fetch_client_id()
                except (RuntimeError, requests.RequestException) as err:
                    # Один сбой не должен останавливать музыку: прежний ключ или ключ из входа.
                    spare = self._client_id or self.fallback_client_id()
                    if not spare:
                        raise RuntimeError("Не удалось получить ключ SoundCloud (client_id) — "
                                           "нет сети или сайт поменялся") from err
                    print(f"SoundCloud: ключ со страницы не получен ({type(err).__name__}), беру запасной")
                    self._client_id = spare
            return self._client_id

    def _fetch_client_id(self) -> str:
        # Ключ лежит в одном из JS-файлов главной страницы — обычно в последних.
        # Сеть на телефоне иногда моргает — вторая попытка.
        for attempt in range(2):
            try:
                page = self.session.get("https://soundcloud.com/", timeout=15).text
                for src in reversed(re.findall(r'<script[^>]+src="([^"]+)"', page)):
                    script = self.session.get(src, timeout=15).text
                    match = re.search(r'client_id\s*[:=]\s*"([0-9a-zA-Z]{32})"', script)
                    if match:
                        return match.group(1)
            except requests.RequestException:
                if attempt:
                    raise
            if attempt == 0:
                time.sleep(1)
        raise RuntimeError("Не удалось получить ключ SoundCloud (client_id) — сайт поменялся?")

    def get(self, path: str, token: str | None = None, **params) -> dict | list:
        """GET к API. path — «/search/tracks» или полный next_href.
        token — свой (проверка входа), иначе — из self.auth()."""
        url = path if path.startswith("http") else API + path
        token = self.auth() if token is None else token
        headers = {"Authorization": f"OAuth {token}"} if token else {}
        for attempt in (0, 1):
            response = self.session.get(url, params={**params, "client_id": self.client_id(fresh=attempt == 1)},
                                        headers=headers, timeout=20)
            if response.status_code in (401, 403) and attempt == 0:
                continue  # возможно, ключ сменился — берём свежий и пробуем ещё раз
            response.raise_for_status()
            return response.json()
        raise AssertionError("unreachable")

    def send(self, method: str, path: str, json_body: dict | None = None) -> dict:
        """Изменяющий запрос (PUT/POST) от имени вошедшего аккаунта."""
        token = self.auth()
        if not token:
            raise LoginError("Вход в SoundCloud не выполнен или устарел")
        response = self.session.request(method, API + path, params={"client_id": self.client_id()},
                                        json=json_body, headers={"Authorization": f"OAuth {token}"}, timeout=20)
        response.raise_for_status()
        return response.json() if response.content else {}

    def pages(self, path: str, limit: int = 200, **params) -> list[dict]:
        """Все элементы списка с постраничной выдачей (next_href)."""
        items: list[dict] = []
        data = self.get(path, limit=limit, **params)
        while True:
            items.extend(data.get("collection") or [])
            next_href = data.get("next_href")
            if not next_href:
                return items
            # В next_href уже есть offset/limit; client_id добавит get().
            query = {k: v[0] for k, v in parse_qs(urlparse(next_href).query).items() if k != "client_id"}
            data = self.get(next_href.split("?")[0], **query)


class SoundCloudSource(Source):
    name = "soundcloud"
    title = "SoundCloud"
    supports_account = True

    def __init__(self) -> None:
        self.api = SoundCloudAPI()
        self.api.auth = self._access_token
        self.api.fallback_client_id = self._token_client_id
        self._account = ""
        self._user_id = 0
        self._access = ""      # токен доступа (JWT, живёт меньше суток)
        self._refresh = ""     # токен обновления (одноразовый: каждый раз выдают новый)
        self._session_dead = False  # обновить не дали — нужен новый вход
        self._auth_lock = threading.Lock()
        # Окно подписывается, чтобы сохранять обновлённые токены в хранилище:
        # старый токен обновления после использования больше не действует.
        self.secret_changed: Callable[[dict], None] | None = None
        self._cache: dict[str, tuple[Stream, float]] = {}
        self._lock = threading.Lock()

    # --- Поиск, плейлисты, похожие -------------------------------------------------

    def search(self, query: str, limit: int = 20) -> list[Track]:
        data = self.api.get("/search/tracks", q=query, limit=limit * 2)  # с запасом: часть — только Go+
        return [t for t in map(to_track, data.get("collection") or []) if t][:limit]

    def get_related(self, track: Track, limit: int = 20) -> list[Track]:
        data = self.api.get(f"/tracks/{track.id}/related", limit=limit)
        return [t for t in map(to_track, data.get("collection") or []) if t and t.id != track.id][:limit]

    def track_url(self, track: Track) -> str:
        url = self.api.get(f"/tracks/{track.id}").get("permalink_url") or ""
        if urlparse(url).scheme != "https" or urlparse(url).hostname != "soundcloud.com":
            raise ValueError("SoundCloud не дал ссылку на этот трек")
        return url

    def get_playlist(self, ref: str) -> RemotePlaylist:
        """ref — ссылка soundcloud.com/... (плейлист, альбом) или id плейлиста."""
        if ref == LIKES_ID:
            return self._likes()
        if ref.startswith(SYSTEM_PLAYLIST):
            data = self.api.get(f"/system-playlists/{ref}")
            tracks, skipped = self._full_tracks(data.get("tracks") or [])
            return RemotePlaylist(self.name, ref, data.get("short_title") or data.get("title") or "Плейлист",
                                  tracks, skipped, editable=False)
        if ref.isdigit():
            data = self.api.get(f"/playlists/{ref}", representation="full")
        else:
            url = ref if "://" in ref else "https://" + ref
            data = self.api.get("/resolve", url=url.split("?")[0])
            if data.get("kind") != "playlist":
                raise ValueError("Это не плейлист и не альбом SoundCloud")
        tracks, skipped = self._full_tracks(data.get("tracks") or [])
        owner = int((data.get("user") or {}).get("id") or 0)
        return RemotePlaylist(self.name, str(data["id"]), data.get("title") or "Плейлист", tracks, skipped,
                              editable=bool(owner) and owner == self._user_id, owner=str(owner or ""))

    def open_link(self, url: str) -> Link | None:
        """soundcloud.com/…, а также короткие on.soundcloud.com/… из «Поделиться»."""
        host = urlparse(url).netloc.lower()
        if not (host == "soundcloud.com" or host.endswith(".soundcloud.com") or host == "soundcloud.app.goo.gl"):
            return None
        if host in ("on.soundcloud.com", "soundcloud.app.goo.gl"):
            # Короткая ссылка — переадресация на полную.
            url = self.api.session.get(url, allow_redirects=True, timeout=15).url
        url = url.split("?")[0].replace("://m.soundcloud.com", "://soundcloud.com")
        data = self.api.get("/resolve", url=url)
        kind = data.get("kind")
        if kind == "track":
            track = to_track(data)
            if track is None:
                raise ValueError("Этот трек на SoundCloud недоступен для прослушивания")
            return Link("track", self.name, track.id, track.title, track)
        if kind == "playlist":
            return Link("playlist", self.name, str(data["id"]), data.get("title") or "")
        if kind == "user":
            return Link("artist", self.name, str(data["id"]), data.get("username") or "")
        raise ValueError("Не понял ссылку SoundCloud: открыть можно трек, плейлист, альбом или автора")

    # --- Исполнители (в SoundCloud — пользователи, загрузившие треки) ---------------

    supports_artists = True

    def get_artist(self, artist_id: str, name: str = "") -> ArtistPage:
        user = self.api.get(f"/users/{artist_id}")
        sections = []
        top = [t for t in map(to_track, self.api.get(f"/users/{artist_id}/toptracks", limit=50)
                              .get("collection") or []) if t]
        if top:
            sections.append(ArtistSection("Популярное", tracks=top))
        # Все треки — одна большая страница (до 200), новые сверху.
        everything = [t for t in map(to_track, self.api.get(f"/users/{artist_id}/tracks", limit=200)
                                     .get("collection") or []) if t]
        if everything and {t.id for t in everything} != {t.id for t in top}:  # не повторять тот же набор
            sections.append(ArtistSection("Все треки", tracks=everything))
        for path, title in (("albums", "Альбомы"), ("playlists_without_albums", "Плейлисты")):
            try:
                items = [i for i in map(to_item, self.api.get(f"/users/{artist_id}/{path}", limit=50)
                                        .get("collection") or []) if i]
            except Exception:
                items = []  # не самое важное — без этого раздела
            if items:
                sections.append(ArtistSection(title, items=items))
        return ArtistPage(self.name, str(artist_id), user.get("username") or name or "?",
                          thumbnail=artwork(user.get("avatar_url") or ""),
                          about=followers(user.get("followers_count")),
                          kind="Исполнитель" if user.get("verified") else "Автор",
                          sections=sections)

    def get_home(self, chip: str = "") -> HomePage:
        personal = bool(self._account and self._access_token())
        rows = []
        for row in self.api.get("/mixed-selections", limit=20).get("collection") or []:
            items = unique_items(map(home_item, (row.get("items") or {}).get("collection") or []))
            if personal and ":recently-played:" in str(row.get("urn")):
                items = self._recently_played() or items
            if items:
                rows.append(HomeRow(home_title(row.get("title") or ""), items))
        return HomePage(self.name, rows, personal=personal)

    def _recently_played(self) -> list[BrowseItem]:
        """Что слушали: исполнители, плейлисты, подборки. В самом ряду главной SoundCloud
        присылает последнего исполнителя двадцать раз подряд, а история лежит отдельно."""
        try:
            history = self.api.get("/me/play-history/contexts", token=self._access_token(), limit=25)
        except (requests.RequestException, LoginError) as err:
            print(f"Главная SoundCloud: историю не загрузить ({type(err).__name__})")
            return []
        return unique_items(home_item(c.get("user") or c.get("playlist") or c.get("system_playlist") or {})
                            for c in history.get("collection") or [])

    search_kinds = (("songs", "Композиции"), ("playlists", "Плейлисты"), ("albums", "Альбомы"), ("artists", "Исполнители"))

    def search_kind(self, query: str, kind: str) -> list[Track] | list[BrowseItem]:
        if kind == "songs":
            return self.search(query, 40)
        if kind == "artists":
            return self._search_users(query, 30)
        path = "/search/albums" if kind == "albums" else "/search/playlists_without_albums"
        return unique_items(map(found_card, self.api.get(path, q=query, limit=40).get("collection") or []))

    def _search_users(self, query: str, limit: int) -> list[BrowseItem]:
        users = self.api.get("/search/users", q=query, limit=limit).get("collection") or []
        return [BrowseItem("artist", str(u["id"]), u.get("username") or "?",
                           followers(u.get("followers_count")) or "Автор", artwork(u.get("avatar_url") or ""))
                for u in users if u.get("id")]

    def search_collections(self, query: str) -> list[BrowseItem]:
        """Авторы (до 4) и альбомы (до 8)."""
        items = self._search_users(query, 4)
        try:
            albums = self.api.get("/search/albums", q=query, limit=8).get("collection") or []
        except Exception:
            albums = []  # без альбомов — не беда, авторы уже есть
        return items + [card for card in map(found_card, albums) if card]

    def find_artist(self, name: str) -> str | None:
        users = self.api.get("/search/users", q=name, limit=5).get("collection") or []
        same = [u for u in users if (u.get("username") or "").strip().lower() == name.strip().lower()]
        best = (same or users or [{}])[0]
        return str(best["id"]) if best.get("id") else None

    def _full_tracks(self, items: list[dict]) -> tuple[list[Track], int]:
        """В плейлисте полные данные есть только у первых треков, у остальных —
        лишь id. Дозапрашиваем их пачками по 50 (столько API отдаёт за раз)."""
        full = {str(t["id"]): t for t in items if t.get("title")}
        missing = [str(t["id"]) for t in items if str(t["id"]) not in full]
        for i in range(0, len(missing), 50):
            for t in self.api.get("/tracks", ids=",".join(missing[i:i + 50])):
                full[str(t["id"])] = t
        tracks = [to_track(full[str(t["id"])]) if str(t["id"]) in full else None for t in items]
        playable = [t for t in tracks if t]
        return playable, len(tracks) - len(playable)

    # --- Воспроизведение и скачивание ---------------------------------------------

    def resolve(self, track: Track, video: bool = False) -> Stream:
        with self._lock:
            cached = self._cache.get(track.id)
            if cached and cached[1] > time.time():
                return cached[0]
        data = self.api.get(f"/tracks/{track.id}")
        transcodings = [t for t in (data.get("media") or {}).get("transcodings") or [] if not t.get("snipped")]
        if not transcodings:
            raise RuntimeError("SoundCloud не отдаёт этот трек целиком (только отрывок или недоступен)")
        # AAC 160 звучит лучше MP3 128 — его первым.
        transcodings.sort(key=lambda t: "mp4" not in t["format"]["mime_type"])
        url = self.api.get(transcodings[0]["url"], track_authorization=data.get("track_authorization", ""))["url"]
        stream = Stream(uri=url, headers={"User-Agent": USER_AGENT})
        with self._lock:
            # Ссылка подписана и живёт ограниченное время; 10 минут — с запасом.
            self._cache[track.id] = (stream, time.time() + 600)
        return stream

    def forget(self, track: Track) -> None:
        with self._lock:
            self._cache.pop(track.id, None)

    def can_download(self, track: Track) -> bool:
        return True

    def download(self, track: Track, folder: Path, progress: Callable[[float], None]) -> Path:
        """yt-dlp склеивает кусочки HLS в один .m4a — без ffmpeg."""
        folder.mkdir(parents=True, exist_ok=True)

        def hook(d: dict) -> None:
            # У HLS размер заранее неизвестен — прогресс считаем по кусочкам.
            done, total = d.get("fragment_index"), d.get("fragment_count")
            if d.get("status") == "downloading" and done and total:
                progress(min(done / total, 1.0))

        opts = {
            "format": "bestaudio/best",
            "outtmpl": str(folder / f"sc-{track.id}.%(ext)s"),
            "progress_hooks": [hook],
            "quiet": True, "no_warnings": True, "noprogress": True, "fixup": "never",
            # Иначе при обрыве связи yt-dlp пропускает недокачанные кусочки и отдаёт полпесни как готовую.
            "skip_unavailable_fragments": False,
            "retries": 10, "fragment_retries": 10,   # сеть моргнула; сам yt-dlp без этого не повторяет
        }
        # Недокачанное без записи о том, сколько его: yt-dlp дописал бы песню к нему ещё раз целиком.
        for part in folder.glob(f"sc-{track.id}.*.part"):
            if not part.with_name(part.name.removesuffix(".part") + ".ytdl").exists():
                part.unlink(missing_ok=True)
        from yt_dlp import YoutubeDL  # лениво: импорт yt-dlp — 1–4 с, при запуске он не нужен
        problem = ""
        try:
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(f"https://api.soundcloud.com/tracks/{track.id}", download=True)
        except Exception as err:
            problem = str(err) or type(err).__name__
        if problem:
            # Исключение yt-dlp держит недокачанный файл открытым, и Windows не дала бы следующей попытке его тронуть.
            gc.collect()
            raise RuntimeError(problem)
        downloads = info.get("requested_downloads") or [{}]
        path = Path(downloads[0].get("filepath") or ydl.prepare_filename(info))
        if not path.is_file():
            raise RuntimeError(f"yt-dlp не сохранил файл ({path.name})")
        # Кусочки склеены каждый со своим оглавлением — плеер на телефоне видел
        # бы только первые ~10 с. Ставим одно оглавление на весь файл.
        from ..mp4fix import merge_sidx
        merge_sidx(path)
        return path

    # --- Аккаунт ------------------------------------------------------------------

    @property
    def account(self) -> str:
        return self._account

    def account_warning(self) -> str:
        if self._session_dead:
            return "Вход устарел — войди заново"
        if self._account and not self._refresh:
            exp = token_claims(self._access).get("exp")
            if exp:
                left = exp - time.time()
                return ("Токен истёк — подключись заново" if left <= 0 else
                        f"Вход без автообновления — истечёт через {max(left / 3600, 1):.0f} ч")
        return ""

    def login(self, text: str) -> dict:
        access, refresh = parse_credentials(text)
        with self._auth_lock:
            self._access, self._refresh, self._session_dead = access, refresh, False
            if refresh:
                # Сразу обновляем: так проверяем токен обновления и получаем
                # свежую пару (вставленная могла уже наполовину истечь).
                try:
                    self._do_refresh()
                except LoginError:
                    if not access:
                        raise LoginError("SoundCloud не принял oauth_refresh_token. Вставь ещё и значение "
                                         "oauth_token — с новой строки: в нём ключ, для которого выдан "
                                         "токен обновления") from None
                    # Доступ ещё действует — входим без автообновления (карточка предупредит).
                    self._access, self._refresh, self._session_dead = access, "", False
            if self._expires_soon():
                raise LoginError("Этот oauth_token уже истёк. Обнови страницу soundcloud.com (F5) и "
                                 "скопируй свежие oauth_token и oauth_refresh_token")
            access = self._access
        try:
            me = self.api.get("/me", token=access)
        except requests.HTTPError as err:
            raise LoginError("SoundCloud не принял токен: он устарел или скопирован не целиком") from err
        name = me.get("username") or me.get("full_name") or "аккаунт"
        with self._lock:
            self._account, self._user_id = name, int(me["id"])
        return self._secret()

    def _secret(self) -> dict:
        return {"access": self._access, "refresh": self._refresh,
                "account": self._account, "user_id": self._user_id}

    def restore_login(self, secret: dict) -> None:
        with self._auth_lock:
            self._access = secret.get("access") or secret.get("token") or ""  # «token» — старый формат
            self._refresh = secret.get("refresh") or ""
            self._session_dead = False
        with self._lock:
            self._account = secret.get("account") or "аккаунт"
            self._user_id = int(secret.get("user_id") or 0)  # нет — узнаем при первом запросе

    @property
    def login_dead(self) -> bool:
        # Обновить токен уже нельзя, но пока старый не истёк — всё ещё работает.
        return bool(self._account) and self._session_dead and \
            token_claims(self._access).get("exp", 0) <= time.time()

    def logout(self) -> None:
        with self._auth_lock:
            self._access = self._refresh = ""
        with self._lock:
            self._account, self._user_id = "", 0

    def _expires_soon(self) -> bool:
        exp = token_claims(self._access).get("exp")
        if not exp:
            return not self._access  # старый токен «2-…» не истекает; нет никакого — нужен
        return exp - time.time() < REFRESH_BEFORE

    def _access_token(self) -> str:
        """Токен для запроса; истекающий — сначала обновить. Ошибка обновления
        не ломает поиск и игру: они работают и без входа."""
        with self._auth_lock:
            if self._refresh and not self._session_dead and self._expires_soon():
                try:
                    self._do_refresh()
                except LoginError:
                    pass  # _session_dead уже отмечен
                except requests.RequestException:
                    pass  # нет сети — попробуем в следующий раз
            if not self._access or (token_claims(self._access).get("exp", time.time() + 1) <= time.time()):
                return ""
            return self._access

    def _token_client_id(self) -> str:
        claims = token_claims(self._access or "")
        return str(claims.get("client_id") or claims.get("azp") or claims.get("cid") or "")

    def _do_refresh(self) -> None:
        """Обменять токен обновления на новую пару. Вызывать под _auth_lock."""
        # Токен обновления выдан конкретному приложению SoundCloud — его ключ
        # записан в токене доступа. Ключ со страницы — только запасной вариант.
        claims = token_claims(self._access)
        client_id = claims.get("client_id") or claims.get("azp") or claims.get("cid") or self.api.client_id()
        response = self.api.session.post(TOKEN_URL, data={
            "client_id": client_id, "grant_type": "refresh_token", "refresh_token": self._refresh,
        }, timeout=20)
        if response.status_code in (400, 401, 403):
            # В журнал — причину (без токенов): invalid_grant / invalid_client и т.п.
            print(f"SoundCloud: обновление токена отклонено: {response.status_code} {response.text[:120]} "
                  f"(client_id из {'токена' if claims.get('client_id') else 'страницы'})")
            self._session_dead = True
            raise LoginError("SoundCloud не принял oauth_refresh_token: он уже использован или устарел. "
                             "Возьми свежий (см. инструкцию)")
        response.raise_for_status()
        data = response.json()
        # Новый токен обновления запоминаем первым делом: старый уже недействителен.
        self._refresh = data.get("refresh_token") or self._refresh
        self._access = data["access_token"]
        if self.secret_changed and self._account:
            self.secret_changed(self._secret())

    def _my_id(self) -> int:
        """id своего аккаунта. Если его почему-то нет (старая запись входа),
        спрашиваем у SoundCloud, а не шлём запрос про пользователя «0» —
        на него сервер отвечает непонятной ошибкой 500."""
        if self._user_id:
            return self._user_id
        token = self._access_token() if self._account else ""
        if not token:
            raise LoginError("«Понравившиеся» SoundCloud видны только после входа: "
                             "страница «Подключения» → SoundCloud")
        me = self.api.get("/me", token=token)
        with self._lock:
            self._user_id = int(me["id"])
        if self.secret_changed:
            self.secret_changed(self._secret())  # запомнить id на будущее
        return self._user_id

    def _whole_playlist(self, remote_id: str) -> dict:
        """Плейлист перед перезаписью. Пришёл не целиком — не трогаем: записав
        неполный список, мы стёрли бы остальные треки на SoundCloud."""
        data = self.api.get(f"/playlists/{remote_id}")
        if len(data.get("tracks") or []) < int(data.get("track_count") or 0):
            raise ValueError("SoundCloud прислал плейлист не полностью — ничего не меняю, попробуй ещё раз")
        return data

    @staticmethod
    def _write_error(action: str, err: requests.HTTPError) -> Exception:
        code = err.response.status_code if err.response is not None else 0
        if code == 401:
            return LoginError("Вход в SoundCloud устарел — подключись заново на странице «Подключения»")
        # Изменения через api-v2 SoundCloud закрывает защитой от ботов: вместо
        # ответа присылает капчу. Обходить её не пытаемся — честно говорим, как быть.
        if code == 403 and "captcha" in err.response.text:
            return ValueError("SoundCloud требует проверку «я не робот» и не даёт плееру менять плейлисты. "
                              "Сделай это в приложении SoundCloud — сюда всё придёт само")
        return ValueError(f"SoundCloud не дал {action} (ошибка {code})" if code else f"SoundCloud не дал {action}")

    def add_to_account_playlist(self, remote_id: str, tracks: list[Track]) -> None:
        ids = [int(t.id) for t in tracks if t.source == self.name and t.id.isdigit()]
        if not ids:
            raise ValueError("В плейлист SoundCloud можно добавить только трек с SoundCloud")
        try:
            if remote_id == LIKES_ID:  # «Понравившиеся» — это лайки
                for track_id in ids:
                    self.api.send("PUT", f"/users/{self._my_id()}/track_likes/{track_id}")
                return
            # API меняет плейлист целиком: текущий список треков + новые.
            data = self._whole_playlist(remote_id)
            if int((data.get("user") or {}).get("id") or 0) != self._my_id():
                raise ValueError("Это чужой плейлист SoundCloud — добавлять в него можно только автору")
            current = [int(t["id"]) for t in data.get("tracks") or []]
            self.api.send("PUT", f"/playlists/{remote_id}", {"playlist": {"tracks": current + ids}})
        except requests.HTTPError as err:
            print(f"SoundCloud: добавить в плейлист не удалось: {err}")
            raise self._write_error("добавить трек", err) from err
        except requests.RequestException as err:
            raise ValueError("Нет связи с SoundCloud — попробуй ещё раз") from err

    def remove_from_account_playlist(self, remote_id: str, items: list[tuple[Track, int]]) -> None:
        try:
            if remote_id == LIKES_ID:
                for track, _ in items:
                    self.api.send("DELETE", f"/users/{self._my_id()}/track_likes/{track.id}")
                return
            data = self._whole_playlist(remote_id)
            if int((data.get("user") or {}).get("id") or 0) != self._my_id():
                raise ValueError("Это чужой плейлист SoundCloud — убирать из него может только автор")
            wanted = {(t.id, n) for t, n in items}
            seen: dict[str, int] = {}
            keep = []
            for t in data.get("tracks") or []:
                tid = str(t["id"])
                n = seen.get(tid, 0)
                seen[tid] = n + 1
                if (tid, n) not in wanted:
                    keep.append(int(tid))
            self.api.send("PUT", f"/playlists/{remote_id}", {"playlist": {"tracks": keep}})
        except requests.HTTPError as err:
            print(f"SoundCloud: убрать из плейлиста не удалось: {err}")
            raise self._write_error("убрать трек", err) from err
        except requests.RequestException as err:
            raise ValueError("Нет связи с SoundCloud — попробуй ещё раз") from err

    def _likes(self) -> RemotePlaylist:
        items = self.api.pages(f"/users/{self._my_id()}/track_likes")
        tracks = [to_track(i["track"]) for i in items if i.get("track")]
        playable = [t for t in tracks if t]
        return RemotePlaylist(self.name, LIKES_ID, "Понравившиеся", playable, len(items) - len(playable))

    def get_account_playlists(self) -> tuple[list[RemotePlaylist], int]:
        """«Понравившиеся» + свои плейлисты и альбомы + плейлисты, которые ты лайкнул."""
        if not self._account:
            raise LoginError("Вход в SoundCloud не выполнен")
        if not self._access_token():
            raise LoginError("Вход в SoundCloud устарел — отключи площадку и подключись заново")
        playlists, failed = [], 0
        user_id = self._my_id()
        try:
            playlists.append(self._likes())
        except Exception:
            failed += 1
        ids: list[str] = []
        for path, key in ((f"/users/{user_id}/playlists", None),
                          (f"/users/{user_id}/playlist_likes", "playlist")):
            try:
                items = self.api.pages(path, limit=50)
            except Exception:
                failed += 1
                continue
            for item in items:
                playlist = item.get(key) if key else item
                if playlist and playlist.get("id") and str(playlist["id"]) not in ids:
                    ids.append(str(playlist["id"]))
        for playlist_id in ids:
            try:
                playlists.append(self.get_playlist(playlist_id))
            except Exception:
                failed += 1
        return playlists, failed
