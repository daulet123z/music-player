"""Фильтры поиска и «В библиотеку» у чужих плейлистов (без сети)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from player.library import Library
from player.sources import BrowseItem, RemotePlaylist, Source, Track
from player.sources.base import TRACK_KINDS, tracks_word
from player.sources.local import LocalFileSource
from player.sources.soundcloud import SoundCloudSource
from player.sources.ytmusic import YouTubeMusicSource


def test_words():
    assert [tracks_word(n) for n in (1, 2, 5, 11, 21, 463)] == ["трек", "трека", "треков", "треков", "трек", "трека"]


def test_youtube_kinds():
    asked = []
    answers = {
        "featured_playlists": [{"browseId": f"VLF{n}", "title": f"Подборка {n}", "author": "YouTube Music", "itemCount": 49} for n in range(9)],
        "community_playlists": [{"browseId": "VLPL1", "title": "Мой фонк", "author": "Кто-то", "itemCount": None},
                                {"browseId": "VLF0", "title": "та же"}, {"title": "без id"}],
        "albums": [{"browseId": "MPREb1", "title": "Пластинка", "type": "Single", "year": "2026", "artists": [{"name": "MACAN"}]}],
        "artists": [{"browseId": "UC1", "artist": "MACAN"}],
    }

    class Client:
        def search(self, query, filter=None, limit=20):
            asked.append(filter)
            return answers.get(filter, [])
    source = YouTubeMusicSource.__new__(YouTubeMusicSource)
    source._yt = Client()
    found = source.search_kind("phonk", "playlists")
    assert [i.id for i in found] == ["F0", "F1", "F2", "F3", "F4", "F5", "PL1"]        # без VL, без повторов
    assert found[0].subtitle == "YouTube Music • 49 треков" and found[-1].subtitle == "Кто-то"
    assert source.search_kind("x", "albums")[0].kind == "album" and source.search_kind("x", "artists")[0].title == "MACAN"
    assert source.search_kind("x", "videos") == [] and asked[-1] == "videos"
    assert [i.kind for i in source.search_collections("x")] == ["artist", "album"]


def test_soundcloud_kinds():
    asked = []
    data = {"id": 5, "title": "ФОНК", "track_count": 463, "user": {"username": "LWY"},
            "tracks": [{"id": 1}, {"artwork_url": "https://i1.sndcdn.com/a-large.jpg"}]}
    source = SoundCloudSource()
    source.api.get = lambda path, **params: asked.append(path) or {"collection": [data, data]}
    card, = source.search_kind("фонк", "playlists")
    assert (card.kind, card.id, card.subtitle) == ("playlist", "5", "LWY • 463 трека") and "sndcdn" in card.thumbnail
    data["is_album"] = True
    assert source.search_kind("фонк", "albums")[0].subtitle == "Альбом • LWY"
    assert asked == ["/search/playlists_without_albums", "/search/albums"]


# --- Окно ---

def song(n):
    return Track("a", str(n), f"Песня {n}", "Кто-то")


class Platform(Source):
    def __init__(self, name, kinds):
        self.name = self.title = name
        self.search_kinds, self.asked, self.broken = kinds, [], False

    def resolve(self, track, video=False):
        raise ConnectionError

    def search(self, query, limit=20):
        self.asked.append((query, ""))
        return [song(1), song(2)]

    def search_kind(self, query, kind):
        self.asked.append((query, kind))
        if self.broken:
            raise ConnectionError("нет сети")
        return [song(3)] if kind in TRACK_KINDS else [BrowseItem("playlist", "P1", "Чужой"), BrowseItem("artist", "U1", "Кто-то")]

    def search_collections(self, query):
        return [BrowseItem("artist", "U", "Кто-то")]

    def get_playlist(self, ref):
        self.asked.append(("плейлист", ref))
        return RemotePlaylist(self.name, ref, "Чужой", [song(1), song(2)])


@pytest.fixture
def window(monkeypatch, tmp_path):
    from player.engine import Engine
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    waiting = []

    def now(fn, done, failed):
        if waiting and waiting[0] is True:
            waiting.append(lambda: now_run(fn, done, failed))
            return
        now_run(fn, done, failed)

    def now_run(fn, done, failed):
        try:
            result = fn()
        except Exception as err:
            failed(f"{type(err).__name__}: {err}")
        else:
            done(result)
    monkeypatch.setattr(mw, "run_in_background", now)
    library = Library(tmp_path / "l.db")
    a = Platform("a", (("songs", "Композиции"), ("videos", "Видео"), ("playlists", "Плейлисты")))
    b = Platform("b", (("songs", "Композиции"), ("playlists", "Плейлисты")))
    w = mw.MainWindow(Engine(), {"local": LocalFileSource(), "a": a, "b": b}, library)
    w.show()
    w._open_page(mw.PAGE_SEARCH)
    yield w, a, b, library, mw, waiting
    w._quitting = True
    monkeypatch.setattr(app, "quit", lambda: None, raising=False)
    w.close()


def chips(w):
    from PySide6.QtWidgets import QPushButton
    return {b.text(): b for b in w.search_chips.widget().findChildren(QPushButton)}


def find(w, text):
    w.search_edit.setText(text)
    w.search()


def test_filters_appear_with_search(window):
    w, a, _b, _library, _mw, _ = window
    assert w.search_chips.isHidden()
    find(w, "фонк")
    assert list(chips(w)) == ["Все", "Композиции", "Видео", "Плейлисты"] and chips(w)["Все"].isChecked()
    assert len(w.results_list.tracks()) == 2 and not w.search_cards.isHidden()
    chips(w)["Плейлисты"].click()
    assert w.search_body.currentIndex() == 1 and w.search_grid.count() == 2 and w.search_cards.isHidden()
    assert chips(w)["Плейлисты"].isChecked() and not chips(w)["Все"].isChecked()
    chips(w)["Композиции"].click()
    assert [t.id for t in w.results_list.tracks()] == ["3"] and w.search_body.currentIndex() == 0
    chips(w)["Плейлисты"].click()
    assert a.asked == [("фонк", ""), ("фонк", "playlists"), ("фонк", "songs")]         # к фильтру вернулись — без сети
    find(w, "другое")
    assert a.asked[-1] == ("другое", "playlists")                                       # новый запрос, фильтр прежний


def test_filter_follows_platform(window):
    w, _a, b, *_ = window
    find(w, "фонк")
    chips(w)["Плейлисты"].click()
    w.set_search_source("b")
    assert b.asked == [("фонк", "playlists")] and list(chips(w)) == ["Все", "Композиции", "Плейлисты"]
    w.set_search_source("a")
    chips(w)["Видео"].click()
    w.set_search_source("b")                                                             # видео там не ищут
    assert b.asked[-1] == ("фонк", "") and chips(w)["Все"].isChecked()


def test_late_and_failed_answers(window):
    w, a, _b, _library, _mw, waiting = window
    waiting.append(True)
    find(w, "фонк")
    chips(w)["Плейлисты"].click()
    late, _cards, fresh = waiting[1:]
    fresh()
    late()                                                                               # ответ на прежний фильтр опоздал
    assert w.search_grid.count() == 2 and w.results_list.tracks() == [] and w.search_message.isHidden()
    waiting.clear()
    a.broken = True
    chips(w)["Видео"].click()
    assert "Не получилось" in w.search_message.text() and not w.search_message.isHidden()
    a.broken = False
    find(w, "фонк")
    assert w.search_message.isHidden() and len(w.results_list.tracks()) == 1


def test_add_foreign_playlist(window):
    w, a, _b, library, mw, _ = window
    find(w, "фонк")
    chips(w)["Плейлисты"].click()
    w.search_grid.itemClicked.emit(w.search_grid.item(0))
    assert w.save_album_btn.text() == mw.ADD_TO_LIBRARY and w.pages.currentIndex() == mw.PAGE_ARTIST
    w.save_album_btn.click()
    assert w.save_album_btn.text() == mw.IN_LIBRARY and w.pages.currentIndex() == mw.PAGE_ARTIST   # остались тут же
    assert [(n, c) for _, n, c in library.playlists()] == [("Чужой", 2)] and w.playlists_list.count() == 2   # заголовок площадки и он
    w.browse_back()
    assert w.pages.currentIndex() == mw.PAGE_SEARCH and w.search_grid.count() == 2
    pid = library.playlists()[0][0]
    library.remove_from_playlist(pid, [0])
    w._add_card_to_library(BrowseItem("playlist", "P1", "Чужой"), "a")
    assert len(library.playlist_tracks(pid)) == 1 and "уже в библиотеке" in w.statusBar().currentMessage()
    w.open_browse_item(BrowseItem("playlist", "P1", "Чужой"), source_name="a")
    assert w.save_album_btn.text() == mw.IN_LIBRARY
    w.save_album_btn.click()                                                             # уже там — открыть
    assert w.pages.currentIndex() == mw.PAGE_PLAYLIST and w._playlist_id == pid
    w._add_card_to_library(BrowseItem("album", "P2", "Альбом"), "b")
    assert len(library.playlists()) == 2


def test_added_playlist_sits_with_its_platform(window):
    from player.ui.sidebar import GROUP_ROLE
    w, _a, _b, library, mw, _ = window
    library.create_playlist("Свой")
    for name in ("b", "a"):
        library.sync_playlists(name, [RemotePlaylist(name, "S", f"из аккаунта {name}", [song(1)])])
    for ref, title in (("P1", "первый"), ("P2", "второй")):
        w._add_to_library(RemotePlaylist("a", ref, title, [song(2)]))
    w._add_to_library(RemotePlaylist("c", "P3", "с третьей", [song(2)]))

    def menu():
        rows = [w.playlists_list.item(i) for i in range(w.playlists_list.count())]
        return [r.data(GROUP_ROLE)[0::2] if r.data(GROUP_ROLE) else r.text() for r in rows]
    assert menu() == ["Свой", ("b", 1), "из аккаунта b", ("a", 3), "второй", "первый", "из аккаунта a", ("c", 1), "с третьей"]
    w._open_page(mw.PAGE_LIBRARY)
    assert [c.title for c in w.library_view._shown] == ["Понравившиеся", "Свой", "из аккаунта b", "второй", "первый",
                                                        "из аккаунта a", "с третьей"]
    w.library_view.set_group("a")
    assert [c.title for c in w.library_view._shown] == ["второй", "первый", "из аккаунта a"]
    w.library_view.set_group("")
    assert [c.title for c in w.library_view._shown if c.id != "liked"] == ["Свой"]
    w.pin_playlist(library.find_remote_playlist("a", "P1"), True)
    assert menu()[:2] == ["первый", "Свой"] and ("a", 2) in menu()
    library.remove_synced_playlists("a")                                 # вышли из аккаунта — добавленное осталось
    w._refresh_playlists()
    assert "второй" in menu() and "из аккаунта a" not in menu()
