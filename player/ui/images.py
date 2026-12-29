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
from collections import OrderedDict
from typing import Callable

from PySide6.QtCore import QObject, QStandardPaths, QUrl, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache, QNetworkReply, QNetworkRequest

from ..sources.soundcloud import artwork

_SIZE_IN_URL = re.compile(r"=w\d+-h\d+")
_SPOTIFY_COVER = re.compile(r"(/ab67616d)(?:00004851|00001e02|0000b273)")   # только обложки альбомов


def sized(url: str, px: int) -> str:
    """Ссылки googleusercontent содержат размер (=w120-h120...) — сервер сам
    отдаст картинку нужного размера. Для иконки списка незачем качать 544px,
    а для большой обложки 120px будет мыльной."""
    if "sndcdn.com" in url:  # у SoundCloud размер — в имени файла (-t500x500.jpg)
        return artwork(url, px)
    if "i.scdn.co/image/" in url:  # у Spotify размер — в середине имени; есть 64, 300 и 640
        size = "00004851" if px <= 120 else "00001e02" if px <= 300 else "0000b273"
        return _SPOTIFY_COVER.sub(rf"\g<1>{size}", url, count=1)
    return _SIZE_IN_URL.sub(f"=w{px}-h{px}", url, count=1)


_YOUTUBE_FRAME = re.compile(r"^https?://i\.ytimg\.com/vi(?:_webp)?/([\w-]+)/")


def large_covers(url: str) -> list[str]:
    """Адреса крупной обложки, от лучшей к запасной (1280×720 есть не у каждого видео)."""
    if not url:
        return []
    frame = _YOUTUBE_FRAME.match(url)
    if frame:
        base = f"https://i.ytimg.com/vi/{frame.group(1)}"
        return [f"{base}/hq720.jpg", f"{base}/sddefault.jpg", url]
    return list(dict.fromkeys((sized(url, 1200), url)))


def square(pixmap: QPixmap) -> QPixmap:
    """Обрезать по центру до квадрата: кадры видео 16:9, а обложки квадратные —
    в списке всё должно выглядеть одинаково."""
    side = min(pixmap.width(), pixmap.height())
    x = (pixmap.width() - side) // 2
    y = (pixmap.height() - side) // 2
    return pixmap.copy(x, y, side, side)


MEMORY_LIMIT = 100 * 1024 * 1024   # байты распакованных картинок


def _size(pixmap: QPixmap) -> int:
    return pixmap.width() * pixmap.height() * 4


class ImageLoader(QObject):
    def __init__(self) -> None:
        super().__init__()
        self._net = QNetworkAccessManager(self)
        cache = QNetworkDiskCache(self)
        cache_dir = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        cache.setCacheDirectory(f"{cache_dir}/images")
        cache.setMaximumCacheSize(100 * 1024 * 1024)
        self._net.setCache(cache)
        self._memory: OrderedDict[str, QPixmap] = OrderedDict()   # недавние — в конце
        self._bytes = 0
        # url -> кто ждёт эту картинку. Если одна обложка нужна в поиске и в
        # очереди одновременно, качаем её один раз.
        self._waiting: dict[str, list[Callable[[QPixmap], None]]] = {}
        self._large: tuple[str, QPixmap] | None = None  # крупная — только последняя: они тяжёлые

    def cached(self, url: str) -> QPixmap | None:
        if url in self._memory:
            self._memory.move_to_end(url)
        return self._memory.get(url)

    def load(self, url: str, callback: Callable[[QPixmap], None]) -> None:
        """Вызвать callback(pixmap) в главном потоке, когда картинка будет готова.
        Если уже в памяти — сразу. При ошибке callback не вызывается."""
        if not url:
            return
        if (ready := self.cached(url)) is not None:
            callback(ready)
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

    def load_large(self, url: str, callback: Callable[[QPixmap], None]) -> None:
        """Крупная обложка целиком (без обрезки до квадрата) — для большого экрана песни."""
        if self._large and self._large[0] == url:
            callback(self._large[1])
            return

        def attempt(urls: list[str]) -> None:
            if not urls:
                return
            request = QNetworkRequest(QUrl(urls[0]))
            request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute,
                                 QNetworkRequest.CacheLoadControl.PreferCache)
            reply = self._net.get(request)

            def finished() -> None:
                pixmap = QPixmap()
                ok = reply.error() == QNetworkReply.NetworkError.NoError and pixmap.loadFromData(reply.readAll())
                reply.deleteLater()
                if ok:
                    self._large = (url, pixmap)
                    callback(pixmap)
                else:
                    attempt(urls[1:])  # такого размера нет — берём запасной
            reply.finished.connect(finished)
        attempt(large_covers(url))

    def _on_finished(self, url: str, reply: QNetworkReply) -> None:
        callbacks = self._waiting.pop(url, [])
        pixmap = QPixmap()
        ok = reply.error() == QNetworkReply.NetworkError.NoError and pixmap.loadFromData(reply.readAll())
        reply.deleteLater()  # ответ — Qt-объект, освобождаем явно
        if not ok:
            return
        pixmap = square(pixmap)
        self._memory[url] = pixmap
        self._bytes += _size(pixmap)
        while self._bytes > MEMORY_LIMIT and len(self._memory) > 1:   # давние — есть на диске
            self._bytes -= _size(self._memory.popitem(last=False)[1])
        for callback in callbacks:
            callback(pixmap)


def scaled(pixmap: QPixmap, px: int) -> QPixmap:
    return pixmap.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
