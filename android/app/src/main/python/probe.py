"""Этап A1: разведка — работает ли код плеера с ПК на телефоне.

Каждая функция делает одну проверку и возвращает строку для экрана:
что получилось и сколько заняло. Вызывает их MainActivity по кнопке.
"""
import os
import time
import traceback

_yt = None
_sc = None
_found = {}


def setup(cache_dir: str) -> str:
    """Куда yt-dlp и прочие пишут кэш: в папку приложения (своего ~ на Android нет)."""
    os.environ.setdefault("XDG_CACHE_HOME", cache_dir)
    os.environ.setdefault("HOME", cache_dir)
    import sys
    return f"Python {sys.version.split()[0]} запущен"


def _timed(title, fn):
    start = time.time()
    try:
        text = fn()
        return f"✓ {title} — {time.time() - start:.1f} с\n{text}"
    except Exception as err:
        tb = traceback.format_exc().strip().splitlines()[-3:]
        return f"✗ {title} — {time.time() - start:.1f} с\n{type(err).__name__}: {err}\n" + "\n".join(tb)


def import_sources() -> str:
    def run():
        global _yt, _sc
        from player.sources.ytmusic import YouTubeMusicSource
        from player.sources.soundcloud import SoundCloudSource
        _yt, _sc = YouTubeMusicSource(), SoundCloudSource()
        return "player.sources (код с ПК) загружен"
    return _timed("Импорт ytmusicapi, yt-dlp, requests", run)


def _list(tracks):
    return "\n".join(f"  {t.title} — {t.artist}" for t in tracks[:5])


def search_ytm(query: str) -> str:
    def run():
        tracks = _yt.search(query)
        _found["ytm"] = tracks
        return f"найдено {len(tracks)}:\n" + _list(tracks)
    return _timed(f"YouTube Music: поиск «{query}»", run)


def search_sc(query: str) -> str:
    def run():
        tracks = _sc.search(query)
        _found["sc"] = tracks
        return f"найдено {len(tracks)}:\n" + _list(tracks)
    return _timed(f"SoundCloud: поиск «{query}»", run)


def _describe(stream):
    host = stream.uri.split("/")[2] if "://" in stream.uri else stream.uri[:40]
    return f"  поток: {host}…"


def resolve_sc() -> str:
    track = _found["sc"][0]
    return _timed(f"SoundCloud: ссылка на «{track.title}»", lambda: _describe(_sc.resolve(track)))


def resolve_ytm() -> str:
    track = _found["ytm"][0]
    return _timed(f"YouTube Music: ссылка на «{track.title}» (yt-dlp, без JS)",
                  lambda: _describe(_yt.resolve(track)))


def _download_speed(stream, size=2_000_000):
    """Скачать первые ~2 МБ потока: ссылка не только выдана, но и реально отдаёт звук."""
    import requests
    start = time.time()
    got = 0
    headers = dict(stream.headers)
    headers["Range"] = f"bytes=0-{size - 1}"
    with requests.get(stream.uri, headers=headers, stream=True, timeout=20) as r:
        r.raise_for_status()
        for chunk in r.iter_content(65536):
            got += len(chunk)
            if got >= size:
                break
    spent = time.time() - start
    return f"HTTP {r.status_code}, {got / 1e6:.1f} МБ за {spent:.1f} с ({got / 1e6 / max(spent, 0.01):.1f} МБ/с)"


def stream_check_ytm(count: int = 3) -> str:
    def run():
        lines = []
        for track in [t for t in _found["ytm"] if t.kind == "song"][:count]:
            t0 = time.time()
            stream = _yt.resolve(track)
            resolved = time.time() - t0
            lines.append(f"  {track.title}: ссылка {resolved:.1f} с, {_download_speed(stream)}")
        return "\n".join(lines)
    return _timed("YouTube Music: потоки реально качаются", run)


def stream_check_sc() -> str:
    def run():
        track = _found["sc"][0]
        stream = _sc.resolve(track)
        if ".m3u8" in stream.uri or "playlist" in stream.uri:
            import requests
            first = [l for l in requests.get(stream.uri, timeout=20).text.splitlines() if l and not l.startswith("#")][0]
            return f"  HLS-плейлист получен, первый кусок: {first.split('/')[2] if '://' in first else first[:40]}"
        return "  " + _download_speed(stream)
    return _timed("SoundCloud: поток реально качается", run)
