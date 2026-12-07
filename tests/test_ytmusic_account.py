"""Вход в YouTube Music и плейлисты аккаунта (без сети: заглушки)."""
import threading

import pytest

from player.sources.ytmusic import LIKED_ID, LoginError, YouTubeMusicSource, parse_login_text

COOKIE = "SID=abc; __Secure-3PAPISID=XyZ/123; HSID=q"

CHROME_COPY = f""":authority: music.youtube.com
:method: POST
accept: */*
cookie: {COOKIE}
origin: https://music.youtube.com
sec-fetch-mode: same-origin
user-agent: Mozilla/5.0 Test
x-goog-authuser: 1
"""


def test_parse_chrome_headers():
    h = parse_login_text(CHROME_COPY)
    assert h["cookie"] == COOKIE
    assert h["x-goog-authuser"] == "1"           # свой номер аккаунта сохраняем
    assert "SAPISIDHASH" in h["authorization"]    # чтобы ytmusicapi понял: вход через браузер
    assert not any(k.startswith((":", "sec")) for k in h)


def test_parse_headers_without_authuser_gets_default():
    h = parse_login_text(f"cookie: {COOKIE}\nuser-agent: X")
    assert h["x-goog-authuser"] == "0"


def test_parse_bare_cookie():
    h = parse_login_text(f'  "{COOKIE}"  ')
    assert h["cookie"] == COOKIE and h["origin"] == "https://music.youtube.com"
    assert parse_login_text(f"Cookie: {COOKIE}")["cookie"] == COOKIE


@pytest.mark.parametrize("text", ["", "просто текст", "SID=abc; HSID=q"])
def test_parse_rejects_bad_input(text):
    with pytest.raises(LoginError):
        parse_login_text(text)


class FakeAccount:
    def __init__(self, library, playlists, broken=()):
        self.library, self.playlists, self.broken = library, playlists, set(broken)
        self.asked = []

    def get_library_playlists(self, limit=25):
        return self.library

    def get_playlist(self, playlist_id, limit=None):
        self.asked.append(playlist_id)
        if playlist_id in self.broken:
            raise RuntimeError("нет доступа")
        return {"title": f"Плейлист {playlist_id}", "tracks": [
            {"videoId": f"{playlist_id}-v{i}", "title": f"Песня {i}", "artists": [{"name": "Кто-то"}],
             "duration_seconds": 100 + i, "videoType": "MUSIC_VIDEO_TYPE_ATV"} for i in range(2)]}


def make_source(account):
    source = object.__new__(YouTubeMusicSource)  # без __init__: не ходим в сеть
    source._yt = object()                        # анонимный клиент не должен понадобиться
    source._account_yt, source._account = account, "Тест"
    source._account_headers = None
    source._lock = threading.Lock()
    return source


def test_account_playlists():
    fake = FakeAccount(
        library=[{"playlistId": LIKED_ID, "title": "Liked Music"}, {"playlistId": "PL1"},
                 {"playlistId": "SE"}, {"playlistId": "PL2"}, {"title": "без id"}],
        playlists=None, broken={"PL2"})
    playlists, failed = make_source(fake).get_account_playlists()
    assert fake.asked == [LIKED_ID, "PL1", "PL2"]  # лайки первыми, без дублей и служебных
    assert [p.id for p in playlists] == [LIKED_ID, "PL1"] and failed == 1
    assert playlists[0].title == "Понравившиеся"
    assert playlists[1].tracks[0].id == "PL1-v0" and playlists[1].tracks[0].kind == "song"


def test_account_playlists_need_login():
    source = make_source(None)
    with pytest.raises(LoginError):
        source.get_account_playlists()


def test_logout():
    source = make_source(FakeAccount([], None))
    assert source.account == "Тест"
    source.logout()
    assert source.account == "" and source._account_yt is None


def test_restore_login_is_lazy(monkeypatch):
    source = make_source(None)
    made = []
    monkeypatch.setattr(YouTubeMusicSource, "_make_account_client",
                        staticmethod(lambda headers: made.append(headers) or FakeAccount([], None)))
    source.restore_login({"headers": {"cookie": COOKIE}, "account": "Даулет"})
    assert source.account == "Даулет" and made == []   # при запуске — без сети
    playlists, _ = source.get_account_playlists()       # первый запрос создаёт клиент
    assert len(made) == 1 and [p.id for p in playlists] == [LIKED_ID]
    source.get_account_playlists()
    assert len(made) == 1                                # и дальше переиспользует
