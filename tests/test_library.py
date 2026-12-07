"""Тесты библиотеки. База в памяти (":memory:") — каждый тест с чистого листа."""
import time

import pytest

from player.library import Library
from player.sources import Track


def t(name: str, **kw) -> Track:
    return Track(source="ytmusic", id=name, title=name.upper(), **kw)


@pytest.fixture
def lib():
    library = Library(":memory:")
    yield library
    library.close()


def test_likes_newest_first(lib):
    lib.set_liked(t("a"), True)
    time.sleep(0.01)
    lib.set_liked(t("b"), True)
    assert [x.id for x in lib.liked_tracks()] == ["b", "a"]
    assert lib.is_liked(t("a")) and not lib.is_liked(t("c"))


def test_unlike_and_double_like(lib):
    lib.set_liked(t("a"), True)
    lib.set_liked(t("a"), True)           # повторный лайк не дублирует
    assert len(lib.liked_tracks()) == 1
    lib.set_liked(t("a"), False)
    assert lib.liked_tracks() == []


def test_track_metadata_roundtrip(lib):
    track = t("a", artist="X", album="Y", duration=123.0, kind="video", thumbnail="http://img")
    lib.set_liked(track, True)
    assert lib.liked_tracks() == [track]  # Track — dataclass, сравнение по полям


def test_metadata_update_keeps_known_duration(lib):
    lib.set_liked(t("a", duration=100.0), True)
    lib.set_liked(Track("ytmusic", "a", "NEW TITLE"), True)  # без длительности
    got = lib.liked_tracks()[0]
    assert got.title == "NEW TITLE" and got.duration == 100.0


def test_playlists(lib):
    p1 = lib.create_playlist("Дорога")
    p2 = lib.create_playlist("Спорт")
    lib.add_to_playlist(p1, [t("a"), t("b")])
    lib.add_to_playlist(p1, [t("c"), t("a")])  # дубль в плейлисте разрешён
    assert [x.id for x in lib.playlist_tracks(p1)] == ["a", "b", "c", "a"]
    assert lib.playlists() == [(p1, "Дорога", 4), (p2, "Спорт", 0)]

    lib.remove_from_playlist(p1, [0, 2])
    assert [x.id for x in lib.playlist_tracks(p1)] == ["b", "a"]
    lib.add_to_playlist(p1, [t("d")])          # позиции после удаления не конфликтуют
    assert [x.id for x in lib.playlist_tracks(p1)] == ["b", "a", "d"]

    lib.rename_playlist(p2, "Зал")
    lib.delete_playlist(p1)
    assert lib.playlists() == [(p2, "Зал", 0)]


def test_queue_and_settings(lib):
    lib.save_queue([t("a"), t("b"), t("a")])
    assert [x.id for x in lib.load_queue()] == ["a", "b", "a"]
    lib.save_queue([t("c")])
    assert [x.id for x in lib.load_queue()] == ["c"]

    assert lib.get_setting("volume", 70) == 70
    lib.set_setting("volume", 35)
    lib.set_setting("volume", 40)
    assert lib.get_setting("volume") == 40
    lib.set_setting("state", {"row": 2, "position": 81.5})
    assert lib.get_setting("state") == {"row": 2, "position": 81.5}


def test_remote_playlists(lib):
    pid = lib.create_playlist("Любимые песни", remote=("ytmusic", "PLabc"))
    own = lib.create_playlist("Своё")
    assert lib.playlist_remote(pid) == ("ytmusic", "PLabc")
    assert lib.playlist_remote(own) is None
    assert lib.find_remote_playlist("ytmusic", "PLabc") == pid
    assert lib.find_remote_playlist("ytmusic", "other") is None

    lib.add_to_playlist(pid, [t("a"), t("b")])
    lib.replace_playlist_tracks(pid, [t("c"), t("a")])   # «Обновить» из YouTube
    assert [x.id for x in lib.playlist_tracks(pid)] == ["c", "a"]


def test_migration_from_v1_keeps_data(tmp_path):
    """База от прошлой версии плеера (схема 1) обновляется и ничего не теряет."""
    import sqlite3
    from player.library import SCHEMA_V1, SCHEMA_VERSION

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA_V1)
    db.execute("PRAGMA user_version = 1")
    db.execute("INSERT INTO tracks (source, id, title) VALUES ('ytmusic', 'a', 'A')")
    db.execute("INSERT INTO likes VALUES ('ytmusic', 'a', 1.0)")
    db.execute("INSERT INTO playlists (name, created_at) VALUES ('Старый', 1.0)")
    db.commit()
    db.close()

    lib = Library(path)
    assert lib.schema_version == SCHEMA_VERSION
    assert [x.id for x in lib.liked_tracks()] == ["a"]
    [(pid, name, count)] = lib.playlists()
    assert name == "Старый" and lib.playlist_remote(pid) is None
    lib.close()


def test_newer_database_is_refused(tmp_path):
    import sqlite3
    path = tmp_path / "future.db"
    db = sqlite3.connect(path)
    db.execute("PRAGMA user_version = 999")
    db.close()
    with pytest.raises(RuntimeError):
        Library(path)


def test_persists_on_disk(tmp_path):
    path = tmp_path / "sub" / "library.db"   # папки ещё нет — создастся сама
    lib = Library(path)
    lib.set_liked(t("a"), True)
    lib.close()
    lib = Library(path)                       # «перезапуск плеера»
    assert [x.id for x in lib.liked_tracks()] == ["a"]
    lib.close()


# --- Скачанное для офлайна ----------------------------------------------------

def test_downloads_remember_and_forget(tmp_path):
    lib = Library(":memory:")
    song = Track("ytmusic", "abc", "Май", "MACAN", duration=157)
    other = Track("ytmusic", "xyz", "Кино", "MACAN")
    assert lib.download_path(song) is None
    f = tmp_path / "abc.webm"
    f.write_bytes(b"x" * 1000)
    lib.save_download(song, f, 1000)
    assert lib.download_path(song) == f
    assert lib.downloaded_keys() == {("ytmusic", "abc")}
    assert lib.downloaded_tracks() == [song]       # метаданные сохранены — список есть и без сети
    assert lib.downloads_size() == 1000
    assert lib.download_path(other) is None
    assert lib.forget_download(song) == f           # путь отдаём — файл удаляет вызывающий
    assert lib.download_path(song) is None and f.exists()


def test_download_file_deleted_by_hand(tmp_path):
    lib = Library(":memory:")
    song = Track("ytmusic", "abc", "Май")
    f = tmp_path / "abc.webm"
    f.write_bytes(b"x")
    lib.save_download(song, f, 1)
    f.unlink()                                      # файл стёрли руками
    assert lib.download_path(song) is None          # трек сыграет из сети
    assert lib.downloaded_keys() == set()           # и запись забыта
