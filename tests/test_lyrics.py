"""Тексты песен: разбор LRC, текущая строка, выбор источника, кэш (без сети)."""
import pytest

from player import lyrics as lyrics_module
from player.library import LYRICS_NOT_FOUND_TTL, Library
from player.lyrics import LyricLine, Lyrics, clean_title, find_lyrics, parse_lrc, plain_lines, split_title
from player.sources import Source, Stream, Track

TRACK = Track("ytmusic", "x", "Пополам", artist="BRANYA, MACAN", duration=142.0)


def test_parse_lrc():
    text = (
        "[ar:MACAN]\n"                     # служебный тег — пропустить
        "[00:11.58] Эй, эй\n"
        "[00:01.5]Первая\n"                # одна цифра дробной части = десятые
        "[00:20][01:05.250] Припев\n"      # две метки — строка повторяется
        "\n"
        "[00:30.00]\n"                     # пустая строка-пауза остаётся
    )
    assert parse_lrc(text) == [
        LyricLine(1.5, "Первая"),
        LyricLine(11.58, "Эй, эй"),
        LyricLine(20.0, "Припев"),
        LyricLine(30.0, ""),
        LyricLine(65.25, "Припев"),
    ]


def test_line_at():
    lyr = Lyrics([LyricLine(0, "♪"), LyricLine(11.5, "a"), LyricLine(13.7, "b")], synced=True)
    assert [lyr.line_at(t) for t in (0, 5, 11.5, 12, 13.7, 999)] == [0, 0, 1, 1, 2, 2]
    assert Lyrics([LyricLine(5, "a")], synced=True).line_at(1) == -1   # до первой строки
    assert Lyrics(plain_lines("a\nb"), synced=False).line_at(10) == -1  # без таймингов


def test_clean_title():
    assert clean_title("Джиган, Artik & Asti - Худи (ПРЕМЬЕРА КЛИПА 2024)") == "Худи"
    assert clean_title("Скриптонит - не расслабляйся [аудио 2024]") == "не расслабляйся"
    assert clean_title("Как же (feat. Kiliana)") == "Как же"
    assert clean_title("Пополам") == "Пополам"
    assert split_title("BUSHIDO ZHO, Scally Milano — днями и ночами") == ("BUSHIDO ZHO, Scally Milano", "днями и ночами")
    assert split_title("Hip-Hop") == ("", "Hip-Hop")   # дефис внутри слова — не разделитель


def test_json_roundtrip():
    lyr = Lyrics([LyricLine(1.0, "a"), LyricLine(2.5, "б")], True, "LRCLIB")
    assert Lyrics.from_json(lyr.to_json()) == lyr


class FakeSource(Source):
    name = "ytmusic"

    def __init__(self, result=None, error=False):
        self.result, self.error = result, error

    def resolve(self, track):
        return Stream("")

    def get_lyrics(self, track):
        if self.error:
            raise RuntimeError("YouTube недоступен")
        return self.result


SYNCED_OWN = Lyrics([LyricLine(1, "own")], True, "Musixmatch")
PLAIN_OWN = Lyrics(plain_lines("own"), False, "Musixmatch")
SYNCED_LRCLIB = Lyrics([LyricLine(1, "lrclib")], True, "LRCLIB")
PLAIN_LRCLIB = Lyrics(plain_lines("lrclib"), False, "LRCLIB")


@pytest.mark.parametrize("own, lrclib, expected", [
    (SYNCED_OWN, SYNCED_LRCLIB, SYNCED_OWN),      # оба синхронные — свой источник (точнее по id)
    (PLAIN_OWN, SYNCED_LRCLIB, SYNCED_LRCLIB),    # синхронный лучше обычного
    (PLAIN_OWN, PLAIN_LRCLIB, PLAIN_OWN),
    (None, PLAIN_LRCLIB, PLAIN_LRCLIB),
    (None, None, None),
])
def test_find_lyrics_prefers_synced(monkeypatch, own, lrclib, expected):
    monkeypatch.setattr(lyrics_module, "lrclib_lyrics", lambda track: lrclib)
    assert find_lyrics(TRACK, FakeSource(own)) == expected


def test_find_lyrics_survives_source_error(monkeypatch):
    monkeypatch.setattr(lyrics_module, "lrclib_lyrics", lambda track: PLAIN_LRCLIB)
    assert find_lyrics(TRACK, FakeSource(error=True)) == PLAIN_LRCLIB


def test_find_lyrics_error_is_not_not_found(monkeypatch):
    """Источник упал и текста нет — это ошибка, а не «не найдено» (чтобы не кэшировать)."""
    monkeypatch.setattr(lyrics_module, "lrclib_lyrics", lambda track: None)
    with pytest.raises(RuntimeError):
        find_lyrics(TRACK, FakeSource(error=True))


def test_lyrics_cache(monkeypatch):
    lib = Library(":memory:")
    assert lib.cached_lyrics(TRACK) == (False, None)            # ещё не искали
    lib.save_lyrics(TRACK, SYNCED_OWN.to_json())
    hit, data = lib.cached_lyrics(TRACK)
    assert hit and Lyrics.from_json(data) == SYNCED_OWN

    other = Track("ytmusic", "y", "Другая")
    lib.save_lyrics(other, None)                                 # искали — не нашли
    assert lib.cached_lyrics(other) == (True, None)              # в сеть снова не идём
    import time
    real_time = time.time
    monkeypatch.setattr(time, "time", lambda: real_time() + LYRICS_NOT_FOUND_TTL + 1)
    assert lib.cached_lyrics(other) == (False, None)             # через неделю — поищем снова
    assert lib.cached_lyrics(TRACK)[0]                           # найденный текст не устаревает
    lib.close()
