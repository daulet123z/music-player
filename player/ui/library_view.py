"""Вкладка «Библиотека»: «Понравившиеся» и все плейлисты карточками, как в YouTube Music.

Здесь только вид. Какие карточки показать и что открыть, решает окно.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ..sources import BrowseItem
from .browse import ItemGrid
from .home_view import ChipBar
from .images import ImageLoader

ALL = "all"


@dataclass(frozen=True)
class LibraryCard:
    id: str                  # номер плейлиста или "liked"
    title: str
    subtitle: str            # «Spotify • 974 трека»
    group: str = ""          # площадка аккаунта; "" — своё
    cover: str = ""          # адрес обложки
    pinned: bool = False


class LibraryView(QWidget):
    opened = Signal(str)          # LibraryCard.id
    menu_requested = Signal(str)

    def __init__(self, images: ImageLoader, pictures: dict[str, QPixmap], blank: QPixmap) -> None:
        """pictures — готовые картинки карточек (id -> картинка); blank — у плейлистов без обложки."""
        super().__init__()
        self._pictures, self._blank = pictures, blank
        self._cards: list[LibraryCard] = []
        self._groups: list[tuple[str, str]] = []
        self._shown: list[LibraryCard] | None = None
        self.group = ALL

        self.edit = QLineEdit(objectName="SearchEdit", placeholderText="Найти плейлист", clearButtonEnabled=True)
        self.edit.setMaximumWidth(280)
        self.edit.textChanged.connect(lambda _text: self._show(from_top=True))
        top = QHBoxLayout()
        top.addWidget(QLabel("Библиотека", objectName="PageTitle"))
        top.addStretch(1)
        top.addWidget(self.edit, stretch=1)
        top.addSpacing(8)
        self.chip_bar = ChipBar()
        self.grid = ItemGrid(images)
        self.grid.opened.connect(lambda item: self.opened.emit(item.id))
        self.grid.menu_requested.connect(lambda item: self.menu_requested.emit(item.id))
        self.message = QLabel(objectName="ConnectionAbout", alignment=Qt.AlignmentFlag.AlignCenter)
        self.message.hide()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 10, 0)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(self.chip_bar)
        layout.addWidget(self.message)
        layout.addWidget(self.grid, stretch=1)

    def set_cards(self, cards: list[LibraryCard], groups: list[tuple[str, str]]) -> None:
        """groups — кнопки над карточками: [(площадка, название)]."""
        self._cards = cards
        chips = [(ALL, "Все"), *groups] if len(groups) > 1 else []
        if self.group not in {name for name, _ in chips}:
            self.group = ALL
        if chips != self._groups:
            self._groups = chips
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            for name, title in chips:
                btn = QPushButton(title, objectName="ChoiceButton", checkable=True)
                btn.setProperty("group", name)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _on, n=name: self.set_group(n))
                layout.addWidget(btn)
            layout.addStretch(1)
            self.chip_bar.setWidget(row)
            self.chip_bar.setFixedHeight(row.sizeHint().height() + 2)
        self.chip_bar.setVisible(bool(chips))
        self._show()

    def chip_buttons(self) -> list[QPushButton]:
        return self.chip_bar.widget().findChildren(QPushButton) if self.chip_bar.widget() else []

    def set_group(self, name: str) -> None:
        self.group = name
        self._show(from_top=True)

    def _show(self, from_top: bool = False) -> None:
        for btn in self.chip_buttons():
            btn.setChecked(btn.property("group") == self.group)
        words = self.edit.text().casefold().split()
        cards = [c for c in self._cards if self.group in (ALL, c.group) and all(w in c.title.casefold() for w in words)]
        self.message.setText("Ничего не нашлось" if words else "Здесь пока пусто")
        self.message.setVisible(not cards)
        self.grid.setVisible(bool(cards))
        if cards == self._shown:
            return   # то же самое — не мигаем и не сбрасываем прокрутку
        self._shown = cards
        scroll = 0 if from_top else self.grid.verticalScrollBar().value()
        pictures = {c.id: self._pictures.get(c.id, self._blank) for c in cards if c.id in self._pictures or not c.cover}
        self.grid.set_items([BrowseItem("playlist", c.id, c.title, c.subtitle, c.cover) for c in cards],
                            pictures, {c.id for c in cards if c.pinned})
        self.grid.doItemsLayout()   # высота списка нужна сейчас, чтобы вернуть прокрутку на место
        self.grid.verticalScrollBar().setValue(scroll)
