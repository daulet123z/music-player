"""Та ли это песня: Spotify -> YouTube Music."""
import pytest

from player.matching import GOOD, best, score
from player.sources import Track


def sp(title, artist, duration=200.0, *more):
    return Track("spotify", "x", title, ", ".join((artist, *more)), duration=duration,
                 artists=tuple((n, "") for n in (artist, *more)))


def yt(title, artist, duration=200.0, kind="song", id="y"):
    return Track("ytmusic", id, title, artist, duration=duration, kind=kind)


@pytest.mark.parametrize("wanted, found", [
    (sp("Bohemian Rhapsody - Remastered 2011", "Queen", 354), yt("Bohemian Rhapsody", "Queen", 355)),
    (sp("See You Again (feat. Kali Uchis)", "Tyler, The Creator", 180, "Kali Uchis"), yt("See You Again", "Tyler, The Creator", 181)),
    (sp("Группа крови", "Кино", 286), yt("ГРУППА КРОВИ", "Kino", 285)),
    (sp("Déjà Vu", "Beyoncé", 240), yt("Deja Vu", "Beyonce", 240)),
    (sp("Get Lucky (feat. Pharrell Williams) - Radio Edit", "Daft Punk", 248), yt("Get Lucky", "Daft Punk", 249)),
    (sp("Пачка сигарет", "Виктор Цой", 270), yt("Виктор Цой - Пачка Сигарет", "foleywarlocks", 278, "video")),
    (sp("Metamorphosis - Slowed", "INTERWORLD", 170), yt("METAMORPHOSIS (Slowed)", "INTERWORLD", 171)),
    (sp("HUMBLE.", "Kendrick Lamar", 177), yt("HUMBLE.", "Kendrick Lamar", None)),
])
def test_same_recording(wanted, found):
    assert score(wanted, found) >= GOOD


@pytest.mark.parametrize("wanted, found", [
    (sp("Sen emes", "Ninety One", None), yt("Men Emes", "Ninety One", 255)),          # одна буква — другая песня
    (sp("Hotel California", "Eagles", 391), yt("Hotel California (Live)", "Eagles", 391)),
    (sp("Metamorphosis", "INTERWORLD", 143), yt("METAMORPHOSIS (Slowed + Reverb)", "INTERWORLD", 170)),
    (sp("Another Love", "Tom Odell", 244), yt("Another Love", "MLRX", 174)),          # чужой ремейк
    (sp("Another Love", "Tom Odell", 244), yt("Another Love (Tiësto Remix)", "Tom Odell", 244)),
    (sp("Скучаю", "Dequine", 180), yt("Шрамы", "Dequine", 97)),
    (sp("Forever", "Drake", 357), yt("Forever", "Drake", 60)),                          # отрывок
])
def test_another_recording(wanted, found):
    assert score(wanted, found) < GOOD


def test_best_prefers_song_then_order():
    wanted = sp("Май", "MACAN", 157)
    clip, song, copy = yt("Май", "MACAN", 157, "video", "clip"), yt("Май", "MACAN", 157, id="song"), yt("Май", "MACAN", 157, id="copy")
    assert best(wanted, [clip, song, copy])[0].id == "song"
    assert best(wanted, []) == (None, 0.0)
