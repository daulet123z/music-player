"""Тексты песен: формат, разбор LRC и поиск по двум источникам.

Синхронный текст — это строки с временем начала: по нему подсвечивается
строка, которая звучит сейчас. Обычный — просто текст без времени.

Источники:
  YouTube Music — Source.get_lyrics: точно по id трека, но у клипов часто
                  без таймингов;
  LRCLIB        — открытая база lrclib.net, без ключа: ищет по названию,
                  исполнителю и длительности; таймингов больше.
find_lyrics опрашивает оба параллельно и берёт лучшее.

Без Qt: всё проверяется тестами (tests/test_lyrics.py).
"""
from __future__ import annotations

import bisect
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from .sources import Source, Track

LRCLIB_URL = "https://lrclib.net/api"
# Своё имя клиента без личных данных: LRCLIB просит указывать, кто к ним ходит.
USER_AGENT = "MusicPlayer/0.1 (personal desktop player)"


@dataclass(frozen=True)
class LyricLine:
    time: float | None  # секунды от начала; None — текст без таймингов
    text: str


@dataclass(frozen=True)
class Lyrics:
    lines: list[LyricLine] = field(default_factory=list)
    synced: bool = False
    source: str = ""     # «Musixmatch», «LRCLIB» — показываем мелко под текстом

    def line_at(self, seconds: float) -> int:
        """Номер строки, которая звучит в момент seconds; -1 — ещё до первой."""
        if not self.synced:
            return -1
        times = [line.time for line in self.lines]
        return bisect.bisect_right(times, seconds) - 1

    # --- В базу и обратно (JSON) ------------------------------------------------

    def to_json(self) -> str:
        return json.dumps({
            "synced": self.synced, "source": self.source,
            "lines": [[line.time, line.text] for line in self.lines],
        }, ensure_ascii=False)

    @classmethod
    def from_json(cls, data: str) -> Lyrics:
        d = json.loads(data)
        return cls([LyricLine(t, s) for t, s in d["lines"]], d["synced"], d.get("source", ""))


# --- Разбор формата LRC ------------------------------------------------------------

# [01:23.45] или [01:23] или [01:23:45] — в начале строки, может быть несколько подряд
_STAMP = re.compile(r"\[(\d+):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def parse_lrc(text: str) -> list[LyricLine]:
    """«[00:11.58] Эй, эй» -> LyricLine(11.58, "Эй, эй").

    Строка с несколькими метками ([00:10][00:50] Припев) повторяется в каждой.
    Служебные теги вроде [ar:Исполнитель] пропускаем. Результат по времени.
    """
    lines = []
    for raw in text.splitlines():
        stamps = []
        pos = 0
        while m := _STAMP.match(raw, pos):
            minutes, secs, frac = m.groups()
            fraction = int(frac) / 10 ** len(frac) if frac else 0.0
            stamps.append(int(minutes) * 60 + int(secs) + fraction)
            pos = m.end()
        if not stamps:
            continue  # [ar:...], [offset:...] и пустые строки
        words = raw[pos:].strip()
        lines += [LyricLine(t, words) for t in stamps]
    lines.sort(key=lambda line: line.time)
    return lines


def plain_lines(text: str) -> list[LyricLine]:
    return [LyricLine(None, s.strip()) for s in text.strip().splitlines()]


# --- LRCLIB -------------------------------------------------------------------------

_BRACKETS = re.compile(r"\s*[(\[][^)\]]*[)\]]")
_DASH = re.compile(r"\s+[-–—]\s+")  # « - », « – », « — » между исполнителем и песней


def split_title(title: str) -> tuple[str, str]:
    """Название клипа -> (исполнитель из названия или "", название песни):
    «Джиган - Худи (ПРЕМЬЕРА КЛИПА 2024)» -> («Джиган», «Худи»)."""
    title = _BRACKETS.sub("", title).strip()
    parts = _DASH.split(title, maxsplit=1)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else ("", title)


def clean_title(title: str) -> str:
    return split_title(title)[1]


def _lrclib(path: str, params: dict) -> object | None:
    url = f"{LRCLIB_URL}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return None  # не нашли — это нормальный ответ, а не ошибка
        raise


def _from_lrclib_record(record: dict) -> Lyrics | None:
    if record.get("syncedLyrics"):
        lines = parse_lrc(record["syncedLyrics"])
        if lines:
            return Lyrics(lines, True, "LRCLIB")
    if record.get("plainLyrics"):
        return Lyrics(plain_lines(record["plainLyrics"]), False, "LRCLIB")
    return None


def lrclib_lyrics(track: Track) -> Lyrics | None:
    artist = track.artist.split(",")[0].split("&")[0].strip()
    title_artist, song = split_title(track.title)
    if not artist and not title_artist:
        return None

    def distance(record: dict) -> float:
        if not track.duration or not record.get("duration"):
            return 0
        return abs(record["duration"] - track.duration)

    def best(results: list[dict]) -> Lyrics | None:
        # Длительность далеко (>20 с) — скорее всего другая песня или версия.
        near = sorted((r for r in results if distance(r) <= 20),
                      key=lambda r: (not r.get("syncedLyrics"), distance(r)))
        for record in near:
            if found := _from_lrclib_record(record):
                return found
        return None

    # 1) Точный запрос: LRCLIB сам сверяет длительность (±2 с).
    if artist and track.duration:
        record = _lrclib("get", {"track_name": track.title, "artist_name": artist,
                                 "duration": round(track.duration)})
        if record and (found := _from_lrclib_record(record)):
            return found
    # 2) Поиск по «очищенному» названию: у клипов и названия длиннее, и
    #    длительность отличается от студийной версии.
    if artist and (found := best(_lrclib("search", {"track_name": song, "artist_name": artist}) or [])):
        return found
    # 3) Клип залит чужим каналом («leynov192»), а исполнитель — в названии:
    #    «BUSHIDO ZHO, Scally Milano — днями и ночами». Ищем по тексту целиком.
    if title_artist:
        return best(_lrclib("search", {"q": f"{title_artist.split(',')[0]} {song}"}) or [])
    return None


# --- Выбор лучшего ---------------------------------------------------------------------

def find_lyrics(track: Track, source: Source) -> Lyrics | None:
    """Опросить источник трека и LRCLIB параллельно, вернуть лучшее:
    синхронный текст лучше обычного; при равенстве — источник трека
    (он нашёл по точному id, а не по названию)."""
    errors: list[Exception] = []

    def safe(fn):
        try:
            return fn(track)
        except Exception as err:
            errors.append(err)
            return None  # один источник упал — второй ещё может выручить

    with ThreadPoolExecutor(max_workers=2) as pool:
        own_future = pool.submit(safe, source.get_lyrics)
        lrclib_future = pool.submit(safe, lrclib_lyrics)
        own, lrclib = own_future.result(), lrclib_future.result()

    options = [x for x in (own, lrclib) if x and x.lines]
    if not options:
        if errors:
            # Не нашли, но кто-то из источников не ответил (нет сети?). Это не
            # «текста нет» — иначе окно запомнило бы пустоту на неделю.
            raise errors[0]
        return None
    return max(options, key=lambda x: x.synced)  # max берёт первый из равных — свой источник
