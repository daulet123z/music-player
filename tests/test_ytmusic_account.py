"""Вход в YouTube Music и плейлисты аккаунта (без сети: заглушки)."""
import threading

import pytest
import requests

from player.sources import Track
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
    assert "Test" not in h["user-agent"]          # User-Agent — стандартный, не из браузера


CURL_BASH = (r"""curl 'https://music.youtube.com/youtubei/v1/browse?prettyPrint=false' \
  -H 'accept: */*' \
  -H 'authorization: SAPISIDHASH 1796651119_abc SAPISID1PHASH 1796651119_abc' \
  -b 'COOKIE' \
  -H 'user-agent: Mozilla/5.0 (Linux; Android 16; Pixel 10)' \
  -H 'x-goog-authuser: 1' \
  -H 'x-goog-visitor-id: Cgs3ZW' \
  --data-raw $'{"context":{"client":{"hl":"ru","note":"it\'s"}}}'""").replace("COOKIE", COOKIE)

CURL_CMD = (r"""curl ^"https://music.youtube.com/youtubei/v1/browse?prettyPrint=false^" ^
  -H ^"accept: */*^" ^
  -b ^"COOKIE^" ^
  -H ^"x-goog-authuser: 1^" ^
  --data-raw ^"^{^\^"context^\^":1^}^"
""").replace("COOKIE", COOKIE.replace("%", "^%"))

# Блок «Заголовки запроса», выделенный мышью в DevTools Chrome: имя и значение
# на соседних строках, длинные значения переносятся.
CHROME_SELECTION = f"""Authorization
SAPISIDHASH 1796651119_abc
SAPISID1PHASH
1796651119_abc
Content-Type
application/json
Cookie
{COOKIE}
Referer
https://music.youtube.com/playlist?list=PL8
Sec-Ch-Ua-Mobile
?1
User-Agent
Mozilla/5.0 (Linux; Android 16; Pixel 10)
X-Goog-Authuser
1
X-Goog-Visitor-Id
Cgs3ZW"""


@pytest.mark.parametrize("text", [CURL_BASH, CURL_CMD, CHROME_SELECTION,
                                  "\n".join(f"{a}\t{b}" for a, b in [("Cookie", COOKIE), ("X-Goog-Authuser", "1")])])
def test_parse_other_copy_formats(text):
    h = parse_login_text(text)
    assert h["cookie"] == COOKIE
    assert h["x-goog-authuser"] == "1"
    assert "Android" not in h["user-agent"]


def test_parse_provisional_headers_without_cookie():
    with pytest.raises(LoginError, match="Библиотека"):
        parse_login_text("Authorization\nSAPISIDHASH 1_a\nX-Goog-Authuser\n1")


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
    source._logins, source._owners = None, {}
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


# --- Два аккаунта Google в одном входе -----------------------------------------

class GoogleAccount:
    """Аккаунт с номером: свои плейлисты может менять, чужие — только читать."""

    def __init__(self, name, channel, own, library, world):
        self.name, self.channel, self.own, self.library, self.world = name, channel, own, library, world
        self.added = []

    def get_account_info(self):
        return {"accountName": self.name, "channelHandle": "@" + self.channel}

    def get_library_playlists(self, limit=25):
        return [{"playlistId": p} for p in self.library]

    def get_playlist(self, pid, limit=None):
        owner = self.channel if pid == LIKED_ID else self.world[pid]
        return {"title": pid, "owned": pid in self.own, "author": {"name": owner, "id": owner},
                "tracks": [{"videoId": "v", "setVideoId": "s"}]}

    def add_playlist_items(self, pid, ids, duplicates=False):
        assert pid in self.own, "YouTube не дал бы"
        self.added.append((pid, ids))
        return {"status": "STATUS_SUCCEEDED"}


@pytest.fixture
def two_accounts(monkeypatch):
    world = {"A1": "main", "B1": "second", "X": "stranger"}
    accounts = {"0": GoogleAccount("Главный", "main", {"A1"}, ["A1"], world),
                "1": GoogleAccount("Второй", "second", {"B1"}, ["A1", "B1", "X"], world)}

    class SignedOut:
        def get_account_info(self):
            raise KeyError("header")

    monkeypatch.setattr(YouTubeMusicSource, "_make_account_client",
                        staticmethod(lambda h: accounts.get(h["x-goog-authuser"], SignedOut())))
    source = make_source(None)
    source.restore_login({"headers": {"cookie": COOKIE, "x-goog-authuser": "1", "x-goog-pageid": "7"},
                          "account": "Второй"})
    return source, accounts


SONG = Track("ytmusic", "song", "Песня")


def test_add_uses_owner_account(two_accounts):
    source, accounts = two_accounts
    source.add_to_account_playlist("A1", [SONG])  # лежит в библиотеке второго, владелец — главный
    source.add_to_account_playlist("B1", [SONG])
    assert accounts["0"].added == [("A1", ["song"])] and accounts["1"].added == [("B1", ["song"])]
    with pytest.raises(ValueError, match="чужой"):
        source.add_to_account_playlist("X", [SONG])


def test_sync_marks_editable(two_accounts):
    playlists, failed = two_accounts[0].get_account_playlists()
    assert failed == 0
    assert {p.id: p.editable for p in playlists} == {LIKED_ID: True, "A1": True, "B1": True, "X": False}


def test_choose_account(two_accounts):
    source, _ = two_accounts
    assert [(c.id, c.label, c.current) for c in source.account_choices()] == [
        ("0", "Главный (@main) — плейлистов: 1", False), ("1", "Второй (@second) — плейлистов: 3", True)]
    secret = source.choose_account("0")
    assert secret["headers"]["x-goog-authuser"] == "0" and "x-goog-pageid" not in secret["headers"]
    assert secret["account"] == source.account == "Главный (@main)"
    assert [p.id for p in source.get_account_playlists()[0]] == [LIKED_ID, "A1"]
    with pytest.raises(LoginError):
        source.choose_account("5")


@pytest.mark.parametrize("error, text", [
    (requests.ConnectionError("x"), "Нет связи"),
    (RuntimeError("Server returned HTTP 401: Unauthorized."), "устарел"),
    (RuntimeError("Server returned HTTP 409: Conflict."), "ошибка 409"),
])
def test_add_shows_real_reason(two_accounts, monkeypatch, error, text):
    source, accounts = two_accounts

    def boom(*a, **k):
        raise error
    monkeypatch.setattr(accounts["1"], "add_playlist_items", boom)
    with pytest.raises((ValueError, LoginError), match=text):
        source.add_to_account_playlist("B1", [SONG])
