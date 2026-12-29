"""Источник Spotify: разбор ответов сайта, подбор записи, вход и окно (без сети и без браузера)."""
import json
import os
import threading
import time
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from player import spotify_page as sp, spotify_web as sw
from player.sources import RemotePlaylist, Source, Stream, Track
from player.sources.spotify import LIKED_ID, LoginError, NotFound, SpotifySource, parse_cookies, to_track


def sid(n):
    return f"{n:022d}"


def song(n, title="Песня", artist="Кто-то", ms=200_000, **extra):
    return {"__typename": "Track", "uri": f"spotify:track:{sid(n)}", "name": f"{title} {n}",
            "artists": {"items": [{"profile": {"name": artist}, "uri": "spotify:artist:a"}]},
            "albumOfTrack": {"name": "Альбом", "coverArt": {"sources": [{"url": "s", "width": 64}, {"url": "L", "width": 640}]}},
            "trackDuration": {"totalMilliseconds": ms}, **extra}


class Web:
    """Подменный сайт. library — {id: (название, [песни])}; отдаёт не больше cap строк за раз."""
    signed_in, broken, renewed, cap, old = True, (), {}, 50, False   # old — «Любимые» отдельным списком

    def __init__(self, library, liked):
        self.library, self.liked, self.log, self.liked_id = library, liked, [], sid(999)

    def __call__(self, cookies):
        self.given = cookies
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.log.append("закрыт")

    def open(self, path):
        self.log.append(path)

    def visit(self, path, name):
        self.open(path)
        self.wait_for(name)

    def wait_for(self, *names, timeout=0):
        if not self.signed_in:
            raise sw.SignedOut("Вход в Spotify больше не действует — войди заново")
        opened = any(p.startswith("/playlist/") for p in self.log)
        here = {"libraryV3", "profileAttributes", *(["home"] if "/" in self.log else []),
                *(["getAlbum"] if any(p.startswith("/album/") for p in self.log) else []), *(["fetchLibraryTracks"] if self.old else ["fetchPlaylist"]),
                *(["fetchPlaylist"] if opened else [])}
        return next((n for n in names if n in here), "")

    def asked(self, name):
        return {"uri": f"spotify:playlist:{self.liked_id}"}

    def cookies(self):
        return {**self.given, **self.renewed}

    def query_many(self, name, variables):
        return [self.query(name, **v) for v in variables]

    def query(self, name, offset=0, limit=100, **v):
        assert self.wait_for(name), f"сайт не задавал {name}"

        def page(rows):
            return {"items": rows[offset:offset + min(limit, self.cap)], "totalCount": len(rows)}
        if name == "home":
            return {"home": {"sectionContainer": {"sections": {"items": HOME}}}}
        if name == "getAlbum":
            songs = [{"track": {k: x for k, x in song(n).items() if k != "albumOfTrack"}} for n in range(60)]
            return {"albumUnion": {"name": "Альбом", "coverArt": {"sources": [{"url": "обложка", "width": 640}]}, "tracksV2": page(songs)}}
        if name == "profileAttributes":
            return {"me": {"profile": {"name": "Даулет", "username": "u"}}}
        if name == "fetchLibraryTracks":
            rows = [{"track": {"_uri": s.pop("uri"), "data": s}} for s in json.loads(json.dumps(self.liked))]
            return {"me": {"library": {"tracks": page(rows)}}}
        if name == "libraryV3":
            assert v["filters"] == ["Playlists"] and v["flatten"]
            rows = [{"item": {"_uri": f"spotify:playlist:{i}", "data": {"name": t}}} for i, (t, _) in self.library.items()]
            gone = {"item": {"_uri": "spotify:playlist:" + sid(404), "data": {"__typename": "NotFound"}}}
            return {"me": {"libraryV3": page([{"item": {"_uri": "spotify:folder:x", "data": {"name": "Папка"}}}, gone, *rows])}}
        playlist_id = v["uri"].rsplit(":", 1)[-1]
        if playlist_id in self.broken:
            raise sw.SpotifyWebError("ошибка 500")
        title, songs = {**self.library, sid(999): ("Liked Songs", self.liked)}[playlist_id]
        return {"playlistV2": {"name": title, "content": page([{"itemV2": {"data": s}} for s in songs])}}


def section(title, *items):
    return {"data": {"title": {"transformedLabel": title}}, "sectionItems": {"items": [{"content": {"data": i}} for i in items]}}


HOME = [
    section("Новинки", {"__typename": "Album", "uri": "spotify:album:" + sid(1), "name": "Пластинка", "albumType": "SINGLE",
                        "artists": {"items": [{"profile": {"name": "MACAN"}}]},
                        "coverArt": {"sources": [{"url": "640", "width": 640}, {"url": "64", "width": 64}, {"url": "300", "width": 300}]}},
            {"__typename": "Podcast", "uri": "spotify:show:" + sid(2), "name": "Подкаст"}),
    section("Недавние", {"__typename": "List", "uri": "spotify:list:recents:main"}),       # пустой ряд не показываем
    section("Для тебя", {"__typename": "Playlist", "uri": "spotify:playlist:" + sid(3), "name": "Микс",
                         "description": 'Тут <a href="x">Шиза</a> &amp; другие', "images": {"items": [{"sources": [{"url": "м", "width": None}]}]}},
            {"__typename": "Artist", "uri": "spotify:artist:" + sid(4), "profile": {"name": "Шиза"},
             "visuals": {"avatarImage": {"sources": [{"url": "а", "width": 320}]}}}, None),
]


class Sound(Source):
    """Вместо YouTube Music."""
    name, title = "ytmusic", "YouTube Music"

    def __init__(self):
        self.songs, self.videos, self.asked, self.resolved, self.folder = [], [], [], [], None

    def find(self, query, kind):
        self.asked.append((kind, query))
        return self.songs if kind == "songs" else self.videos

    def search(self, query, limit=20):
        return self.songs + self.videos

    def resolve(self, track, video=False):
        self.resolved.append(track.id)
        return Stream("http://звук/" + track.id)

    def is_ready(self, track, video=False):
        return track.id in self.resolved

    def download(self, track, folder, progress):
        self.folder = folder
        return folder / track.id

    def get_radio(self, track, limit=50):
        return [track, Track("ytmusic", "r", "Похожая")]


A, B = sid(101), sid(102)


@pytest.fixture
def spotify():
    web = Web({A: ("Первый", [song(n) for n in range(120)]), B: ("Второй", [
        song(1), {"__typename": "Episode", "uri": "spotify:episode:1", "name": "Подкаст"}, {"__typename": "NotFound"}])},
        [song(n) for n in range(7)])
    store, sound = {}, Sound()
    source = SpotifySource(sound, web, store.get, store.__setitem__)
    source.restore_login({"cookies": {"sp_dc": "c"}, "account": "Я"})
    return source, web, sound, store


# --- Ответы сайта ---

def test_track_is_read():
    track = to_track({"data": song(5, "Май", "MACAN", 157_300)})
    assert (track.source, track.id, track.title, track.artist, track.album) == ("spotify", sid(5), "Май 5", "MACAN", "Альбом")
    assert track.duration == 157.3 and track.thumbnail == "L" and track.artists == (("MACAN", ""),)
    assert to_track(None) is None and to_track({"data": {"uri": "spotify:local:x", "name": "файл"}}) is None


@pytest.mark.parametrize("old", [False, True])
def test_whole_library_by_pages(spotify, old):
    source, web, *_ = spotify
    web.old = old
    playlists, failed = source.get_account_playlists()
    assert failed == 0 and [(p.id, p.title, len(p.tracks), p.skipped) for p in playlists] == [
        (LIKED_ID, "Любимые треки", 7, 0), (A, "Первый", 120, 0), (B, "Второй", 1, 2)]
    assert [t.id for t in playlists[1].tracks] == [sid(n) for n in range(120)]      # порядок и без дыр
    assert not any(p.editable for p in playlists) and web.log == [
        "/collection/tracks", *(["/playlist/" + A] if old else []), "закрыт"]


def test_strange_liked_page_is_not_taken_for_liked(spotify):
    source, web, *_ = spotify
    web.liked_id = A                                       # страница спросила обычный плейлист
    playlists, failed = source.get_account_playlists()
    assert failed == 1 and [p.id for p in playlists] == [A, B]   # не полностью: из базы ничего не удалят


def test_one_broken_playlist_does_not_stop_the_rest(spotify):
    source, web, *_ = spotify
    web.broken = (A,)
    playlists, failed = source.get_account_playlists()
    assert failed == 1 and [p.id for p in playlists] == [LIKED_ID, B]


def test_too_often_ends_reading_but_keeps_what_was_read(spotify, monkeypatch):
    source, web, *_ = spotify
    asked = []

    def playlist(site, playlist_id, title=""):
        asked.append(playlist_id)
        raise sp.TooOften("Spotify просит подождать")
    monkeypatch.setattr(source, "_liked", lambda *_: replace_liked)
    replace_liked = RemotePlaylist("spotify", LIKED_ID, "Любимые", [])
    monkeypatch.setattr(source, "_playlist", playlist)
    playlists, failed = source.get_account_playlists()
    assert [p.id for p in playlists] == [LIKED_ID] and failed == 2 and len(asked) == 1


def test_missing_songs_are_not_an_empty_playlist(spotify):
    source, web, *_ = spotify
    web.cap = 0
    web.library, web.liked = {}, [song(1)]
    with pytest.raises(ValueError, match="ни одной"):
        source.get_account_playlists()


def test_empty_account(spotify):
    source, web, *_ = spotify
    web.library, web.liked = {}, []
    playlists, failed = source.get_account_playlists()
    assert failed == 0 and [(p.id, p.tracks) for p in playlists] == [(LIKED_ID, [])]


# --- Вход ---

def test_login(spotify):
    source, web, *_ = spotify
    source.logout()
    assert source.get_account_playlists() == ([], 0) and web.log == []      # не вошли — браузер не запускаем
    secret = source.login("sp_dc=AQ=x; sp_key=k; лишнее=1")
    assert secret == {"cookies": {"sp_dc": "AQ=x", "sp_key": "k"}, "account": "Даулет"} and source.account == "Даулет"
    with pytest.raises(LoginError):
        parse_cookies("sp_key=k")


def test_login_is_kept_when_site_is_silent(spotify):
    source, web, *_ = spotify
    web.wait_for, web.describe = lambda *names, **k: "", lambda: "тишина"
    assert source.login("sp_dc=x")["account"] == "аккаунт" and source.account


def test_dead_login_is_said(spotify):
    source, web, *_ = spotify
    web.signed_in = False
    with pytest.raises(sw.SignedOut):
        source.get_account_playlists()
    assert source.login_dead and "войди заново" in source.account_warning()
    web.signed_in = True
    source.login("sp_dc=новый")
    assert not source.login_dead


def test_renewed_cookie_is_saved(spotify):
    source, web, *_ = spotify
    saved = []
    source.secret_changed = saved.append
    source.get_account_playlists()
    assert saved == []
    web.renewed = {"sp_dc": "свежий"}
    source.get_account_playlists()
    assert saved == [{"cookies": {"sp_dc": "свежий"}, "account": "Я"}]


def test_playlist_by_link(spotify):
    source, web, *_ = spotify
    source.logout()
    for ref in (f"https://open.spotify.com/playlist/{A}?si=1", f"https://open.spotify.com/intl-ru/playlist/{A}",
                f"spotify:playlist:{A}", A):
        assert source.get_playlist(ref).title == "Первый"
    assert web.given == {}
    with pytest.raises(ValueError, match="не ссылка"):
        source.get_playlist("https://open.spotify.com/track/" + A)


# --- Главная ---

def test_home_rows(spotify):
    source, web, *_ = spotify
    page = source.get_home()
    assert page.personal and page.chips == [] and [r.title for r in page.rows] == ["Новинки", "Для тебя"]
    album, mix, artist = *page.rows[0].items, *page.rows[1].items
    assert (album.kind, album.id, album.subtitle, album.thumbnail) == ("album", "album:" + sid(1), "Сингл • MACAN", "300")
    assert (mix.kind, mix.id, mix.subtitle, mix.thumbnail) == ("playlist", sid(3), "Тут Шиза & другие", "м")
    assert (artist.kind, artist.title, artist.thumbnail) == ("artist", "Шиза", "а")
    source._close_idle()


def test_home_window_waits_for_next_card(spotify, monkeypatch):
    source, web, *_ = spotify
    source.get_home()
    album = source.get_playlist("album:" + sid(1))
    assert (album.id, album.title, len(album.tracks), album.editable) == ("album:" + sid(1), "Альбом", 60, False)
    assert album.tracks[0].album == "Альбом" and album.tracks[0].thumbnail == "обложка"
    assert source.get_playlist(f"https://open.spotify.com/intl-ru/album/{sid(1)}?si=2").title == "Альбом"
    source.get_home()
    assert web.log == ["/", "/album/" + sid(1)]                    # одно окно и по одному переходу
    source.get_account_playlists()                                  # синхронизации нужно своё
    assert web.log[2:] == ["закрыт", "/collection/tracks", "закрыт"] and source._idle is None
    monkeypatch.setattr("player.sources.spotify.KEEP_OPEN", 0.05)
    source.get_home()
    time.sleep(0.4)
    assert web.log[-1] == "закрыт" and source._idle is None         # никто не пришёл — закрыли сами


def test_broken_idle_window_is_replaced(spotify):
    source, web, *_ = spotify
    source.get_home()
    query, web.query = web.query, lambda *a, **k: 1 / 0
    original = web.__class__.__enter__
    try:
        web.__class__.__enter__ = lambda self: setattr(self, "query", query) or self   # новое окно — исправное
        assert source.get_home().rows
    finally:
        web.__class__.__enter__ = original
    assert web.log.count("закрыт") == 1
    source._close_idle()


def test_home_of_guest_and_after_dead_login(spotify):
    source, web, *_ = spotify
    source.logout()
    assert source.get_home().rows and not source.get_home().personal and web.given == {}
    source._close_idle()
    source.restore_login({"cookies": {"sp_dc": "старый"}, "account": "Я"})
    wait = web.wait_for

    def dead(*names, **k):
        if web.given:
            raise sw.SignedOut("войди заново")
        return wait(*names, **k)
    web.wait_for = dead
    page = source.get_home()
    assert page.rows and not page.personal and source.login_dead    # общая главная вместо ошибки
    source._close_idle()


# --- Звук ---

WANTED = Track("spotify", sid(1), "Май", "MACAN", duration=157.0, artists=(("MACAN", ""),))
RIGHT = Track("ytmusic", "right", "Май", "MACAN", duration=157.0)
WRONG = Track("ytmusic", "wrong", "Май (Live)", "MACAN", duration=190.0)


def test_plays_matching_recording_and_remembers(spotify, tmp_path):
    source, _web, sound, store = spotify
    sound.songs = [WRONG, RIGHT]
    assert not source.is_ready(WANTED) and source.resolve(WANTED).uri.endswith("right") and source.is_ready(WANTED)
    source.resolve(WANTED)
    assert len(sound.asked) == 1                                  # второй раз не ищем
    again = SpotifySource(sound, None, store.get, store.__setitem__)
    assert again.known_match(WANTED) == Track("ytmusic", "right", "Май", "MACAN", duration=157.0)
    assert [t.id for t in source.get_radio(WANTED)] == [WANTED.id, "r"]
    source.download(WANTED, tmp_path, lambda f: None)
    assert sound.folder == tmp_path / "spotify" / WANTED.id       # не поверх файла из YouTube Music


def test_not_found_and_own_choice(spotify):
    source, _web, sound, store = spotify
    sound.songs = [WRONG]
    with pytest.raises(NotFound, match="Выбрать другую запись"):
        source.resolve(WANTED)
    assert [k for k, _ in sound.asked] == ["songs", "videos"] * 2 and store == {}   # «MACAN Май» и просто «Май»
    source.set_match(WANTED, WRONG)
    assert source.resolve(WANTED).uri.endswith("wrong")
    source._remember(WANTED, RIGHT, by_hand=False)                # запоздавший подбор выбор не отменяет
    assert source.known_match(WANTED).id == "wrong"


class Spare(Sound):
    """Вместо SoundCloud: у него нет is_ready и find."""
    name, title = "soundcloud", "SoundCloud"
    is_ready = find = None

    def search(self, query, limit=20):
        self.asked.append(query)
        if isinstance(self.songs, Exception):
            raise self.songs
        return self.songs


def test_missing_song_is_taken_from_soundcloud(spotify, tmp_path):
    _source, web, sound, store = spotify
    spare = Spare()
    source = SpotifySource(sound, web, store.get, store.__setitem__, spare)
    spare.songs = [Track("soundcloud", "sc", "MACAN - Май", "Заливщик", duration=157.2)]
    sound.songs = [RIGHT]
    assert source.match(replace(WANTED, id=sid(3))).id == "right" and spare.asked == []     # есть в YouTube Music
    sound.songs = [WRONG]
    assert source.resolve(WANTED).uri.endswith("sc") and spare.resolved == ["sc"] and sound.resolved == []
    assert not source.is_ready(WANTED) and not source.has_video(WANTED)
    source.forget(WANTED)
    source.download(WANTED, tmp_path, lambda f: None)
    assert spare.folder and sound.folder is None
    assert [t.source for t in source.candidates("Май")] == ["ytmusic", "soundcloud"]
    again = SpotifySource(sound, web, store.get, store.__setitem__, spare)
    assert again.known_match(WANTED).source == "soundcloud"


def test_broken_soundcloud_does_not_matter(spotify):
    _source, web, sound, store = spotify
    spare = Spare()
    spare.songs = ConnectionError("нет")
    source = SpotifySource(sound, web, store.get, store.__setitem__, spare)
    sound.songs = [replace(RIGHT, title="Май (что-то ещё тут)", duration=170.0)]
    assert source.match(WANTED).source == "ytmusic" and spare.asked          # сомнительная, но другой нет
    assert len(source.candidates("Май")) == 1
    sound.songs = []
    with pytest.raises(NotFound):
        source.match(replace(WANTED, id=sid(4)))


def test_old_rules_are_forgotten_but_own_choice_is_kept(spotify):
    source, _web, sound, store = spotify
    source._remember(WANTED, WRONG, by_hand=False)
    source.set_match(replace(WANTED, id=sid(2)), WRONG)
    for m in store["matches"].values():
        del m["rules"]                                            # записано прошлой версией плеера
    again = SpotifySource(sound, None, store.get, store.__setitem__)
    sound.songs = [RIGHT]
    assert again.known_match(WANTED) is None and again.match(WANTED).id == "right"
    assert again.known_match(replace(WANTED, id=sid(2))).id == "wrong"


def test_doubtful_first_answer_is_not_final(spotify):
    source, _web, sound, _ = spotify
    clip, exact = Track("ytmusic", "clip", "Май (отрывок)", "MACAN", duration=170.0), RIGHT
    sound.find = lambda query, kind: [exact] if query == "Май" and kind == "songs" else [clip]
    assert source.match(WANTED).id == "right"


# --- Скрытый браузер ---

class Socket:
    """Браузер на том конце: answers — что вернёт fetch (код, текст) по очереди."""

    def __init__(self, answers):
        self.answers, self.queue, self.sent = list(answers), [], []

    def send(self, text):
        message = json.loads(text)
        self.sent.append(message)
        result = {}
        if message["method"] == "Runtime.evaluate":
            result = {"result": {"value": json.dumps(self.answers.pop(0))}}
        elif message["method"] == "Network.getResponseBody":
            result = {"body": '{"isAnonymous": true, "accessToken": "x"}'}
        self.queue.append({"id": message["id"], "result": result})

    def recv(self, timeout):
        if not self.queue:
            raise TimeoutError
        return json.dumps(self.queue.pop(0))


def page_request(name, **variables):
    return {"method": "Network.requestWillBeSent", "params": {"requestId": "1", "request": {
        "url": "https://api-partner.spotify.com/pathfinder/v2/query", "method": "POST",
        "headers": {"authorization": "Bearer x", "client-token": "c", "User-Agent": "ua"},
        "postData": json.dumps({"operationName": name, "variables": variables, "extensions": {"h": 1}})}}}


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(sp, "RETRY_AFTER", (0.0, 0.0))

    def make(answers, cookies=None):
        browser = sw.SpotifyWeb(cookies or {})
        browser._ws = Socket(answers)
        return browser, browser._ws
    return make


OK = (200, '{"data": {"n": 1}}')


def test_page_request_is_repeated(web):
    browser, socket = web([OK, (429, ""), OK])
    socket.queue.append(page_request("fetchPlaylist", uri="a", offset=0, extra=True))
    assert browser.query("fetchPlaylist", offset=50) == {"n": 1} and browser.asked("fetchPlaylist")["uri"] == "a"
    code = socket.sent[0]["params"]["expression"]
    assert '\\"offset\\": 50' in code and '\\"extra\\": true' in code and "ua" not in code.split("headers:")[1].split("body:")[0]
    assert browser.query("fetchPlaylist") == {"n": 1} and len(socket.sent) == 3        # 429 — повторили


def test_refusals_are_said_in_words(web):
    browser, socket = web([(429, "")] * 3 + [(400, "")] + [(200, '{"errors": [{"message": "PersistedQueryNotFound"}]}')])
    socket.queue.append(page_request("q"))
    with pytest.raises(sw.SpotifyWebError, match="подождать"):
        browser.query("q")
    with pytest.raises(sw.SpotifyWebError, match="400"):
        browser.query("q")
    with pytest.raises(sw.SpotifyWebError, match="обновление"):
        browser.query("q")


def test_guest_page_means_signed_out(web):
    browser, socket = web([], {"sp_dc": "старый"})
    socket.queue += [{"method": "Network.requestWillBeSent", "params": {"requestId": "7", "request": {
        "url": sw.SITE + "/api/token?x=1", "method": "GET", "headers": {}}}},
        {"method": "Network.loadingFinished", "params": {"requestId": "7"}}]
    with pytest.raises(sw.SignedOut):
        browser.wait_for("libraryV3", timeout=2)


def test_stop_ends_waiting(web, monkeypatch):
    monkeypatch.setattr(sp, "RETRY_AFTER", (30.0,))
    browser, socket = web([(429, "")])
    socket.queue.append(page_request("q"))
    threading.Timer(0.1, browser.stop).start()
    began = time.monotonic()
    with pytest.raises(sw.SpotifyWebError):
        browser.query("q")
    assert time.monotonic() - began < 5


# --- Окно на телефоне ---

class PhoneWindow:
    """Вместо core/SpotifyWindow.kt: state — что видит скрипт на странице по очереди опросов."""

    def __init__(self, states, answers=()):
        self.states, self.answers, self.log = list(states), list(answers), []

    def start(self, cookies, script, blocked):
        assert "__mp" in script and __import__("re").search(blocked, "https://i.scdn.co/image/x")
        assert not __import__("re").search(blocked, "https://api-partner.spotify.com/pathfinder/v2/query")
        self.log.append(("start", json.loads(cookies)))

    def open(self, url):
        self.log.append(("open", url))

    def run(self, code, ms):
        if code.startswith("__mp.ask("):
            self.log.append(code)
            return json.dumps(self.answers.pop(0)) if self.answers else ""
        return json.dumps(self.states.pop(0) if len(self.states) > 1 else self.states[0])

    def cookies(self):
        return json.dumps({"sp_dc": "новый", "чужое": "x"})

    def close(self):
        self.log.append("закрыто")


def test_phone_page(monkeypatch):
    monkeypatch.setattr(sp, "RETRY_AFTER", (0.0,))
    ok = [200, '{"data": {"n": 1}}']
    window = PhoneWindow([None, [[], None], [["libraryV3"], False]], [[ok, [429, ""]], [ok]])
    with sp.PhonePage(window, {"sp_dc": "старый"}) as page:
        page.open("/collection/tracks")
        assert page.wait_for("нет", "libraryV3", timeout=5) == "libraryV3"
        assert page.query_many("libraryV3", [{"offset": 0}, {"offset": 50}]) == [{"n": 1}] * 2
        assert page.cookies() == {"sp_dc": "новый"}
        with pytest.raises(sp.SpotifyWebError):                      # окно не ответило
            page.query("libraryV3")
    assert window.log[0] == ("start", {"sp_dc": "старый"}) and window.log[-1] == "закрыто"
    assert '[{"offset": 50}]' in window.log[3]                       # повторили только неудавшийся


def test_stuck_page_is_opened_again(monkeypatch, capsys):
    monkeypatch.setattr(sp, "STUCK_AFTER", 0.5)
    monkeypatch.setattr(sp, "PAGE_TIMEOUT", 0.5)
    window = PhoneWindow([[["profileAttributes"], False]])
    window.open = lambda url: (window.log.append(url), window.log.count(url) == 2 and window.states.insert(0, [["home"], False]))
    with sp.PhonePage(window, {}) as page:
        page.visit("/", "home")
    assert window.log.count(sp.SITE + "/") == 2 and "замерла" in capsys.readouterr().out


def test_phone_page_signed_out():
    window = PhoneWindow([[[], True]])
    with pytest.raises(sp.SignedOut):
        with sp.PhonePage(window, {"sp_dc": "старый"}) as page:
            page.wait_for("libraryV3", timeout=5)
    assert window.log[-1] == "закрыто"


def test_links_and_qr(spotify):
    from player.links import LinkError, open_link
    from player.login_transfer import spotify_login_text
    source, *_ = spotify
    link = open_link(f"Послушай open.spotify.com/playlist/{A}?si=1", {"spotify": source})
    assert (link.kind, link.source, link.id) == ("playlist", "spotify", A)
    assert open_link(f"https://open.spotify.com/album/{A}", {"spotify": source}).id == "album:" + A
    with pytest.raises(ValueError, match="только плейлисты и альбомы"):
        open_link(f"https://open.spotify.com/track/{A}", {"spotify": source})
    with pytest.raises(LinkError):
        open_link("https://example.com/spotify", {"spotify": source})
    secret = {"cookies": {"sp_dc": "AQ=x", "sp_key": "k"}, "account": "Я"}
    assert parse_cookies(spotify_login_text(secret)) == secret["cookies"]


# --- Окно ---

@pytest.fixture
def window(monkeypatch, tmp_path, spotify):
    from PySide6.QtCore import QStandardPaths
    from player.engine import Engine
    from player.library import Library
    from player.sources.local import LocalFileSource
    from player.ui import main_window as mw, recording_dialog as rd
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
    monkeypatch.setattr(rd, "run_in_background", now)
    source, web, sound, _ = spotify
    sound.supports_artists = True
    sources = {s.name: s for s in (LocalFileSource(), sound, source)}
    w = mw.MainWindow(Engine(), sources, Library(tmp_path / "l.db"))
    source.restore_login({"cookies": {"sp_dc": "c"}, "account": "Я"})    # окно спросило своё, пустое хранилище
    w.vault.save = lambda *a: None
    yield w, source, web, sound, rd
    w._quitting = True
    monkeypatch.setattr(app, "quit", lambda: None, raising=False)
    w.close()


def test_window_syncs_and_waits_between(window):
    w, source, web, _sound, _rd = window
    w._sync_all()
    assert [(n, c) for _, n, c in w.library.playlists()] == [("Любимые треки", 7), ("Первый", 120), ("Второй", 1)]
    card = w.connections_page.cards["spotify"]
    assert "Подключено: Я" in card.status.text() and not card.phone_btn.isHidden()
    web.log.clear()
    w._sync_all()
    assert web.log == []                                   # три часа не прошли
    w.sync_account("spotify")
    assert web.log                                         # а кнопкой — можно
    w.library.set_setting("last_sync_spotify", time.time() - 4 * 3600)
    web.log.clear()
    w._sync_all()
    assert web.log


def test_window_choose_recording(window, monkeypatch):
    w, source, _web, sound, rd = window
    sound.songs = [RIGHT, WRONG]
    menu = w._track_menu([WANTED], [])
    assert "Выбрать другую запись…" in [a.text() for a in menu.actions()]
    source.match(WANTED)
    w.library.save_lyrics(WANTED, None)

    def pick(dialog):
        assert "сейчас играет эта" in dialog.list.item(0).text() and "сейчас" not in dialog.list.item(1).text()
        dialog.list.setCurrentRow(1)
        dialog.pick_btn.click()
        return dialog.result()
    monkeypatch.setattr(rd.RecordingDialog, "exec", pick)
    w.choose_recording(WANTED)
    assert source.known_match(WANTED).id == "wrong" and w.library.cached_lyrics(WANTED) == (False, None)


def test_window_not_found_moves_on(window, monkeypatch):
    w, _source, _web, _sound, _rd = window
    advanced = []
    monkeypatch.setattr(w, "_advance", advanced.append)
    w.play_track(WANTED)
    assert advanced == ["error"] and "Не нашёл «Май»" in w.statusBar().currentMessage()


def test_window_artist_is_looked_up_on_youtube(window, monkeypatch):
    w, _source, _web, sound, _rd = window
    asked = []
    monkeypatch.setattr(sound, "find_artist", lambda name: asked.append(name))
    w.open_artist_of(WANTED, "MACAN", "")
    assert asked == ["MACAN"] and w._browse_stack[-1].source == "ytmusic"
