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
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from ytmusicapi import YTMusic
from yt_dlp import YoutubeDL

from ..lyrics import LyricLine, Lyrics, plain_lines
from .base import RemotePlaylist, Source, Stream, Track

WATCH_URL = "https://music.youtube.com/watch?v={}"
# Видео не выше 720p (экономим трафик: окно клипа обычно небольшое). H.264
# (avc1) — первым: его декодирует видеокарта почти любого компьютера.
VIDEO_FORMAT = ("bestvideo[height<=720][vcodec^=avc1]+bestaudio/"
                "bestvideo[height<=720]+bestaudio/best[height<=720]/best")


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
        self._cache: dict[tuple[str, bool], tuple[Stream, float]] = {}
        self._inflight: dict[tuple[str, bool], Future] = {}  # (videoId, видео?) -> «результат, который ещё грузится»
        self._lock = threading.Lock()  # resolve может идти из нескольких потоков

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

        def author(video_id: str) -> str:
            try:
                details = self._yt.get_song(video_id).get("videoDetails") or {}
            except Exception:
                return ""  # не вышло — оставим без исполнителя, это не повод ронять поиск
            return clean_author(details.get("author") or "")

        with ThreadPoolExecutor(max_workers=8) as pool:
            names = list(pool.map(author, [tracks[i].id for i in missing]))
        tracks = list(tracks)
        for i, name in zip(missing, names):
            if name:
                tracks[i] = replace(tracks[i], artist=name)  # Track неизменяемый — делаем копию
        return tracks

    def get_playlist(self, ref: str) -> RemotePlaylist:
        playlist_id = parse_playlist_id(ref)
        # limit=None — все треки. Для больших плейлистов ytmusicapi сам
        # догружает их порциями по 100 (так же листает и сайт).
        data = self._yt.get_playlist(playlist_id, limit=None)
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
                album=(item.get("album") or {}).get("name", ""),
                duration=item.get("duration_seconds"),
                # ATV (Audio Track Video) — песня с обложкой альбома;
                # OMV — официальный клип, UGC — загруженное пользователем видео.
                kind="song" if item.get("videoType") == "MUSIC_VIDEO_TYPE_ATV" else "video",
                thumbnail=self._best_thumbnail(item),
            ))
        tracks = self._fill_missing_artists(tracks)
        return RemotePlaylist(self.name, playlist_id, data.get("title") or "Плейлист", tracks, skipped)

    def get_related(self, track: Track, limit: int = 20) -> list[Track]:
        """Похожие: очередь «Далее», которую YouTube Music строит после трека
        (микс RDAMVM…, ~50 треков, первый — сам трек). Это то же, что сайт
        включает в автовоспроизведении."""
        data = self._yt.get_watch_playlist(videoId=track.id, limit=limit + 1)
        tracks = [self._watch_item_to_track(item) for item in data.get("tracks") or []]
        return [t for t in tracks if t is not None and t.id != track.id][:limit]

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
            "format": "bestaudio/best",
            "outtmpl": str(folder / f"{track.id}.%(ext)s"),
            "progress_hooks": [hook],
            "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
            "fixup": "never",  # «починки» контейнера требуют ffmpeg, которого нет
        }
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(WATCH_URL.format(track.id), download=True)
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
        opts = {"format": VIDEO_FORMAT if video else "bestaudio/best",
                "quiet": True, "no_warnings": True, "noplaylist": True}
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(WATCH_URL.format(video_id), download=False)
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
        return stream, self._expires_at(main["url"])

    @staticmethod
    def _expires_at(url: str) -> float:
        # Ссылки googlevideo содержат параметр expire=<unix-время>.
        expire = parse_qs(urlparse(url).query).get("expire", [""])[0]
        return float(expire) if expire.isdigit() else time.time() + 3600
