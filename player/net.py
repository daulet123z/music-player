"""Есть ли интернет — чтобы отличить «трек недоступен» от «пропала сеть»."""
from __future__ import annotations

import socket

# Те же серверы, с которых играем: сеть «есть», если открывается хотя бы один.
_HOSTS = ("music.youtube.com", "api-v2.soundcloud.com")


def online(timeout: float = 3) -> bool:
    """Только из фонового потока: без сети ответ может занять несколько секунд."""
    for host in _HOSTS:
        try:
            socket.create_connection((host, 443), timeout).close()
            return True
        except OSError:
            continue
    return False
