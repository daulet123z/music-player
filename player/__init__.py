"""Пакет плеера.

Этот код выполняется при первом же `import player...` — до mpv и yt-dlp.
В libs/ лежат нативные зависимости, которые не ставятся через pip:
  libmpv-2.dll — движок воспроизведения (нужен python-mpv);
  deno.exe     — JS-движок, которым yt-dlp решает защиту YouTube.
Добавляем libs/ в PATH, чтобы оба нашлись.
"""
import os
import sys
from pathlib import Path

LIBS_DIR = Path(__file__).resolve().parent.parent / "libs"
if sys.platform == "win32" and LIBS_DIR.is_dir():
    os.add_dll_directory(str(LIBS_DIR))
    os.environ["PATH"] = str(LIBS_DIR) + os.pathsep + os.environ.get("PATH", "")
