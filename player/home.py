"""Главная: последняя загруженная страница каждой площадки — на диске.

SoundCloud собирает главную секунды четыре. Чтобы вкладка не открывалась пустой,
сразу показываем прошлую, а свежую подгружаем в фоне. Общее для ПК и телефона;
где хранить, решает вызывающий: get(key) и set(key, value), как в support.py.
"""
from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any, Callable

from .sources import BrowseItem, HomePage, HomeRow, Track

FORMAT = 2          # поменялось, что кладём в страницу, — +1: сохранённая раньше не покажется
FRESH = 30 * 60.0   # моложе получаса — при открытии вкладки не перезагружаем


def page_dict(page: HomePage) -> dict:
    return asdict(page)


def _track(data: dict | None) -> Track | None:
    if not data:
        return None
    return Track(**{**data, "artists": tuple((name, ref) for name, ref in data.get("artists") or ())})


def page_from(data: dict) -> HomePage:
    return HomePage(
        data["source"],
        [HomeRow(row["title"], [BrowseItem(**{**item, "track": _track(item.get("track"))}) for item in row["items"]])
         for row in data["rows"]],
        [(text, param) for text, param in data.get("chips") or []],
        bool(data.get("personal")))


class HomeCache:
    def __init__(self, get: Callable[[str], Any], set: Callable[[str, Any], None]) -> None:
        self._get, self._set = get, set

    def load(self, source: str) -> tuple[HomePage, float] | None:
        """(страница, её возраст в секундах) или None."""
        saved = self._get(f"home_{source}")
        try:
            if saved["format"] != FORMAT:
                return None
            age = time.time() - float(saved["at"])
            return page_from(saved["page"]), age if age >= 0 else FRESH  # часы перевели назад — пусть обновится
        except (TypeError, KeyError, ValueError):
            return None  # ещё не загружали или запись от другой версии плеера

    def save(self, page: HomePage) -> None:
        if page.rows:
            self._set(f"home_{page.source}", {"format": FORMAT, "at": time.time(), "page": page_dict(page)})

    def drop(self, source: str) -> None:
        """Вошли, вышли или сменили аккаунт: прежняя главная — чужая."""
        self._set(f"home_{source}", None)
