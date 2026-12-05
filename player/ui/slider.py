"""Ползунок, который по клику прыгает прямо в точку клика.

У обычного QSlider клик мимо ручки сдвигает значение на «страницу»
(pageStep) в сторону клика — так принято в Windows для полос прокрутки.
Для плеера привычнее, как в YouTube: нажал в середину — играет с середины.

Как это сделано: поведение ползунка задаёт стиль (QStyle), и у него есть
подсказка SH_Slider_AbsoluteSetButtons — «какими кнопками мыши ставить
значение прямо в точку клика». QProxyStyle позволяет подменить один
ответ стиля, оставив всё остальное (внешний вид) как в системном стиле.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QProxyStyle, QSlider, QStyle


class _JumpToClickStyle(QProxyStyle):
    def styleHint(self, hint, option=None, widget=None, returnData=None):
        if hint == QStyle.StyleHint.SH_Slider_AbsoluteSetButtons:
            return Qt.MouseButton.LeftButton.value
        return super().styleHint(hint, option, widget, returnData)


class JumpSlider(QSlider):
    def __init__(self, orientation: Qt.Orientation) -> None:
        super().__init__(orientation)
        # QProxyStyle() без аргументов берёт за основу стиль приложения.
        # setStyle не забирает стиль во владение — держим ссылку сами,
        # иначе Python удалит объект, а ползунок останется с «мёртвым» стилем.
        self._jump_style = _JumpToClickStyle()
        self.setStyle(self._jump_style)
