"""SoundCloud: разбор токена, ответов API и плейлисты аккаунта (без сети: заглушки)."""
import pytest

import base64
import json
import time

from player.sources.soundcloud import (LIKES_ID, TOKEN_URL, LoginError, SoundCloudSource, artwork,
                                       parse_credentials, to_track, token_claims)

LEGACY = "2-123456-789012-AbCdEf123"
REFRESH = "lDr9ZizwNhDBneaAbQvWEexampleRefreshToken12"


def jwt(exp_in=3600, client_id="cid-from-jwt"):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'RS256'})}.{enc({'exp': time.time() + exp_in, 'client_id': client_id})}.c2lnbmF0dXJl"


ACCESS = jwt()


@pytest.mark.parametrize("text, expected", [
    (ACCESS, (ACCESS, "")),
    (LEGACY, (LEGACY, "")),
    (f"  {REFRESH}\n", ("", REFRESH)),
    (f"{ACCESS}\n{REFRESH}", (ACCESS, REFRESH)),
    (f"{REFRESH} {ACCESS}", (ACCESS, REFRESH)),
    (f"oauth_token={ACCESS}; oauth_refresh_token={REFRESH}; sc_anonymous_id=1-2-3", (ACCESS, REFRESH)),
    (f"curl 'https://api-v2.soundcloud.com/me' -H 'authorization: OAuth {ACCESS}' "
     f"-b 'a=1; oauth_refresh_token={REFRESH}; b=2'", (ACCESS, REFRESH)),
])
def test_parse_credentials(text, expected):
    assert parse_credentials(text) == expected


@pytest.mark.parametrize("text", ["какой-то текст без токена", "", "a=1; b=2"])
def test_parse_credentials_rejects_garbage(text):
    with pytest.raises(LoginError):
        parse_credentials(text)


def test_token_claims():
    assert token_claims(ACCESS)["client_id"] == "cid-from-jwt"
    assert token_claims(LEGACY) == {} and token_claims("a.b.c") == {}


def test_artwork_size():
    url = "https://i1.sndcdn.com/artworks-abc-large.jpg"
    assert artwork(url) == "https://i1.sndcdn.com/artworks-abc-t500x500.jpg"
    assert artwork(url, 60) == "https://i1.sndcdn.com/artworks-abc-t67x67.jpg"
    assert artwork("") == ""


def api_track(i, policy="ALLOW", **extra):
    return {"id": i, "title": f"Песня {i}", "policy": policy, "duration": 30000, "full_duration": 157833,
            "user": {"username": "uploader", "avatar_url": "https://i1.sndcdn.com/avatars-x-large.jpg"},
            "artwork_url": None, **extra}


def test_to_track():
    t = to_track(api_track(5, publisher_metadata={"artist": "MACAN", "album_title": "Альбом"}))
    assert (t.source, t.id, t.artist, t.album, t.duration) == ("soundcloud", "5", "MACAN", "Альбом", 157.833)
    assert t.thumbnail.endswith("avatars-x-t500x500.jpg")  # нет обложки — аватар автора
    assert to_track(api_track(6)).artist == "uploader"
    assert to_track(api_track(7, policy="SNIP")) is None   # только отрывок Go+
    assert to_track(api_track(8, policy="BLOCK")) is None
    assert to_track({"id": 9}) is None                      # «заглушка» без данных


class FakeResponse:
    def __init__(self, status, data):
        self.status_code, self._data = status, data
        self.text = json.dumps(data)

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    """Сервер токенов: принимает только текущий токен обновления и каждый раз выдаёт новый."""

    def __init__(self, valid_refresh):
        self.valid, self.posts, self.n = valid_refresh, [], 0

    def post(self, url, data, timeout):
        self.posts.append((url, dict(data)))
        if data["refresh_token"] != self.valid:
            return FakeResponse(400, {"error": "invalid_grant"})
        self.n += 1
        self.valid = f"refresh-{self.n}"
        return FakeResponse(200, {"access_token": jwt(), "refresh_token": self.valid})


class FakeAPI:
    """Отвечает на пути api-v2 из словаря; запоминает запросы."""

    def __init__(self, routes, valid_refresh=REFRESH):
        self.routes, self.asked, self.tokens = routes, [], []
        self.session = FakeSession(valid_refresh)
        self.auth = lambda: ""

    def client_id(self, fresh=False):
        return "cid-from-page"

    def get(self, path, token=None, **params):
        self.tokens.append(self.auth() if token is None else token)
        self.asked.append((path, params.get("ids")))
        value = self.routes[path]
        return value(params) if callable(value) else value

    def pages(self, path, limit=200, **params):
        return self.get(path)["collection"]


def make_source(routes, **kw):
    src = SoundCloudSource()
    src.api = FakeAPI(routes, **kw)
    src.api.auth = src._access_token
    return src


def test_playlist_fills_stub_tracks_in_order():
    stubs = [api_track(1)] + [{"id": i, "kind": "track"} for i in range(2, 60)] + [api_track(60, policy="SNIP")]
    by_id = lambda p: [api_track(int(i)) for i in reversed(p["ids"].split(","))]  # API не держит порядок
    src = make_source({"/playlists/77": {"id": 77, "title": "Дорога", "tracks": stubs}, "/tracks": by_id})
    pl = src.get_playlist("77")
    assert [t.id for t in pl.tracks] == [str(i) for i in range(1, 60)]
    assert pl.skipped == 1
    assert [len(ids.split(",")) for path, ids in src.api.asked if path == "/tracks"] == [50, 8]


def test_account_playlists():
    src = make_source({
        "/users/42/track_likes": {"collection": [{"track": api_track(1)}, {"track": api_track(2, policy="SNIP")}]},
        "/users/42/playlists": {"collection": [{"id": 10}, {"id": 11}]},
        "/users/42/playlist_likes": {"collection": [{"playlist": {"id": 11}}, {"playlist": {"id": 12}}]},
        "/playlists/10": {"id": 10, "title": "Мой", "tracks": [api_track(3)]},
        "/playlists/11": {"id": 11, "title": "Общий", "tracks": [api_track(4)]},
        "/playlists/12": lambda p: (_ for _ in ()).throw(RuntimeError("приватный чужой")),
    })
    src.restore_login({"token": LEGACY, "account": "Даулет", "user_id": 42})  # старый формат записи
    assert src.account == "Даулет" and src._access_token() == LEGACY
    playlists, failed = src.get_account_playlists()
    assert [(p.id, p.title) for p in playlists] == [(LIKES_ID, "Понравившиеся"), ("10", "Мой"), ("11", "Общий")]
    assert playlists[0].skipped == 1 and failed == 1
    src.logout()
    assert src.account == "" and src._access_token() == ""
    with pytest.raises(LoginError):
        src.get_account_playlists()


ME = {"/me": {"id": 42, "username": "мой мрак"}}


def test_login_with_refresh_token_rotates_and_saves():
    src = make_source(dict(ME))
    saved = []
    src.secret_changed = saved.append
    secret = src.login(f"{jwt(-10)}\n{REFRESH}")           # протухший доступ + токен обновления
    assert src.account == "мой мрак" and secret["user_id"] == 42
    assert secret["refresh"] == "refresh-1"                  # одноразовый — сразу заменён новым
    url, data = src.api.session.posts[0]
    assert url == TOKEN_URL and data["grant_type"] == "refresh_token" and data["client_id"] == "cid-from-jwt"
    assert src.account_warning() == ""

    # Токен истекает — следующий запрос сам его обновит и попросит пересохранить.
    src._access = jwt(60)
    token = src._access_token()
    assert token == src._access and token_claims(token)["exp"] > time.time() + 3000
    assert saved and saved[-1]["refresh"] == "refresh-2"


def test_login_with_access_token_only_warns():
    src = make_source(dict(ME))
    src.login(jwt(5 * 3600))
    assert "истечёт" in src.account_warning()
    with pytest.raises(LoginError, match="истёк"):
        make_source(dict(ME)).login(jwt(-10))


def test_used_refresh_token():
    src = make_source(dict(ME), valid_refresh="some-other")
    with pytest.raises(LoginError, match="oauth_token"):   # подсказка вставить и oauth_token
        src.login(REFRESH)


def test_refresh_rejected_but_access_valid_logs_in_without_refresh():
    src = make_source(dict(ME), valid_refresh="some-other")
    access = jwt(6 * 3600)
    secret = src.login(access + " " + REFRESH)
    assert src.account == "мой мрак" and secret["access"] == access and secret["refresh"] == ""
    assert "без автообновления" in src.account_warning()
    assert src.api.session.posts[0][1]["client_id"] == "cid-from-jwt"  # ключ — из токена доступа


def test_dead_session_falls_back_to_anonymous():
    src = make_source({**ME, "/search/tracks": {"collection": [api_track(1)]}})
    src.restore_login({"access": jwt(-10), "refresh": "revoked", "account": "мой мрак", "user_id": 42})
    assert [t.id for t in src.search("x")] == ["1"]          # поиск работает и без входа
    assert src.api.tokens[-1] == ""
    assert "устарел" in src.account_warning()
    with pytest.raises(LoginError, match="устарел"):
        src.get_account_playlists()


def test_likes_without_user_id_asks_me_instead_of_user_zero():
    src = make_source({**ME, "/users/42/track_likes": {"collection": [{"track": api_track(1)}]}})
    saved = []
    src.secret_changed = saved.append
    src.restore_login({"token": LEGACY, "account": "мой мрак"})   # запись без user_id
    pl = src.get_playlist(LIKES_ID)
    assert [t.id for t in pl.tracks] == ["1"]
    assert ("/users/0/track_likes", None) not in src.api.asked
    assert saved and saved[-1]["user_id"] == 42                      # запомнили на будущее


def test_likes_when_logged_out_explains_login():
    src = make_source({})
    with pytest.raises(LoginError, match="Подключения"):
        src.get_playlist(LIKES_ID)
    assert src.api.asked == []                                       # в сеть не ходили
