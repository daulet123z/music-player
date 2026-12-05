"""Разбор ссылок на плейлисты (без сети)."""
import pytest

from player.sources.ytmusic import parse_playlist_id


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
