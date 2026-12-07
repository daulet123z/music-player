"""Нарисовать иконку программы: assets/icon.ico (и icon.png для окна).

Запуск (один раз, результат лежит в репозитории):
    .venv\\Scripts\\python tools\\make_icon.py
Рисуем кодом, как и остальные иконки: красный круг и белый треугольник «play».
"""
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPolygonF, QRadialGradient

SIZE = 256
OUT = Path(__file__).resolve().parent.parent / "assets"


def draw() -> QImage:
    img = QImage(SIZE, SIZE, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QRadialGradient(QPointF(SIZE * 0.35, SIZE * 0.3), SIZE * 0.75)
    gradient.setColorAt(0, QColor("#ff3b30"))
    gradient.setColorAt(1, QColor("#c40000"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawEllipse(8, 8, SIZE - 16, SIZE - 16)
    p.setBrush(QColor("#ffffff"))
    s = SIZE / 24  # та же сетка 24×24, что в ui/icons.py
    p.drawPolygon(QPolygonF([QPointF(9.5 * s, 7 * s), QPointF(17.5 * s, 12 * s), QPointF(9.5 * s, 17 * s)]))
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication([])
    OUT.mkdir(exist_ok=True)
    image = draw()
    image.save(str(OUT / "icon.png"))
    assert image.save(str(OUT / "icon.ico")), "Qt не смог записать .ico"
    print("готово:", OUT)
