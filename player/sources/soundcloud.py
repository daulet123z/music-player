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

import re
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

import requests
from yt_dlp import YoutubeDL

from .base import RemotePlaylist, Source, Stream, Track

API = "https://api-v2.soundcloud.com"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
LIKES_ID = "likes"  # «Понравившиеся» аккаунта: в SoundCloud это не плейлист, id наш
# Токен вида 2-123456-789012-AbCdEfGh... (из cookie oauth_token или заголовка Authorization).
_TOKEN = re.compile(r"\b(2-\d+-\d+-[A-Za-z0-9]+)\b")
_ARTWORK_SIZE = re.compile(r"-(large|t\d+x\d+|crop|original|mini|tiny|small|badge)\.(jpg|png)")


class LoginError(Exception):
    """Вход не удался — текст можно показывать пользователю как есть."""


def parse_token(text: str) -> str:
    """Достать OAuth-токен из того, что вставил пользователь: значение cookie
    oauth_token, строка «oauth_token=...», заголовок «Authorization: OAuth ...»
    или целиком cURL-запрос к api-v2.soundcloud.com."""
    match = _TOKEN.search(text)
    if not match:
        raise LoginError("Не нашёл токен. Нужно значение cookie oauth_token — оно начинается с «2-»")
    return match.group(1)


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
    )


class SoundCloudAPI:
    """Тонкий клиент api-v2: client_id со страницы сайта + (необязательно) токен."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.token = ""
        self._client_id = ""
        self._lock = threading.Lock()

    def client_id(self, fresh: bool = False) -> str:
        with self._lock:
            if fresh or not self._client_id:
                self._client_id = self._fetch_client_id()
            return self._client_id

    def _fetch_client_id(self) -> str:
        # Ключ лежит в одном из JS-файлов главной страницы — обычно в последних.
        page = self.session.get("https://soundcloud.com/", timeout=15).text
        for src in reversed(re.findall(r'<script[^>]+src="([^"]+)"', page)):
            script = self.session.get(src, timeout=15).text
            match = re.search(r'client_id\s*:\s*"([0-9a-zA-Z]{32})"', script)
            if match:
                return match.group(1)
        raise RuntimeError("Не удалось получить ключ SoundCloud (client_id) — сайт поменялся?")

    def get(self, path: str, token: str | None = None, **params) -> dict | list:
        """GET к API. path — «/search/tracks» или полный next_href.
        token — свой (проверка входа), иначе — сохранённый self.token."""
        url = path if path.startswith("http") else API + path
        token = self.token if token is None else token
        headers = {"Authorization": f"OAuth {token}"} if token else {}
        for attempt in (0, 1):
            response = self.session.get(url, params={**params, "client_id": self.client_id(fresh=attempt == 1)},
                                        headers=headers, timeout=20)
            if response.status_code in (401, 403) and attempt == 0:
                continue  # возможно, ключ сменился — берём свежий и пробуем ещё раз
            response.raise_for_status()
            return response.json()
        raise AssertionError("unreachable")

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
        self._account = ""
        self._user_id = 0
        self._cache: dict[str, tuple[Stream, float]] = {}
        self._lock = threading.Lock()

    # --- Поиск, плейлисты, похожие -------------------------------------------------

    def search(self, query: str, limit: int = 20) -> list[Track]:
        data = self.api.get("/search/tracks", q=query, limit=limit * 2)  # с запасом: часть — только Go+
        return [t for t in map(to_track, data.get("collection") or []) if t][:limit]

    def get_related(self, track: Track, limit: int = 20) -> list[Track]:
        data = self.api.get(f"/tracks/{track.id}/related", limit=limit)
        return [t for t in map(to_track, data.get("collection") or []) if t and t.id != track.id][:limit]

    def get_playlist(self, ref: str) -> RemotePlaylist:
        """ref — ссылка soundcloud.com/... (плейлист, альбом) или id плейлиста."""
        if ref == LIKES_ID:
            return self._likes()
        if ref.isdigit():
            data = self.api.get(f"/playlists/{ref}", representation="full")
        else:
            url = ref if "://" in ref else "https://" + ref
            data = self.api.get("/resolve", url=url.split("?")[0])
            if data.get("kind") != "playlist":
                raise ValueError("Это не плейлист и не альбом SoundCloud")
        tracks, skipped = self._full_tracks(data.get("tracks") or [])
        return RemotePlaylist(self.name, str(data["id"]), data.get("title") or "Плейлист", tracks, skipped)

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
        }
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(f"https://api.soundcloud.com/tracks/{track.id}", download=True)
        downloads = info.get("requested_downloads") or [{}]
        path = Path(downloads[0].get("filepath") or ydl.prepare_filename(info))
        if not path.is_file():
            raise RuntimeError(f"yt-dlp не сохранил файл ({path.name})")
        return path

    # --- Аккаунт ------------------------------------------------------------------

    @property
    def account(self) -> str:
        return self._account

    def login(self, text: str) -> dict:
        token = parse_token(text)
        try:
            me = self.api.get("/me", token=token)
        except requests.HTTPError as err:
            raise LoginError("SoundCloud не принял токен: он устарел или скопирован не целиком") from err
        name = me.get("username") or me.get("full_name") or "аккаунт"
        with self._lock:
            self.api.token, self._account, self._user_id = token, name, int(me["id"])
        return {"token": token, "account": name, "user_id": int(me["id"])}

    def restore_login(self, secret: dict) -> None:
        with self._lock:
            self.api.token = secret["token"]
            self._account = secret.get("account") or "аккаунт"
            self._user_id = int(secret["user_id"])

    def logout(self) -> None:
        with self._lock:
            self.api.token, self._account, self._user_id = "", "", 0

    def _likes(self) -> RemotePlaylist:
        items = self.api.pages(f"/users/{self._user_id}/track_likes")
        tracks = [to_track(i["track"]) for i in items if i.get("track")]
        playable = [t for t in tracks if t]
        return RemotePlaylist(self.name, LIKES_ID, "Понравившиеся", playable, len(items) - len(playable))

    def get_account_playlists(self) -> tuple[list[RemotePlaylist], int]:
        """«Понравившиеся» + свои плейлисты и альбомы + плейлисты, которые ты лайкнул."""
        if not self._account:
            raise LoginError("Вход в SoundCloud не выполнен")
        playlists, failed = [], 0
        try:
            playlists.append(self._likes())
        except Exception:
            failed += 1
        ids: list[str] = []
        for path, key in ((f"/users/{self._user_id}/playlists", None),
                          (f"/users/{self._user_id}/playlist_likes", "playlist")):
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
