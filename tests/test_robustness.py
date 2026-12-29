"""Сбои сети, отказы YouTube и изменения плейлистов во время синхронизации."""
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import yt_dlp

from player.library import Library
from player.queue import PlayQueue
from player.sources import RemotePlaylist, Source, Stream, Track
from player.sources import ytmusic


def t(i):
    return Track("fake", str(i), f"Песня {i}", "Кто-то")


def remote(*ids):
    return RemotePlaylist("fake", "PL", "Мой", [t(i) for i in ids], editable=True)


@pytest.fixture
def lib():
    library = Library(":memory:")
    library.sync_playlists("fake", [remote(1, 2, 3)])
    yield library
    library.close()


def ids(lib):
    return [x.id for x in lib.playlist_tracks(lib.playlists()[0][0])]


# --- Синхронизация и изменения одновременно ---------------------------------

def test_sync_keeps_playlist_edited_meanwhile(lib):
    pid = lib.playlists()[0][0]
    mark = lib.sync_mark()                       # площадка отдала старый список…
    lib.add_to_playlist(pid, [t(4)])             # …а песню добавили, пока он грузился
    lib.sync_playlists("fake", [remote(1, 2, 3)], since=mark)
    assert ids(lib) == ["1", "2", "3", "4"]
    lib.sync_playlists("fake", [remote(1, 2)], since=lib.sync_mark())  # следующая — как обычно
    assert ids(lib) == ["1", "2"]


def test_account_add_is_not_doubled_by_sync(lib):
    pid = lib.playlists()[0][0]
    before = lib.playlist_tracks(pid)
    lib.sync_playlists("fake", [remote(1, 2, 3, 4)])  # синхронизация принесла песню раньше
    lib.finish_account_add(pid, before, [t(4)])
    assert ids(lib) == ["1", "2", "3", "4"]
    lib.finish_account_add(pid, lib.playlist_tracks(pid), [t(4)])  # осознанно второй раз
    assert ids(lib) == ["1", "2", "3", "4", "4"]


def test_account_remove_finds_the_song_again(lib):
    pid = lib.playlists()[0][0]
    before = lib.playlist_tracks(pid)
    lib.sync_playlists("fake", [remote(9, 1, 2, 3)])  # строки сдвинулись
    lib.finish_account_remove(pid, before, [(t(1), 0)])
    assert ids(lib) == ["9", "2", "3"]
    before = lib.playlist_tracks(pid)
    lib.sync_playlists("fake", [remote(9, 3)])        # уже убрана синхронизацией
    lib.finish_account_remove(pid, before, [(t(2), 0)])
    assert ids(lib) == ["9", "3"]


# --- Очередь ----------------------------------------------------------------

def test_insert_next_after_removing_current():
    q = PlayQueue()
    q.replace([t(i) for i in "ABCD"], 1)
    q.remove(1)
    q.insert_next([t("N")])
    assert [e.track.id for e in q.entries] == ["A", "N", "C", "D"]
    assert q.next().id == "N" and q.next().id == "C"


# --- YouTube отказывает целому сеансу ---------------------------------------

class _Response:
    def __init__(self, code):
        self.status_code = code

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


class Session:
    """Вместо YoutubeDL."""
    def __init__(self, *_):
        pass


def _source(monkeypatch, codes):
    src = object.__new__(ytmusic.YouTubeMusicSource)
    src._lock, src._cache, src._sessions = threading.Lock(), {}, {False: [], True: []}
    sessions = []   # какими сеансами ходили за ссылкой
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Session)
    monkeypatch.setattr(src, "_extract", lambda session, vid, video: (sessions.append(session), (Stream(f"https://x/{len(sessions)}"), 0))[1])
    monkeypatch.setattr(ytmusic.requests, "get", lambda url, **_: _Response(codes[int(url[-1]) - 1]))
    return src, sessions


def test_refused_link_is_replaced(monkeypatch):
    src, sessions = _source(monkeypatch, [403, 403, 200])
    src._sessions[False] = [used := Session()]
    assert src._fetch("v", False)[0].uri == "https://x/3"
    assert sessions[0] is used and len(set(sessions)) == 3   # после отказа — каждый раз новый
    assert src._sessions == {False: [sessions[2]], True: []}   # удачный остался для следующей песни
    monkeypatch.setattr(ytmusic.requests, "get", lambda url, **_: _Response(200))
    src._fetch("w", False)
    assert sessions[3] is sessions[2] and src._sessions[False] == [sessions[2]]


def test_broken_session_is_not_reused(monkeypatch):
    src, _ = _source(monkeypatch, [])

    def fail(*_):
        raise RuntimeError("обрыв")
    monkeypatch.setattr(src, "_extract", fail)
    src._sessions[False] = [Session()]
    with pytest.raises(RuntimeError):
        src._fetch("v", False)
    assert src._sessions[False] == []


def test_sessions_of_the_old_engine_are_dropped(monkeypatch):
    """«Обновить движок» подменяет yt-dlp на ходу: сеансы прежнего не должны доставать песни дальше."""
    src, sessions = _source(monkeypatch, [200])
    src._sessions[False] = ["от прежнего движка"]
    src._fetch("v", False)
    assert type(sessions[0]) is Session and src._sessions[False] == sessions


def test_refused_links_do_not_loop_forever(monkeypatch):
    src, sessions = _source(monkeypatch, [403] * 9)
    src._fetch("v", False)
    assert len(sessions) == ytmusic.LINK_ATTEMPTS


# --- Нет интернета (ПК) -----------------------------------------------------

class Offline(Source):
    name = "fake"
    title = "Fake"
    up = False

    def search(self, query, limit=20):
        return []

    def resolve(self, track, video=False):
        if not self.up:
            raise ConnectionError("нет сети")
        return Stream("нет-такого-файла")


def test_offline_keeps_place_in_queue(monkeypatch, tmp_path):
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication
    from player.engine import Engine
    from player.sources.local import LocalFileSource
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    source = Offline()
    monkeypatch.setattr(mw, "online", lambda: source.up)
    monkeypatch.setattr(mw, "NETWORK_POLL_MS", 50)
    library = Library(tmp_path / "l.db")
    library.set_setting("autoplay", False)
    w = mw.MainWindow(Engine(), {"local": LocalFileSource(), "fake": source}, library)

    def wait(done, seconds=5):
        end = time.time() + seconds
        while time.time() < end and not done():
            app.processEvents()
            time.sleep(0.005)
        return done()
    try:
        w.play_list([t(i) for i in range(50)], 7)
        assert wait(lambda: "Нет интернета" in w.statusBar().currentMessage())
        wait(lambda: False, 0.6)
        assert w.queue.current_row == 7 and w.track == t(7)
        started = []
        monkeypatch.setattr(w, "play_track", lambda track, start=None, again=False: started.append((track, start)))
        w._last_position = w._resume_position = 42.0
        source.up = True
        assert wait(lambda: started) and started[0] == (t(7), 42.0)
    finally:
        w._quitting = True
        monkeypatch.setattr(app, "quit", lambda: None, raising=False)
        w.close()
