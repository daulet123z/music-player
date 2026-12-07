"""SoundCloud: разбор токена, ответов API и плейлисты аккаунта (без сети: заглушки)."""
import pytest

from player.sources.soundcloud import (LIKES_ID, LoginError, SoundCloudSource, artwork, parse_token,
                                       to_track)

TOKEN = "2-123456-789012-AbCdEf123"


@pytest.mark.parametrize("text", [
    TOKEN,
    f"  {TOKEN}\n",
    f"oauth_token={TOKEN}; sc_anonymous_id=1",
    f"curl 'https://api-v2.soundcloud.com/me' -H 'authorization: OAuth {TOKEN}' -b 'a=1'",
    f"Authorization\nOAuth {TOKEN}",
])
def test_parse_token(text):
    assert parse_token(text) == TOKEN


def test_parse_token_rejects_garbage():
    with pytest.raises(LoginError):
        parse_token("какой-то текст без токена")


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


class FakeAPI:
    """Отвечает на пути api-v2 из словаря; запоминает запросы."""

    def __init__(self, routes):
        self.routes, self.asked, self.token = routes, [], ""

    def get(self, path, token=None, **params):
        self.asked.append((path, params.get("ids")))
        value = self.routes[path]
        return value(params) if callable(value) else value

    def pages(self, path, limit=200, **params):
        return self.get(path)["collection"]


def make_source(routes):
    src = SoundCloudSource()
    src.api = FakeAPI(routes)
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
    src.restore_login({"token": TOKEN, "account": "Даулет", "user_id": 42})
    assert src.account == "Даулет" and src.api.token == TOKEN
    playlists, failed = src.get_account_playlists()
    assert [(p.id, p.title) for p in playlists] == [(LIKES_ID, "Понравившиеся"), ("10", "Мой"), ("11", "Общий")]
    assert playlists[0].skipped == 1 and failed == 1
    src.logout()
    assert src.account == "" and src.api.token == ""
    with pytest.raises(LoginError):
        src.get_account_playlists()
