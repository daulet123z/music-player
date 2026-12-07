"""Скачивание треков для офлайна: очередь загрузок и удаление скачанного.

Качаем по одному треку за раз. Параллельно было бы быстрее, но YouTube
на пачку одновременных запросов с одного адреса начинает отвечать отказами,
а трек и так скачивается за ~10 с (из них ~5 — получить ссылку).

Скачивание идёт в фоновом потоке (run_in_background), прогресс оттуда
приходит в главный поток через Qt-сигнал — тот же приём, что в bridge.py.
Библиотеку (SQLite) трогаем только из главного потока: соединение с базой
нельзя использовать из чужого потока.
"""
from __future__ import annotations

from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from ..library import Library
from ..sources import Source, Track
from .tasks import run_in_background


class DownloadManager(QObject):
    changed = Signal()                 # состав скачанного изменился — обновить значки
    status = Signal(str)               # строка для панели состояния ("" — нечего показывать)
    _progress = Signal(object, float)  # из фонового потока: (трек, 0..1)

    def __init__(self, sources: dict[str, Source], library: Library, folder: Path) -> None:
        super().__init__()
        self.sources = sources
        self.library = library
        self.folder = folder
        self._waiting: deque[Track] = deque()
        self._current: Track | None = None
        self._percent = -1
        self._batch_total = 0          # сколько поставили в очередь с тех пор, как она опустела
        self._batch_done = 0
        self._failed: list[str] = []
        self.last_errors: list[str] = []  # ошибки последней пачки — для подсказки
        self._progress.connect(self._on_progress)
        self._delete_leftovers()

    # --- Что скачано ------------------------------------------------------------

    def is_downloaded(self, track: Track) -> bool:
        return (track.source, track.id) in self.library.downloaded_keys()

    def can_download(self, track: Track) -> bool:
        source = self.sources.get(track.source)
        return source is not None and source.can_download(track)

    @property
    def busy(self) -> bool:
        """Идёт скачивание (или ждёт своей очереди)."""
        return self._current is not None

    def is_pending(self, track: Track) -> bool:
        return track == self._current or track in self._waiting

    # --- Скачать ----------------------------------------------------------------

    def enqueue(self, tracks: list[Track]) -> int:
        """Поставить в очередь то, что ещё не скачано и не стоит в ней. Вернуть сколько."""
        downloaded = self.library.downloaded_keys()
        added = 0
        for track in tracks:
            if ((track.source, track.id) in downloaded or self.is_pending(track)
                    or not self.can_download(track)):
                continue
            self._waiting.append(track)
            added += 1
        self._batch_total += added
        if added and self._current is None:
            self._start_next()
        self._emit_status()
        return added

    def _start_next(self) -> None:
        if not self._waiting:
            self._current = None
            self._report_batch()
            return
        track = self._current = self._waiting.popleft()
        self._percent = -1
        self._emit_status()
        source = self.sources[track.source]
        # progress вызывается из фонового потока — передаём через сигнал.
        report = lambda fraction: self._progress.emit(track, fraction)  # noqa: E731
        run_in_background(lambda: source.download(track, self.folder, report),
                          lambda path: self._on_done(track, path),
                          lambda error: self._on_failed(track, error))

    def _on_progress(self, track: Track, fraction: float) -> None:
        percent = int(fraction * 100)
        if track == self._current and percent != self._percent:  # не перерисовываем на каждый килобайт
            self._percent = percent
            self._emit_status()

    def _on_done(self, track: Track, path: Path) -> None:
        self.library.save_download(track, path, path.stat().st_size)
        self._batch_done += 1
        self.changed.emit()
        self._start_next()

    def _on_failed(self, track: Track, error: str) -> None:
        self._failed.append(f"{track.title}: {error}")
        self._batch_done += 1
        self._start_next()

    def _emit_status(self) -> None:
        if self._current is None:
            return
        percent = f" — {self._percent}%" if self._percent >= 0 else ""
        self.status.emit(f"Скачиваю {self._batch_done + 1} из {self._batch_total}: "
                         f"{self._current.title}{percent}")

    def _report_batch(self) -> None:
        ok = self._batch_done - len(self._failed)
        if self._failed:
            text = f"Скачано {ok} из {self._batch_total}. Не удалось: {len(self._failed)} (подробности — в подсказке)"
        else:
            text = f"Скачано: {ok}" if ok else ""
        self.status.emit(text)
        self.last_errors = list(self._failed)
        self._batch_total = self._batch_done = 0
        self._failed.clear()

    # --- Удалить ----------------------------------------------------------------

    def remove(self, tracks: list[Track]) -> int:
        """Удалить скачанные файлы (и убрать из очереди загрузок). Вернуть сколько."""
        removed = 0
        for track in tracks:
            if track in self._waiting:
                self._waiting.remove(track)
                self._batch_total -= 1
            path = self.library.forget_download(track)
            if path is not None:
                self._delete_file(path)
                removed += 1
        if removed:
            self.changed.emit()
        self._emit_status()
        return removed

    def _delete_file(self, path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            # Windows не даёт удалить файл, который сейчас открыт (трек играет
            # с него). Запомним и удалим при следующем запуске.
            pending = self.library.get_setting("delete_later", [])
            self.library.set_setting("delete_later", pending + [str(path)])

    def _delete_leftovers(self) -> None:
        still = []
        for name in self.library.get_setting("delete_later", []):
            try:
                Path(name).unlink(missing_ok=True)
            except OSError:
                still.append(name)
        self.library.set_setting("delete_later", still)
