"""Окно клипа (мини-плеер видео).

Как картинка попадает сюда: у виджета `surface` есть собственное окно
Windows (HWND) — WA_NativeWindow. Его номер отдаём mpv (Engine.set_video_window),
и mpv рисует видео прямо в нём, через видеокарту. Qt в этом участке ничего
не рисует — поэтому поверх него нельзя положить обычный QLabel, и сообщение
«нет клипа» лежит на отдельной странице стопки (QStackedWidget).

Окно не модальное и не мешает основному. Закрыли — плеер вернулся к одному
звуку (сигнал closed): незачем качать видео, которое никто не смотрит.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget


class VideoWindow(QWidget):
    closed = Signal()        # пользователь закрыл окно
    pause_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        # Флаг Window: отдельное окно, но «принадлежит» главному — сворачивается
        # и закрывается вместе с ним.
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("VideoWindow")
        self.setWindowTitle("Клип")
        self.resize(720, 460)

        self.surface = QWidget(objectName="VideoSurface")
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)                 # свой HWND для mpv
        self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)   # …но только у него
        self.message = QLabel(objectName="VideoMessage", alignment=Qt.AlignmentFlag.AlignCenter)
        self.message.setWordWrap(True)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.surface)
        self.stack.addWidget(self.message)

        self.title = QLabel(objectName="VideoTitle")
        self.title.setMinimumWidth(50)
        self.pin_btn = QPushButton("Поверх окон", objectName="PillButton", checkable=True)
        self.pin_btn.setToolTip("Держать окно клипа поверх остальных окон")
        self.pin_btn.toggled.connect(self.set_on_top)
        full_btn = QPushButton("⛶  Во весь экран", objectName="PillButton")
        full_btn.setToolTip("Во весь экран (F). Выход — Esc")
        full_btn.clicked.connect(self.toggle_fullscreen)
        self.bar = QWidget(objectName="VideoBar")
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.addWidget(self.title, stretch=1)
        bar.addWidget(self.pin_btn)
        bar.addWidget(full_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.stack, stretch=1)
        layout.addWidget(self.bar)

    def surface_id(self) -> int:
        """HWND для mpv. winId() создаёт нативное окно, если его ещё нет."""
        return int(self.surface.winId())

    # --- Что показывать ------------------------------------------------------------

    def show_video(self, title: str) -> None:
        self._set_title(title)
        self.stack.setCurrentIndex(0)

    def show_message(self, text: str, title: str = "") -> None:
        self._set_title(title)
        self.message.setText(text)
        self.stack.setCurrentIndex(1)

    def _set_title(self, title: str) -> None:
        self.title.setText(title)
        self.setWindowTitle(f"{title} — клип" if title else "Клип")

    # --- Режимы окна ----------------------------------------------------------------

    def set_on_top(self, on: bool) -> None:
        # Смена флагов окна в Qt прячет его — показываем снова.
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        self.show()

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.bar.show()
        else:
            self.bar.hide()  # во весь экран — только картинка
            self.showFullScreen()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_F, Qt.Key.Key_F11):
            self.toggle_fullscreen()
        elif key == Qt.Key.Key_Escape and self.isFullScreen():
            self.toggle_fullscreen()
        elif key == Qt.Key.Key_Space:
            self.pause_requested.emit()
        else:
            super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.toggle_fullscreen()

    def closeEvent(self, event) -> None:
        if self.isFullScreen():
            self.showNormal()
            self.bar.show()
        self.closed.emit()
        super().closeEvent(event)
