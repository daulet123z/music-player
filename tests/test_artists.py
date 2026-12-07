"""Исполнители: разбор имён, ссылки из ответов площадок, страница SoundCloud (без сети)."""
import pytest

from player.sources import Track, split_artist_names
from player.sources.ytmusic import artist_refs
from player.ui.main_window import artist_links

from test_soundcloud import api_track, make_source


@pytest.mark.parametrize("text, names", [
    ("YASMI, MACAN feat. Скриптонит", ["YASMI", "MACAN", "Скриптонит"]),
    ("A & B", ["A", "B"]),
    ("A x B", ["A", "B"]),
    ("Lil Nas X", ["Lil Nas X"]),
    ("", []),
])
def test_split_artist_names(text, names):
    assert split_artist_names(text) == names


def test_artist_refs_skip_names_without_id():
    item = {"artists": [{"name": "MACAN ", "id": "UC1"}, {"name": "просто подпись", "id": None}]}
    assert artist_refs(item) == (("MACAN", "UC1"),)


def test_artist_links_fallback_to_names():
    assert artist_links(Track("ytmusic", "x", "t", artist="A, B")) == [("A", ""), ("B", "")]
    linked = Track("ytmusic", "x", "t", artist="A", artists=(("A", "UC1"),))
    assert artist_links(linked) == [("A", "UC1")]


def test_soundcloud_track_links_to_uploader():
    from player.sources.soundcloud import to_track
    data = api_track(5, publisher_metadata={"artist": "MACAN"})
    data["user"]["id"] = 77
    assert to_track(data).artists == (("uploader", "77"),)


def test_soundcloud_artist_page():
    src = make_source({
        "/users/77": {"id": 77, "username": "YASMI", "followers_count": 1612, "avatar_url": ""},
        "/users/77/toptracks": {"collection": [api_track(1), api_track(2)]},
        "/users/77/tracks": {"collection": [api_track(2), api_track(1)]},   # тот же набор — раздел не нужен
        "/users/77/albums": {"collection": [{"id": 9, "title": "OR WHAT", "is_album": True, "track_count": 15}]},
        "/users/77/playlists_without_albums": {"collection": []},
        "/search/users": {"collection": [{"id": 5, "username": "yasmi fan"}, {"id": 77, "username": "YASMI"}]},
    })
    page = src.get_artist("77")
    assert (page.name, page.about) == ("YASMI", "1,6K подписчиков")
    assert [s.title for s in page.sections] == ["Популярное", "Альбомы"]
    assert page.sections[1].items[0].kind == "album" and page.sections[1].items[0].subtitle == "15 треков"
    assert src.find_artist("yasmi") == "77"   # точное имя важнее порядка выдачи


def test_soundcloud_search_collections():
    src = make_source({
        "/search/users": {"collection": [{"id": 77, "username": "YASMI", "followers_count": 1612}]},
        "/search/albums": {"collection": [{"id": 9, "title": "OR WHAT", "is_album": True,
                                           "user": {"username": "YASMI"}}]},
    })
    items = src.search_collections("yasmi")
    assert [(i.kind, i.id, i.title, i.subtitle) for i in items] == [
        ("artist", "77", "YASMI", "1,6K подписчиков"),
        ("album", "9", "OR WHAT", "Альбом • YASMI"),
    ]


def test_ytmusic_album_subtitle():
    from player.sources.ytmusic import album_subtitle
    item = {"type": "Single", "year": "2019", "artists": [{"name": "MACAN"}, {"name": "A.V.G"}]}
    assert album_subtitle(item) == "Сингл • 2019 • MACAN, A.V.G"
    assert album_subtitle({}) == "Альбом"
