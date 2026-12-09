"""Значок в трее (область уведомлений возле часов).

Окно можно закрыть крестиком — плеер спрячется сюда и продолжит играть.
Клик по значку — мини-плеер (показать/спрятать), двойной клик — большое
окно, правый клик — меню управления. Без мини-плеера клик, как раньше,
показывает и прячет окно.
Сам значок ничего не решает: все действия — функции главного окна.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget


class TrayIcon(QSystemTrayIcon):
    def __init__(self, app_icon: QIcon, parent: QWidget, *, toggle_window: Callable[[], None],
                 show_window: Callable[[], None], play_pause: Callable[[], None],
                 next_track: Callable[[], None], previous_track: Callable[[], None],
                 set_close_to_tray: Callable[[bool], None], quit_app: Callable[[], None],
                 mini_player: Callable[[], None] | None = None,
                 toggle_mini: Callable[[], None] | None = None) -> None:
        super().__init__(app_icon, parent)
        self._toggle_window = toggle_window
        self._show_window = show_window
        self._toggle_mini = toggle_mini
        # Двойной клик Windows присылает как «клик» + «двойной клик». Чтобы
        # двойной не мигнул мини-плеером, одиночный ждём: вдруг будет второй.
        self._click_timer = QTimer(self, singleShot=True,
                                   interval=QApplication.doubleClickInterval())
        self._click_timer.timeout.connect(lambda: self._toggle_mini and self._toggle_mini())
        self.setToolTip("Music Player")

        menu = QMenu(parent)
        # Первая строка — что играет; некликабельная, просто подпись.
        self.now_action = QAction("Ничего не играет", menu, enabled=False)
        self.play_action = QAction("Играть", menu, triggered=play_pause)
        menu.addAction(self.now_action)
        menu.addSeparator()
        menu.addAction(self.play_action)
        menu.addAction(QAction("Следующий", menu, triggered=next_track))
        menu.addAction(QAction("Предыдущий", menu, triggered=previous_track))
        menu.addSeparator()
        menu.addAction(QAction("Показать плеер", menu, triggered=show_window))
        if mini_player is not None:
            menu.addAction(QAction("Мини-плеер", menu, triggered=mini_player))
        self.close_to_tray_action = QAction("Сворачивать в трей при закрытии", menu,
                                            checkable=True, toggled=set_close_to_tray)
        menu.addAction(self.close_to_tray_action)
        menu.addSeparator()
        menu.addAction(QAction("Выход", menu, triggered=quit_app))
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if self._toggle_mini is None:
            if reason == QSystemTrayIcon.ActivationReason.Trigger:  # обычный левый клик
                self._toggle_window()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._click_timer.start()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._click_timer.stop()
            self._show_window()

    def set_track(self, title: str, artist: str) -> None:
        text = f"{title} — {artist}" if artist else title
        self.now_action.setText(text)
        # Подсказка у значка в Windows ограничена ~127 символами.
        self.setToolTip(text if len(text) < 120 else text[:117] + "…")

    def set_playing(self, playing: bool) -> None:
        self.play_action.setText("Пауза" if playing else "Играть")
