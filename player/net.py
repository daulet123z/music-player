"""Есть ли интернет — чтобы отличить «трек недоступен» от «пропала сеть»."""
from __future__ import annotations

import socket
import threading
import time
from queue import Empty, SimpleQueue

# Те же серверы, с которых играем: сеть «есть», если открывается хотя бы один.
_HOSTS = ("music.youtube.com", "api-v2.soundcloud.com")


def online(timeout: float = 6) -> bool:
    """Только из фонового потока: без сети ответ может занять несколько секунд.
    Стучимся ко всем сразу и ждём не дольше timeout на всё: адресов у сервера много,
    а поиск адреса своего срока не имеет."""
    answers: SimpleQueue[bool] = SimpleQueue()

    def knock(host: str) -> None:
        try:
            socket.create_connection((host, 443), 3).close()
            answers.put(True)
        except OSError:
            answers.put(False)
    for host in _HOSTS:
        threading.Thread(target=knock, args=(host,), daemon=True).start()
    end = time.monotonic() + timeout
    for _ in _HOSTS:
        try:
            if answers.get(timeout=max(0.0, end - time.monotonic())):
                return True
        except Empty:
            break
    return False
