"""Разбор ссылок и ответов YouTube Music (без сети)."""
import pytest

from player.sources import Track
from player.sources.ytmusic import YouTubeMusicSource, clean_author, parse_length, parse_playlist_id


class FakeYT:
    """Заглушка вместо ytmusicapi: отвечает get_song из словаря."""

    def __init__(self, authors: dict[str, str]) -> None:
        self.authors = authors
        self.asked: list[str] = []

    def get_song(self, video_id: str) -> dict:
        self.asked.append(video_id)
        if video_id == "broken":
            raise RuntimeError("сеть упала")
        return {"videoDetails": {"author": self.authors[video_id]}}


def test_fill_missing_artists():
    source = object.__new__(YouTubeMusicSource)  # без __init__: не ходим в сеть
    source._yt = FakeYT({"a": "MACAN - Topic", "c": "BRANYA & MACAN"})
    tracks = [
        Track("ytmusic", "a", "Как же"),
        Track("ytmusic", "b", "Есть", artist="Баста"),
        Track("ytmusic", "c", "Пополам"),
        Track("ytmusic", "broken", "Сломанный"),
    ]
    got = source._fill_missing_artists(tracks)
    assert [t.artist for t in got] == ["MACAN", "Баста", "BRANYA & MACAN", ""]
    assert sorted(source._yt.asked) == ["a", "broken", "c"]   # у кого исполнитель есть — не спрашиваем


def test_clean_author():
    assert clean_author("MACAN - Topic") == "MACAN"
    assert clean_author("  Xcho ") == "Xcho"
    assert clean_author("Topic") == "Topic"


@pytest.mark.parametrize("text, expected", [
    ("https://music.youtube.com/playlist?list=PLabc_123-x", "PLabc_123-x"),
    ("https://music.youtube.com/playlist?list=PLabc&si=xyz", "PLabc"),
    ("music.youtube.com/playlist?list=PLabc", "PLabc"),
    ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLabc&index=3", "PLabc"),
    ("https://youtube.com/playlist?list=OLAK5uy_abc", "OLAK5uy_abc"),
    ("  PLabc  ", "PLabc"),
    ("VLPLabc", "PLabc"),
])
def test_parse_ok(text, expected):
    assert parse_playlist_id(text) == expected


@pytest.mark.parametrize("text", [
    "https://music.youtube.com/watch?v=dQw4w9WgXcQ",   # ссылка на трек, не плейлист
    "",
    "привет мир",
])
def test_parse_bad(text):
    with pytest.raises(ValueError):
        parse_playlist_id(text)


@pytest.mark.parametrize("text, expected", [
    ("2:37", 157.0), ("0:05", 5.0), ("1:02:03", 3723.0), ("", None), ("live", None), ("1:2:3:4", None),
])
def test_parse_length(text, expected):
    assert parse_length(text) == expected


class FakeWatchYT:
    """Заглушка get_watch_playlist: формат как в настоящем ответе (поле length, thumbnail)."""

    def get_watch_playlist(self, videoId: str, limit: int) -> dict:
        def item(vid, title, artists, kind="MUSIC_VIDEO_TYPE_OMV", length="3:00"):
            return {"videoId": vid, "title": title, "artists": [{"name": a} for a in artists],
                    "videoType": kind, "length": length,
                    "thumbnail": [{"url": f"small-{vid}", "width": 60}, {"url": f"big-{vid}", "width": 400}]}
        return {"tracks": [
            item(videoId, "Сам трек", ["MACAN"]),
            item("a", "Кино", ["MACAN"], length="3:05"),
            {"title": "без id"},                                   # недоступный — пропустить
            item("b", "Неужели", ["MACAN", "NAVAI  "], kind="MUSIC_VIDEO_TYPE_ATV"),
            item("c", "Третий", ["X"]),
        ]}


def test_get_related():
    source = object.__new__(YouTubeMusicSource)
    source._yt = FakeWatchYT()
    got = source.get_related(Track("ytmusic", "seed", "Май"), limit=2)
    assert [t.id for t in got] == ["a", "b"]                   # без самого трека, не больше limit
    assert got[0].duration == 185.0 and got[0].kind == "video" and got[0].thumbnail == "big-a"
    assert got[1].artist == "MACAN, NAVAI" and got[1].kind == "song"
