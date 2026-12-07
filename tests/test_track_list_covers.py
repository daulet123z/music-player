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


def test_hint_when_row_selected_and_after_hover_pause():
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    import time
    view = TrackList(FakeImages())
    view.resize(400, 300)
    view.show()
    view.set_tracks([track(i) for i in range(5)])
    hinted = []
    view.track_hinted.connect(lambda t: hinted.append(t.id))
    view.setCurrentRow(2)
    assert hinted == ["2"]                      # выделили — сразу
    pos = view.visualRect(view.model().index(4, 0)).center()
    move = QMouseEvent(QMouseEvent.Type.MouseMove, QPointF(pos), QPointF(view.viewport().mapToGlobal(pos)),
                       Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    view.mouseMoveEvent(move)
    assert hinted == ["2"]                      # мышь только пришла — ещё ждём
    end = time.time() + 2
    while time.time() < end and len(hinted) < 2:
        app.processEvents()
    assert hinted == ["2", "4"]


def test_single_row_cards_scroll_sideways_with_wheel():
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from player.sources import BrowseItem
    from player.ui.browse import ItemGrid
    grid = ItemGrid(FakeImages(), cover=100, single_row=True)
    grid.resize(300, grid.height())
    grid.show()
    grid.set_items([BrowseItem("album", str(i), f"Альбом {i}") for i in range(12)])
    app.processEvents()
    bar = grid.horizontalScrollBar()
    assert bar.maximum() > 0 and bar.value() == 0
    wheel = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    grid.wheelEvent(wheel)
    assert bar.value() > 0
