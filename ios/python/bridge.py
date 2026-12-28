"""Дверь из Swift в общий код: Swift зовёт call("имя функции core", аргументы в JSON).

Сам core.py — тот же, что в Android-приложении; при сборке он кладётся рядом.
"""
from __future__ import annotations

import json
import sys
import traceback


class NoCipher:
    """Входов на iPhone пока нет (этап I2: ключ будет в Keychain). Ничего секретного без шифра не пишем."""

    def protect(self, data: bytes) -> bytes:
        raise RuntimeError("Вход в аккаунты на iPhone ещё не сделан")

    unprotect = protect


def start(data_dir: str) -> str:
    import core
    from player.sources.ytmusic import YouTubeMusicSource
    # AVPlayer не играет WebM/Opus, который YouTube отдаёт первым, — просим AAC в MP4.
    YouTubeMusicSource.audio_format = "bestaudio[ext=m4a]/best[ext=mp4]/bestaudio/best"
    core.start(data_dir, NoCipher())
    return sys.version.split()[0]


def call(name: str, args_json: str) -> str:
    """{"ok": ответ} или {"error": текст для человека}. Исключения наружу не выпускаем: там Swift."""
    try:
        args = json.loads(args_json)
        if name == "start":
            result = start(*args)
        else:
            import core
            result = getattr(core, name)(*args)
        return json.dumps({"ok": result}, ensure_ascii=False)
    except BaseException as err:  # noqa: BLE001
        traceback.print_exc()
        return json.dumps({"error": str(err) or type(err).__name__, "kind": type(err).__name__}, ensure_ascii=False)
