"""YouTube Music: плохая связь и неполные ответы (без сети: заглушки)."""
import threading

import pytest
import requests

from player.sources import ytmusic
from player.sources.ytmusic import LoginError, YouTubeMusicSource


def source(client=None, headers=None):
    src = object.__new__(YouTubeMusicSource)
    src._lock, src._account_yt, src._account_headers, src._yt = threading.Lock(), client, headers, client
    return src


class Client:
    signed_out = False

    def __init__(self, rows, count, playlists=()):
        self.rows, self.count, self.playlists = rows, count, list(playlists)

    def get_playlist(self, _id, limit=None):
        return {"title": "П", "trackCount": self.count, "tracks": [
            {"videoId": f"v{i}", "title": "x", "artists": [{"name": "a", "id": "c"}]} for i in range(self.rows)]}

    def get_library_playlists(self, limit=None):
        return self.playlists


def test_cut_playlist_is_an_error():
    with pytest.raises(ValueError, match="не целиком"):
        source(Client(100, 437)).get_playlist("PLx")
    for rows, count in ((100, 100), (100, 103), (57, 60), (100, None), (0, 5)):
        assert len(source(Client(rows, count)).get_playlist("PLx").tracks) == rows


def test_empty_library_does_not_delete_anything():
    playlists, failed = source(Client(3, 3)).get_account_playlists()
    assert [p.title for p in playlists] == ["Понравившиеся"] and failed == 1


def test_slow_network_does_not_hold_the_lock(monkeypatch):
    src, go, inside = source(headers={"cookie": "x"}), threading.Event(), threading.Event()

    def make(headers, language="en"):
        inside.set()
        go.wait(5)
        return "клиент"
    monkeypatch.setattr(src, "_make_account_client", make)
    thread = threading.Thread(target=src._account_client)
    thread.start()
    assert inside.wait(5) and src._lock.acquire(timeout=1)
    src._lock.release()
    go.set()
    thread.join()
    assert src._account_yt == "клиент"


def test_no_connection_is_not_a_bad_login(monkeypatch):
    def fail(**_):
        raise requests.ConnectionError("HTTPSConnectionPool(host='music.youtube.com')")
    monkeypatch.setattr(ytmusic, "_AccountYT", fail)
    with pytest.raises(requests.ConnectionError, match="Нет связи"):
        YouTubeMusicSource._make_account_client({})
    monkeypatch.setattr(ytmusic, "_AccountYT", lambda **_: 1 / 0)
    with pytest.raises(LoginError):
        YouTubeMusicSource._make_account_client({})
