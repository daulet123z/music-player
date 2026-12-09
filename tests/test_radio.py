"""Радио: трек первым, за ним похожие; радио исполнителя."""
from player.sources import ArtistPage, ArtistSection, Source, Track
from player.sources.ytmusic import YouTubeMusicSource

from test_soundcloud import api_track, make_source


class Related(Source):
    name = "fake"

    def resolve(self, track, video=False):
        raise NotImplementedError

    def get_related(self, track, limit=20):
        return [Track("fake", f"r{i}", f"Похожий {i}") for i in range(limit)]


def test_default_radio_is_track_then_related():
    seed = Track("fake", "s", "Семя")
    radio = Related().get_radio(seed, limit=3)
    assert [t.id for t in radio] == ["s", "r0", "r1", "r2"]


def test_default_artist_radio_starts_from_top_track():
    page = ArtistPage("fake", "a", "Кто-то", sections=[
        ArtistSection("Альбомы"), ArtistSection("Популярное", tracks=[Track("fake", "hit", "Хит")])])
    assert Related().get_artist_radio(page, limit=2)[0].id == "hit"
    assert Related().get_artist_radio(ArtistPage("fake", "a", "Пусто")) == []


def item(vid, title):
    return {"videoId": vid, "title": title, "artists": [{"name": "MACAN", "id": "UC1"}], "length": "2:30"}


class FakeYT:
    def __init__(self):
        self.calls = []

    def get_watch_playlist(self, **kw):
        self.calls.append(kw)
        return {"tracks": [item("seed", "Май (с сайта)"), item("a", "A"), {"title": "без id"}, item("b", "B")]}


def test_ytmusic_radio_keeps_our_seed_first():
    src = YouTubeMusicSource.__new__(YouTubeMusicSource)   # без сети и без настройки клиента
    src._yt = FakeYT()
    seed = Track("ytmusic", "seed", "Май", thumbnail="https://our/cover")
    radio = src.get_radio(seed)
    assert [t.id for t in radio] == ["seed", "a", "b"] and radio[0] is seed
    assert src._yt.calls[0]["radio"] is True

    page = ArtistPage("ytmusic", "UC1", "MACAN", radio_id="RDEM1")
    assert [t.id for t in src.get_artist_radio(page)] == ["seed", "a", "b"]
    assert src._yt.calls[-1]["playlistId"] == "RDEM1"


def test_soundcloud_radio_from_related():
    seed_data = api_track(1)
    src = make_source({"/tracks/1/related": {"collection": [api_track(1), api_track(2), api_track(3)]}})
    from player.sources.soundcloud import to_track
    radio = src.get_radio(to_track(seed_data))
    assert [t.id for t in radio] == ["1", "2", "3"]   # сам трек не повторяется
