"""Ядро Android-приложения (android/app/src/main/python/core.py) — на ПК.

Площадки и шифр подменные: сеть не нужна, Keystore тоже.
"""
import importlib
import json
import sys
import threading
from pathlib import Path

import pytest

from player.sources import AccountChoice, Link, RemotePlaylist, Source, Stream, Track

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main" / "python"))

SONG = Track("fake", "v1", "Май", "MACAN", duration=180.0, thumbnail="https://img/1",
             artists=(("MACAN", "UC1"),))


class FakeCipher:
    def protect(self, data):
        return bytes(b ^ 0x33 for b in data)

    def unprotect(self, data):
        return bytes(b ^ 0x33 for b in data)


class FakeSource(Source):
    name = "fake"
    title = "Fake"
    supports_account = True

    def __init__(self):
        self._account = ""
        self.restored = None

    def search(self, query, limit=20):
        return [SONG, Track("fake", "v2", f"{query} 2", "Кто-то")]

    def resolve(self, track, video=False):
        return Stream(f"https://cdn/{track.id}", {"User-Agent": "x"})

    def get_lyrics(self, track):
        from player.lyrics import LyricLine, Lyrics
        return Lyrics([LyricLine(1.0, "строка")], synced=True, source="Fake")

    @property
    def account(self):
        return self._account

    def login(self, text):
        self._account = "Даулет"
        return {"token": text}

    def restore_login(self, secret):
        self.restored = secret
        self._account = "Даулет"

    def logout(self):
        self._account = ""

    def get_related(self, track, limit=20):
        return [Track("fake", "r1", "Похожий", "Кто-то")]

    def get_account_playlists(self):
        return [RemotePlaylist("fake", "PL1", "Мой плейлист", [SONG])], 0

    def get_playlist(self, ref):
        return RemotePlaylist("fake", ref, "Чужой плейлист", [SONG, SONG], skipped=1)

    added = None

    def can_download(self, track):
        return True

    def download(self, track, folder, progress):
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{track.id}.webm"
        path.write_bytes(b"x" * 1000)
        progress(0.5)
        progress(1.0)
        return path

    supports_account_choice = True

    def account_choices(self):
        return [AccountChoice("0", "Главный"), AccountChoice("1", "Второй", current=True)]

    def choose_account(self, choice_id):
        self._account = f"Аккаунт {choice_id}"
        return {"token": choice_id}

    def add_to_account_playlist(self, remote_id, tracks):
        self.added = (remote_id, [t.id for t in tracks])

    removed = None

    def remove_from_account_playlist(self, remote_id, items):
        self.removed = (remote_id, [(t.id, n) for t, n in items])

    def open_link(self, url):
        if "fake.example" not in url:
            return None
        if "/track/" in url:
            return Link("track", "fake", SONG.id, SONG.title, SONG)
        if "/set/" in url:
            return Link("playlist", "fake", url.rsplit("/", 1)[1])
        raise ValueError("Не понял ссылку Fake")


@pytest.fixture
def core(tmp_path, monkeypatch):
    monkeypatch.setattr("player.lyrics.lrclib_lyrics", lambda track: None)  # без сети
    module = importlib.import_module("core")
    module = importlib.reload(module)  # чистое состояние на каждый тест
    source = FakeSource()
    module.start(str(tmp_path), FakeCipher(), {"fake": source})
    module.fake = source
    return module


def test_search_and_track_roundtrip(core):
    tracks = json.loads(core.search("fake", "Май"))
    assert tracks[0]["title"] == "Май" and tracks[0]["artists"] == [["MACAN", "UC1"]]
    assert core.track_from_json(json.dumps(tracks[0])) == SONG
    assert core.track_from_json(json.dumps(tracks[0])).artists == (("MACAN", "UC1"),)


def test_resolve(core):
    stream = json.loads(core.resolve(json.dumps(core._track_dict(SONG))))
    assert stream == {"uri": "https://cdn/v1", "headers": {"User-Agent": "x"}, "offline": False,
                      "duration": SONG.duration}


class Spotify(FakeSource):
    """Как SpotifySource: песни подбираются, исполнители — у другой площадки."""
    name, title = "spotify", "Spotify"
    artist_source = "fake"
    sync_pause = 3 * 3600
    known = None

    def candidates(self, query):
        return [Track("ytmusic", query, "Май")]

    def known_match(self, track):
        return self.known

    def set_match(self, track, chosen):
        self.known = chosen


def test_choose_recording_for_spotify_song(core):
    core._sources["spotify"] = src = Spotify()
    song = json.dumps(core._track_dict(Track("spotify", "s1", "Май", "MACAN")))
    answer = json.loads(core.recordings(song, "запрос"))
    assert [t["id"] for t in answer["tracks"]] == ["запрос"] and answer["current"] == ""
    core.lyrics(song)                                       # текст прежней записи уже в базе
    core.choose_recording(song, json.dumps(answer["tracks"][0]))
    assert src.known == Track("ytmusic", "запрос", "Май")
    assert json.loads(core.recordings(song, "x"))["current"] == "ytmusic:запрос"
    src.known = Track("ytmusic", "запрос", "Май", duration=190.0)
    assert json.loads(core.resolve(song))["duration"] == 190.0   # длина записи, а не песни в Spotify
    assert core._db(lambda: core._library.cached_lyrics(Track("spotify", "s1", "Май"))) == (False, None)


def test_spotify_artist_is_looked_up_elsewhere(core):
    from player.sources import ArtistPage
    core._sources["spotify"] = Spotify()
    core.fake.find_artist = lambda name: "UC-" + name
    core.fake.get_artist = lambda artist_id, name="": ArtistPage("fake", artist_id, name)
    page = json.loads(core.get_artist("spotify", "id-у-spotify", "MACAN"))
    assert (page["source"], page["id"]) == ("fake", "UC-MACAN")


def test_spotify_is_not_synced_on_every_start(core, monkeypatch):
    core._sources["spotify"] = src = Spotify()
    src._account = core.fake._account = "Я"
    assert set(json.loads(core.sync_all(1800))) == {"fake", "spotify"}
    later = core.time.time() + 3600
    monkeypatch.setattr(core.time, "time", lambda: later)
    assert set(json.loads(core.sync_all(1800))) == {"fake"}             # час спустя Spotify не трогаем
    assert set(json.loads(core.sync_all(0))) == {"fake", "spotify"}     # а кнопкой — да


def test_home_before_network_and_history(core):
    from player.sources import BrowseItem, HomePage, HomeRow
    page = HomePage("fake", [HomeRow("Свой", [BrowseItem("track", "v1", "Май", track=SONG)])], [], True)
    assert core.home_saved("fake") == "null"                       # показать нечего
    seen = []
    core.fake.prepare_home = lambda library: seen.append(library.liked_tracks())
    core.fake.local_home, core.fake.get_home = lambda: page, lambda chip="": page
    quick = json.loads(core.home_saved("fake"))
    assert quick["rows"][0]["items"][0]["track"]["id"] == "v1" and quick["fresh"] is False
    core.home("fake")
    assert json.loads(core.home_saved("fake"))["fresh"] is True and len(seen) == 2
    core.add_play(json.dumps(core._track_dict(SONG)))
    assert [t.id for t, _at, _n in core._db(lambda: core._library.last_plays("fake"))] == ["v1"]


def test_search_kinds(core):
    from player.sources import BrowseItem
    core.fake.search_kinds = (("songs", "Композиции"), ("playlists", "Плейлисты"))
    core.fake.search_kind = lambda query, kind: [SONG] if kind == "songs" else [BrowseItem("playlist", "P", query)]
    assert json.loads(core.search_kinds("fake")) == [["songs", "Композиции"], ["playlists", "Плейлисты"]]
    songs = json.loads(core.search_kind("fake", "май", "songs"))
    assert [t["id"] for t in songs["tracks"]] == ["v1"] and songs["items"] == []
    cards = json.loads(core.search_kind("fake", "май", "playlists"))
    assert cards["tracks"] == [] and cards["items"][0]["title"] == "май"


def test_add_to_library(core):
    loads = []
    get = core.fake.get_playlist
    core.fake.get_playlist = lambda ref: loads.append(ref) or get(ref)
    assert json.loads(core.get_playlist("fake", "PL7"))["saved"] is False
    added = json.loads(core.add_to_library("fake", "PL7"))
    assert added["created"] and added["count"] == 2 and loads == ["PL7"]        # открытый второй раз не загружаем
    assert json.loads(core.get_playlist("fake", "PL7"))["saved"] is True
    assert [(p["source"], p["synced"]) for p in json.loads(core.playlists())] == [("fake", None)]   # у своей площадки
    core.remove_from_playlist(added["id"], "[0]")
    again = json.loads(core.add_to_library("fake", "PL7"))
    assert again["id"] == added["id"] and not again["created"]
    assert [p["count"] for p in json.loads(core.playlists())] == [1]             # что поменяли — осталось
    assert json.loads(core.add_to_library("fake", "PL8"))["created"] and loads[-1] == "PL8"


def test_playlists_have_covers(core):
    core.fake._account = "Я"
    core.sync("fake")
    assert [p["cover"] for p in json.loads(core.playlists())] == [SONG.thumbnail]


def test_unknown_source(core):
    with pytest.raises(ValueError, match="Неизвестная площадка"):
        core.search("nope", "x")


def test_library_from_other_threads(core):
    """Kotlin зовёт из разных потоков — SQLite не должен ругаться."""
    song = json.dumps(core._track_dict(SONG))
    errors = []

    def work():
        try:
            core.set_liked(song, True)
            assert core.is_liked(song)
        except Exception as err:
            errors.append(err)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert [t["id"] for t in json.loads(core.liked())] == ["v1"]
    core.set_liked(song, False)
    assert json.loads(core.liked()) == []


def test_playlists_and_queue(core):
    pid = core.create_playlist("Дорога")
    core.add_to_playlist(pid, json.dumps([core._track_dict(SONG)]))
    assert json.loads(core.playlists()) == [{"id": pid, "name": "Дорога", "count": 1, "synced": None, "remote": False, "remote_id": "",
                                                "editable": True, "pinned": False, "cover": SONG.thumbnail, "source": ""}]
    assert json.loads(core.playlist_tracks(pid))[0]["title"] == "Май"
    core.save_queue(json.dumps([core._track_dict(SONG)]))
    assert json.loads(core.load_queue())[0]["id"] == "v1"


def test_settings(core):
    assert json.loads(core.get_setting("volume")) is None
    core.set_setting("volume", json.dumps(70))
    assert json.loads(core.get_setting("volume")) == 70


def test_lyrics_cached(core, monkeypatch):
    song = json.dumps(core._track_dict(SONG))
    first = json.loads(core.lyrics(song))
    assert first["synced"] and first["lines"] == [[1.0, "строка"]] and first["shift"] == 0
    monkeypatch.setattr(core.fake, "get_lyrics", lambda t: pytest.fail("второй раз — из кэша"))
    assert json.loads(core.lyrics(song))["lines"] == [[1.0, "строка"]]
    core.set_lyrics_shift(song, 0.5)
    assert json.loads(core.lyrics(song))["shift"] == 0.5


def test_login_sync_logout(core, tmp_path):
    accounts = json.loads(core.login("fake", "секрет"))
    assert accounts[0]["account"] == "Даулет"
    blob = (tmp_path / "accounts" / "fake.bin").read_bytes()
    assert "секрет".encode() not in blob  # на диске зашифровано
    result = json.loads(core.sync("fake"))
    assert result["playlists"] == 1 and result["created"] == 1
    lists = json.loads(core.playlists())
    assert lists[0]["name"] == "Мой плейлист" and lists[0]["synced"]
    assert json.loads(core.accounts())[0]["last_sync"]
    core.logout("fake")
    assert json.loads(core.playlists()) == []
    assert not (tmp_path / "accounts" / "fake.bin").exists()


def test_login_restored_on_start(tmp_path, monkeypatch):
    module = importlib.reload(importlib.import_module("core"))
    first = FakeSource()
    module.start(str(tmp_path), FakeCipher(), {"fake": first})
    module.login("fake", "токен")
    module._db_thread.submit(module._library.close).result()

    module = importlib.reload(module)
    again = FakeSource()
    accounts = json.loads(module.start(str(tmp_path), FakeCipher(), {"fake": again}))
    assert again.restored == {"token": "токен"} and accounts[0]["account"] == "Даулет"


def test_related_and_radio(core):
    song = json.dumps(core._track_dict(SONG))
    assert [t["id"] for t in json.loads(core.related(song))] == ["r1"]
    assert [t["id"] for t in json.loads(core.radio(song))] == ["v1", "r1"]  # радио по умолчанию: сам трек + похожие


def test_import_login_from_qr(core, tmp_path):
    from player.login_transfer import make_payload
    accounts = json.loads(core.import_login(make_payload("fake", "токен с ПК")))
    assert accounts[0]["account"] == "Даулет"
    assert (tmp_path / "accounts" / "fake.bin").exists()
    with pytest.raises(ValueError, match="не QR входа"):
        core.import_login("https://example.com")


def test_open_link(core):
    got = json.loads(core.open_link("Слушай https://fake.example/track/1 !"))
    assert got["kind"] == "track" and got["track"]["id"] == "v1"
    assert json.loads(core.open_link("https://fake.example/set/PL9"))["id"] == "PL9"
    with pytest.raises(ValueError, match="нет ссылки"):
        core.open_link("просто текст")
    with pytest.raises(ValueError, match="Это не ссылка"):
        core.open_link("https://example.org/x")


def test_silent_source_is_an_error(core, monkeypatch):
    source = core._sources["fake"]
    monkeypatch.setattr(type(source), "account", "я", raising=False)
    monkeypatch.setattr(source, "get_account_playlists", lambda: ([], 3), raising=False)
    before = core._db(lambda: core._library.get_setting("last_sync_fake"))
    with pytest.raises(ValueError, match="не ответила"):
        core.sync("fake")
    assert core._db(lambda: core._library.get_setting("last_sync_fake")) == before


def test_refresh_keeps_own_songs(core, monkeypatch):
    pid = json.loads(core.import_playlist("https://fake.example/set/PL9"))["id"]
    own = Track("fake", "own", "Своя", "Я")
    core._db(lambda: core._library.add_to_playlist(pid, [own]))
    assert json.loads(core.refresh_playlist(pid))["count"] == 3
    assert core._db(lambda: core._library.playlist_tracks(pid))[-1] == own
    source = core._sources["fake"]
    load = source.get_playlist

    def deleted_meanwhile(ref):
        core.delete_playlist(pid)
        return load(ref)
    monkeypatch.setattr(source, "get_playlist", deleted_meanwhile)
    with pytest.raises(ValueError, match="удалили"):
        core.refresh_playlist(pid)
    assert all(p["id"] != pid for p in json.loads(core.playlists()))


def test_import_rename_remove_delete(core):
    first = json.loads(core.import_playlist("https://fake.example/set/PL9"))
    assert first["created"] and first["count"] == 2 and first["skipped"] == 1
    again = json.loads(core.import_playlist("https://fake.example/set/PL9"))
    assert not again["created"] and again["id"] == first["id"]  # обновлён, а не копия
    with pytest.raises(ValueError, match="не на плейлист"):
        core.import_playlist("https://fake.example/track/1")
    pid = first["id"]
    [info] = [p for p in json.loads(core.playlists()) if p["id"] == pid]
    assert info["remote"] and not info["synced"]
    core.rename_playlist(pid, "  Моё  ")
    core.remove_from_playlist(pid, "[0]")
    [info] = [p for p in json.loads(core.playlists()) if p["id"] == pid]
    assert info["name"] == "Моё" and info["count"] == 1
    assert json.loads(core.refresh_playlist(pid))["count"] == 2
    with pytest.raises(ValueError):
        core.rename_playlist(pid, " ")
    core.delete_playlist(pid)
    assert all(p["id"] != pid for p in json.loads(core.playlists()))


def test_sync_all(core):
    assert json.loads(core.sync_all()) == {}  # не подключено — нечего
    core.login("fake", "token")
    assert json.loads(core.sync_all())["fake"]["playlists"] == 1
    assert json.loads(core.sync_all(max_age=3600)) == {}  # только что синхронизировали


def test_new_login_loads_playlists_again(core):
    """Прежний вход умер, вошли заново (может быть, другим аккаунтом) — плейлисты надо загрузить, не дожидаясь срока."""
    core.login("fake", "token")
    core.sync("fake")
    assert json.loads(core.accounts())[0]["last_sync"]
    assert json.loads(core.login("fake", "другой"))[0]["last_sync"] is None
    assert set(json.loads(core.sync_all(max_age=3600))) == {"fake"}


def test_sync_starts_with_the_longest_waiting(core):
    core._sources["spotify"] = Spotify()
    for name in ("fake", "spotify"):
        core.login(name, "token")
    core.sync("fake")
    assert list(json.loads(core.sync_all())) == ["spotify", "fake"]


def test_add_to_account_playlist_goes_to_platform(core):
    core.login("fake", "token")
    core.sync("fake")
    [synced] = [p for p in json.loads(core.playlists()) if p["synced"]]
    other = Track("fake", "v9", "Новая", "Кто-то")
    core.add_to_playlist(synced["id"], json.dumps([core._track_dict(other)]))
    assert core.fake.added == ("PL1", ["v9"])  # на площадку
    assert [t["id"] for t in json.loads(core.playlist_tracks(synced["id"]))][-1] == "v9"  # и сразу у нас
    own = core.create_playlist("Своё")
    core.fake.added = None
    core.add_to_playlist(own, json.dumps([core._track_dict(other)]))
    assert core.fake.added is None  # свой плейлист — только в базе


def test_downloads(core, tmp_path):
    seen = []

    class Listener:
        def onProgress(self, f):
            seen.append(f)

    track = core._track_dict(SONG)
    got = json.loads(core.download(json.dumps(track), Listener()))
    assert got["size"] == 1000 and seen == [0.5, 1.0]
    assert json.loads(core.downloaded_keys()) == ["fake:v1"]
    assert json.loads(core.resolve(json.dumps(track)))["offline"]  # играет с телефона
    listing = json.loads(core.downloads())
    assert listing["size"] == 1000 and listing["tracks"][0]["id"] == "v1"
    seen.clear()
    core.download(json.dumps(track), Listener())  # уже скачан — заново не качает
    assert seen == []
    (tmp_path / "downloads" / "v2.webm.part").write_bytes(b"x")
    assert core.delete_all_downloads() == 1
    assert json.loads(core.downloaded_keys()) == []
    assert not list((tmp_path / "downloads").iterdir())


def test_remove_from_account_playlist_goes_to_platform(core):
    core.login("fake", "token")
    core.sync("fake")
    [synced] = [p for p in json.loads(core.playlists()) if p["synced"]]
    core.add_to_playlist(synced["id"], json.dumps([core._track_dict(SONG)]))  # теперь v1 дважды
    core.remove_from_playlist(synced["id"], "[1]")
    assert core.fake.removed == ("PL1", [("v1", 1)])  # именно второе вхождение
    assert len(json.loads(core.playlist_tracks(synced["id"]))) == 1


def test_remove_follows_the_song_not_the_row(core):
    """Пока на экране старый список, плейлист обновился: убираем ту песню, на которую нажали."""
    a, b, c = (core.Track("fake", i, i.upper()) for i in "abc")
    pid = core.create_playlist("Дорога")
    core.add_to_playlist(pid, json.dumps([core._track_dict(t) for t in (b, c)]))   # на экране были a, b, c
    core.remove_from_playlist(pid, "[1]", '["fake:b"]')
    assert [t["id"] for t in json.loads(core.playlist_tracks(pid))] == ["c"]
    with pytest.raises(ValueError, match="уже нет"):
        core.remove_from_playlist(pid, "[0]", '["fake:a"]')
    core.add_to_playlist(pid, json.dumps([core._track_dict(t) for t in (a, c)]))   # c, a, c
    with pytest.raises(ValueError, match="обновился"):
        core.remove_from_playlist(pid, "[7]", '["fake:c"]')
    core.remove_from_playlist(pid, "[2]", '["fake:c"]')
    assert [t["id"] for t in json.loads(core.playlist_tracks(pid))] == ["c", "a"]


def test_sound_settings(core):
    got = json.loads(core.sound_settings())
    assert len(got["bands"]) == 10 and "Бас" in got["presets"]
    assert got["equalizer"]["enabled"] is False and got["crossfade"] == 0
    eq = json.loads(core.set_equalizer(True, "Бас"))
    assert eq["preset"] == "Бас" and eq["gains"][0] == 6
    eq = json.loads(core.set_equalizer(True, "", json.dumps([1] * 10)))
    assert eq["preset"] == "Свой"
    core.set_setting("crossfade", "5")
    assert json.loads(core.sound_settings())["crossfade"] == 5


def test_update_engine(core, monkeypatch):
    """Свежий yt-dlp: скачивается, сверяется сумма, импортируется вместо встроенного."""
    import hashlib
    import io
    import sys
    import zipfile
    import requests

    buf = io.BytesIO()
    buf.write(b"#!/usr/bin/env python3\n")  # как у настоящего yt-dlp: zip после строки запуска
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("yt_dlp/__init__.py", "FAKE_ENGINE = True\n")
    blob = buf.getvalue()

    class Resp:
        def __init__(self, data=b"", js=None):
            self.content, self.text, self.headers = data, data.decode("latin-1"), js or {}
        def raise_for_status(self): pass

    state = {"sum": hashlib.sha256(blob).hexdigest(), "tag": "2099.01.02"}
    def fake_get(url, **kw):
        site = "https://github.com/yt-dlp/yt-dlp/releases/"
        if url == site + "latest":
            return Resp(js={"Location": site + "tag/" + state["tag"]})
        assert url.startswith(site + f"download/{state['tag']}/")
        if url.endswith("/SHA2-256SUMS"):
            return Resp(f"{state['sum']}  yt-dlp\n0000  yt-dlp.exe\n".encode())
        return Resp(blob)
    monkeypatch.setattr(requests, "get", fake_get)
    saved = {k: v for k, v in sys.modules.items() if k == "yt_dlp" or k.startswith("yt_dlp.")}
    try:
        got = json.loads(core.update_engine())
        assert got == {"version": "2099.01.02", "updated": True}
        import yt_dlp
        assert getattr(yt_dlp, "FAKE_ENGINE", False)
        assert json.loads(core.engine_info())["version"] == "2099.01.02"
        assert json.loads(core.update_engine())["updated"] is False  # уже свежий
        # Неверная сумма — не ставим.
        state.update(sum="0" * 64, tag="2099.01.03")
        with pytest.raises(RuntimeError):
            core.update_engine()
        assert json.loads(core.engine_info())["version"] == "2099.01.02"  # старый остался
    finally:
        sys.path[:] = [p for p in sys.path if not p.endswith("yt-dlp.zip")]
        for name in [m for m in sys.modules if m == "yt_dlp" or m.startswith("yt_dlp.")]:
            del sys.modules[name]
        sys.modules.update(saved)


def test_choose_account(core):
    core.login("fake", "token")
    core.sync("fake")
    assert [c["label"] for c in json.loads(core.account_choices("fake"))] == ["Главный", "Второй"]
    core._syncing.add("fake")
    with pytest.raises(ValueError, match="Идёт синхронизация"):
        core.choose_account("fake", "0")
    core._syncing.clear()
    [account] = json.loads(core.choose_account("fake", "0"))
    assert account["account"] == "Аккаунт 0" and account["can_switch"] and account["last_sync"] is None
    assert core._vault.load("fake") == {"token": "0"}
    assert json.loads(core.playlists()) == []  # плейлисты прежнего аккаунта убраны


def test_track_url(core, monkeypatch):
    song = json.dumps(core._track_dict(SONG))
    assert core.track_url(song) == ""  # у площадки нет страниц
    monkeypatch.setattr(core.fake, "track_url", lambda t: f"https://fake/{t.id}")
    assert core.track_url(song) == "https://fake/v1"


def test_pin_playlist(core):
    first, second = core.create_playlist("Первый"), core.create_playlist("Второй")
    core.set_playlist_pinned(second, True)
    assert [(p["id"], p["pinned"]) for p in json.loads(core.playlists())] == [(second, True), (first, False)]


def test_video_only_for_clips(core, monkeypatch):
    from player.sources import Stream
    source = core._source("fake")
    monkeypatch.setattr(source, "has_video", lambda t: t.kind == "video", raising=False)
    monkeypatch.setattr(source, "resolve", lambda t, video=False: Stream("https://v", {"A": "b"}, video=video), raising=False)
    song = core._track_dict(SONG)
    with pytest.raises(LookupError, match="нет видео"):
        core.resolve_video(json.dumps(song | {"kind": "song"}))
    assert json.loads(core.resolve_video(json.dumps(song | {"kind": "video"}))) == {"uri": "https://v", "headers": {"A": "b"}}


def test_artist_without_id_is_searched_by_name(core, monkeypatch):
    from player.sources import ArtistPage
    source, asked = core._source("fake"), []
    monkeypatch.setattr(source, "find_artist", lambda name: "UC1" if name == "MACAN" else None, raising=False)
    monkeypatch.setattr(source, "get_artist", lambda aid, name="": asked.append(aid) or ArtistPage("fake", aid, name), raising=False)
    core.get_artist("fake", "", "MACAN")
    assert asked == ["UC1"]
    with pytest.raises(LookupError, match="Не нашёл"):
        core.get_artist("fake", "", "Никто")


def _during_sync(core, action):
    """Выполнить action, пока sync ждёт ответа площадки."""
    import threading
    source = core._sources["fake"]
    real, asked, go = source.get_account_playlists, threading.Event(), threading.Event()

    def slow():
        answer = real()
        asked.set()
        go.wait(5)
        return answer
    source.get_account_playlists = slow
    thread = threading.Thread(target=core.sync, args=("fake",))
    thread.start()
    asked.wait(5)
    action()
    go.set()
    thread.join(10)
    source.__dict__.pop("get_account_playlists", None)
    assert not thread.is_alive()


def test_playlist_changes_during_sync_survive(core):
    core.login("fake", "t")
    core.sync("fake")
    pid = json.loads(core.playlists())[0]["id"]
    ids = lambda: [x["id"] for x in json.loads(core.playlist_tracks(pid))]
    new = json.dumps([core._track_dict(Track("fake", "v2", "Новая", "Кто-то"))])
    _during_sync(core, lambda: core.add_to_playlist(pid, new))
    assert ids() == ["v1", "v2"]
    _during_sync(core, lambda: core.remove_from_playlist(pid, "[0]"))
    assert ids() == ["v2"]


def test_logout_during_sync_leaves_nothing(core):
    core.login("fake", "t")
    core.sync("fake")
    _during_sync(core, lambda: core.logout("fake"))
    assert json.loads(core.playlists()) == []
    assert json.loads(core.accounts())[0]["last_sync"] is None


def test_new_login_during_sync_loads_new_account(core):
    core.login("fake", "t")

    def relogin():
        core.logout("fake")
        core.login("fake", "другой")
        core.fake.get_account_playlists = lambda: ([RemotePlaylist("fake", "PL9", "Новый аккаунт", [SONG])], 0)
    _during_sync(core, relogin)
    assert [p["name"] for p in json.loads(core.playlists())] == ["Новый аккаунт"]


# --- Новая версия приложения ---

RELEASE = {
    "tag_name": "v0.12.80",
    "body": "**Что нового**\n- Первое\r\n- Второе\n\n**Как поставить:** скачай файл",
    "assets": [{"name": "MusicPlayer.apk",
                "browser_download_url": "https://github.com/daulet123z/music-player/releases/download/v0.12.80/MusicPlayer.apk"}],
}


FEED = """<?xml version="1.0" encoding="UTF-8"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>tag:github.com,2008:Repository/1/v0.12.79</id><content type="html">&lt;li&gt;Старое&lt;/li&gt;</content></entry>
<entry><id>tag:github.com,2008:Repository/1/%s</id><content type="html">&lt;p&gt;&lt;strong&gt;Что нового&lt;/strong&gt;&lt;/p&gt;
&lt;ul&gt;&lt;li&gt;Первое &amp;amp; &lt;strong&gt;главное&lt;/strong&gt;&lt;/li&gt;&lt;li&gt;Второе&lt;/li&gt;&lt;/ul&gt;&lt;p&gt;Скачай файл&lt;/p&gt;</content></entry></feed>"""


@pytest.fixture
def github(monkeypatch):
    """Подменный GitHub: calls — сколько раз спросили, release — что ответит (None — сети нет);
    site — работает ли страница релизов, feed — лента, file — есть ли в релизе наш файл."""
    class Answer:
        def __init__(self, status=200, location="", content=b"", data=None):
            self.status_code, self.headers, self.content, self.data = status, {"Location": location}, content, data

        def raise_for_status(self):
            if self.status_code >= 400:
                raise OSError(self.status_code)

        def json(self): return self.data

    class GitHub:
        calls, api_calls, release, site, feed, file, connected = 0, 0, RELEASE, True, FEED, True, False

        def get(self, url, **kwargs):
            repo = "daulet123z/music-player/releases"
            if self.release is None:
                raise ConnectionError("нет сети")
            tag = self.release["tag_name"]
            if url == f"https://github.com/{repo}/latest":
                self.calls += 1
                assert kwargs["allow_redirects"] is False
                return Answer(302, f"https://github.com/{repo}/tag/{tag}") if self.site else Answer(500)
            if url == f"https://github.com/{repo}.atom":
                return Answer(content=(self.feed % tag).encode()) if self.feed else Answer(500)
            assert url == f"https://api.github.com/repos/{repo}/latest"
            self.api_calls += 1
            return Answer(data=self.release)

        def head(self, url, **kwargs):
            assert url.endswith(f"/releases/download/{self.release['tag_name']}/MusicPlayer.apk")
            return Answer(302 if self.file else 404)
    fake = GitHub()
    monkeypatch.setattr("requests.get", fake.get)
    monkeypatch.setattr("requests.head", fake.head)
    monkeypatch.setattr("player.net.online", lambda: fake.connected)
    return fake


def test_app_update_found_once_a_day(core, github):
    update = json.loads(core.app_update("0.12.75"))
    assert update["version"] == "0.12.80" and update["url"].endswith("/MusicPlayer.apk") and update["remind"]
    assert update["notes"] == "• Первое & главное\n• Второе"   # без «как поставить», прошлых версий и HTML
    assert github.api_calls == 0                              # у API лимит на весь интернет-адрес
    assert json.loads(core.app_update("0.12.75")) and github.calls == 1  # второй раз — из памяти
    assert core.app_update("0.12.80") == "null"               # поставили — больше не предлагаем
    assert core.app_update("0.12.100") == "null"              # 100 новее 80: сравниваем числа, не буквы
    core.app_update("0.12.75", True)
    assert github.calls == 2                                  # кнопка спрашивает сразу


def test_app_update_later(core, github, monkeypatch):
    core.app_update("0.12.75")
    core.app_update_later("0.12.80")
    assert json.loads(core.app_update("0.12.75"))["remind"] is False
    now = core.time.time()
    monkeypatch.setattr(core.time, "time", lambda: now + 4 * 24 * 3600)
    assert json.loads(core.app_update("0.12.75"))["remind"] is True   # через три дня напоминаем
    core.app_update_later("0.12.80")
    github.release = {**RELEASE, "tag_name": "v0.12.81"}
    assert json.loads(core.app_update("0.12.75", True))["remind"] is True  # вышла ещё новее


def test_app_update_without_network_or_file(core, github):
    github.release = None
    assert core.app_update("0.12.75") == "null"
    with pytest.raises(RuntimeError, match="нет интернета"):
        core.app_update("0.12.75", True)
    github.connected = True
    with pytest.raises(RuntimeError, match="GitHub не отвечает"):
        core.app_update("0.12.75", True)
    github.release, github.file = RELEASE, False
    assert core.app_update("0.12.75", True) == "null"         # в релизе нет файла для этой версии плеера


def test_app_update_spare_ways(core, github):
    github.feed = ""
    update = json.loads(core.app_update("0.12.75", True))
    assert update["version"] == "0.12.80" and update["notes"] == ""   # без описания, но предлагаем
    github.site = False
    update = json.loads(core.app_update("0.12.75", True))
    assert update["notes"] == "• Первое\n• Второе" and github.api_calls == 1
    github.release = {**RELEASE, "assets": [{"name": "MusicPlayer.apk", "browser_download_url": "https://evil.example/x.apk"}]}
    assert core.app_update("0.12.75", True) == "null"  # чужой адрес не предлагаем


@pytest.fixture
def support(monkeypatch):
    """Подменный сервер поддержки: sent — запросы, tickets — что он ответит на /status."""
    class Support:
        def __init__(self):
            self.sent, self.tickets, self.error = [], [], None

        def post(self, url, timeout, files=None, json=None):
            assert url.startswith("https://")
            self.sent.append((url.rpartition("/")[2], files or json))
            if self.error:
                return type("Answer", (), {"json": lambda _: {"ok": False, "error": self.error}})()
            body = {"ok": True, "tickets": self.tickets} if json else {"ok": True, "id": len(self.sent), "key": "k"}
            return type("Answer", (), {"json": lambda _: body})()
    fake = Support()
    monkeypatch.setattr("requests.post", fake.post)
    return fake


def test_send_report_with_photo(core, support, tmp_path, monkeypatch):
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"jpeg")
    core.send_report("idea", "Тёмная тема", "@me", "0.12.78", "журнал", json.dumps([str(photo)]))
    parts = support.sent[0][1]
    assert ("kind", (None, "idea")) in parts and ("log", (None, "журнал")) in parts
    assert parts[-1] == ("photo", ("0.jpg", b"jpeg", "image/jpeg"))
    mine = json.loads(core.reports())
    assert [(r["id"], r["kind"], r["status"], r["news"]) for r in mine] == [(1, "idea", "new", [])]
    assert "key" not in mine[0]
    support.error = "Слишком часто"
    with pytest.raises(RuntimeError, match="Слишком часто"):
        core.send_report("idea", "a", "", "")
    assert len(json.loads(core.reports())) == 1   # не ушло — в «моих» его нет
    monkeypatch.setattr("requests.post", lambda *a, **k: 1 / 0)
    with pytest.raises(RuntimeError, match="нет сети"):
        core.send_report("idea", "a", "", "")


def test_report_news_until_seen(core, support):
    assert core.check_reports() == "[]" and not support.sent      # обращений нет — в сеть не ходим
    core.send_report("broken", "Не играет", "", "")
    support.tickets = [{"id": 1, "status": "progress", "answers": [{"text": "Смотрю", "at": 1}]}]
    news = json.loads(core.check_reports())[0]["news"]
    assert news == ["🔧 Взяли в работу", "💬 Смотрю"]
    assert json.loads(core.reports())[0]["news"] == news           # закрыли плеер, не прочитав — покажем снова
    core.reports_seen()
    assert json.loads(core.check_reports())[0]["news"] == []
    assert len(support.sent) == 2                                  # чаще раза в 10 минут не спрашиваем
    support.tickets = [{"id": 1, "status": "new", "answers": [{"text": "Смотрю"}]}]
    assert json.loads(core.check_reports(True))[0]["news"] == []   # назад — молча
    support.tickets = [{"id": 1, "status": "done", "answers": [{"text": "Смотрю"}, {"text": "Готово"}]}]
    assert json.loads(core.check_reports(True))[0]["news"] == ["✅ Решено. Спасибо, что написал!", "💬 Готово"]


def test_home(core):
    from player.sources import BrowseItem, HomePage, HomeRow
    source = core._sources["fake"]
    asked = []

    def get_home(chip=""):
        asked.append(chip)
        return HomePage("fake", [HomeRow("Ряд", [BrowseItem("track", "v1", "Май", "MACAN", "", SONG)])],
                        [("Сон", "p")], bool(source.account))
    source.get_home = get_home
    assert core.home_saved("fake") == "null"
    page = json.loads(core.home("fake"))
    assert core.track_from_json(page["rows"][0]["items"][0]["track"]) == SONG
    assert page["chips"] == [["Сон", "p"]] and not page["connected"]
    core.home("fake", "p")                                    # кнопка настроения общую главную не подменяет
    saved = json.loads(core.home_saved("fake"))
    assert saved["fresh"] and saved["rows"] == page["rows"] and asked == ["", "p"]
    core.login("fake", "секрет")
    assert core.home_saved("fake") == "null"                  # вошли — прежняя главная забыта
    assert json.loads(core.home("fake"))["personal"]
    core.logout("fake")
    assert core.home_saved("fake") == "null"


def test_spotify_failure_is_not_repeated_at_every_start(core, monkeypatch):
    core._sources["spotify"] = src = Spotify()
    core.login("spotify", "token")
    tries = []

    def fail():
        tries.append(1)
        raise RuntimeError("Spotify не ответил")
    src.get_account_playlists = fail
    for _ in range(3):
        core.sync_all(1800)
    assert len(tries) == 1
    core.sync_all(0)                       # кнопкой — всегда
    assert len(tries) == 2
    later = core.time.time() + 4000
    monkeypatch.setattr(core.time, "time", lambda: later)
    core.sync_all(1800)
    assert len(tries) == 3


def test_delete_download_when_memory_is_full(core, tmp_path, monkeypatch):
    import sqlite3
    core.download(json.dumps(core._track_dict(SONG)))
    path = core._db(lambda: core._library.download_path(SONG))
    real = core._library.forget_download

    def forget(track):
        if path.exists():
            raise sqlite3.OperationalError("database or disk is full")
        return real(track)
    monkeypatch.setattr(core._library, "forget_download", forget)
    core.delete_download(json.dumps(core._track_dict(SONG)))
    assert not path.exists() and json.loads(core.downloaded_keys()) == []
