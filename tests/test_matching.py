"""Та ли это песня: Spotify -> YouTube Music."""
import pytest

from player.matching import DOUBT, GOOD, best, score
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
    (sp("Песенка о медведях - Где-то на белом свете", "Аида Ведищева", 178), yt("Песенка о медведях (Где-то на белом свете)", "Аида Ведищева", 179)),
    (sp("Vibes - TikTok Edition", "Meedas", 115), yt("Vibes (TikTok Edition)", "Meedas", 116)),
    (sp("Guts Rage - Super Slowed", "Osaphio", 196), yt("Guts Rage (super s𝐥𝐨𝐰𝐞𝐝)", "Osaphio", 197, "video")),
    (sp("Danza Kuduro", "Don Omar", 199, "Lucenzo"), yt("Don Omar, Lucenzo - Danza Kuduro", "LatinHype", 199, "video")),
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
    (sp("Drowning", "mikeeysmind", 118), yt("drowning", "vowl.", 118)),                 # имя из одного слова ничего не доказывает
    # Подделки: настоящий исполнитель — только в названии.
    (sp("Danza Kuduro", "Don Omar", 199, "Lucenzo"), yt("Danza Kuduro (8-Bit Don Omar & Lucenzo Emulation)", "8-Bit Arcade", 210)),
    (sp("Danza Kuduro", "Don Omar", 199, "Lucenzo"), yt("Danza Kuduro", "Don Lore V", 195)),
    (sp("I'm Still Standing", "Elton John", 183), yt("I'm Still Standing (Originally Performed By Elton John)", "Paris Music", 190)),
    (sp("Sway", "Michael Bublé", 188), yt("Sway (Made Famous by Michael Bublé)", "Adult Pop All-Stars", 191)),
    (sp("Forever", "Drake", 357), yt("Forever", "Drake", 60)),                          # отрывок
])
def test_another_recording(wanted, found):
    assert score(wanted, found) < GOOD


def test_same_recording_under_another_name():
    """Мемы и slowed выкладывают под чужими именами: верим точной длине и длинному названию."""
    wanted = sp("Red Sun In The Sky Phonk", "Sahel Ahmed", 135)
    other = Track("soundcloud", "sc", "Red Sun In The Sky Phonk", "Nimzo", duration=135.2)
    assert GOOD <= score(wanted, other) < DOUBT
    assert best(wanted, [other, yt("Red Sun In The Sky Phonk", "Sahel Ahmed", 141, id="own")])[0].id == "own"
    for title, seconds in (("Red Sun In The Sky Phonk", 139), ("Red Sun In The Sky Phonk (Slowed)", 135)):
        assert score(wanted, Track("soundcloud", "sc", title, "Nimzo", duration=seconds)) < GOOD


def test_soundcloud_uploader_is_not_the_artist():
    wanted = sp("Mr. Manson", "HXPETRAIN", 91)
    assert score(wanted, Track("soundcloud", "x", "hxpetrain - mr. manson", "K¡F¡R", duration=91.3)) >= DOUBT


def test_original_beats_look_alikes():
    wanted = sp("Sway", "Michael Bublé", 188)
    fake, real = yt("Sway", "Micheal Bubble", 188, id="fake"), yt("Sway", "Michael Bublé", 189, "video", "real")
    assert best(wanted, [fake, real])[0].id == "real"
    remix = Track("ytmusic", "remix", "Danza Kuduro", "Don Omar", "Danza Kuduro (Luigi Ramirez Remix)", 199)
    plain = Track("ytmusic", "plain", "Danza Kuduro", "Don Omar", "Meet The Orphans", 204)
    assert best(sp("Danza Kuduro", "Don Omar", 199), [remix, plain])[0].id == "plain"


def test_best_prefers_song_then_order():
    wanted = sp("Май", "MACAN", 157)
    clip, song, copy = yt("Май", "MACAN", 157, "video", "clip"), yt("Май", "MACAN", 157, id="song"), yt("Май", "MACAN", 157, id="copy")
    assert best(wanted, [clip, song, copy])[0].id == "song"
    assert best(wanted, []) == (None, 0.0)
