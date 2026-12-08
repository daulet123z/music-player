"""Карточка «Сейчас играет» в Windows (System Media Transport Controls, SMTC).

Зачем: Windows и другие программы узнают, что играет, только из SMTC — это
окошко над регулятором громкости, экран блокировки, виджеты рабочего стола
(Rainmeter и т.п.). Без него они видят, что звук идёт, но не знают ни
названия, ни исполнителя, и не могут поставить плеер на паузу.

Как: у Windows.Media.Playback.MediaPlayer есть свой SMTC. Сам MediaPlayer мы
не используем (играет mpv), берём только его SMTC: выключаем автоматическое
управление (command_manager) и сами пишем туда название/исполнителя/статус.

Нажатия кнопок SMTC (из окошка громкости, виджета и т.д.) приходят в чужом
потоке — отдаём их в поток интерфейса через сигнал Qt.

Если пакетов winrt нет (не Windows, старая сборка) — модуль молча ничего не
делает: плеер работает как раньше.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Signal

try:
    from winrt.windows.foundation import Uri
    from winrt.windows.media import (
        MediaPlaybackStatus,
        MediaPlaybackType,
        SystemMediaTransportControlsButton as Button,
    )
    from winrt.windows.media.playback import MediaPlayer
    from winrt.windows.storage.streams import RandomAccessStreamReference
except Exception:  # noqa: BLE001 — нет winrt: работаем без карточки
    MediaPlayer = None

_BUTTONS = {}
if MediaPlayer is not None:
    _BUTTONS = {
        Button.PLAY: "play", Button.PAUSE: "pause", Button.STOP: "stop",
        Button.NEXT: "next", Button.PREVIOUS: "previous",
    }


class SystemMediaControls(QObject):
    """Сообщает Windows текущий трек и принимает её кнопки."""

    _pressed = Signal(str)  # из потока Windows -> в поток интерфейса

    def __init__(self, actions: dict[str, Callable[[], None]]) -> None:
        super().__init__()
        self.actions = actions
        self._smtc = None
        self._player = None
        self._token = None
        self._pressed.connect(self._dispatch)
        if MediaPlayer is None:
            return
        try:
            self._player = MediaPlayer()
            self._player.command_manager.is_enabled = False  # кнопками управляем сами
            smtc = self._player.system_media_transport_controls
            smtc.is_enabled = True
            smtc.is_play_enabled = smtc.is_pause_enabled = smtc.is_stop_enabled = True
            smtc.is_next_enabled = smtc.is_previous_enabled = True
            smtc.playback_status = MediaPlaybackStatus.CLOSED
            self._token = smtc.add_button_pressed(self._on_button)
            self._smtc = smtc
        except Exception:  # noqa: BLE001 — SMTC недоступен: плеер всё равно работает
            self._smtc = None

    # --- плеер -> Windows ---

    def set_track(self, title: str, artist: str, album: str = "", thumbnail: str = "") -> None:
        if self._smtc is None:
            return
        try:
            updater = self._smtc.display_updater
            updater.clear_all()
            updater.type = MediaPlaybackType.MUSIC
            music = updater.music_properties
            music.title = title or ""
            music.artist = artist or ""
            music.album_title = album or ""
            if thumbnail.startswith(("http://", "https://")):
                updater.thumbnail = RandomAccessStreamReference.create_from_uri(Uri(thumbnail))
            updater.update()
            # Трек показан, но ещё не играл (например, восстановлен после запуска) —
            # для Windows это «на паузе», а не «закрыт».
            if self._smtc.playback_status == MediaPlaybackStatus.CLOSED:
                self._smtc.playback_status = MediaPlaybackStatus.PAUSED
        except Exception:  # noqa: BLE001
            pass

    def set_state(self, state: str) -> None:
        """state: "playing", "paused" или "stopped"."""
        if self._smtc is None:
            return
        status = {
            "playing": MediaPlaybackStatus.PLAYING,
            "paused": MediaPlaybackStatus.PAUSED,
            "stopped": MediaPlaybackStatus.STOPPED,
        }.get(state)
        if status is not None and self._smtc.playback_status != status:
            try:
                self._smtc.playback_status = status
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        if self._smtc is None:
            return
        try:
            if self._token is not None:
                self._smtc.remove_button_pressed(self._token)
            self._smtc.playback_status = MediaPlaybackStatus.CLOSED
            self._smtc.display_updater.clear_all()
            self._smtc.display_updater.update()
            self._smtc.is_enabled = False
        except Exception:  # noqa: BLE001
            pass
        self._smtc = None
        self._player = None

    # --- Windows -> плеер ---

    def _on_button(self, _sender, args) -> None:
        name = _BUTTONS.get(args.button)
        if name:
            self._pressed.emit(name)

    def _dispatch(self, name: str) -> None:
        action = self.actions.get(name)
        if action is not None:
            action()
