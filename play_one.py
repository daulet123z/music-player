"""Этап 1: проиграть один файл из консоли.

Запуск:  .venv\\Scripts\\python play_one.py "C:\\путь\\к\\песне.mp3"

Клавиши:
  пробел — пауза/продолжить
  ← / →  — назад/вперёд на 10 секунд
  ↑ / ↓  — громкость +/- 5
  q      — выход
"""
from __future__ import annotations

import msvcrt  # чтение клавиш без Enter (только Windows)
import sys
import time

from player.engine import Engine
from player.sources import LocalFileSource


def fmt(seconds: float | None) -> str:
    if seconds is None:
        return "--:--"
    m, s = divmod(int(seconds), 60)
    return f"{m:02d}:{s:02d}"


def read_key() -> str | None:
    """Вернуть нажатую клавишу или None, если ничего не нажато."""
    if not msvcrt.kbhit():
        return None
    ch = msvcrt.getwch()
    # Стрелки приходят двумя символами: префикс '\xe0' (или '\x00') + код.
    if ch in ("\x00", "\xe0"):
        return {"K": "left", "M": "right", "H": "up", "P": "down"}.get(msvcrt.getwch())
    return ch


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)

    source = LocalFileSource()
    try:
        track = source.get_track(sys.argv[1])
    except (FileNotFoundError, ValueError) as err:
        # Ожидаемая ошибка пользователя — коротко сообщаем, без traceback.
        print(err)
        sys.exit(1)
    engine = Engine()
    engine.volume = 70
    engine.play(source.resolve(track))
    engine.wait_until_loaded()
    print(f"▶ {track.title}")

    paused = False
    try:
        while not engine.finished:
            key = read_key()
            if key == " ":
                paused = engine.toggle_pause()
            elif key == "left":
                engine.seek(-10)
            elif key == "right":
                engine.seek(10)
            elif key == "up":
                engine.volume += 5
            elif key == "down":
                engine.volume -= 5
            elif key in ("q", "Q"):
                break

            state = "⏸" if paused else "▶"
            line = f"{state} {fmt(engine.position)} / {fmt(engine.duration)}  громкость {engine.volume:3.0f}"
            print("\r" + line.ljust(50), end="", flush=True)
            time.sleep(0.1)  # 10 обновлений в секунду, чтобы не грузить процессор
    except KeyboardInterrupt:
        pass
    finally:
        print()
        engine.close()


if __name__ == "__main__":
    main()
