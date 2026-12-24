"""Ссылки из «Поделиться»: найти ссылку в тексте и понять, что по ней открыть.

Приложения площадок делятся по-разному: YouTube Music — голой ссылкой,
SoundCloud — фразой вида «Listen to … on #SoundCloud https://on.soundcloud.com/…».
Поэтому сначала ищем в тексте саму ссылку, потом спрашиваем площадки,
чья она (Source.open_link).
"""

from __future__ import annotations

import re
from typing import Mapping

from .sources import Link, Source

# Ссылка целиком (до пробела) или адрес без https:// — его тоже иногда копируют.
_URL = re.compile(
    r"https?://\S+"
    r"|(?:(?:www|m|music|on)\.)?(?:youtube\.com|youtu\.be|soundcloud\.com|open\.spotify\.com)/\S*",
    re.IGNORECASE,
)


class LinkError(ValueError):
    """Текст для человека: что не так со ссылкой."""


def find_url(text: str) -> str:
    """Первая ссылка в тексте; "" — ссылки нет."""
    match = _URL.search(text or "")
    if not match:
        return ""
    url = match.group(0).rstrip(".,;:!?)»\"'")  # знаки препинания после ссылки — не её часть
    return url if "://" in url else "https://" + url


def open_link(text: str, sources: Mapping[str, Source]) -> Link:
    """Что открыть по тексту «Поделиться». Может ходить в сеть — только из фона."""
    url = find_url(text)
    if not url:
        raise LinkError("В том, чем поделились, нет ссылки")
    for source in sources.values():
        link = source.open_link(url)
        if link is not None:
            return link
    raise LinkError("Это не ссылка YouTube Music, SoundCloud или Spotify")
