"""Только один запущенный плеер.

Плеер прячется в трей, и легко забыть, что он уже открыт: второй запуск
ярлыком дал бы два плеера сразу (а медиаклавиши у второго были бы заняты).

Две части:
  1. Именованный мьютекс Windows — флажок «плеер уже запущен». Ставится
     атомарно в первые же мгновения и сам исчезает, когда процесс завершился
     (даже аварийно). Он отвечает на вопрос «есть ли уже плеер?» без гонок:
     канал (п. 2) появляется лишь через несколько секунд после старта, и
     двойной щелчок по ярлыку успел бы проскочить в эту щель.
  2. Именованный канал (QLocalServer, на Windows — named pipe), по которому
     новый запуск говорит работающему плееру «покажись» / «открой файл» /
     «выйди».
"""
from __future__ import annotations

import ctypes
import getpass
import sys
import time
from typing import Callable

from PySide6.QtNetwork import QLocalServer, QLocalSocket

# Имя пользователя в имени: у каждого пользователя Windows — свой плеер.
NAME = f"MusicPlayer-{getpass.getuser()}"
ERROR_ALREADY_EXISTS = 183

_mutex = None  # держим ссылку всё время работы: закрыли бы — флажок исчез


def is_first_instance() -> bool:
    """Поставить флажок «плеер запущен». False — его уже поставил другой процесс."""
    global _mutex
    if sys.platform != "win32":
        from PySide6.QtCore import QLockFile, QStandardPaths
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation) \
            or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation)
        lock = QLockFile(f"{folder}/{NAME}.lock")
        lock.setStaleLockTime(0)   # чужой считается, пока жив его процесс, а не по часам
        if not lock.tryLock(0):
            return False
        _mutex = lock
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _mutex = kernel32.CreateMutexW(None, False, "Local\\" + NAME)
    if ctypes.get_last_error() != ERROR_ALREADY_EXISTS:
        return True
    kernel32.CloseHandle(_mutex)   # иначе чужой флажок держали бы и мы, и следующий запуск считал бы нас плеером
    _mutex = None
    return False


def send_to_running(message: str, wait: float = 0.0) -> bool:
    """Передать сообщение работающему плееру. wait — сколько секунд ждать,
    пока он откроет канал (он мог только что запуститься). False — не дождались."""
    deadline = time.monotonic() + wait
    while True:
        socket = QLocalSocket()
        socket.connectToServer(NAME)
        if socket.waitForConnected(500):
            socket.write(message.encode("utf-8") + b"\n")
            socket.waitForBytesWritten(1000)
            # Ждём ответ «ok»: если сразу разорвать соединение, плеер иногда
            # не успевает прочитать сообщение — оно теряется.
            delivered = socket.waitForReadyRead(5000) and bytes(socket.readLine()).strip() == b"ok"
            socket.disconnectFromServer()
            if delivered:
                return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.3)


class InstanceServer(QLocalServer):
    """Слушает сообщения от новых запусков и отдаёт их в on_message."""

    def __init__(self, on_message: Callable[[str], None]) -> None:
        super().__init__()
        self._on_message = on_message
        self.newConnection.connect(self._accept)
        QLocalServer.removeServer(NAME)  # остаток от упавшего процесса (актуально вне Windows)
        self.listen(NAME)

    def _accept(self) -> None:
        while (socket := self.nextPendingConnection()) is not None:
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            self._read(socket)  # данные могли прийти раньше, чем мы подписались

    def _read(self, socket: QLocalSocket) -> None:
        while socket.canReadLine():
            message = bytes(socket.readLine()).decode("utf-8").rstrip("\n")
            socket.write(b"ok\n")  # подтверждение — до действия: «выйти» закроет и нас
            socket.flush()
            self._on_message(message)
