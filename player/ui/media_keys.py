"""Глобальные медиаклавиши (пауза, следующий, предыдущий, стоп) — работают, даже когда окно свёрнуто.

Как: функция Windows RegisterHotKey говорит системе «эту клавишу присылай
мне». Тогда при нажатии Windows кладёт в очередь нашего окна сообщение
WM_HOTKEY, а Qt отдаёт его в MainWindow.nativeEvent -> handle().

Почему не перехват всей клавиатуры (низкоуровневый хук): он видит каждое
нажатие в системе, и медленный Python-обработчик тормозил бы ввод везде.
К тому же клавиша доходила бы и до других программ — пауза ставилась бы
и у нас, и в браузере. RegisterHotKey отдаёт клавишу только нам.

Если клавишу уже забрала другая программа (Spotify и т.п.), регистрация не
удастся — отнимать не будем, а в окне клавиши продолжат работать как раньше.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000  # зажатая клавиша не шлёт повторы

# Виртуальные коды медиаклавиш Windows.
KEYS = {
    0xB3: "play_pause",
    0xB0: "next",
    0xB1: "previous",
    0xB2: "stop",
}
# Словами, а не значками ⏯ ⏭: Windows рисует их цветными эмодзи.
NAMES = {"play_pause": "пауза", "next": "следующий", "previous": "предыдущий", "stop": "стоп"}


class GlobalMediaKeys:
    def __init__(self, actions: dict[str, Callable[[], None]]) -> None:
        self.actions = actions
        self._hwnd = 0
        self._registered: list[int] = []  # id горячих клавиш = их виртуальные коды

    def register(self, hwnd: int) -> list[str]:
        """Зарегистрировать клавиши для окна hwnd. Вернуть те, что заняты другими."""
        if sys.platform != "win32":
            return []
        self._hwnd = hwnd
        user32 = ctypes.windll.user32
        busy = []
        for vk, name in KEYS.items():
            if name not in self.actions:
                continue
            if user32.RegisterHotKey(wintypes.HWND(hwnd), vk, MOD_NOREPEAT, vk):
                self._registered.append(vk)
            else:
                busy.append(NAMES[name])
        return busy

    def unregister(self) -> None:
        for vk in self._registered:
            ctypes.windll.user32.UnregisterHotKey(wintypes.HWND(self._hwnd), vk)
        self._registered.clear()

    def handle(self, message: int) -> bool:
        """message — адрес структуры MSG от Qt. True, если это наша клавиша."""
        msg = wintypes.MSG.from_address(message)
        if msg.message != WM_HOTKEY or msg.wParam not in self._registered:
            return False
        self.actions[KEYS[msg.wParam]]()
        return True
