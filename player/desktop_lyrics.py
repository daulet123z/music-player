"""Текст песни для виджета рабочего стола.

Плеер кладёт в маленький JSON-файл строки вокруг той, что звучит сейчас:
две до, текущую и две после. Виджет (например, скин Rainmeter) читает файл
и показывает их; чей это текст, он сверяет по названию трека с карточкой
«Сейчас играет» Windows, так что после закрытия плеера старый текст
не повиснет на экране.

Файл переписывается только когда меняется строка, атомарно (через
временный файл), чтобы читатель не застал его наполовину записанным.

Без Qt: проверяется тестами (tests/test_desktop_lyrics.py).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .lyrics import Lyrics

CONTEXT = 2  # строк до и после текущей


def default_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "MusicPlayer" / "desktop_lyrics.json"


class DesktopLyrics:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or default_path()
        self._title = ""
        self._artist = ""
        self._lyrics: Lyrics | None = None
        self._shift = 0.0
        self._position = 0.0
        self._written: str | None = None

    def set_track(self, title: str, artist: str, lyrics: Lyrics | None, shift: float = 0.0) -> None:
        """Новый трек. Текст без таймингов виджету не нужен — показывать нечего."""
        self._title, self._artist = title, artist
        self._lyrics = lyrics if lyrics is not None and lyrics.synced and lyrics.lines else None
        self._shift = shift
        self._position = 0.0
        self._write()

    def set_shift(self, shift: float) -> None:
        self._shift = shift
        self._write()

    def set_position(self, seconds: float) -> None:
        self._position = seconds
        self._write()

    def clear(self) -> None:
        self._title = self._artist = ""
        self._lyrics = None
        self._write()

    def window(self) -> list[str]:
        """Строки -2..+2 вокруг текущей; пустые там, где строк нет."""
        if self._lyrics is None:
            return []
        lines = self._lyrics.lines
        current = self._lyrics.line_at(self._position - self._shift)
        out = []
        for i in range(current - CONTEXT, current + CONTEXT + 1):
            out.append(lines[i].text if 0 <= i < len(lines) else "")
        return out

    def _write(self) -> None:
        data = json.dumps({"title": self._title, "artist": self._artist, "lines": self.window()},
                          ensure_ascii=False)
        if data == self._written:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(data, encoding="utf-8")
            os.replace(tmp, self.path)
            self._written = data
        except OSError:
            pass  # виджет — приятная мелочь; из-за него плеер падать не должен
