"""Вкладка «Главная»: разбор ответов площадок, запись на диск, окно и умерший вход (без сети)."""
import json
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from player.home import FRESH, HomeCache, page_dict, page_from
from player.sources import BrowseItem, HomePage, HomeRow, RemotePlaylist, Source, Track
from player.sources.soundcloud import SoundCloudSource, home_item, home_title
from player.sources.ytmusic import LoginError, YouTubeMusicSource, _AccountYT, _logged_in


def answer(logged_in, **extra):
    return {"responseContext": {"serviceTrackingParams": [{"params": [{"key": "logged_in", "value": logged_in}]}]}, **extra}


@pytest.fixture
def yt():
    source = YouTubeMusicSource.__new__(YouTubeMusicSource)   # без сети: клиент ytmusicapi не создаём
    import threading
    source._lock = threading.Lock()
    source._account_yt = source._account_headers = source._home_yt = None
    source._account = ""
    return source


# --- YouTube Music ---

def test_logged_in_is_read_from_answer():
    assert _logged_in(answer("1")) is True and _logged_in(answer("0")) is False
    assert _logged_in({}) is None and _logged_in({"responseContext": {}}) is None


def test_client_notices_dead_login(monkeypatch):
    client = _AccountYT.__new__(_AccountYT)
    replies = iter([answer("0"), {}, answer("1")])
    monkeypatch.setattr("player.sources.ytmusic.YTMusic._send_request", lambda self, *a, **k: next(replies))
    states = []
    for _ in range(3):
        client._send_request("browse", {})
        states.append(client.signed_out)
    assert states == [True, True, False]   # в ответе не сказано — остаётся как было


def test_sync_with_dead_login_is_an_error_not_empty_library(yt):
    class Client:
        signed_out = True

        def get_library_playlists(self, limit):
            return []
    yt._account_yt, yt._account_headers, yt._account = Client(), {"cookie": "x"}, "Я"
    with pytest.raises(LoginError, match="войди заново"):
        yt.get_account_playlists()
    assert yt.login_dead
    Client.signed_out = False
    assert not yt.login_dead


def test_home_items(yt):
    wide, square = [{"url": "w", "width": 400, "height": 225}], [{"url": "s", "width": 226, "height": 226}]
    video = yt._home_item({"title": "ЛИТЕРАЛ", "videoId": "v1", "thumbnails": wide,
                           "artists": [{"name": "DYPLAY", "id": "UC1"}, {"name": "4 млн просмотров", "id": None}]})
    assert (video.kind, video.track.kind, video.track.artist, video.subtitle) == \
        ("track", "video", "DYPLAY", "DYPLAY • 4 млн просмотров")
    song = yt._home_item({"title": "Песня", "videoId": "v2", "thumbnails": square, "artists": [{"name": "50 Cent", "id": None}]})
    assert song.track.kind == "song" and song.track.artist == "50 Cent"   # имя с цифры — не просмотры
    assert yt._home_item({"title": "Микс", "playlistId": "RD1", "thumbnails": square, "description": "д"}).kind == "playlist"
    assert yt._home_item({"title": "А", "browseId": "MPREb_1", "type": "Сингл", "artists": []}).kind == "album"
    assert yt._home_item({"title": "И", "browseId": "UCx"}).kind == "artist"
    assert yt._home_item({"title": "Подкаст", "browseId": "MPSP1"}) is None and yt._home_item(None) is None


def test_home_page_chips_and_guest(yt):
    chip = {"chipCloudChipRenderer": {"text": {"runs": [{"text": "Сон"}]}, "navigationEndpoint": {
        "browseEndpoint": {"browseId": "FEmusic_home", "params": "p1"}}}}
    asked = []

    class Client:
        def _send_request(self, endpoint, body, extra=""):
            asked.append(body)
            return {"contents": {"singleColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {"content": {
                "sectionListRenderer": {"header": {"chipCloudRenderer": {"chips": [chip]}},
                                        "contents": [{"неизвестный": {"contents": [{}]}}]}}}}]}}}
    yt._home_yt = (None, Client())
    page = yt.get_home("p1")
    assert page.chips == [("Сон", "p1")] and not page.personal and asked[0]["params"] == "p1"


# --- SoundCloud ---

def test_soundcloud_home():
    assert home_title("Mixed for Ghost") == "Миксы для Ghost" and home_title("Новый ряд") == "Новый ряд"
    urn = "soundcloud:system-playlists:personalized-tracks:1:2"
    item = home_item({"kind": "system-playlist", "urn": urn, "title": "Related tracks: X", "short_title": "X",
                      "short_description": "a, b", "artwork_url": None, "calculated_artwork_url": "https://i1.sndcdn.com/a-large.jpg"})
    assert (item.id, item.title, item.subtitle) == (urn, "X", "a, b") and "t500x500" in item.thumbnail
    assert home_item({"kind": "user", "id": 5, "username": "u"}).kind == "artist"
    assert home_item({"kind": "playlist", "id": 7, "title": "A", "is_album": True, "user": {"username": "o"}}).subtitle == "o"
    assert home_item({"kind": "track", "id": 1}) is None

    source = SoundCloudSource()
    source.api.get = lambda path, **k: {"title": "Подборка", "tracks": [{"id": 1}]} if path == f"/system-playlists/{urn}" \
        else [{"id": 1, "title": "t", "user": {}}]
    playlist = source.get_playlist(urn)
    assert playlist.title == "Подборка" and [t.id for t in playlist.tracks] == ["1"] and not playlist.editable


def test_recently_played_comes_from_history_without_repeats():
    """SoundCloud кладёт в ряд «Recently Played» последнего исполнителя двадцать раз."""
    user = {"kind": "user", "id": 5, "username": "мой мрак"}
    row = {"title": "Recently Played", "urn": "soundcloud:selections:recently-played:1", "items": {"collection": [user] * 20}}
    history = {"collection": [{"kind": "user", "user": user}, {"kind": "playlist", "user": None, "playlist": {
        "kind": "playlist", "id": 7, "title": "Retro Dark Fantasy"}}, {"kind": "user", "user": user}, {"kind": "новое"}]}
    source = SoundCloudSource()
    source._account, source._access_token = "Я", lambda: "t"
    source.api.get = lambda path, **k: {"collection": [row]} if path == "/mixed-selections" else history
    assert [i.title for i in source.get_home().rows[0].items] == ["мой мрак", "Retro Dark Fantasy"]
    history["collection"] = []                         # истории нет — хотя бы без повторов
    assert [i.title for i in source.get_home().rows[0].items] == ["мой мрак"]


# --- На диске ---

TRACK = Track("fake", "t1", "Песня", "Кто-то", artists=(("Кто-то", "a1"),))
PAGE = HomePage("fake", [HomeRow("Послушать ещё раз", [BrowseItem("track", "t1", "Песня", "Кто-то", "", TRACK),
                                                       BrowseItem("playlist", "p1", "Микс")])], [("Сон", "p")], True)


def test_page_survives_json_and_cache(monkeypatch):
    again = page_from(json.loads(json.dumps(page_dict(PAGE))))
    assert again == PAGE and again.rows[0].items[0].track.artists == (("Кто-то", "a1"),)
    data = {}
    cache = HomeCache(data.get, data.__setitem__)
    assert cache.load("fake") is None
    cache.save(PAGE)
    assert cache.load("fake")[0] == PAGE and cache.load("fake")[1] < 5
    data["home_fake"]["format"] -= 1                   # сохранила прежняя версия плеера
    assert cache.load("fake") is None
    cache.save(PAGE)
    cache.save(HomePage("fake"))                       # пустой ответ прежнюю главную не стирает
    assert cache.load("fake")[0] == PAGE
    data["home_fake"]["at"] = time.time() + 9999       # часы перевели
    assert cache.load("fake")[1] >= FRESH
    data["home_fake"]["page"]["rows"][0]["items"][0]["новое"] = 1
    assert cache.load("fake") is None                  # запись от другой версии — просто нет
    cache.save(PAGE)
    cache.drop("fake")
    assert cache.load("fake") is None


# --- Окно ---

class Fake(Source):
    name, title, supports_account = "fake", "Fake", True
    dead = False

    def __init__(self):
        self.asked, self.page, self.who = [], PAGE, "Я"

    account = property(lambda self: self.who)
    login_dead = property(lambda self: self.dead)

    def get_home(self, chip=""):
        self.asked.append(chip)
        if isinstance(self.page, Exception):
            raise self.page
        return self.page

    def get_account_playlists(self):
        return [], 0

    def get_playlist(self, ref):
        return RemotePlaylist(self.name, ref, "Микс", [TRACK])

    def resolve(self, track, video=False):
        raise ConnectionError


@pytest.fixture
def window(monkeypatch, tmp_path):
    from PySide6.QtCore import QStandardPaths
    from player.engine import Engine
    from player.library import Library
    from player.sources.local import LocalFileSource
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])

    def now(fn, done, failed):
        try:
            result = fn()
        except Exception as err:
            failed(f"{type(err).__name__}: {err}")
        else:
            done(result)
    monkeypatch.setattr(mw, "run_in_background", now)
    source = Fake()
    w = mw.MainWindow(Engine(), {"local": LocalFileSource(), "fake": source}, Library(tmp_path / "l.db"))
    data = {}
    w.home_cache = HomeCache(data.get, data.__setitem__)
    yield w, source, app, mw
    w._quitting = True
    monkeypatch.setattr(app, "quit", lambda: None, raising=False)
    w.close()


def test_window_opens_home_and_uses_cache(window):
    w, source, app, mw = window
    assert source.asked == []                          # окна ещё не видно — в сеть не ходим
    w.show()
    app.processEvents()
    assert w.pages.currentIndex() == mw.PAGE_HOME and source.asked == [""]
    assert [r.grid.count() for r in w.home_view.rows] == [2] and w.home_view.note.isHidden()
    w._open_page(mw.PAGE_SEARCH)
    w._open_page(mw.PAGE_HOME)
    assert source.asked == [""]                        # свежая — второй раз не грузим
    w.home_view.refresh_btn.click()
    assert source.asked == ["", ""]
    w.home_view.chip_buttons()[0].click()
    assert source.asked[-1] == "p" and w.home_view.chip_buttons()[0].isChecked()
    w.home_view.chip_buttons()[0].click()              # ещё раз — снова вся главная, из сохранённой
    assert len(source.asked) == 3 and w._home_chip == ""


def test_window_offline_and_dead_login(window):
    w, source, app, _mw = window
    source.page = ConnectionError("нет сети")
    w.show()
    app.processEvents()
    assert "Не получилось" in w.home_view.message.text() and w.home_view.rows == []
    source.dead, source.page = True, HomePage("fake", PAGE.rows, [], False)
    w.home_view.refresh_btn.click()
    assert not w.home_view.note.isHidden() and w.home_view.login_btn.text() == "Войти заново"
    card = w.connections_page.cards["fake"]
    assert card.status.text().startswith("Нужно войти заново") and not card.connect_btn.isHidden() and card.sync_btn.isHidden()
    source.dead, source.page = False, PAGE
    w._login_changed("fake")                           # вошли — главная прежнего входа забыта
    app.processEvents()
    assert w.home_view.note.isHidden()
    w.home_view.refresh_btn.click()
    source.page = ConnectionError("нет сети")
    w.home_view.refresh_btn.click()
    assert w.home_view.rows and "Не удалось" in w.home_view.status.text()   # прошлая остаётся на экране


def test_window_opens_cards(window, monkeypatch):
    w, source, app, mw = window
    w.show()
    app.processEvents()
    played = []
    monkeypatch.setattr(w, "play_list", lambda tracks, row, name="": played.append(tracks[row]))
    w._open_home_item(PAGE.rows[0].items[0])
    assert played == [TRACK]
    w._open_home_item(PAGE.rows[0].items[1])
    assert w.pages.currentIndex() == mw.PAGE_ARTIST and w._browse_stack[-1].playlist.title == "Микс"
    w.browse_back()
    assert w.pages.currentIndex() == mw.PAGE_HOME      # «Назад» — на главную
    assert "Играть следующим" in [a.text() for a in w._track_menu([TRACK], w.results_list.actions()).actions()]
