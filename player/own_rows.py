"""Свои ряды для главной: из любимых песен человека, а не из подборок площадки.

Нужны там, где площадка о человеке ничего не знает: Spotify строит личные
подборки по тому, что слушали у него самого, а наш плеер играет не через него.
"""
from __future__ import annotations

import random
from collections import Counter
from typing import Callable, Iterable

from .matching import song_key
from .sources.base import BrowseItem, HomeRow, Track, unique_items

ROW = 20          # карточек в ряду


def track_item(track: Track) -> BrowseItem:
    return BrowseItem("track", track.id, track.title, track.artist, track.thumbnail, track)


def top_artists(liked: list[Track], faces: Callable[[str], str] = lambda name: "") -> HomeRow:
    """Кто чаще всего встречается в любимых. faces — фото исполнителя по имени; нет — обложка его песни."""
    count: Counter[str] = Counter()
    cover: dict[str, str] = {}
    for track in liked:
        for name in {name for name, _ in track.artists if name}:
            count[name] += 1
            cover.setdefault(name, track.thumbnail)
    top = [(name, n) for name, n in count.most_common(ROW) if n > 1]   # одна песня — ещё не «твой исполнитель»
    return HomeRow("Твои исполнители", [BrowseItem("artist", "name:" + name, name, f"{n} в любимых", faces(name) or cover[name])
                                        for name, n in top])


def some_liked(liked: list[Track]) -> HomeRow:
    return HomeRow("Из любимых треков", [track_item(t) for t in random.sample(liked, min(ROW, len(liked)))])


def your_taste(liked: list[Track], similar: Iterable[list[Track]]) -> HomeRow:
    """similar — похожие на несколько любимых песен, списком на каждую. Берём по одной от каждой
    по кругу и только то, чего в любимых ещё нет (под любым написанием)."""
    known = {song_key(t) for t in liked}
    lists = [list(tracks) for tracks in similar]
    picked: list[Track] = []
    for place in range(max(map(len, lists), default=0)):
        for tracks in lists:
            if place < len(tracks) and song_key(tracks[place]) not in known:
                known.add(song_key(tracks[place]))
                picked.append(tracks[place])
    return HomeRow("Ещё в твоём вкусе", unique_items(track_item(t) for t in picked)[:ROW])
