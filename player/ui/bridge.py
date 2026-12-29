"""Мост между потоком mpv и главным потоком Qt.

Проблема: mpv вызывает наши callback'и из своего потока, а виджеты Qt
можно трогать ТОЛЬКО из главного (GUI) потока — иначе случайные падения.

Решение: callback лишь «испускает» Qt-сигнал (emit). Qt видит, что сигнал
отправлен из чужого потока, кладёт его в очередь событий главного потока,
и подключённые слоты выполняются уже там. Это стандартный приём Qt
(queued connection), он работает автоматически.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..engine import Engine


class EngineBridge(QObject):
    position_changed = Signal(float, int)   # секунды и номер файла (Engine.serial)
    duration_changed = Signal(float)   # секунды (0, если неизвестно)
    pause_changed = Signal(bool)
    volume_changed = Signal(float)
    idle_changed = Signal(bool)
    track_ended = Signal(str)          # "eof", "error" или "audio"

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        # mpv присылает None, когда файла нет (ещё не открыт или доиграл).
        # Такие значения не пересылаем: пусть окно показывает последний трек,
        # а не «00:00 / 00:00». Да и Signal(float) не принимает None.
        engine.on_position(lambda v: v is not None and self.position_changed.emit(v, engine.serial))
        engine.on_duration(lambda v: v is not None and self.duration_changed.emit(v))
        engine.on_pause(lambda v: self.pause_changed.emit(bool(v)))
        engine.on_volume(lambda v: self.volume_changed.emit(v or 0.0))
        engine.on_idle(lambda v: self.idle_changed.emit(bool(v)))
        engine.on_track_end(self.track_ended.emit)
