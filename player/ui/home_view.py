"""Вкладка «Главная»: то же, что на главной странице площадки, — ряды карточек.

Здесь только вид. Что загрузить, что взять из прошлого раза и что открыть по
нажатию, решает окно (main_window.py, раздел «Главная»).
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from ..sources import HomePage, HomeRow, Source
from .browse import ItemGrid
from .icons import icon
from .images import ImageLoader
from .smooth import SmoothScroll


class ChipBar(QScrollArea):
    """Кнопки настроений в одну строку: не поместились — листаются колёсиком."""

    def __init__(self) -> None:
        super().__init__(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def wheelEvent(self, event) -> None:
        bar = self.horizontalScrollBar()
        if bar.maximum() == 0:
            event.ignore()  # листать нечего — пусть крутится страница
            return
        delta = event.angleDelta()
        bar.setValue(bar.value() - (delta.y() or delta.x()))
        event.accept()


class RowView(QWidget):
    """Ряд: заголовок, стрелки и карточки."""

    def __init__(self, row: HomeRow, images: ImageLoader) -> None:
        super().__init__()
        self.grid = ItemGrid(images, single_row=True, wheel_sideways=False)
        self.grid.set_items(row.items)
        self.left = QPushButton(objectName="RowArrow")
        self.right = QPushButton(objectName="RowArrow")
        head = QHBoxLayout()
        head.addWidget(QLabel(row.title, objectName="RowTitle", textFormat=Qt.TextFormat.PlainText), stretch=1)
        for btn, name, step in ((self.left, "left", -1), (self.right, "right", 1)):
            btn.setIcon(icon(name, 16))
            btn.setFixedSize(32, 32)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, s=step: self._scroll(s))
            head.addWidget(btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(head)
        layout.addWidget(self.grid)
        self._bar = self.grid.horizontalScrollBar()
        self._move = QPropertyAnimation(self._bar, b"value", self, duration=250,
                                        easingCurve=QEasingCurve.Type.OutCubic)
        self._bar.rangeChanged.connect(self._update_arrows)
        self._bar.valueChanged.connect(self._update_arrows)
        self._update_arrows()

    def _scroll(self, step: int) -> None:
        start = self._move.endValue() if self._move.state() == QPropertyAnimation.State.Running else self._bar.value()
        self._move.stop()
        target = start + step * max(self.grid.viewport().width() - 100, 170)  # чуть меньше экрана: видно, где был
        self._move.setStartValue(self._bar.value())
        self._move.setEndValue(max(0, min(target, self._bar.maximum())))
        self._move.start()

    def _update_arrows(self, *_args) -> None:
        self.left.setEnabled(self._bar.value() > 0)
        self.right.setEnabled(self._bar.value() < self._bar.maximum())


class HomeView(QWidget):
    source_picked = Signal(str)
    chip_picked = Signal(str)       # параметр кнопки, "" — снова вся главная
    refresh_requested = Signal()
    login_requested = Signal()
    opened = Signal(object)         # BrowseItem
    menu_requested = Signal(object)  # BrowseItem: правый клик по песне

    def __init__(self, sources: list[Source], images: ImageLoader) -> None:
        super().__init__()
        self._images = images
        self._page: HomePage | None = None
        self._chips: list[tuple[str, str]] = []
        self.rows: list[RowView] = []

        top = QHBoxLayout()
        self.source_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        for source in sources:
            btn = QPushButton(source.title, objectName="PillButton", checkable=True)
            btn.clicked.connect(lambda _=False, n=source.name: self.source_picked.emit(n))
            group.addButton(btn)
            top.addWidget(btn)
            self.source_buttons[source.name] = btn
        self.status = QLabel(objectName="ConnectionAbout", alignment=Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status.setMinimumWidth(1)  # в узком окне пусть обрежется подпись, а не кнопки
        top.addWidget(self.status, stretch=1)
        self.refresh_btn = QPushButton(objectName="RowArrow", toolTip="Обновить")
        self.refresh_btn.setIcon(icon("refresh", 16))
        self.refresh_btn.setFixedSize(32, 32)
        self.refresh_btn.clicked.connect(self.refresh_requested)
        top.addWidget(self.refresh_btn)
        top.addSpacing(8)
        for btn in (self.refresh_btn, *self.source_buttons.values()):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        self.chip_bar = ChipBar()
        self.chip_bar.hide()

        # Подсказка про вход: без него главная общая, с умершим — тоже.
        self.note = QFrame(objectName="ConnectionCard")
        self.note_text = QLabel(wordWrap=True)
        self.login_btn = QPushButton("Войти", objectName="PrimaryButton")
        self.login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.login_btn.clicked.connect(self.login_requested)
        note = QHBoxLayout(self.note)
        note.setContentsMargins(16, 10, 16, 10)
        note.addWidget(self.note_text, stretch=1)
        note.addWidget(self.login_btn)
        self.note.hide()

        self.message = QLabel(objectName="ConnectionAbout", alignment=Qt.AlignmentFlag.AlignCenter, wordWrap=True)
        body = QWidget()
        self._body = QVBoxLayout(body)
        self._body.setContentsMargins(0, 0, 8, 0)
        self._body.setSpacing(2)
        self._body.addWidget(self.message)
        self._body.addStretch(1)
        body.setMinimumWidth(1)  # ширина — по окну, ряды листаются сами
        self.scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)
        SmoothScroll(self.scroll)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 10, 0)
        layout.setSpacing(12)
        layout.addLayout(top)
        layout.addWidget(self.chip_bar)
        layout.addWidget(self.note)
        layout.addWidget(self.scroll, stretch=1)

    def set_source(self, name: str) -> None:
        self.source_buttons[name].setChecked(True)

    def set_status(self, text: str, busy: bool = False) -> None:
        self.status.setText(text)
        self.refresh_btn.setEnabled(not busy)

    def set_note(self, text: str, button: str = "Войти") -> None:
        self.note_text.setText(text)
        self.login_btn.setText(button)
        self.note.setVisible(bool(text))

    def set_chips(self, chips: list[tuple[str, str]], current: str) -> None:
        """current — параметр нажатой кнопки. Нажать её ещё раз — вернуть всю главную."""
        if chips != self._chips:
            self._chips = list(chips)
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            for text, param in chips:
                btn = QPushButton(text, objectName="ChoiceButton", checkable=True)
                btn.setProperty("chip", param)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda on, p=param: self.chip_picked.emit(p if on else ""))
                layout.addWidget(btn)
            layout.addStretch(1)
            self.chip_bar.setWidget(row)  # прежнюю строку QScrollArea удалит сам
            self.chip_bar.setFixedHeight(row.sizeHint().height() + 2)
        for btn in self.chip_buttons():
            btn.setChecked(btn.property("chip") == current)
        self.chip_bar.setVisible(bool(chips))

    def chip_buttons(self) -> list[QPushButton]:
        return self.chip_bar.widget().findChildren(QPushButton) if self.chip_bar.widget() else []

    def show_page(self, page: HomePage | None, message: str = "") -> None:
        """Показать ряды; None — пусто, вместо них message."""
        self.message.setText(message)
        self.message.setVisible(bool(message))
        rows = page.rows if page else []
        if self._page and page and rows == self._page.rows and page.source == self._page.source:
            self._page = page
            return  # то же самое — не мигаем и не сбрасываем прокрутку
        # Свои ряды показали сразу, а остальные приехали из сети ниже — прокрутку не трогаем.
        shown = [r.title for r in self._page.rows] if self._page and page and self._page.source == page.source else []
        keep = self.scroll.verticalScrollBar().value() if shown and [r.title for r in rows][:len(shown)] == shown else 0
        self._page = page
        for view in self.rows:
            self._body.removeWidget(view)
            view.hide()
            view.deleteLater()
        self.rows = []
        for i, row in enumerate(rows):
            view = RowView(row, self._images)
            view.grid.opened.connect(self.opened)
            view.grid.menu_requested.connect(self.menu_requested)
            self._body.insertWidget(i + 1, view)
            self.rows.append(view)
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(keep))
