"""Файл с текущими строками текста для виджета рабочего стола."""
import json

from player.desktop_lyrics import DesktopLyrics
from player.lyrics import LyricLine, Lyrics

SYNCED = Lyrics([LyricLine(0.0, "раз"), LyricLine(10.0, "два"), LyricLine(20.0, "три"),
                 LyricLine(30.0, "четыре")], synced=True)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_window_around_current_line(tmp_path):
    f = tmp_path / "l.json"
    d = DesktopLyrics(f)
    d.set_track("Песня", "Артист", SYNCED)
    assert read(f) == {"title": "Песня", "artist": "Артист", "lines": ["", "", "раз", "два", "три"]}
    d.set_position(21)
    assert read(f)["lines"] == ["раз", "два", "три", "четыре", ""]


def test_before_first_line_and_shift(tmp_path):
    f = tmp_path / "l.json"
    d = DesktopLyrics(f)
    late = Lyrics([LyricLine(5.0, "a"), LyricLine(9.0, "b")], synced=True)
    d.set_track("t", "a", late)
    assert read(f)["lines"] == ["", "", "", "a", "b"]   # ещё до первой строки
    d.set_position(9.2)
    assert read(f)["lines"][2] == "b"
    d.set_shift(0.5)                                     # текст позже — «b» ещё не началась
    assert read(f)["lines"][2] == "a"


def test_unsynced_or_missing_lyrics_give_no_lines(tmp_path):
    f = tmp_path / "l.json"
    d = DesktopLyrics(f)
    d.set_track("t", "a", Lyrics([LyricLine(None, "x")], synced=False))
    assert read(f)["lines"] == []
    d.set_track("t", "a", None)
    assert read(f)["lines"] == []


def test_rewrites_only_on_change_and_clear(tmp_path):
    f = tmp_path / "l.json"
    d = DesktopLyrics(f)
    d.set_track("t", "a", SYNCED)
    f.write_text("tampered", encoding="utf-8")
    d.set_position(3)            # та же строка — файл не трогаем
    assert f.read_text(encoding="utf-8") == "tampered"
    d.clear()
    assert read(f) == {"title": "", "artist": "", "lines": []}
