"""Большой экран песни: обложка целиком или клип на всю середину окна.

Открывается стрелкой справа в панели плеера (или кликом по маленькой обложке),
очередь и текст остаются справа. Сверху — переключатель «Обложка / Видео».

Клип рисует mpv прямо в `surface` (у него своё окно Windows), как и в
отдельном окне клипа, — см. video_window.py. Когда грузить и показывать
видео, решает главное окно: страница только сообщает о выборе (video_toggled).
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QStackedWidget, QToolButton, QVBoxLayout, QWidget

from .icons import icon
from .track_list import placeholder


class CoverView(QWidget):
    """Картинка по центру, целиком: вписываем в место, а не обрезаем."""

    def __init__(self) -> None:
        super().__init__()
        self._pixmap: QPixmap | None = None
        self._ready: QPixmap | None = None  # уже уменьшенная под текущий размер

    def set_pixmap(self, pixmap: QPixmap | None) -> None:
        self._pixmap, self._ready = pixmap, None
        self.update()

    def resizeEvent(self, event) -> None:
        self._ready = None
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:
        if self._ready is None:
            ratio = self.devicePixelRatioF()
            source = self._pixmap or placeholder(320)
            size = QSize(round(self.width() * ratio), round(self.height() * ratio))
            if self._pixmap is None:  # заглушку на весь экран не растягиваем
                size = size.boundedTo(QSize(round(320 * ratio), round(320 * ratio)))
            self._ready = source.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
            self._ready.setDevicePixelRatio(ratio)
        size = self._ready.deviceIndependentSize()
        rect = QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                      size.width(), size.height())
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 8, 8)
        p.setClipPath(clip)
        p.drawPixmap(rect.topLeft(), self._ready)


class NowPage(QWidget):
    video_toggled = Signal(bool)  # пользователь выбрал «Видео» (True) или «Обложка»

    def __init__(self) -> None:
        super().__init__()
        self.video_on = False   # выбор пользователя: остаётся и на песнях без клипа
        self._has_video = False
        self.cover_btn = self._button("headphones", "Обложка")
        self.video_btn = self._button("video", "Видео")
        group = QButtonGroup(self)
        group.addButton(self.cover_btn)
        group.addButton(self.video_btn)
        self.cover_btn.clicked.connect(lambda: self.set_video_on(False))
        self.video_btn.clicked.connect(lambda: self.set_video_on(True))
        switch = QFrame(objectName="VideoSwitch")
        row = QHBoxLayout(switch)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        row.addWidget(self.cover_btn)
        row.addWidget(self.video_btn)

        self.cover = CoverView()
        self.surface = QWidget(objectName="VideoSurface")
        self.surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)                # своё окно для mpv
        self.surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)  # …но только у него
        self.stack = QStackedWidget()
        self.stack.addWidget(self.cover)
        self.stack.addWidget(self.surface)
        self.status = QLabel(objectName="NowPageStatus", alignment=Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 12)
        layout.setSpacing(12)
        layout.addWidget(switch, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.stack, stretch=1)
        layout.addWidget(self.status)
        self.set_state(False, False)

    @staticmethod
    def _button(name: str, text: str) -> QToolButton:
        btn = QToolButton(text=text, checkable=True)
        btn.setIcon(icon(name, 18))
        btn.setIconSize(QSize(18, 18))
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        return btn

    def surface_id(self) -> int:
        return int(self.surface.winId())

    def set_video_on(self, on: bool) -> None:
        if on != self.video_on:
            self.video_on = on
            self.video_toggled.emit(on)
        self._update_buttons()

    def set_state(self, has_video: bool, playing_video: bool, status: str = "") -> None:
        """has_video — у песни есть клип; playing_video — он уже загружен и рисуется здесь."""
        self._has_video = has_video
        self.stack.setCurrentIndex(1 if playing_video else 0)
        self.status.setText(status)
        self._update_buttons()

    def _update_buttons(self) -> None:
        video = self.video_on and self._has_video
        self.video_btn.setEnabled(self._has_video)
        self.video_btn.setToolTip("" if self._has_video else "У этой песни нет видео — только обложка")
        (self.video_btn if video else self.cover_btn).setChecked(True)
