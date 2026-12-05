"""Общий интерфейс источника музыки.

Плеер не знает, откуда берутся треки (диск, YouTube, сервер...).
Он работает только с Track и Source. Новый источник = новый класс-наследник Source,
плеер при этом не меняется.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Track:
    """Описание трека, понятное плееру.

    uri — то, что можно отдать движку воспроизведения: путь к файлу или URL.
    title — пока просто имя файла; на этапе 4 сюда придут теги.
    """
    uri: str
    title: str


class Source(ABC):
    """Источник треков."""

    @abstractmethod
    def get_track(self, ref: str) -> Track:
        """Превратить «ссылку» источника (путь, id и т.п.) в Track."""
