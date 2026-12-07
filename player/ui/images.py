"""Загрузка обложек из сети с кэшем.

Почему QNetworkAccessManager, а не requests в фоновом потоке (как поиск):
QNetworkAccessManager асинхронный САМ по себе — запрос уходит, а ответ
приходит сигналом finished прямо в главный поток, когда данные готовы.
Никаких потоков и мостов не нужно, окно не зависает. Для поиска так не
выйдет: ytmusicapi и yt-dlp — обычный блокирующий Python-код.

Два уровня кэша:
  в памяти   — словарь url -> QPixmap, мгновенно, живёт до закрытия;
  на диске   — QNetworkDiskCache, переживает перезапуск (до 100 МБ).
"""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QObject, QStandardPaths, QUrl, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache, QNetworkReply, QNetworkRequest

from ..sources.soundcloud import artwork

_SIZE_IN_URL = re.compile(r"=w\d+-h\d+")


def sized(url: str, px: int) -> str:
    """Ссылки googleusercontent содержат размер (=w120-h120...) — сервер сам
    отдаст картинку нужного размера. Для иконки списка незачем качать 544px,
    а для большой обложки 120px будет мыльной."""
    if "sndcdn.com" in url:  # у SoundCloud размер — в имени файла (-t500x500.jpg)
        return artwork(url, px)
    return _SIZE_IN_URL.sub(f"=w{px}-h{px}", url, count=1)


def square(pixmap: QPixmap) -> QPixmap:
    """Обрезать по центру до квадрата: кадры видео 16:9, а обложки квадратные —
    в списке всё должно выглядеть одинаково."""
    side = min(pixmap.width(), pixmap.height())
    x = (pixmap.width() - side) // 2
    y = (pixmap.height() - side) // 2
    return pixmap.copy(x, y, side, side)


class ImageLoader(QObject):
    def __init__(self) -> None:
        super().__init__()
        self._net = QNetworkAccessManager(self)
        cache = QNetworkDiskCache(self)
        cache_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        cache.setCacheDirectory(f"{cache_dir}/images")
        cache.setMaximumCacheSize(100 * 1024 * 1024)
        self._net.setCache(cache)
        self._memory: dict[str, QPixmap] = {}
        # url -> кто ждёт эту картинку. Если одна обложка нужна в поиске и в
        # очереди одновременно, качаем её один раз.
        self._waiting: dict[str, list[Callable[[QPixmap], None]]] = {}

    def cached(self, url: str) -> QPixmap | None:
        return self._memory.get(url)

    def load(self, url: str, callback: Callable[[QPixmap], None]) -> None:
        """Вызвать callback(pixmap) в главном потоке, когда картинка будет готова.
        Если уже в памяти — сразу. При ошибке callback не вызывается."""
        if not url:
            return
        if url in self._memory:
            callback(self._memory[url])
            return
        if url in self._waiting:
            self._waiting[url].append(callback)
            return
        self._waiting[url] = [callback]

        request = QNetworkRequest(QUrl(url))
        # Брать с диска, если есть, даже если сервер считает копию устаревшей:
        # обложки трека не меняются.
        request.setAttribute(
            QNetworkRequest.Attribute.CacheLoadControlAttribute,
            QNetworkRequest.CacheLoadControl.PreferCache,
        )
        reply = self._net.get(request)
        reply.finished.connect(lambda: self._on_finished(url, reply))

    def _on_finished(self, url: str, reply: QNetworkReply) -> None:
        callbacks = self._waiting.pop(url, [])
        pixmap = QPixmap()
        ok = reply.error() == QNetworkReply.NetworkError.NoError and pixmap.loadFromData(reply.readAll())
        reply.deleteLater()  # ответ — Qt-объект, освобождаем явно
        if not ok:
            return
        pixmap = square(pixmap)
        self._memory[url] = pixmap
        for callback in callbacks:
            callback(pixmap)


def scaled(pixmap: QPixmap, px: int) -> QPixmap:
    return pixmap.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
