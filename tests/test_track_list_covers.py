"""Список треков грузит обложки только для видимых строк (иначе долгий запуск)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # без настоящего окна

from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from player.sources import Track
from player.ui.track_list import TrackList

app = QApplication.instance() or QApplication([])


class FakeImages:
    def __init__(self):
        self.asked, self.memory = [], {}

    def cached(self, url):
        return self.memory.get(url)

    def load(self, url, callback):
        self.asked.append((url, callback))


def track(i, cover=None):
    return Track("ytmusic", str(i), f"Песня {i}", thumbnail=f"https://img/{cover if cover is not None else i}=w60-h60")


def test_only_visible_covers_are_loaded_and_scroll_loads_more():
    images = FakeImages()
    view = TrackList(images)
    view.resize(400, 300)
    view.show()
    view.set_tracks([track(i) for i in range(2000)])
    app.processEvents()
    first = len(images.asked)
    assert 0 < first < 60                       # не 2000

    view.scrollToBottom()
    app.processEvents()
    urls = [u for u, _ in images.asked]
    assert len(urls) > first and "https://img/1999=w120-h120" in urls

    # Пришла картинка — иконка ставится только в свои строки.
    url, callback = images.asked[-1]
    callback(QPixmap(10, 10))
    row = int(url.split("/")[-1].split("=")[0])
    assert not view.item(row).icon().isNull()


def test_same_cover_in_many_rows_is_requested_once():
    images = FakeImages()
    view = TrackList(images)
    view.resize(400, 300)
    view.show()
    view.set_tracks([track(i, cover="album") for i in range(10)])
    app.processEvents()
    assert len(images.asked) == 1
    images.asked[0][1](QPixmap(10, 10))
    assert all(not view.item(r).icon().isNull() for r in range(10))
