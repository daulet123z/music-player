"""Источник: YouTube Music (без входа в аккаунт).

Две неофициальные библиотеки, у каждой своя роль:
  ytmusicapi — поиск и метаданные (название, исполнитель, длительность);
  yt-dlp     — по videoId достаёт прямую ссылку на аудиопоток.
yt-dlp для YouTube нужен JS-движок Deno (libs/deno.exe) — он решает
JS-«задачки», которыми YouTube защищает ссылки. Отсюда ~3–5 с на resolve.
"""
from __future__ import annotations

import locale
import threading
import time
from urllib.parse import parse_qs, urlparse

from ytmusicapi import YTMusic
from yt_dlp import YoutubeDL

from .base import Source, Stream, Track

WATCH_URL = "https://music.youtube.com/watch?v={}"


def reset_numeric_locale() -> None:
    """libmpv требует LC_NUMERIC="C" (точка как разделитель дробей).
    YTMusic() при создании переключает локаль всего процесса — возвращаем."""
    locale.setlocale(locale.LC_NUMERIC, "C")


class YouTubeMusicSource(Source):
    name = "ytmusic"

    def __init__(self) -> None:
        # Язык оставляем английским: ytmusicapi разбирает ответы по служебным
        # словам интерфейса, и с английским он работает надёжнее всего.
        self._yt = YTMusic()
        reset_numeric_locale()
        # Кэш ссылок: videoId -> (Stream, когда протухнет). Повторное
        # воспроизведение того же трека не ждёт yt-dlp ещё 5 секунд.
        self._cache: dict[str, tuple[Stream, float]] = {}
        self._lock = threading.Lock()  # resolve может идти из нескольких потоков

    def search(self, query: str, limit: int = 20) -> list[Track]:
        results = self._yt.search(query, filter="songs", limit=limit)
        tracks = []
        for r in results:
            if not r.get("videoId"):
                continue  # изредка попадаются элементы без видео
            tracks.append(Track(
                source=self.name,
                id=r["videoId"],
                title=r.get("title") or "?",
                artist=", ".join(a["name"] for a in r.get("artists") or []),
                album=(r.get("album") or {}).get("name", ""),
                duration=r.get("duration_seconds"),
            ))
        return tracks

    def resolve(self, track: Track) -> Stream:
        with self._lock:
            cached = self._cache.get(track.id)
            if cached and cached[1] > time.time() + 60:  # минута запаса
                return cached[0]

        opts = {"format": "bestaudio/best", "quiet": True, "no_warnings": True, "noplaylist": True}
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(WATCH_URL.format(track.id), download=False)

        # Без этих заголовков (User-Agent и т.п.) сервер может ответить 403.
        stream = Stream(uri=info["url"], headers=dict(info.get("http_headers") or {}))
        with self._lock:
            self._cache[track.id] = (stream, self._expires_at(info["url"]))
        return stream

    @staticmethod
    def _expires_at(url: str) -> float:
        # Ссылки googlevideo содержат параметр expire=<unix-время>.
        expire = parse_qs(urlparse(url).query).get("expire", [""])[0]
        return float(expire) if expire.isdigit() else time.time() + 3600
