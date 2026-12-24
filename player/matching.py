"""Та же песня на другой площадке: по названию, исполнителям и длине.

Нужно для Spotify: плейлисты оттуда, а звук — из YouTube Music. Площадки пишут
одно и то же по-разному («Song - Remastered 2011», «Song (feat. X)», «Кино» и
«Kino»), поэтому сравниваем не строки, а слова — без регистра, ударений и
приписок. А вот «live», «slowed», «remix» — это другая запись: если такая
приписка есть только с одной стороны, песня не та.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from .sources.base import Track

GOOD = 0.72   # от этой оценки считаем, что песня та самая

# Приписки, которые меняют саму запись. Слева — как ищем, справа — чем считаем.
_VERSIONS = {
    "live": r"live|концерт\w*|вживую", "remix": r"(?:re)?mix|ремикс|rework|bootleg|vip", "slowed": r"slowed|slow(?:ed)?\s*down|замедлен\w*",
    "sped": r"sped\s*up|speed\s*up|nightcore|ускорен\w*", "cover": r"cover|кавер", "karaoke": r"karaoke|караоке",
    "instrumental": r"instrumental|инструментал\w*|минус|минусовка", "acoustic": r"acoustic|unplugged|акусти\w*", "8d": r"8d", "demo": r"demo|демо",
    "acapella": r"a\s?cappella|acapella|акапелла", "reverb": r"reverb",
}
# «Original Mix», «Radio Mix», «Extended Mix» — не ремикс чужой рукой, а та же песня.
_SAME_MIX = re.compile(r"\b(?:original|radio|album|single|main|stereo|mono)\s+(?:mix|edit|version)\b", re.IGNORECASE)
_BRACKETS = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_AFTER_DASH = re.compile(r"\s+[-–—]\s+(?=[^-–—]*\b(?:remaster\w*|version|edit|mix|remix|live|mono|stereo|deluxe|bonus|from|single|"
                         r"acoustic|feat|ft|ремастер\w*|версия|slowed|sped|demo|instrumental)\b).*$", re.IGNORECASE)
_FEAT = re.compile(r"\s+(?:feat|ft|featuring|при\s+уч)\b\.?.*$", re.IGNORECASE)

_LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяәғқңөұүһі",
                  ("a b v g d e e zh z i i k l m n o p r s t u f h ts ch sh sh _ y _ e yu ya a g k n o u u h i").split()))


def _plain(text: str) -> str:
    """Нижний регистр, без ударений, кириллица — латиницей: «Кино» == «Kino»."""
    text = "".join(_LATIN.get(c, c) for c in text.casefold()).replace("_", "")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", text.replace("&", " and ").replace("'", "").replace("’", "").replace("$", "s")).strip()


def _title(text: str) -> str:
    """Название без приписок. Если кроме приписки ничего нет — как было."""
    core = _FEAT.sub("", _AFTER_DASH.sub("", _BRACKETS.sub("", text)))
    return _plain(core) or _plain(text)


def _versions(text: str) -> set[str]:
    text = _SAME_MIX.sub(" ", text)
    return {name for name, pattern in _VERSIONS.items() if re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text, re.IGNORECASE)}


def _alike(a: str, b: str) -> float:
    """0…1: насколько похожи две строки из слов (порядок слов почти не важен)."""
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()
    one, two = set(a.split()), set(b.split())
    return max(ratio, len(one & two) / max(len(one), len(two)))


def _names(track: Track) -> list[str]:
    names = [name for name, _ in track.artists] or re.split(r",\s*|\s+&\s+|\s+и\s+", track.artist)
    return [n for n in ({_plain(x): 1 for x in names if x.strip()}) if n]


def score(wanted: Track, found: Track) -> float:
    """0…1: насколько found — та же запись, что wanted."""
    title = _alike(_title(wanted.title), _title(found.title))
    names, theirs = _names(wanted), _names(found)
    artist = max((_alike(a, b) for a in names for b in theirs), default=0.0)
    whole = _plain(found.title)
    if artist < 0.8 and names and any(f" {n} " in f" {whole} " for n in names):
        # Видео с канала-перезаливщика: «Исполнитель - Песня», а исполнитель — канал.
        artist = 0.9
        core = _title(wanted.title)
        title = max(title, 1.0 if core and f" {core} " in f" {whole} " else 0.0)
    if title < 0.87 or artist < 0.6:   # строго: «Sen emes» и «Men emes» — разные песни (0.86)
        return min(title, artist) * 0.7   # другая песня или другой исполнитель — длина не спасёт
    if wanted.duration and found.duration:
        gap = abs(wanted.duration - found.duration)
        length = 1.0 if gap <= 3 else 0.8 if gap <= 7 else 0.45 if gap <= 15 else 0.1 if gap <= 40 else -0.6
    else:
        length = 0.5
    result = 0.45 * title + 0.35 * artist + 0.2 * length
    if _versions(wanted.title) != _versions(found.title):
        result -= 0.3
    return max(0.0, result - (0.03 if found.kind == "video" else 0.0))   # при равных — запись, а не клип


def best(wanted: Track, candidates: list[Track]) -> tuple[Track | None, float]:
    """Самый похожий из найденных и его оценка. При равных — кто выше в выдаче."""
    scored = [(score(wanted, c), -i, c) for i, c in enumerate(candidates)]
    if not scored:
        return None, 0.0
    value, _, track = max(scored, key=lambda x: x[:2])
    return track, value
