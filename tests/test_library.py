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


# --- Синхронизация плейлистов аккаунта ------------------------------------------

def _remote(pid, title, ids):
    from player.sources import RemotePlaylist
    return RemotePlaylist("ytmusic", pid, title, [Track("ytmusic", i, f"Песня {i}") for i in ids])


def test_sync_creates_updates_and_deletes():
    lib = Library(":memory:")
    mine = lib.create_playlist("Мой")                                   # свой — не трогаем
    imported = lib.create_playlist("Старый импорт", remote=("ytmusic", "PL1"))
    other = lib.create_playlist("Импорт не из аккаунта", remote=("ytmusic", "PLX"))

    assert lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a", "b"]),
                                          _remote("PL1", "Новое имя", ["c"])])[:3] == (1, 1, 0)
    names = [n for _, n, _ in lib.playlists()]
    assert names == ["Мой", "Новое имя", "Импорт не из аккаунта", "Лайки"]
    liked = lib.find_remote_playlist("ytmusic", "LM")
    assert [t.id for t in lib.playlist_tracks(liked)] == ["a", "b"]
    assert lib.playlist_synced(imported) == "ytmusic"   # импорт по ссылке стал синхронизированным
    assert lib.playlist_synced(mine) is None and lib.playlist_synced(other) is None

    # На площадке PL1 удалили, в лайках поменялся состав.
    result = lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["b", "d"])])
    assert result[:3] == (0, 1, 1) and result.changed == {liked}
    assert lib.find_remote_playlist("ytmusic", "PL1") is None
    assert lib.find_remote_playlist("ytmusic", "PLX") == other          # обычный импорт остался
    assert [t.id for t in lib.playlist_tracks(liked)] == ["b", "d"]


def test_sync_incomplete_does_not_delete():
    lib = Library(":memory:")
    lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a"]), _remote("PL1", "П", ["b"])])
    assert lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a"])], complete=False)[:3] == (0, 0, 0)
    assert lib.find_remote_playlist("ytmusic", "PL1") is not None


def test_remove_synced_keeps_tracks_elsewhere():
    lib = Library(":memory:")
    lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a"])])
    mine = lib.create_playlist("Мой")
    lib.add_to_playlist(mine, [Track("ytmusic", "a", "Песня a")])
    assert lib.remove_synced_playlists("ytmusic") == 1
    assert [n for _, n, _ in lib.playlists()] == ["Мой"]
    assert [t.id for t in lib.playlist_tracks(mine)] == ["a"]


def test_artist_links_survive_and_are_not_erased(lib):
    track = t("a", artist="YASMI, MACAN", artists=(("YASMI", "1"), ("MACAN", "2")))
    lib.set_liked(track, True)
    assert lib.liked_tracks()[0].artists == (("YASMI", "1"), ("MACAN", "2"))
    # Тот же трек без ссылок (старая очередь) — известные ссылки не стираются.
    lib.save_queue([t("a", artist="YASMI, MACAN")])
    assert lib.load_queue()[0].artists == (("YASMI", "1"), ("MACAN", "2"))
    assert track == t("a", artist="YASMI, MACAN")  # ссылки не влияют на «тот же трек»


def test_sync_skips_unchanged_playlists():
    lib = Library(":memory:")
    first = lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a", "b"]), _remote("PL1", "П", ["c"])])
    assert first.created == 2 and len(first.changed) == 2
    again = lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a", "b"]), _remote("PL1", "П", ["c"])])
    assert again[:3] == (0, 0, 0) and not again.changed          # ничего не поменялось — ничего не трогаем
    # Поменялись только данные трека (например, пришли ссылки на исполнителя) — это изменение.
    linked = _remote("PL1", "П", ["c"])
    linked = linked.__class__(linked.source, linked.id, linked.title,
                              [Track("ytmusic", "c", "Песня c", artists=(("X", "UC1"),))])
    assert lib.sync_playlists("ytmusic", [_remote("LM", "Лайки", ["a", "b"]), linked]).updated == 1
    pl1 = lib.find_remote_playlist("ytmusic", "PL1")
    assert lib.playlist_tracks(pl1)[0].artists == (("X", "UC1"),)
    renamed = lib.sync_playlists("ytmusic", [_remote("LM", "Любимое", ["a", "b"]), linked])
    assert renamed.updated == 1 and lib.find_remote_playlist("ytmusic", "LM") in renamed.changed


def test_sync_remembers_editable():
    from dataclasses import replace
    lib = Library(":memory:")
    own = lib.create_playlist("Свой")
    foreign = replace(_remote("X", "Чужой", ["a"]), editable=False)
    lib.sync_playlists("ytmusic", [foreign])
    pid = lib.find_remote_playlist("ytmusic", "X")
    assert lib.playlist_editable(own) and not lib.playlist_editable(pid)
    # Поменялось только право менять — это тоже изменение.
    assert lib.sync_playlists("ytmusic", [replace(foreign, editable=True)]).updated == 1
    assert lib.playlist_editable(pid)


def test_pinned_playlists_go_first(lib):
    a, b, c = (lib.create_playlist(n) for n in "abc")
    lib.set_playlist_pinned(b, True)
    lib.set_playlist_pinned(c, True)
    assert [p[0] for p in lib.playlists()] == [c, b, a]  # последний закреплённый — первым
    lib.set_playlist_pinned(c, False)
    assert [p[0] for p in lib.playlists()] == [b, a, c]
    assert lib.pinned_playlists() == {b}


def test_pin_survives_account_switch(lib):
    """Сменили аккаунт — его плейлисты удалились; вернулись — снова закреплён."""
    from player.sources import RemotePlaylist
    mine = RemotePlaylist("ytmusic", "PL1", "Моё", [])
    lib.sync_playlists("ytmusic", [RemotePlaylist("ytmusic", "PL0", "Другое", []), mine])
    lib.set_playlist_pinned(lib.find_remote_playlist("ytmusic", "PL1"), True)
    lib.sync_playlists("ytmusic", [])
    assert lib.playlists() == []
    lib.sync_playlists("ytmusic", [RemotePlaylist("ytmusic", "PL0", "Другое", []), mine])
    assert [p[1] for p in lib.playlists()] == ["Моё", "Другое"]


def test_deleted_playlist_forgets_its_pin(lib):
    pid = lib.create_playlist("Старый")
    lib.set_playlist_pinned(pid, True)
    lib.delete_playlist(pid)
    lib.create_playlist("Новый")  # SQLite может выдать тот же номер
    assert lib.pinned_playlists() == set()
