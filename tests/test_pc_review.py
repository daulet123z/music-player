"""Находки большой проверки ПК-версии: чтобы не вернулись."""
import os
import shutil
import sqlite3
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from player.library import Library
from player.queue import PlayQueue, Repeat
from player.sources import RemotePlaylist, Source, Stream, Track
from player.ui import downloads as dl
from player.ui import main_window as mw
from player.ui.downloads import DownloadManager
from player.ui.track_list import MARK_ROLE, TrackList


def t(i):
    return Track("fake", str(i), f"Песня {i}", "Кто-то")


def wait(done, seconds=5.0):
    app, end = QApplication.instance(), time.time() + seconds
    while time.time() < end and not done():
        app.processEvents()
        time.sleep(0.005)
    return done()


@pytest.fixture
def app():
    QStandardPaths.setTestModeEnabled(True)
    return QApplication.instance() or QApplication([])


class Net(Source):
    name, title = "fake", "Площадка"

    def __init__(self):
        self.files, self.asked, self.fail, self.slow = {}, [], set(), 0.0

    def resolve(self, track, video=False):
        self.asked.append(track.id)
        time.sleep(self.slow)
        if track.id in self.fail:
            raise RuntimeError("Video unavailable")
        return Stream("нет-такого-файла")

    def can_download(self, track):
        return True

    def download(self, track, folder, progress):
        if track.id in self.fail:
            raise RuntimeError("не вышло")
        folder.mkdir(parents=True, exist_ok=True)
        for step in range(20):
            progress(step / 20)
            time.sleep(self.slow / 20)
        path = folder / f"{track.id}.m4a"
        path.write_bytes(b"1")
        return path


# --- Очередь ---------------------------------------------------------------------

def test_removing_the_song_before_the_gap():
    q = PlayQueue()
    q.replace([t(i) for i in "ABCD"], 2)
    q.remove(2)                       # играет C — убрали её
    q.remove(1)                       # и ту, что перед ней
    assert q.next(auto=True) == t("D")


# --- База ------------------------------------------------------------------------

def test_own_songs_in_a_linked_playlist_survive_sync():
    lib = Library(":memory:")
    pid = lib.create_playlist("Мой", ("fake", "PL"))
    lib.replace_playlist_tracks(pid, [t(1), t(2), t(9)])
    lib.sync_playlists("fake", [RemotePlaylist("fake", "PL", "Мой", [t(1), t(2)], editable=True)])
    assert [x.id for x in lib.playlist_tracks(pid)] == ["1", "2", "9"] and not lib.playlist_synced(pid)
    lib.replace_playlist_tracks(pid, [t(1)])          # своих больше нет — его ведёт площадка
    lib.sync_playlists("fake", [RemotePlaylist("fake", "PL", "Мой", [t(1), t(2)], editable=True)])
    assert [x.id for x in lib.playlist_tracks(pid)] == ["1", "2"] and lib.playlist_synced(pid)


def test_many_at_once(tmp_path):
    lib = Library(":memory:")
    lib.set_liked_many([t(i) for i in range(5)], True)
    lib.set_liked_many([t(0), t(1)], False)
    assert {x.id for x in lib.liked_tracks()} == {"2", "3", "4"}
    for i in range(3):
        lib.save_download(t(i), tmp_path / f"{i}", 1)
    assert lib.forget_downloads([t(0), t(2), t(7)]) == [tmp_path / "0", tmp_path / "2"]
    assert lib.downloaded_keys() == {("fake", "1")}


# --- Скачивание --------------------------------------------------------------------

@pytest.fixture
def manager(app, tmp_path, monkeypatch):
    monkeypatch.setattr(dl, "online", lambda: True)
    source, library = Net(), Library(tmp_path / "l.db")
    return DownloadManager({"fake": source}, library, tmp_path / "offline"), source, library


def test_queue_survives_restart(manager, tmp_path):
    m, source, library = manager
    source.slow = 0.3
    m.enqueue([t(i) for i in range(3)])
    m.close()                                        # вышли, пока качалась первая
    wait(lambda: False, 0.5)
    again = DownloadManager({"fake": source}, library, tmp_path / "offline")
    source.slow = 0
    again.resume()
    assert wait(lambda: not again.busy) and len(library.downloaded_keys()) == 3
    assert library.get_setting(dl.QUEUE) == []


def test_offline_keeps_the_song(manager, monkeypatch):
    m, source, library = manager
    up = [False]
    monkeypatch.setattr(dl, "online", lambda: up[0])
    monkeypatch.setattr(dl, "OFFLINE_POLL_MS", 20)
    said = []
    m.status.connect(said.append)
    source.fail = {"0"}
    m.enqueue([t(0), t(1)])
    assert wait(lambda: any("Нет интернета" in s for s in said))
    wait(lambda: False, 0.2)
    assert m.is_pending(t(0)) and m.is_pending(t(1)) and not m._failed
    source.fail, up[0] = set(), True
    assert wait(lambda: not m.busy) and len(library.downloaded_keys()) == 2


def test_cancel_stops_the_current_one(manager):
    m, source, library = manager
    source.slow = 1.0
    m.enqueue([t(i) for i in range(4)])
    wait(lambda: False, 0.2)
    assert m.cancel_all() == 4 and not m.busy
    source.slow = 0
    m.enqueue([t(9)])                                # новое — после того, как прежняя остановится
    assert wait(lambda: not m.busy)
    assert library.downloaded_keys() == {("fake", "9")} and not m.last_errors


def test_cancel_removes_leftovers(manager):
    m, source, library = manager
    m.folder.joinpath("fake", "0").mkdir(parents=True)
    part = m.folder / "fake" / "0" / "recording.webm.part"   # у Spotify файл зовётся не по id песни
    part.write_bytes(b"1")
    source.slow = 0.3
    m.enqueue([t(0)])
    m.cancel_all()
    assert wait(lambda: m._current is None) and not part.exists()


def test_full_disk(manager, monkeypatch):
    m, source, library = manager
    said = []
    m.status.connect(said.append)
    monkeypatch.setattr(dl.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(100, 90, 10))
    m.enqueue([t(1), t(2)])
    assert any("мало места" in s for s in said) and not m.busy and not library.downloaded_keys()
    monkeypatch.undo()
    monkeypatch.setattr(dl, "online", lambda: True)
    monkeypatch.setattr(library, "save_download", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    m.enqueue([t(3)])
    assert wait(lambda: not m.busy) and not (m.folder / "3.m4a").exists() and m.last_errors


# --- Список ------------------------------------------------------------------------

def test_list_keeps_selection(app):
    from player.ui.images import ImageLoader
    box = TrackList(ImageLoader())
    songs = [t(i) for i in range(5)]
    assert box.set_tracks(songs, 0) is True
    box.item(3).setSelected(True)
    first = box.item(1)
    assert box.set_tracks(list(songs), 1) is False   # заиграла следующая
    assert box.item(1) is first and first.data(MARK_ROLE) and not box.item(0).data(MARK_ROLE)
    assert [i.row() for i in box.selectedIndexes()] == [3]
    box.set_tracks([t(9)] + songs, None, keep_selection=True)   # сверху появилась ещё одна
    assert [i.row() for i in box.selectedIndexes()] == [4]


def test_image_memory_is_limited(app, monkeypatch):
    from player.ui import images
    monkeypatch.setattr(images, "MEMORY_LIMIT", 3 * 10 * 10 * 4)
    loader = images.ImageLoader()

    class Reply:
        def error(self):
            return images.QNetworkReply.NetworkError.NoError

        def readAll(self):
            return b""

        def deleteLater(self):
            pass
    monkeypatch.setattr(images.QPixmap, "loadFromData", lambda self, data: True)
    monkeypatch.setattr(images, "square", lambda p: QPixmap(10, 10))
    for i in range(4):
        loader._on_finished(str(i), Reply())
        loader.cached("0")                           # её показывают постоянно
    assert set(loader._memory) == {"0", "2", "3"}


# --- Окно ----------------------------------------------------------------------------

@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from player.engine import Engine
    from player.sources.local import LocalFileSource
    source = Net()
    monkeypatch.setattr(mw, "online", lambda: True)
    library = Library(tmp_path / "l.db")
    library.set_setting("autoplay", False)
    w = mw.MainWindow(Engine(), {"local": LocalFileSource(), "fake": source}, library)
    w.source = source
    yield w
    w._quitting = True
    monkeypatch.setattr(app, "quit", lambda: None, raising=False)
    w.close()


def test_pause_while_loading(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window.engine, "play", lambda stream, start=None: calls.append(("play", window.engine.paused)))
    window.source.slow = 0.2
    window.play_list([t(1), t(2)], 0)
    window.toggle_pause()                            # ещё грузится
    assert wait(lambda: calls) and window.engine.paused
    window.source.slow = 0
    window.play_list([t(3)], 0)                      # выбрал другую — играет сразу
    assert wait(lambda: len(calls) == 2)
    wait(lambda: False, 0.05)
    assert not window.engine.paused


def test_failed_song_does_not_start_the_next_one_when_paused(window):
    window.source.fail, window.source.slow = {"1"}, 0.1
    window.play_list([t(1), t(2)], 0)
    window.toggle_pause()
    assert wait(lambda: "не открылась" in window.statusBar().currentMessage())
    wait(lambda: False, 0.3)
    assert window.track == t(1) and not window._loading   # саму «2» могли подготовить заранее, но не включить


def test_stale_song_is_not_even_asked(window, monkeypatch):
    jobs = []
    monkeypatch.setattr(mw, "run_in_background", lambda fn, done, failed: jobs.append(fn))
    window.play_track(t(1))
    first = list(jobs)
    window.play_track(t(2))
    for job in first:
        job()
    assert "1" not in window.source.asked


def test_endings(window, monkeypatch):
    went = []
    monkeypatch.setattr(window, "_advance", went.append)
    window.track, window._loading = t(1), False
    window.queue.replace([t(1), t(2)], 0)
    window._song_length, window._last_position = 200.0, 60.0
    window._on_track_ended("audio")                  # наушники сели — остаёмся на песне
    assert not went and window._resume_position == 60.0
    assert "Нет устройства" in window.statusBar().currentMessage()
    window._resume_position = None
    window._retried_request = window._play_request
    window._on_track_ended("eof")                    # «кончилась» на середине — это обрыв
    assert wait(lambda: went) and went == ["error"]
    window._last_position = 198.0
    window._on_track_ended("eof")
    assert went == ["error", "eof"]


def test_repeat_one_does_not_repeat_a_broken_song(window, monkeypatch):
    played = []
    monkeypatch.setattr(window, "play_track", lambda track, **kw: played.append(track))
    window.queue.replace([t(1), t(2)], 0)
    window.queue.repeat = Repeat.ONE
    window.track = t(1)
    window._advance("error")
    window._advance("eof")
    assert played == [t(2), t(2)]


def test_late_position_of_the_previous_song(window):
    window._loading, window.track, window._engine_serial = False, t(1), 5
    window._on_position(100.0, 4)
    assert window._last_position != 100.0
    window._on_position(3.0, 5)
    assert window._last_position == 3.0


def test_artist_from_the_song_screen_returns_there(window):
    window.track = t(1)
    window.pages.setCurrentIndex(mw.PAGE_LIBRARY)
    window.toggle_now_page()
    window._begin_browse()
    assert window._browse_origin == mw.PAGE_LIBRARY


def test_narrow_window_hides_the_panel(window):
    window.show()
    window.resize(1300, 700)
    wait(lambda: False, 0.05)
    assert not window.queue_panel.isHidden()
    window.resize(1000, 700)
    wait(lambda: False, 0.05)
    assert window.queue_panel.isHidden() and window.volume_slider.isHidden()
    window.resize(1300, 700)
    wait(lambda: False, 0.05)
    assert not window.queue_panel.isHidden() and not window.volume_slider.isHidden()


def test_refresh_asks_about_own_songs(window, monkeypatch):
    lib = window.library
    window._store_remote_playlist(RemotePlaylist("fake", "PL", "Мой", [t(1), t(2)], editable=False))
    pid = lib.playlists()[0][0]
    lib.add_to_playlist(pid, [t(9)])
    for answer, ids in ((mw.QMessageBox.StandardButton.Yes, ["1", "3", "2", "9"]), (mw.QMessageBox.StandardButton.No, ["1", "3"])):
        monkeypatch.setattr(mw.QMessageBox, "question", lambda *a, **k: answer)
        window._store_remote_playlist(RemotePlaylist("fake", "PL", "Мой", [t(1), t(3)], editable=False))
        assert sorted(x.id for x in lib.playlist_tracks(pid)) == sorted(ids)


# --- Второй запуск ---------------------------------------------------------------------

@pytest.mark.skipif(os.name != "nt", reason="флажок есть только в Windows")
def test_foreign_flag_is_not_held(monkeypatch):
    import ctypes
    from player.ui import single_instance as si
    monkeypatch.setattr(si, "NAME", f"MusicPlayer-test-{os.getpid()}")
    kernel = ctypes.WinDLL("kernel32")
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    other = kernel.CreateMutexW(None, False, "Local\\" + si.NAME)   # прежний плеер ещё закрывается
    assert not si.is_first_instance() and not si.is_first_instance()
    kernel.CloseHandle(other)
    assert si.is_first_instance()
    kernel.CloseHandle(si._mutex)
    si._mutex = None


# --- Spotify: запись удалили -----------------------------------------------------------

def test_deleted_recording_is_replaced_once():
    from player.sources.spotify import NotFound, SpotifySource, _gone
    song = Track("spotify", "s", "Song", "Artist", duration=200.0)
    old, new = (Track("ytmusic", i, "Song", "Artist", duration=200.0) for i in ("old", "new"))

    class Sound(Net):
        name, found = "ytmusic", [old, new]

        def find(self, query, kind):
            return list(self.found)

    sound, saved = Sound(), {}
    sound.fail = {"old"}
    source = SpotifySource.__new__(SpotifySource)
    import threading
    source._lock, source._matches, source._sound, source._spare = threading.Lock(), {}, sound, None
    source._players, source._save = {"ytmusic": sound}, saved.__setitem__
    source._remember(song, old, by_hand=False)
    assert source.resolve(song).uri and source.known_match(song).id == "new" and saved["matches"]["s"]["id"] == "new"
    source._remember(song, old, by_hand=True)        # выбрал сам — не меняем
    with pytest.raises(NotFound):
        source.resolve(song)
    assert source.known_match(song).id == "old"
    assert _gone(RuntimeError("Private video. Sign in if you've been granted access to this video"))
    assert not _gone(RuntimeError("Video unavailable. This content isn't available, try again later."))


# --- Второй круг: что нашли в самих исправлениях ------------------------------------------

def test_icon_and_play_while_loading(window):
    window.source.slow = 0.3
    window.play_list([t(1), t(2)], 0)
    assert window.play_btn.icon().cacheKey() == window._icon_pause.cacheKey()   # грузится — значит, заиграет
    window.toggle_pause()
    assert window._pause_wanted and window.play_btn.icon().cacheKey() == window._icon_play.cacheKey()
    window.system_media._actions["play"]() if hasattr(window.system_media, "_actions") else window._pause_loading(False)
    assert not window._pause_wanted


def test_engine_knows_about_pause(window, monkeypatch):
    seen = []
    monkeypatch.setattr(window, "_retry_current", lambda: seen.append(window._pause_wanted))
    window.track, window._loading, window._pause_wanted = t(1), False, True   # паузу сняли уже после загрузки
    window.engine.set_paused(False)
    window._on_engine_ended("error")
    window.engine.set_paused(True)                   # стояла на паузе, и ссылка умерла
    window._on_engine_ended("error")
    assert seen == [False, True]


def test_wrong_length_is_not_a_failure(window, monkeypatch):
    went = []
    monkeypatch.setattr(window, "_advance", went.append)
    window.track, window._loading = t(1), False
    window._song_length = window._last_position = 100.0
    window._last_position = 12.0
    window._retried_request, window._retried_at = window._play_request, 12.0
    window._on_track_ended("eof")
    assert went == ["eof"]
    window._retried_request, window._seek_target = -1, 99.0   # перемотали в конец, а место ещё прежнее
    window._on_track_ended("eof")
    assert went == ["eof", "eof"]


def test_slider_without_sound_moves_the_start(window):
    window.track, window._loading, window._resume_position = t(1), False, 21.0
    window.position_slider.setRange(0, 200_000)
    window.position_slider.setValue(45_000)
    window._on_position_released()
    assert window._resume_position == 45.0


def test_continued_song_is_one_play(window, monkeypatch):
    monkeypatch.setattr(mw, "run_in_background", lambda *a: None)
    window.play_track(t(1))
    window._loading = False
    window._on_position(60.0)
    window._resume_position = 60.0                   # пропал звук, нажали Play
    window.play_track(t(1), start=60.0)
    window._loading = False
    window._on_position(61.0)
    assert [n for _, _, n in window.library.last_plays("fake")] == [1]
    window.play_track(t(1))                          # а это — ещё раз
    window._loading = False
    window._on_position(60.0)
    assert [n for _, _, n in window.library.last_plays("fake")] == [2]


def test_selection_does_not_follow_to_another_playlist(window):
    lib = window.library
    a, b = lib.create_playlist("A"), lib.create_playlist("B")
    lib.add_to_playlist(a, [t(1), t(2)])
    lib.add_to_playlist(b, [t(3), t(4), t(1), t(5), t(1)])
    window._playlist_id = a
    window._refresh_playlists()
    window.playlist_tracks.item(0).setSelected(True)
    window._playlist_id = b
    window._refresh_playlists()
    assert window.playlist_tracks.selected_rows() == []
    window.playlist_tracks.item(4).setSelected(True)
    window.remove_from_playlist()
    assert [x.id for x in lib.playlist_tracks(b)] == ["3", "4", "1", "5"] and window.playlist_tracks.selected_rows() == []


def test_failed_covers_are_asked_again(app):
    from player.ui.images import ImageLoader
    box = TrackList(ImageLoader())
    songs = [t(1)]
    box.set_tracks(songs)
    box._asked = {"u"}
    box.set_tracks(songs, 0)
    assert not box._asked


def test_panel_in_narrow_window_is_temporary(window, monkeypatch):
    asked = []
    monkeypatch.setattr(window, "_ensure_lyrics", lambda: asked.append(window.queue_panel.isHidden()))
    window.show()
    for width in (1300, 1000):
        window.resize(width, 700)
        wait(lambda: False, 0.05)
    window.toggle_queue_panel()
    window.toggle_queue_panel()
    assert window._panel_visible["other"]
    asked.clear()
    window.resize(1300, 700)
    wait(lambda: False, 0.05)
    assert asked and not window.queue_panel.isHidden()


def test_rows_follow_the_width(app):
    from player.ui.images import ImageLoader
    box = TrackList(ImageLoader())
    box.set_tracks([t(i) for i in range(100)])
    box.resize(900, 400)
    box.show()
    wait(lambda: False, 0.05)
    box.resize(500, 400)
    wait(lambda: False, 0.05)
    assert box.visualItemRect(box.item(0)).width() <= box.viewport().width()


def test_play_command_does_not_wake_the_previous_song(window, monkeypatch):
    calls = []
    window.engine.set_paused(True)
    monkeypatch.setattr(type(window.engine), "finished", property(lambda self: False))
    monkeypatch.setattr(window.engine, "set_paused", calls.append)
    window.source.slow = 0.3
    window.play_track(t(2))
    window._pause_loading(True)
    window._pause_loading(False)
    assert calls == [True]


def test_break_after_seeking_back_is_still_a_break(window, monkeypatch):
    went = []
    monkeypatch.setattr(window, "_advance", went.append)
    monkeypatch.setattr(mw, "online", lambda: False)
    window.track, window._loading, window._song_length = t(1), False, 120.0
    window._retried_request, window._retried_at, window._last_position = window._play_request, 80.0, 20.0
    window._on_track_ended("eof")
    assert wait(lambda: "Нет интернета" in window.statusBar().currentMessage()) and not went
