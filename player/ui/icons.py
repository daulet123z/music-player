"""Иконки кнопок, нарисованные кодом.

Почему не картинки и не эмодзи:
  - системные иконки Qt (SP_MediaPlay...) рассчитаны на светлую тему и на
    чёрном фоне выглядят чужеродно;
  - эмодзи ⏮ ⏯ на Windows цветные и разного размера;
  - PNG/SVG-файлы пришлось бы рисовать или брать чужие (лицензии).
Несколько фигур на QPainterPath — это 50 строк, и они чёткие на любом
масштабе экрана: рисуем сразу с учётом devicePixelRatio.

Все фигуры описаны в сетке 24×24 и масштабируются под нужный размер.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap


def _poly(*points: tuple[float, float]) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(*points[0])
    for p in points[1:]:
        path.lineTo(*p)
    path.closeSubpath()
    return path


def _play(p: QPainter) -> None:
    p.fillPath(_poly((7, 4.5), (19.5, 12), (7, 19.5)), p.brush())


def _pause(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(6, 5, 4, 14), 1, 1)
    p.drawRoundedRect(QRectF(14, 5, 4, 14), 1, 1)


def _prev(p: QPainter) -> None:
    p.drawRect(QRectF(5, 5.5, 2.4, 13))
    p.fillPath(_poly((19, 5.5), (8.5, 12), (19, 18.5)), p.brush())


def _next(p: QPainter) -> None:
    p.drawRect(QRectF(16.6, 5.5, 2.4, 13))
    p.fillPath(_poly((5, 5.5), (15.5, 12), (5, 18.5)), p.brush())


def _volume(p: QPainter) -> None:
    p.fillPath(_poly((3, 9), (7, 9), (12, 4.5), (12, 19.5), (7, 15), (3, 15)), p.brush())
    pen = QPen(p.brush().color(), 1.8)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(9, 8, 6, 8), -60 * 16, 120 * 16)    # ближняя волна
    p.drawArc(QRectF(8, 4.5, 11, 15), -60 * 16, 120 * 16)  # дальняя волна


def _queue(p: QPainter) -> None:
    for y in (6, 11, 16):
        p.drawRoundedRect(QRectF(3, y, 12, 2), 1, 1)
    p.fillPath(_poly((17, 12), (22, 15.5), (17, 19)), p.brush())


def _folder(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(3, 6)
    path.lineTo(9, 6)
    path.lineTo(11, 8)
    path.lineTo(21, 8)
    path.lineTo(21, 18.5)
    path.lineTo(3, 18.5)
    path.closeSubpath()
    p.fillPath(path, p.brush())


def _search(p: QPainter) -> None:
    pen = QPen(p.brush().color(), 2.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QRectF(4, 4, 11, 11))
    p.drawLine(QPointF(13.5, 13.5), QPointF(20, 20))


def _heart(p: QPainter) -> None:
    path = QPainterPath()
    path.moveTo(12, 20)
    path.cubicTo(5, 14.5, 2.5, 11.5, 2.5, 8.5)
    path.cubicTo(2.5, 5.5, 4.8, 3.5, 7.5, 3.5)
    path.cubicTo(9.3, 3.5, 11, 4.6, 12, 6.2)
    path.cubicTo(13, 4.6, 14.7, 3.5, 16.5, 3.5)
    path.cubicTo(19.2, 3.5, 21.5, 5.5, 21.5, 8.5)
    path.cubicTo(21.5, 11.5, 19, 14.5, 12, 20)
    p.fillPath(path, p.brush())


def _lyrics(p: QPainter) -> None:
    # Строки текста разной длины и кавычка — «слова песни».
    for y, w in ((5, 16), (10, 12), (15, 14), (20, 8)):
        p.drawRoundedRect(QRectF(3, y - 1, w, 2), 1, 1)
    p.drawEllipse(QRectF(17, 15, 4, 4))
    p.drawRect(QRectF(19.6, 8, 1.4, 9))


def _eq(p: QPainter) -> None:
    # Три вертикальных «ползунка» с ручками на разной высоте.
    for x, knob in ((5, 14), (12, 7), (19, 12)):
        p.drawRoundedRect(QRectF(x - 0.9, 3, 1.8, 18), 0.9, 0.9)
        p.drawEllipse(QRectF(x - 2.6, knob - 2.6, 5.2, 5.2))


def _pin(p: QPainter) -> None:
    # Канцелярская кнопка: шляпка, ножка-конус и игла.
    p.drawRoundedRect(QRectF(6.5, 2.5, 11, 2.6), 1.2, 1.2)
    p.fillPath(_poly((8.5, 4), (15.5, 4), (16, 10), (19, 13.5), (19, 15), (5, 15), (5, 13.5), (8, 10)), p.brush())
    p.fillPath(_poly((11.1, 14.5), (12.9, 14.5), (12.9, 20), (12, 22), (11.1, 20)), p.brush())


def _up(p: QPainter) -> None:
    p.fillPath(_poly((5, 15.5), (12, 8), (19, 15.5)), p.brush())


def _left(p: QPainter) -> None:
    p.fillPath(_poly((15.5, 5), (8, 12), (15.5, 19)), p.brush())


def _right(p: QPainter) -> None:
    p.fillPath(_poly((8.5, 5), (16, 12), (8.5, 19)), p.brush())


def _refresh(p: QPainter) -> None:
    # Почти полный круг со стрелкой на конце — «обновить».
    pen = QPen(p.brush().color(), 2.4)
    brush = p.brush()
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(4.5, 4.5, 15, 15), 40 * 16, 290 * 16)
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(_poly((20.5, 3), (20.5, 11), (12.5, 11)), brush)


def _home(p: QPainter) -> None:
    # Домик: крыша, стены и проём двери.
    p.fillPath(_poly((12, 2.5), (22, 11), (19.5, 11), (19.5, 21), (14.3, 21), (14.3, 14.5), (9.7, 14.5), (9.7, 21),
                     (4.5, 21), (4.5, 11), (2, 11)), p.brush())


def _library(p: QPainter) -> None:
    # Закладка, как у «Библиотеки» в YouTube Music.
    p.fillPath(_poly((5.5, 3), (18.5, 3), (18.5, 21.5), (12, 17), (5.5, 21.5)), p.brush())


def _down(p: QPainter) -> None:
    p.fillPath(_poly((5, 8.5), (12, 16), (19, 8.5)), p.brush())


def _headphones(p: QPainter) -> None:
    arc = QPainterPath()
    arc.moveTo(3, 13)
    arc.arcTo(QRectF(3, 3, 18, 18), 180, -180)
    arc.lineTo(18.8, 13)
    arc.arcTo(QRectF(5.2, 5.2, 13.6, 13.6), 0, 180)
    arc.closeSubpath()
    p.fillPath(arc, p.brush())
    p.drawRoundedRect(QRectF(3, 12, 5, 8.5), 1.8, 1.8)
    p.drawRoundedRect(QRectF(16, 12, 5, 8.5), 1.8, 1.8)


def _video(p: QPainter) -> None:
    # Экран со скруглёнными углами и треугольник «play» внутри (вырезан).
    screen = QPainterPath()
    screen.addRoundedRect(QRectF(2.5, 5, 19, 14), 3, 3)
    p.fillPath(screen.subtracted(_poly((10, 8.5), (16, 12), (10, 15.5))), p.brush())


def _downloaded(p: QPainter) -> None:
    # Круг со стрелкой вниз (вырезана) — как значок скачанного на сайте.
    circle = QPainterPath()
    circle.addEllipse(QRectF(2, 2, 20, 20))
    arrow = _poly((10.6, 6), (13.4, 6), (13.4, 12), (16.5, 12), (12, 17), (7.5, 12), (10.6, 12))
    p.fillPath(circle.subtracted(arrow), p.brush())


def _download(p: QPainter) -> None:
    # Стрелка вниз над «лотком» — кнопка «Скачать».
    p.fillPath(_poly((10.5, 3), (13.5, 3), (13.5, 11), (17.5, 11), (12, 16.5), (6.5, 11), (10.5, 11)), p.brush())
    p.drawRoundedRect(QRectF(4, 18.5, 16, 2.5), 1.2, 1.2)


def _link(p: QPainter) -> None:
    # Два звена цепи под 45° — «Подключения».
    pen = QPen(p.brush().color(), 2.2)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.translate(12, 12)
    p.rotate(-45)
    p.drawRoundedRect(QRectF(-9.5, -3.5, 11, 7), 3.5, 3.5)
    p.drawRoundedRect(QRectF(-1.5, -3.5, 11, 7), 3.5, 3.5)


def _mini(p: QPainter) -> None:
    # Большой экран-контур и маленькое окошко в правом нижнем углу — «мини-плеер».
    frame = QPainterPath()
    frame.addRoundedRect(QRectF(2.5, 4, 19, 16), 2.5, 2.5)
    frame = frame.subtracted(_rounded(QRectF(4.3, 5.8, 15.4, 12.4), 1.2))
    p.fillPath(frame, p.brush())
    p.drawRoundedRect(QRectF(11.5, 11.5, 8, 6), 1, 1)


def _expand(p: QPainter) -> None:
    # Две стрелки в углы — «развернуть в большое окно».
    p.fillPath(_poly((4, 4), (11, 4), (8.6, 6.4), (11.6, 9.4), (9.4, 11.6), (6.4, 8.6), (4, 11)), p.brush())
    p.fillPath(_poly((20, 20), (13, 20), (15.4, 17.6), (12.4, 14.6), (14.6, 12.4), (17.6, 15.4), (20, 13)), p.brush())


def _close(p: QPainter) -> None:
    pen = QPen(p.brush().color(), 2.2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(6, 6), QPointF(18, 18))
    p.drawLine(QPointF(18, 6), QPointF(6, 18))


def _radio(p: QPainter) -> None:
    # Точка и расходящиеся от неё дуги с двух сторон — «эфир».
    p.drawEllipse(QRectF(9.5, 9.5, 5, 5))
    pen = QPen(p.brush().color(), 2)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for r in (6, 10):
        box = QRectF(12 - r, 12 - r, 2 * r, 2 * r)
        p.drawArc(box, -45 * 16, 90 * 16)    # справа
        p.drawArc(box, 135 * 16, 90 * 16)    # слева


def _rounded(rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


SHAPES: dict[str, Callable[[QPainter], None]] = {
    "link": _link, "home": _home, "refresh": _refresh, "left": _left, "right": _right,
    "mini": _mini, "expand": _expand, "close": _close, "radio": _radio,
    "downloaded": _downloaded, "download": _download,
    "video": _video, "pin": _pin, "up": _up, "down": _down, "headphones": _headphones,
    "eq": _eq,
    "lyrics": _lyrics,
    "play": _play, "pause": _pause, "prev": _prev, "next": _next,
    "volume": _volume, "queue": _queue, "folder": _folder,
    "library": _library, "search": _search, "heart": _heart,
}


def icon(name: str, size: int = 24, color: str = "#ffffff") -> QIcon:
    ratio = QGuiApplication.primaryScreen().devicePixelRatio() if QGuiApplication.primaryScreen() else 1.0
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 24, size / 24)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    SHAPES[name](p)
    p.end()
    result = QIcon(pixmap)
    # Без этого Qt в выделенной строке списка перекрашивает иконку в цвет
    # выделения (у нас — голубой). Говорим: «выделенная выглядит так же».
    result.addPixmap(pixmap, QIcon.Mode.Selected)
    return result


def offline_cover(px: int) -> QPixmap:
    """Обложка «Скачанного»: сине-зелёный градиент и значок скачанного."""
    pixmap = QPixmap(px, px)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(QPointF(0, 0), QPointF(px, px))
    gradient.setColorAt(0, QColor("#0f9b8e"))
    gradient.setColorAt(1, QColor("#2b5ee8"))
    p.fillRect(0, 0, px, px, gradient)
    side = px * 0.42
    p.translate((px - side) / 2, (px - side) / 2)
    p.scale(side / 24, side / 24)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ffffff"))
    _downloaded(p)
    p.end()
    return pixmap


def blank_cover(px: int) -> QPixmap:
    """Плейлист без песен (или без единой обложки): тёмный квадрат и наушники."""
    pixmap = QPixmap(px, px)
    pixmap.fill(QColor("#242424"))
    p = QPainter(pixmap)
    side = round(px * 0.36)
    icon("headphones", side, "#5a5a5a").paint(p, (px - side) // 2, (px - side) // 2, side, side)
    p.end()
    return pixmap


def liked_cover(px: int) -> QPixmap:
    """Обложка «Понравившихся»: градиент и сердце, как у автоплейлиста в YTM."""
    pixmap = QPixmap(px, px)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(QPointF(0, 0), QPointF(px, px))
    gradient.setColorAt(0, QColor("#7b2ff7"))
    gradient.setColorAt(1, QColor("#e0245e"))
    p.fillRect(0, 0, px, px, gradient)
    font = p.font()
    font.setPixelSize(int(px * 0.42))
    p.setFont(font)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(0, 0, px, px), Qt.AlignmentFlag.AlignCenter, "♥")
    p.end()
    return pixmap
