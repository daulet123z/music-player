"""Подписи в шапках коллекций: размер на диске, «N треков»."""
import pytest

from player.ui.collection import fmt_size, tracks_word


@pytest.mark.parametrize("size, text", [
    (0, "0 КБ"), (300, "1 КБ"), (850 * 1024, "850 КБ"),
    (int(2.83 * 1024 ** 2), "3 МБ"), (85 * 1024 ** 2, "85 МБ"), (int(1.25 * 1024 ** 3), "1,2 ГБ"),
])
def test_fmt_size(size, text):
    assert fmt_size(size) == text


@pytest.mark.parametrize("n, word", [(1, "трек"), (2, "трека"), (5, "треков"), (11, "треков"), (21, "трек"), (22, "трека")])
def test_tracks_word(n, word):
    assert tracks_word(n) == word
