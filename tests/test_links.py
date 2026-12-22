"""Ссылки из «Поделиться» (player/links.py и open_link площадок) — без сети."""
import pytest

from player.links import LinkError, find_url, open_link
from player.sources import Track
from player.sources.soundcloud import SoundCloudSource
from player.sources.ytmusic import YouTubeMusicSource


@pytest.mark.parametrize("text, url", [
    ("https://music.youtube.com/watch?v=abc&si=x", "https://music.youtube.com/watch?v=abc&si=x"),
    ("Listen to Бенз by MACAN on #SoundCloud https://on.soundcloud.com/AbC12", "https://on.soundcloud.com/AbC12"),
    ("«https://soundcloud.com/a/b».", "https://soundcloud.com/a/b"),
    ("music.youtube.com/playlist?list=PL1", "https://music.youtube.com/playlist?list=PL1"),
    ("ничего тут нет", ""),
])
def test_find_url(text, url):
    assert find_url(text) == url


@pytest.fixture
def ytm(monkeypatch):
    source = YouTubeMusicSource()
    monkeypatch.setattr(source, "get_track", lambda vid: Track("ytmusic", vid, "Песня", "Кто-то"))
    return source


@pytest.mark.parametrize("url, kind, ref", [
    ("https://music.youtube.com/watch?v=dQw4w9WgXcQ&si=zz", "track", "dQw4w9WgXcQ"),
    ("https://youtu.be/dQw4w9WgXcQ?si=zz", "track", "dQw4w9WgXcQ"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLx", "track", "dQw4w9WgXcQ"),
    ("https://music.youtube.com/playlist?list=PLabc&si=1", "playlist", "PLabc"),
    ("https://music.youtube.com/browse/MPREb_xyz", "playlist", "MPREb_xyz"),
    ("https://music.youtube.com/channel/UC123", "artist", "UC123"),
])
def test_ytmusic_links(ytm, url, kind, ref):
    link = ytm.open_link(url)
    assert (link.kind, link.id) == (kind, ref)
    if kind == "track":
        assert link.track.id == ref


def test_ytmusic_not_its_link(ytm):
    assert ytm.open_link("https://soundcloud.com/a/b") is None
    with pytest.raises(ValueError, match="Не понял"):
        ytm.open_link("https://music.youtube.com/explore")


def test_soundcloud_links(monkeypatch):
    source = SoundCloudSource()
    asked = []

    class Redirect:
        url = "https://soundcloud.com/macan/benz?utm_source=share"

    monkeypatch.setattr(source.api.session, "get", lambda url, **kw: Redirect())

    def resolve(path, token=None, **params):
        asked.append(params["url"])
        return {"kind": "track", "id": 7, "title": "Бенз", "user": {"id": 1, "username": "MACAN"}}
    monkeypatch.setattr(source.api, "get", resolve)

    link = source.open_link("https://on.soundcloud.com/AbC12")
    assert link.kind == "track" and link.track.title == "Бенз"
    assert asked == ["https://soundcloud.com/macan/benz"]  # без хвоста «?utm…»
    source.open_link("https://m.soundcloud.com/macan/benz")
    assert asked[-1] == "https://soundcloud.com/macan/benz"
    assert source.open_link("https://music.youtube.com/watch?v=1") is None


def test_open_link_picks_source(ytm):
    sources = {"ytmusic": ytm, "soundcloud": SoundCloudSource()}
    assert open_link("смотри https://youtu.be/abc", sources).kind == "track"
    with pytest.raises(LinkError):
        open_link("https://example.org", sources)


def test_ytmusic_remove_picks_right_occurrence(monkeypatch):
    source = YouTubeMusicSource()

    class Client:
        removed = None

        def get_playlist(self, pid, limit=None):
            return {"owned": True, "tracks": [{"videoId": "a", "setVideoId": "s1"}, {"videoId": "b", "setVideoId": "s2"},
                               {"videoId": "a", "setVideoId": "s3"}]}

        def remove_playlist_items(self, pid, videos):
            Client.removed = videos
            return "STATUS_SUCCEEDED"

    monkeypatch.setattr(source, "_account_client", lambda: Client())
    source.remove_from_account_playlist("PL1", [(Track("ytmusic", "a", "A"), 1)])
    assert Client.removed == [{"videoId": "a", "setVideoId": "s3"}]
    with pytest.raises(ValueError, match="Не нашёл"):
        source.remove_from_account_playlist("PL1", [(Track("ytmusic", "zz", "Z"), 0)])


def test_soundcloud_remove_keeps_other_tracks(monkeypatch):
    source = SoundCloudSource()
    monkeypatch.setattr(source, "_my_id", lambda: 5)
    monkeypatch.setattr(source.api, "get", lambda path, **kw: {"user": {"id": 5}, "tracks": [{"id": 1}, {"id": 2}, {"id": 1}]})
    sent = []
    monkeypatch.setattr(source.api, "send", lambda method, path, body=None: sent.append((method, path, body)))
    source.remove_from_account_playlist("77", [(Track("soundcloud", "1", "X"), 0)])
    assert sent == [("PUT", "/playlists/77", {"playlist": {"tracks": [2, 1]}})]


def test_soundcloud_never_writes_partial_playlist(monkeypatch):
    """Список пришёл не целиком — записав его, мы стёрли бы остальные треки."""
    source = SoundCloudSource()
    monkeypatch.setattr(source, "_my_id", lambda: 5)
    monkeypatch.setattr(source.api, "get",
                        lambda path, **kw: {"user": {"id": 5}, "track_count": 3, "tracks": [{"id": 1}]})
    monkeypatch.setattr(source.api, "send", lambda *a, **k: pytest.fail("ничего не пишем"))
    track = Track("soundcloud", "9", "X")
    with pytest.raises(ValueError, match="не полностью"):
        source.add_to_account_playlist("77", [track])
    with pytest.raises(ValueError, match="не полностью"):
        source.remove_from_account_playlist("77", [(track, 0)])


def test_soundcloud_client_id_survives_network_blip(monkeypatch):
    """Страница не ответила — не падаем: прежний ключ или ключ из входа."""
    import requests
    from player.sources.soundcloud import SoundCloudAPI

    api = SoundCloudAPI()
    monkeypatch.setattr("player.sources.soundcloud.time.sleep", lambda s: None)

    def boom(*a, **k):
        raise requests.ConnectionError("нет сети")
    monkeypatch.setattr(api.session, "get", boom)

    with pytest.raises(RuntimeError):
        api.client_id()  # ни ключа, ни входа — честная ошибка
    api.fallback_client_id = lambda: "T" * 32
    assert api.client_id() == "T" * 32  # ключ из входа
    api.fallback_client_id = lambda: ""
    assert api.client_id(fresh=True) == "T" * 32  # прежний ключ остаётся


def test_soundcloud_client_id_from_page(monkeypatch):
    from player.sources.soundcloud import SoundCloudAPI

    class Resp:
        def __init__(self, text): self.text = text
    pages = {"https://soundcloud.com/": '<script crossorigin src="https://a-v2.sndcdn.com/assets/1.js"></script>',
             "https://a-v2.sndcdn.com/assets/1.js": 'x={client_id:"' + "A1" * 16 + '"}'}
    api = SoundCloudAPI()
    monkeypatch.setattr(api.session, "get", lambda url, **k: Resp(pages[url]))
    assert api.client_id() == "A1" * 16


@pytest.mark.parametrize("status, body, text", [
    (403, '{"url":"https://geo.captcha-delivery.com/captcha/"}', "не робот"),
    (500, "", "ошибка 500"),
])
def test_soundcloud_write_error_reason(monkeypatch, status, body, text):
    import requests
    source = SoundCloudSource()
    monkeypatch.setattr(source, "_my_id", lambda: 5)
    monkeypatch.setattr(source.api, "get", lambda path, **kw: {"user": {"id": 5}, "tracks": []})
    response = requests.Response()
    response.status_code, response._content = status, body.encode()

    def refuse(*a, **k):
        raise requests.HTTPError("нет", response=response)
    monkeypatch.setattr(source.api, "send", refuse)
    with pytest.raises(ValueError, match=text):
        source.add_to_account_playlist("77", [Track("soundcloud", "9", "X")])


def test_soundcloud_track_url(monkeypatch):
    source = SoundCloudSource()
    track = Track("soundcloud", "9", "X")
    url = "https://soundcloud.com/macan/benz"
    monkeypatch.setattr(source.api, "get", lambda path, **kw: {"permalink_url": url})
    assert source.track_url(track) == url
    url = "javascript:alert(1)"  # открываем только страницы самого SoundCloud
    with pytest.raises(ValueError):
        source.track_url(track)
