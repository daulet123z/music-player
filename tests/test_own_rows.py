"""Свои ряды на главной Spotify и история прослушиваний (без сети)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from player.history import listened
from player.library import MAX_PLAYS, Library
from player.own_rows import ROW, some_liked, top_artists, your_taste
from player.sources import HomePage, HomeRow, BrowseItem, RemotePlaylist, Source, Track
from player.sources.spotify import LIKED_ID, SpotifySource


def liked(n, *artists, title=""):
    return Track("spotify", str(n), title or f"Песня {n}", ", ".join(artists), duration=180.0, thumbnail=f"обложка {n}",
                 artists=tuple((a, "") for a in artists))


LIKED = [liked(1, "MACAN"), liked(2, "MACAN", "Шиза"), liked(3, "Шиза"), liked(4, "MACAN"), liked(5, "Один раз")]


def test_top_artists():
    row = top_artists(LIKED, {"Шиза": "фото"}.get)
    assert [(i.kind, i.title, i.subtitle, i.thumbnail) for i in row.items] == [
        ("artist", "MACAN", "3 в любимых", "обложка 1"), ("artist", "Шиза", "2 в любимых", "фото")]
    assert len({i.id for i in row.items}) == 2


def test_some_liked_is_a_random_part():
    many = [liked(n, "Кто-то") for n in range(100)]
    row = some_liked(many)
    assert len(row.items) == ROW == len({i.id for i in row.items}) and row.items[0].kind == "track"
    assert all(i.track in many for i in row.items) and len(some_liked(LIKED).items) == 5
    assert [i.id for i in some_liked(many).items] != [i.id for i in row.items]


def test_your_taste_takes_turns_and_skips_known():
    def yt(id, title, artist):
        return Track("ytmusic", id, title, artist, artists=((artist, "x"),))
    known = yt("a", "ПЕСНЯ 1 (Remastered)", "Macan")                      # уже в любимых, только написана иначе
    row = your_taste(LIKED, [[known, yt("b", "Б", "x"), yt("v", "В", "x")], [], [yt("g", "Г", "x"), yt("b2", "Б", "x")]])
    assert [i.id for i in row.items] == ["g", "b", "v"]
    assert your_taste(LIKED, []).items == []


class Sound(Source):
    name, title = "ytmusic", "YouTube Music"

    def __init__(self):
        self.faces, self.broken = [], False

    def resolve(self, track, video=False):
        raise ConnectionError

    def find(self, query, kind):
        return [Track("ytmusic", "y" + query[-1], query.split(" ", 1)[1], query.split(" ", 1)[0], duration=180.0)]

    def get_related(self, track, limit=20):
        if self.broken:
            raise ConnectionError
        return [Track("ytmusic", "похожая " + track.id, "Похожая " + track.id, "Другой")]

    def artist_face(self, name):
        self.faces.append(name)
        if self.broken:
            raise ConnectionError
        return "фото " + name if name == "MACAN" else ""


@pytest.fixture
def spotify():
    library = Library(":memory:")
    library.sync_playlists("spotify", [RemotePlaylist("spotify", LIKED_ID, "Любимые треки", LIKED[:3], editable=False)])
    store, sound = {}, Sound()
    source = SpotifySource(sound, None, store.get, store.__setitem__)
    source._site_home = lambda: HomePage("spotify", [HomeRow("Общий", [BrowseItem("album", "a", "Альбом")])], [], True)
    yield source, sound, store, library
    library.close()


def test_own_rows_come_first(spotify):
    source, sound, store, library = spotify
    assert source.local_home() is None                                    # библиотеку ещё не дали
    source.prepare_home(library)
    quick = source.local_home()
    assert [r.title for r in quick.rows] == ["Твои исполнители", "Из любимых треков"] and quick.personal and sound.faces == []
    page = source.get_home()
    assert [r.title for r in page.rows] == ["Твои исполнители", "Из любимых треков", "Ещё в твоём вкусе", "Общий"]
    assert page.rows[1] == quick.rows[1]                                  # случайные не перетасовались на глазах
    assert [i.thumbnail for i in page.rows[0].items] == ["фото MACAN", "обложка 2"]
    source.get_home()
    assert sorted(sound.faces) == ["MACAN", "Шиза"] and store["faces"] == {"MACAN": "фото MACAN", "Шиза": ""}
    source.prepare_home(Library(":memory:"))                              # вышли из аккаунта
    assert source.local_home() is None and [r.title for r in source.get_home().rows] == ["Общий"]


def test_own_rows_without_site_or_network(spotify):
    source, sound, store, library = spotify
    source.prepare_home(library)

    def stuck():
        raise RuntimeError("замерла")
    source._site_home = stuck
    assert len(source.get_home().rows) == 3                               # сайт не ответил — свои на месте
    sound.broken = True
    source._faces.clear()
    assert [r.title for r in source.get_home().rows] == ["Твои исполнители", "Из любимых треков"]
    assert source._faces == {}                                            # не вышло — спросим потом
    source._liked_songs = []
    with pytest.raises(RuntimeError):
        source.get_home()


# --- История ---

def test_listened():
    assert not listened(29, 200) and listened(30, 200) and listened(30, None)
    assert listened(8, 15) and not listened(7, 15)                        # мем на 15 секунд


def test_plays(monkeypatch):
    library, now = Library(":memory:"), [1000.0]
    monkeypatch.setattr("player.library.time.time", lambda: now[0])
    for track in (LIKED[0], LIKED[1], LIKED[0], Track("ytmusic", "y", "Чужая")):
        now[0] += 1
        library.add_play(track)
    assert [(t.id, at, times) for t, at, times in library.last_plays("spotify")] == [("1", 1003.0, 2), ("2", 1002.0, 1)]
    assert library.last_plays("spotify")[0][0] == LIKED[0]
    monkeypatch.setattr("player.library.MAX_PLAYS", 2)
    library.add_play(LIKED[2])
    assert library._db.execute("SELECT COUNT(*) FROM plays").fetchone()[0] == 2 and MAX_PLAYS > 2


def test_window_writes_history_once_per_play(monkeypatch, tmp_path):
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication
    from player.engine import Engine
    from player.sources.local import LocalFileSource
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(mw, "run_in_background", lambda fn, done, failed: None)
    library = Library(tmp_path / "l.db")
    w = mw.MainWindow(Engine(), {"local": LocalFileSource(), "ytmusic": Sound()}, library)
    try:
        track = Track("ytmusic", "v", "Песня", duration=200.0)
        count = lambda: [times for _t, _at, times in library.last_plays("ytmusic")]  # noqa: E731
        w.play_track(track)
        w._loading = False
        for second in (1, 29, 30, 31, 90):
            w._on_position(second)
        assert count() == [1]
        w.play_track(track)                       # включили ещё раз
        w._on_position(120)                       # ещё грузится: это позиция прошлого запуска
        assert count() == [1]
        w._loading = False
        w._on_position(40)
        assert count() == [2]
    finally:
        w._quitting = True
        monkeypatch.setattr(app, "quit", lambda: None, raising=False)
        w.close()


@pytest.mark.parametrize("saved", [0, 35])
def test_saved_volume_reaches_the_engine(monkeypatch, tmp_path, saved):
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication
    from player.engine import Engine
    from player.sources.local import LocalFileSource
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    library = Library(tmp_path / "l.db")
    library.set_setting("volume", saved)
    w = mw.MainWindow(Engine(), {"local": LocalFileSource()}, library)
    try:
        assert w.engine.volume == saved == w.volume_slider.value()
    finally:
        w._quitting = True
        monkeypatch.setattr(app, "quit", lambda: None, raising=False)
        w.close()


def test_home_view_keeps_place_when_rows_arrive_below():
    from PySide6.QtWidgets import QApplication
    from player.ui.home_view import HomeView
    from player.ui.images import ImageLoader
    app = QApplication.instance() or QApplication([])
    view = HomeView([], ImageLoader())
    view.resize(700, 300)
    view.show()
    rows = [HomeRow(f"Ряд {n}", [BrowseItem("album", str(n), "А")]) for n in range(6)]
    bar = view.scroll.verticalScrollBar()

    def show(page):
        view.show_page(page)
        for _ in range(5):
            app.processEvents()
    show(HomePage("spotify", rows[:3]))
    bar.setValue(120)
    show(HomePage("spotify", rows))
    assert len(view.rows) == 6 and bar.value() == 120
    show(HomePage("spotify", rows[3:]))
    assert bar.value() == 0
    view.close()
