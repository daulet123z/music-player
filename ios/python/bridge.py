"""Дверь из Swift в общий код: Swift зовёт call("имя функции core", аргументы в JSON).

Сам core.py — тот же, что в Android-приложении; при сборке он кладётся рядом.
"""
from __future__ import annotations

import json
import sys
import traceback


class KeychainCipher:
    """Шифр хранилища входов: AES-GCM, ключ лежит в Keychain (VaultKey.swift). Не вышло — исключение."""

    def protect(self, data: bytes) -> bytes:
        import _native   # модуль самого приложения, см. PythonBridge.m
        return _native.protect(data)

    def unprotect(self, data: bytes) -> bytes:
        import _native
        return _native.unprotect(data)


class SpotifyWindow:
    """Невидимое окно с сайтом Spotify (SpotifyWindow.swift): те же функции, что у окна на Android."""

    def _call(self, name: str, *args) -> str:
        import _native
        return _native.web(name, json.dumps(args))

    def start(self, cookies: str, script: str, blocked: str) -> None:
        self._call("start", cookies, script, blocked)

    def open(self, url: str) -> None:
        self._call("open", url)

    def run(self, code: str, timeout_ms: int) -> str:
        return self._call("run", code, timeout_ms)

    def cookies(self) -> str:
        return self._call("cookies")

    def close(self) -> None:
        self._call("close")


def start(data_dir: str) -> str:
    import core
    from player.sources.ytmusic import YouTubeMusicSource
    # AVPlayer не играет WebM/Opus, который YouTube отдаёт первым, — просим AAC в MP4.
    YouTubeMusicSource.audio_format = "bestaudio[ext=m4a]/best[ext=mp4]/bestaudio/best"
    core.start(data_dir, KeychainCipher(), web=SpotifyWindow())
    core._db(lambda: core._library.downloads_moved(core._downloads_dir))
    return sys.version.split()[0]


_progress: dict[str, float] = {}   # какая часть песни уже скачана: Swift спрашивает сам


class _Listener:
    def __init__(self, key: str) -> None:
        self._key = key

    def onProgress(self, fraction: float) -> None:  # noqa: N802 — так его зовёт core.py
        _progress[self._key] = fraction


def download(track_json: str) -> str:
    import core
    key = core._key(core.track_from_json(track_json))
    try:
        return core.download(track_json, _Listener(key))
    finally:
        _progress.pop(key, None)


def download_progress(key: str) -> float:
    return _progress.get(key, 0.0)


def online() -> bool:
    """Интернет действительно есть, а не только значок сети. Без него ответ — через несколько секунд."""
    from player import net
    return net.online()


def spotify_window_check() -> str:
    """Для самопроверки сборки: открыть сайт Spotify гостем и посмотреть, видны ли его вопросы. Вход не нужен."""
    from player.spotify_page import PhonePage
    with PhonePage(SpotifyWindow(), {}) as page:
        page.open("/album/4aawyAB9vmqN3uQ7FjRGTy")   # на главной сайт гостя ни о чём не спрашивает
        page.wait_for("getAlbum", timeout=40)
        sent = page._run("performance.getEntriesByType('resource').filter(e => e.name.includes('/pathfinder/')).length", 5)
        return f"{page.describe()}, отправлено вопросов: {sent}"


_OWN = {f.__name__: f for f in (start, download, download_progress, online, spotify_window_check)}   # остальное — в core.py


def call(name: str, args_json: str) -> str:
    """{"ok": ответ} или {"error": текст для человека}. Исключения наружу не выпускаем: там Swift."""
    try:
        args = json.loads(args_json)
        function = _OWN.get(name)
        if function is None:
            import core
            function = getattr(core, name)
        result = function(*args)
        return json.dumps({"ok": result}, ensure_ascii=False)
    except BaseException as err:  # noqa: BLE001
        traceback.print_exc()
        return json.dumps({"error": str(err) or type(err).__name__, "kind": type(err).__name__}, ensure_ascii=False)
