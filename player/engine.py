"""Обёртка над libmpv: всё, что плеер умеет делать со звуком.

Зачем обёртка, а не mpv напрямую везде: если когда-нибудь сменим движок
(например, на VLC), переписать придётся только этот файл.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

from .sources import Track

# libmpv-2.dll не ставится через pip — это нативная библиотека.
# Кладём её в папку libs/ рядом с проектом и говорим Windows искать DLL там.
LIBS_DIR = Path(__file__).resolve().parent.parent / "libs"
if sys.platform == "win32" and LIBS_DIR.is_dir():
    os.add_dll_directory(str(LIBS_DIR))
    os.environ["PATH"] = str(LIBS_DIR) + os.pathsep + os.environ.get("PATH", "")

import mpv  # noqa: E402  (импорт после настройки пути к DLL)


class Engine:
    def __init__(self) -> None:
        # video=False: нам нужен только звук, окно видео mpv не откроет.
        self._mpv = mpv.MPV(video=False, ytdl=False)

    def play(self, track: Track) -> None:
        self._mpv.play(track.uri)

    def toggle_pause(self) -> bool:
        """Переключить паузу, вернуть новое состояние (True = на паузе)."""
        self._mpv.pause = not self._mpv.pause
        return self._mpv.pause

    def seek(self, seconds: float) -> None:
        """Относительная перемотка: +10 вперёд, -10 назад."""
        self._mpv.seek(seconds, reference="relative")

    @property
    def volume(self) -> float:
        return self._mpv.volume

    @volume.setter
    def volume(self, value: float) -> None:
        self._mpv.volume = max(0.0, min(100.0, value))

    @property
    def position(self) -> float | None:
        return self._mpv.time_pos  # None, пока файл не загружен

    @property
    def duration(self) -> float | None:
        return self._mpv.duration

    @property
    def finished(self) -> bool:
        return self._mpv.idle_active  # mpv ничего не играет

    @property
    def paused(self) -> bool:
        return self._mpv.pause

    def seek_to(self, seconds: float) -> None:
        """Абсолютная перемотка: на указанную секунду от начала."""
        self._mpv.seek(seconds, reference="absolute")

    # --- Подписки на события -------------------------------------------------
    # mpv сообщает об изменениях сам (вместо того чтобы мы спрашивали его
    # каждые N мс). ВАЖНО: callback вызывается из ВНУТРЕННЕГО потока mpv,
    # а не из главного. Поэтому в GUI их нельзя напрямую трогать виджеты —
    # см. player/ui/bridge.py.
    # Callback = функция одного аргумента (новое значение).

    def on_position(self, callback: Callable[[float | None], None]) -> None:
        self._observe("time-pos", callback)

    def on_duration(self, callback: Callable[[float | None], None]) -> None:
        self._observe("duration", callback)

    def on_pause(self, callback: Callable[[bool], None]) -> None:
        self._observe("pause", callback)

    def on_volume(self, callback: Callable[[float], None]) -> None:
        self._observe("volume", callback)

    def on_idle(self, callback: Callable[[bool], None]) -> None:
        """True — ничего не играет (трек доиграл или ещё не открыт)."""
        self._observe("idle-active", callback)

    def _observe(self, prop: str, callback: Callable) -> None:
        # python-mpv передаёт (имя_свойства, значение); имя нам не нужно.
        self._mpv.observe_property(prop, lambda _name, value: callback(value))

    def wait_until_loaded(self, timeout: float = 5.0) -> None:
        self._mpv.wait_until_playing(timeout=timeout)

    def close(self) -> None:
        self._mpv.terminate()
