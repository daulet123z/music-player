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
VERSION = 2   # правила подбора поменялись так, что старые ответы могут быть неверны, — +1
DOUBT = 0.8   # ниже — стоит поискать ещё и на другой площадке
SAME_UNDER_OTHER_NAME = 0.74   # на крайний случай: всё остальное, что подошло, — лучше
SURE = 0.93   # а от этой — и искать дальше незачем

# Приписки, которые меняют саму запись. Слева — как ищем, справа — чем считаем.
_VERSIONS = {
    "live": r"live|концерт\w*|вживую", "remix": r"(?:re)?mix|ремикс|rework|bootleg|vip", "slowed": r"slowed|slow(?:ed)?\s*down|замедлен\w*",
    "sped": r"sped\s*up|speed\s*up|nightcore|ускорен\w*", "cover": r"cover|кавер", "karaoke": r"karaoke|караоке",
    "instrumental": r"instrumental|инструментал\w*|минус|минусовка", "acoustic": r"acoustic|unplugged|акусти\w*", "8d": r"8d", "demo": r"demo|демо",
    "acapella": r"a\s?cappella|acapella|акапелла", "reverb": r"reverb",
    "copy": r"8[\s-]?bit|chiptune|emulation|tribute|made (?:popular|famous) by|originally performed|in the style of|"
            r"lullaby|music box|chipmunks?|workout|mashup|мэшап|reaction|parody|пародия",
}
# Слова, которые в названии ничего не меняют.
_NEUTRAL = set("""the a an and feat ft featuring with prod by from remaster remastered version edit mix single album original
radio stereo mono deluxe bonus track official video audio music lyric lyrics clip hd hq 4k visualizer visualiser full song
explicit clean текст ofitsialnyi video klip audio premera premiera klipa tekst pesni ofitsialnoe i s feat""".split())
# «Original Mix», «Radio Mix», «Extended Mix» — не ремикс чужой рукой, а та же песня.
_SAME_MIX = re.compile(r"\b(?:original|radio|album|single|main|stereo|mono)\s+(?:mix|edit|version)\b", re.IGNORECASE)
_BRACKETS = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_AFTER_DASH = re.compile(r"\s+[-–—]\s+(?=[^-–—]*\b(?:remaster\w*|version|edit|mix|remix|live|mono|stereo|deluxe|bonus|from|single|"
                         r"acoustic|feat|ft|ремастер\w*|версия|slowed|sped|demo|instrumental)\b).*$", re.IGNORECASE)
_FEAT = re.compile(r"\s+(?:feat|ft|featuring|при\s+уч)\b\.?.*$", re.IGNORECASE)

_LATIN = dict(zip("абвгдеёжзийклмнопрстуфхцчшщъыьэюяәғқңөұүһі",
                  ("a b v g d e e zh z i i k l m n o p r s t u f h ts ch sh sh _ y _ e yu ya a g k n o u u h i").split()))

_LETTERS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "æ": "ae", "œ": "oe", "ı": "i"})   # NFKD их не раскладывает


def _plain(text: str) -> str:
    """Нижний регистр, без ударений, кириллица — латиницей: «Кино» == «Kino»."""
    text = "".join(_LATIN.get(c, c) for c in text.casefold()).replace("_", "").translate(_LETTERS)
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", text.replace("&", " and ").replace("'", "").replace("’", "").replace("$", "s")).strip()


def _title(text: str) -> str:
    """Название без приписок. Если кроме приписки ничего нет — как было."""
    core = _FEAT.sub("", _AFTER_DASH.sub("", _BRACKETS.sub("", text)))
    return _plain(core) or _plain(text)


def _versions(text: str) -> set[str]:
    text = _SAME_MIX.sub(" ", unicodedata.normalize("NFKC", text))   # NFKC: «𝐬𝐥𝐨𝐰𝐞𝐝» — тоже slowed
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


def _cyrillic(track: Track) -> bool:
    return bool(re.search("[а-яё]", track.artist, re.IGNORECASE))


def _artist(wanted: Track, found: Track) -> float:
    """Есть ли среди исполнителей общий. «Don Lore V» — не «Don Omar»: чужие перепевки
    любят похожие имена, поэтому строго. Мягче — только между кириллицей и латиницей."""
    close = 0.6 if _cyrillic(wanted) != _cyrillic(found) else 0.85
    value = 0.0
    for a in _names(wanted):
        for b in _names(found):
            one, two = set(a.split()), set(b.split())
            if a == b or a.replace(" ", "") == b.replace(" ", ""):
                return 1.0
            if one <= two or two <= one:   # «The Weeknd» и «Weeknd», «Queen Official»
                value = max(value, 0.95)
            else:
                ratio = _alike(a, b)
                # Почти то же имя («Micheal Bubble») — может быть и подделка: пусть настоящий, если есть, победит.
                value = max(value, 0.7 if ratio >= close else 0.0)
    return value


def _extra(title: str, known: str) -> int:
    """Сколько в названии слов, которых нет среди известных: «(8-Bit … Emulation)», «(Festival Extended)»."""
    familiar = set(known.split()) | _NEUTRAL
    return sum(1 for word in set(_plain(title).split()) if word not in familiar)


def _same_length_and_title(wanted: Track, found: Track) -> bool:
    """Та же запись под чужим именем: у мемов, slowed и фонка это сплошь и рядом. Верим, только если
    совпали длина (до секунды) и всё название, а оно не из одного-двух слов: «Drowning» есть у каждого."""
    a, b = _plain(wanted.title), _plain(found.title)
    return bool(wanted.duration and found.duration and abs(wanted.duration - found.duration) <= 1.5
                and len(a.split()) >= 3 and _alike(a, b) >= 0.95 and _versions(wanted.title) == _versions(found.title))


def song_key(track: Track) -> tuple[str, str]:
    """Одна и та же песня на разных площадках и в разных написаниях — один ключ."""
    names = _names(track)
    return _title(track.title), names[0] if names else ""


def score(wanted: Track, found: Track) -> float:
    """0…1: насколько found — та же запись, что wanted."""
    # И без приписок, и целиком: «Песенка - Уточнение» и «Песенка (Уточнение)» — одно и то же.
    title = max(_alike(_title(wanted.title), _title(found.title)), _alike(_plain(wanted.title), _plain(found.title)))
    artist = _artist(wanted, found)
    names = _names(wanted)
    uploaded = found.kind == "video" or found.source == "soundcloud"   # выложить мог кто угодно
    if uploaded and artist < 0.85:
        # Перезалив: «Исполнитель - Песня» на чужом канале. Не у «песен» из каталога: там чужой
        # исполнитель с именем настоящего в названии — это караоке, 8-бит или трибьют.
        whole, core = f" {_plain(found.title)} ", _title(wanted.title)
        if core and f" {core} " in whole and any(f" {n} " in whole for n in names):
            title, artist = 1.0, 0.9
    if not artist and _same_length_and_title(wanted, found):
        return SAME_UNDER_OTHER_NAME
    if title < 0.87 or not artist:   # строго: «Sen emes» и «Men emes» — разные песни (0.86)
        return min(title, artist) * 0.7   # другая песня или другой исполнитель — длина не спасёт
    if wanted.duration and found.duration:
        gap = abs(wanted.duration - found.duration)
        length = 1.0 if gap <= 3 else 0.8 if gap <= 7 else 0.45 if gap <= 15 else 0.1 if gap <= 40 else -0.6
    else:
        length = 0.5
    result = 0.45 * title + 0.35 * artist + 0.2 * length
    if _versions(wanted.title) != _versions(found.title):
        result -= 0.3
    elif _versions(f"{wanted.title} {wanted.album}") != _versions(f"{found.title} {found.album}"):
        result -= 0.12   # сама песня без приписки, но она с альбома ремиксов или с концерта
    ours = " ".join((_plain(wanted.title), _plain(wanted.artist), _plain(found.artist)))
    theirs = " ".join((_plain(found.title), _plain(found.artist), _plain(wanted.artist)))
    result -= min(0.2, 0.04 * (_extra(found.title, ours) + _extra(wanted.title, theirs)))
    if wanted.album and _plain(wanted.album) == _plain(found.album):
        result += 0.02
    return max(0.0, result - (0.03 if uploaded else 0.0))   # при равных — запись, а не клип


def queries(track: Track) -> list[str]:
    """Чем искать: сначала как есть; не нашлось — короче (длинный запрос сбивает поиск), потом одним названием."""
    first = track.artists[0][0] if track.artists else track.artist
    core = _FEAT.sub("", _AFTER_DASH.sub("", _BRACKETS.sub("", track.title))).strip() or track.title
    return list(dict.fromkeys((f"{track.artist} {track.title}".strip(), f"{first} {core}".strip(), track.title)))


def best(wanted: Track, candidates: list[Track]) -> tuple[Track | None, float]:
    """Самый похожий из найденных и его оценка. При равных — кто выше в выдаче."""
    scored = [(score(wanted, c), -i, c) for i, c in enumerate(candidates)]
    if not scored:
        return None, 0.0
    value, _, track = max(scored, key=lambda x: x[:2])
    return track, value
