"""Запуск медленных функций (сеть) в фоне, чтобы окно не зависало.

Если вызвать поиск или yt-dlp прямо в обработчике кнопки, главный поток
Qt будет занят 1–5 секунд: окно перестанет перерисовываться и реагировать.
Поэтому функцию выполняет поток из QThreadPool, а результат возвращается
в главный поток тем же приёмом, что и в bridge.py, — через Qt-сигнал.
"""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self.fn = fn
        self.signals = signals

    def run(self) -> None:  # выполняется в фоновом потоке
        try:
            result = self.fn()
        except Exception as err:  # любую ошибку показываем пользователю
            self._emit(self.signals.failed, f"{type(err).__name__}: {err}")
        else:
            self._emit(self.signals.done, result)

    @staticmethod
    def _emit(signal, value) -> None:
        try:
            signal.emit(value)
        except RuntimeError:
            # Окно закрыли, пока задача работала (например, грузилась ссылка
            # на следующий трек), и Qt уже удалил объект сигналов. Результат
            # никому не нужен — просто выбрасываем.
            pass


# Объекты сигналов должны жить, пока результат не дойдёт до главного потока.
_alive: set[_Signals] = set()


def run_in_background(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None],
    on_error: Callable[[str], None],
) -> None:
    """Выполнить fn() в фоне; on_done/on_error вызовутся в главном потоке."""
    signals = _Signals()  # создаём в главном потоке — туда и придут сигналы
    signals.done.connect(on_done)
    signals.failed.connect(on_error)
    signals.done.connect(lambda _: _alive.discard(signals))
    signals.failed.connect(lambda _: _alive.discard(signals))
    _alive.add(signals)
    QThreadPool.globalInstance().start(_Task(fn, signals))
