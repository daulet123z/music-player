"""Вкладка «Библиотека», заголовки площадок в меню и плавная прокрутка (без сети)."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, QStandardPaths, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QListWidget

from player.library import Library
from player.sources import RemotePlaylist, Source, Track
from player.sources.local import LocalFileSource
from player.ui.images import sized
from player.ui.sidebar import GROUP_ROLE
from player.ui.smooth import SmoothScroll


def track(n, source="sc", cover=""):
    return Track(source, str(n), f"Песня {n}", "Кто-то", thumbnail=cover)


class Platform(Source):
    supports_account = True

    def __init__(self, name, title):
        self.name, self.title = name, title

    def resolve(self, track, video=False):
        raise ConnectionError


@pytest.fixture
def window(monkeypatch, tmp_path):
    from player.engine import Engine
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    library = Library(tmp_path / "l.db")
    own = library.create_playlist("Свой")
    library.add_to_playlist(own, [track(1), track(2)])
    for name, count in (("sc", 2), ("sp", 40)):
        library.sync_playlists(name, [RemotePlaylist(name, str(i), f"{name} {i}", [track(i, name)] if i else [])
                                      for i in range(count)])
    library.set_liked(track(5), True)
    sources = {s.name: s for s in (LocalFileSource(), Platform("sc", "SoundCloud"), Platform("sp", "Spotify"))}

    def now(fn, done, failed):
        try:
            result = fn()
        except Exception as err:
            failed(f"{type(err).__name__}: {err}")
        else:
            done(result)
    monkeypatch.setattr(mw, "run_in_background", now)
    w = mw.MainWindow(Engine(), sources, library)
    w.resize(1200, 800)
    w.show()
    yield w, library, app, mw
    w._quitting = True
    monkeypatch.setattr(app, "quit", lambda: None, raising=False)
    w.close()


def titles(w):
    return [c.title for c in w.library_view._shown]


def test_library_page_replaces_liked_tab(window):
    w, library, app, mw = window
    assert [w.nav_list.item(i).text() for i in range(3)] == ["Главная", "Поиск", "Библиотека"]
    w.nav_list.setCurrentRow(mw.PAGE_LIBRARY)
    view = w.library_view
    assert titles(w)[:4] == ["Понравившиеся", "Свой", "sc 0", "sc 1"] and len(titles(w)) == 44
    assert [c.subtitle for c in view._shown[:4]] == ["В плеере • 1 трек", "2 трека", "SoundCloud • 0 треков", "SoundCloud • 1 трек"]
    view.grid.itemClicked.emit(view.grid.item(0))
    assert w.pages.currentIndex() == mw.PAGE_LIKED and w.nav_list.currentRow() == mw.PAGE_LIBRARY
    assert [t.id for t in w.liked_list.tracks()] == ["5"]
    w.nav_list.itemClicked.emit(w.nav_list.item(mw.PAGE_LIBRARY))      # строка та же — но вернуться надо
    assert w.pages.currentIndex() == mw.PAGE_LIBRARY
    view.grid.itemClicked.emit(view.grid.item(3))
    assert w.pages.currentIndex() == mw.PAGE_PLAYLIST and len(w.playlist_tracks.tracks()) == 1


def test_library_chips_search_and_pins(window):
    w, library, app, mw = window
    w._open_page(mw.PAGE_LIBRARY)
    view = w.library_view
    assert [b.text() for b in view.chip_buttons()] == ["Все", "SoundCloud", "Spotify", "Свои"]
    view.chip_buttons()[1].click()
    assert titles(w) == ["sc 0", "sc 1"] and [b.isChecked() for b in view.chip_buttons()] == [False, True, False, False]
    view.edit.setText("СП 1")
    assert titles(w) == [] and not view.message.isHidden()
    view.edit.setText("1")
    assert titles(w) == ["sc 1"]
    view.edit.clear()
    view.set_group("all")
    w.pin_playlist(library.find_remote_playlist("sp", "7"), True)
    assert titles(w)[:3] == ["Понравившиеся", "sp 7", "Свой"] and view._shown[1].pinned   # сразу, не переоткрывая
    w.set_liked([track(6)], True)
    assert view._shown[0].subtitle == "В плеере • 2 трека"


def test_refresh_keeps_scroll_but_filter_starts_from_top(window):
    w, library, app, mw = window
    w._open_page(mw.PAGE_LIBRARY)
    app.processEvents()
    bar = w.library_view.grid.verticalScrollBar()
    bar.setValue(400)
    assert bar.value() == 400
    w.set_liked([track(6)], True)
    assert bar.value() == 400
    w.library_view.set_group("sp")
    assert bar.value() == 0


def test_platform_headers_in_sidebar(window):
    w, *_ = window
    rows = [w.playlists_list.item(i) for i in range(w.playlists_list.count())]
    groups = [(i, r.data(GROUP_ROLE)) for i, r in enumerate(rows) if r.data(GROUP_ROLE)]
    assert [(i, g[0], g[2]) for i, g in groups] == [(1, "SoundCloud", 2), (4, "Spotify", 40)]
    for i, _ in groups:
        assert not rows[i].flags() & Qt.ItemFlag.ItemIsSelectable
        assert w.playlists_list.sizeHintForRow(i) > w.playlists_list.sizeHintForRow(0)


def test_playlist_covers():
    library = Library(":memory:")
    a, b = library.create_playlist("a"), library.create_playlist("b")
    library.add_to_playlist(a, [track(1), track(2, cover="второй"), track(3, cover="третий")])
    assert library.playlist_covers() == {a: "второй"} and b not in library.playlist_covers()


def test_spotify_cover_size():
    url = "https://i.scdn.co/image/ab67616d0000b2732c1f34ecc1929fb59908aad1"
    assert [sized(url, px)[24:40] for px in (120, 300, 544)] == ["ab67616d00004851", "ab67616d00001e02", "ab67616d0000b273"]
    other = "https://i.scdn.co/image/ab67706f00000002cfa356453951f3504f0e4f41"
    assert sized(other, 120) == other


# --- Прокрутка ---

def wheel(area, notches=-1, delta=None):
    point = QPointF(5, 5)
    event = QWheelEvent(point, area.viewport().mapToGlobal(point), QPoint(), QPoint(0, notches * 120 if delta is None else delta),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(area.viewport(), event)
    return event


@pytest.fixture
def lst():
    app = QApplication.instance() or QApplication([])
    lst = QListWidget()
    lst.addItems([str(i) for i in range(200)])
    lst.resize(200, 300)
    lst.show()
    app.processEvents()
    lst.scroller = SmoothScroll(lst)
    app.processEvents()

    def wait(done, seconds=3):
        end = time.monotonic() + seconds
        while not done() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.003)
        assert done()
    return lst, lst.verticalScrollBar(), wait


def test_wheel_moves_gradually_and_adds_up(lst):
    lst, bar, wait = lst
    seen = []
    bar.valueChanged.connect(seen.append)
    wheel(lst)
    assert bar.value() < 105                 # не прыгнул
    wheel(lst)
    wait(lambda: bar.value() == 210)         # два щелчка сложились
    assert len(seen) > 3 and seen == sorted(seen)


def test_jump_by_code_wins_and_edges_are_passed_on(lst):
    lst, bar, wait = lst
    wheel(lst, -3)
    wait(lambda: bar.value() > 0)
    bar.setValue(1000)
    wait(lambda: not lst.scroller._running())
    assert bar.value() == 1000
    bar.setValue(0)
    wheel(lst, 1)
    assert not lst.scroller._running()       # выше некуда
    wheel(lst, delta=-15)                    # тачпад: сразу, без анимации
    assert not lst.scroller._running()
