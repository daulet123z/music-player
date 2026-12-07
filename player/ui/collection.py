"""Шапка страницы-коллекции (плейлист, «Понравившиеся»), как в YouTube Music:

    ┌────────┐  Плейлист • YouTube Music
    │ обложка│  Название крупно
    │        │  60 треков • 3 ч 12 мин
    └────────┘  [ ▶ Играть ] [ ⇄ Перемешать ] [ … свои кнопки ]

Один виджет на обе страницы: отличаются только тексты, обложка и набор
кнопок справа — их окно добавляет через add_button.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..sources import Track
from .images import scaled
from .track_list import placeholder

COVER = 176


def total_duration(tracks: list[Track]) -> str:
    seconds = int(sum(t.duration or 0 for t in tracks))
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours:
        return f"{hours} ч {minutes} мин"
    return f"{minutes} мин"


def fmt_size(size: int) -> str:
    """Байты по-человечески: 850 КБ, 85 МБ, 1.2 ГБ."""
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f} ГБ".replace(".", ",")
    if size >= 1024 ** 2:
        return f"{size / 1024 ** 2:.0f} МБ"
    return f"{max(size // 1024, 1 if size else 0)} КБ"


def tracks_word(n: int) -> str:
    """1 трек, 2 трека, 5 треков — русские окончания."""
    if n % 10 == 1 and n % 100 != 11:
        return "трек"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return "трека"
    return "треков"


def rounded(pixmap: QPixmap, px: int, ratio: float, radius: int = 8) -> QPixmap:
    """Квадратная картинка со скруглёнными углами, чёткая на HiDPI."""
    size = round(px * ratio)
    src = scaled(pixmap, size)
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(0, 0, size, size, radius * ratio, radius * ratio)
    p.setClipPath(path)
    p.drawPixmap(0, 0, src)
    p.end()
    out.setDevicePixelRatio(ratio)
    return out


class CollectionHeader(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.cover = QLabel()
        self.cover.setFixedSize(COVER, COVER)
        self.kind = QLabel(objectName="PageKind")
        self.title = QLabel(objectName="PageTitle")
        self.title.setWordWrap(True)
        # Ignored: ширину задаёт раскладка, а не длина названия. Иначе длинное
        # название импортированного плейлиста растянуло бы окно.
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meta = QLabel(objectName="PageMeta")

        self.play_btn = QPushButton("▶  Играть", objectName="PrimaryButton")
        self.shuffle_btn = QPushButton("⇄  Перемешать", objectName="PillButton")
        for btn in (self.play_btn, self.shuffle_btn):
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._buttons = QHBoxLayout()
        self._buttons.setSpacing(8)
        self._buttons.addWidget(self.play_btn)
        self._buttons.addWidget(self.shuffle_btn)
        self._buttons.addStretch()

        text = QVBoxLayout()
        text.setSpacing(4)
        text.addStretch()
        text.addWidget(self.kind)
        text.addWidget(self.title)
        text.addWidget(self.meta)
        text.addSpacing(12)
        text.addLayout(self._buttons)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 8)
        layout.setSpacing(24)
        layout.addWidget(self.cover, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addLayout(text, stretch=1)
        self.set_cover(None)

    def add_button(self, text: str, tooltip: str = "") -> QPushButton:
        btn = QPushButton(text, objectName="PillButton")
        btn.setToolTip(tooltip)
        # Не сжиматься меньше подписи: обрезанное «Перемеш» хуже, чем чуть шире страница.
        btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._buttons.insertWidget(self._buttons.count() - 1, btn)  # перед растяжкой
        return btn

    def set_info(self, kind: str, title: str, tracks: list[Track]) -> None:
        self.kind.setText(kind)
        self.title.setText(title)
        self.title.setToolTip(title)
        # Длинные названия (у импортированных бывают на три строки) — мельче.
        self.title.setStyleSheet("font-size: 22px;" if len(title) > 40 else "")
        n = len(tracks)
        meta = f"{n} {tracks_word(n)}"
        if any(t.duration for t in tracks):
            meta += f" • {total_duration(tracks)}"
        self.meta.setText(meta)
        for btn in (self.play_btn, self.shuffle_btn):
            btn.setEnabled(n > 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_cover(self, pixmap: QPixmap | None) -> None:
        self.cover.setPixmap(rounded(pixmap or placeholder(COVER), COVER, self.devicePixelRatioF()))
