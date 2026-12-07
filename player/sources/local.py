"""Источник: локальные файлы на диске."""
from __future__ import annotations

from pathlib import Path

from .base import Source, Stream, Track

AUDIO_EXTENSIONS = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aac", ".wav", ".wma"}


class LocalFileSource(Source):
    name = "local"

    def get_track(self, ref: str) -> Track:
        path = Path(ref).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Файл не найден: {path}")
        if path.suffix.lower() not in AUDIO_EXTENSIONS:
            raise ValueError(f"Неподдерживаемое расширение: {path.suffix}")
        return Track(source=self.name, id=str(path), title=path.stem)

    def resolve(self, track: Track, video: bool = False) -> Stream:  # видео с диска пока не показываем
        return Stream(uri=track.id)  # для файла «поток» — это просто путь
