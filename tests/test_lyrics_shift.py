"""Сдвиг текста песни: панель учитывает его, база помнит его для трека."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from player.library import Library
from player.lyrics import LyricLine, Lyrics
from player.sources import Track
from player.ui.lyrics_view import LyricsView

app = QApplication.instance() or QApplication([])
LYRICS = Lyrics([LyricLine(0.0, "раз"), LyricLine(10.0, "два"), LyricLine(20.0, "три")], synced=True)


def test_view_applies_shift_to_highlight_and_seek():
    view = LyricsView()
    view.set_lyrics(LYRICS)
    view.set_position(10.2)
    assert view._current == 1
    view.set_shift(0.5)           # текст спешил — строки позже: «два» загорится в 10,5
    assert view._current == 0
    view.set_position(10.6)
    assert view._current == 1
    seeks = []
    view.seek_requested.connect(seeks.append)
    view._on_click(view.item(2))
    assert seeks == [20.5]        # клик по строке — туда, где она теперь звучит


def test_library_keeps_shift_when_lyrics_are_refreshed():
    lib = Library(":memory:")
    track = Track("ytmusic", "a", "A")
    assert lib.lyrics_shift(track) == 0.0
    lib.save_lyrics(track, LYRICS.to_json())
    lib.set_lyrics_shift(track, -1.5)
    lib.save_lyrics(track, LYRICS.to_json())   # текст перекачали — сдвиг остался
    assert lib.lyrics_shift(track) == -1.5
    assert lib.cached_lyrics(track)[0]
