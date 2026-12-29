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

import shutil
import sqlite3
from collections import deque
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from ..library import Library
from ..net import online
from ..sources import Source, Track
from .tasks import run_in_background


QUEUE = "download_queue"             # настройка: что осталось скачать
SPARE_DISK = 300 * 1024 * 1024       # меньше — не качаем: место нужнее самой Windows
OFFLINE_POLL_MS = 15_000


class DownloadManager(QObject):
    changed = Signal()                 # состав скачанного изменился — обновить значки
    status = Signal(str)               # строка для панели состояния ("" — нечего показывать)
    _progress = Signal(object, float)  # из фонового потока: (трек, 0..1)

    def __init__(self, sources: dict[str, Source], library: Library, folder: Path) -> None:
        super().__init__()
        self.sources = sources
        self.library = library
        self.folder = folder
        # Что не успело скачаться в прошлый раз — продолжит resume().
        self._waiting: deque[Track] = deque(
            Track(**{**d, "artists": tuple(tuple(a) for a in d.get("artists") or ())}) for d in library.get_setting(QUEUE) or ())
        self._current: Track | None = None
        self._cancelled: Track | None = None   # начатую бросаем, как только она об этом узнает
        self._closed = False
        self._percent = -1
        self._batch_total = len(self._waiting)  # сколько поставили в очередь с тех пор, как она опустела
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
        return bool(self._pending())

    def is_pending(self, track: Track) -> bool:
        return track == self._current or track in self._waiting

    # --- Скачать ----------------------------------------------------------------

    def enqueue(self, tracks: list[Track]) -> int:
        """Поставить в очередь то, что ещё не скачано и не стоит в ней. Вернуть сколько."""
        downloaded = self.library.downloaded_keys()
        self.library.downloads_moved(self.folder)   # файлы могли стереть в проводнике
        if (left := self.library.downloaded_keys()) != downloaded:
            downloaded = left
            self.changed.emit()
        known = downloaded | {(t.source, t.id) for t in self._pending()}
        added = 0
        for track in tracks:
            key = (track.source, track.id)
            if key in known or not self.can_download(track):
                continue
            known.add(key)
            self._waiting.append(track)
            added += 1
        self._batch_total += added
        if added:
            self._save()
        if added and self._current is None:
            self._start_next()
        self._emit_status()
        return added

    def _pending(self) -> list[Track]:
        current = [self._current] if self._current and self._cancelled is not self._current else []
        return current + list(self._waiting)

    def _save(self) -> None:
        """Очередь переживает выход из плеера."""
        try:
            self.library.set_setting(QUEUE, [asdict(t) for t in self._pending()])
        except sqlite3.Error as err:
            print(f"Очередь скачивания не сохранена: {err}")

    def resume(self) -> None:
        """Продолжить то, что не успело скачаться в прошлый раз."""
        if self._waiting and self._current is None and not self._closed:
            self._start_next()

    def close(self) -> None:
        self._closed = True

    def _start_next(self) -> None:
        self._current = None
        if self._waiting and self._disk_full():
            left = len(self._waiting)
            self._waiting.clear()
            self._save()
            self._batch_total = self._batch_done = 0
            self._failed.clear()
            self.status.emit(f"На диске мало места — не скачано песен: {left}")
            return
        if not self._waiting:
            self._save()
            self._report_batch()
            return
        self._current = self._waiting.popleft()
        self._save()
        self._download(self._current)

    def _disk_full(self) -> bool:
        folder = self.folder
        while not folder.exists() and folder != folder.parent:
            folder = folder.parent
        try:
            return shutil.disk_usage(folder).free < SPARE_DISK
        except OSError:
            return False

    def _download(self, track: Track) -> None:
        self._percent = -1
        self._emit_status()
        source = self.sources[track.source]

        # Вызывается из фонового потока — передаём через сигнал.
        def report(fraction: float) -> None:
            if self._cancelled is track:
                raise RuntimeError("отменено")   # другого способа остановить yt-dlp нет
            self._progress.emit(track, fraction)
        run_in_background(lambda: source.download(track, self.folder, report),
                          lambda path: self._on_done(track, path),
                          lambda error: self._on_failed(track, error))

    def _on_progress(self, track: Track, fraction: float) -> None:
        percent = int(fraction * 100)
        if track == self._current and percent != self._percent:  # не перерисовываем на каждый килобайт
            self._percent = percent
            self._emit_status()

    def _on_done(self, track: Track, path: Path) -> None:
        if self._closed:
            return
        if self._cancelled is track:   # успела докачаться
            self._delete_file(path)
            self._drop_cancelled(track)
            return
        try:
            self.library.save_download(track, path, path.stat().st_size)
        except (sqlite3.Error, OSError) as err:
            self._delete_file(path)
            self._failed_for_good(track, str(err))
            return
        self._batch_done += 1
        self.changed.emit()
        self._start_next()

    def _on_failed(self, track: Track, error: str) -> None:
        if self._closed:
            return
        if self._cancelled is track:
            self._drop_cancelled(track)
            return
        # Песня виновата или пропала сеть? Без сети «не удалась» бы вся очередь.
        run_in_background(online, lambda ok: self._on_checked(track, error, ok), lambda _: self._on_checked(track, error, True))

    def _on_checked(self, track: Track, error: str, ok: bool) -> None:
        if self._closed or self._current is not track:
            return
        if self._cancelled is track:
            self._drop_cancelled(track)
        elif ok:
            self._failed_for_good(track, error)
        else:
            self.status.emit(f"Нет интернета — докачаю, когда появится (осталось: {len(self._pending())})")
            QTimer.singleShot(OFFLINE_POLL_MS, lambda: self._poll(track))

    def _poll(self, track: Track) -> None:
        if self._closed or self._current is not track:
            return
        run_in_background(online, lambda ok: self._on_polled(track, ok), lambda _: self._on_polled(track, False))

    def _on_polled(self, track: Track, ok: bool) -> None:
        if ok and not self._closed and self._current is track and self._cancelled is not track:
            self._download(track)
        else:
            self._on_checked(track, "", False)

    def _failed_for_good(self, track: Track, error: str) -> None:
        self._failed.append(f"{track.title}: {error}")
        self._batch_done += 1
        self._start_next()

    # --- Отменить ---------------------------------------------------------------

    def cancel_all(self) -> int:
        """Остановить скачивание: ждущие убрать, начатую бросить. Вернуть, сколько не скачано."""
        left = len(self._pending())
        self._waiting.clear()
        self._cancelled = self._current
        self._batch_total = self._batch_done = 0
        self._failed.clear()
        self._save()
        if left:
            self.status.emit("")
        return left

    def _drop_cancelled(self, track: Track) -> None:
        self._cancelled = None
        self.delete_parts()
        self._start_next()

    def delete_parts(self) -> None:
        """Стереть обрывки. Качаем по одной песне, так что ничьих нужных среди них нет."""
        if self._current is not None and self._cancelled is self._current:
            return   # ещё останавливается — сотрём, когда остановится
        for part in list(self.folder.rglob("*")) if self.folder.exists() else ():
            if ".part" in part.name or part.name.endswith(".ytdl"):
                self._delete_file(part)

    def _emit_status(self) -> None:
        if self._current is None or self._cancelled is self._current:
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
        drop = {(t.source, t.id) for t in tracks}
        waiting = [t for t in self._waiting if (t.source, t.id) not in drop]
        if len(waiting) != len(self._waiting):
            self._batch_total -= len(self._waiting) - len(waiting)
            self._waiting = deque(waiting)
            self._save()
        paths = self.library.forget_downloads(tracks)
        for path in paths:
            self._delete_file(path)
        if paths:
            self.changed.emit()
        self._emit_status()
        return len(paths)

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
