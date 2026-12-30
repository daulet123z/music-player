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
    # mpv без неё не загрузится, а ставит её драйвер видеокарты. Нет драйвера — берём запасную.
    if not (Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "vulkan-1.dll").exists() \
            and (LIBS_DIR / "vulkan").is_dir():
        os.add_dll_directory(str(LIBS_DIR / "vulkan"))
    os.environ["PATH"] = str(LIBS_DIR) + os.pathsep + os.environ.get("PATH", "")
elif sys.platform == "linux" and hasattr(sys, "_MEIPASS"):
    # Готовая сборка для Linux: mpv и deno лежат в ней же, на компьютере их может не быть.
    import ctypes.util
    os.environ["PATH"] = str(LIBS_DIR) + os.pathsep + os.environ.get("PATH", "")
    _spare = sorted((Path(sys._MEIPASS) / "spare").glob("*.so*"))
    for _ in range(4):   # запасные библиотеки (MusicPlayer.spec): своя есть — берём её; одни нужны другим
        _left = []
        for _lib in _spare:
            for _name in (_lib.name, str(_lib)):
                try:
                    ctypes.CDLL(_name, mode=ctypes.RTLD_GLOBAL)
                    break
                except OSError:
                    continue
            else:
                _left.append(_lib)
        if not (_spare := _left):
            break
    _find, _mpv = ctypes.util.find_library, sorted(Path(sys._MEIPASS).glob("libmpv.so*"))
    if _mpv:
        ctypes.util.find_library = lambda name: str(_mpv[0]) if name == "mpv" else _find(name)
    # Сборка подсовывает свои библиотеки через эту переменную. Нам она уже не нужна, а Chrome
    # и другие программы, которые мы запускаем, с чужими библиотеками не открылись бы.
    _old = os.environ.pop("LD_LIBRARY_PATH_ORIG", None)
    os.environ.pop("LD_LIBRARY_PATH", None)
    if _old:
        os.environ["LD_LIBRARY_PATH"] = _old
if sys.platform == "linux" and os.environ.get("DISPLAY"):
    # Клип mpv рисует прямо в наше окно — так умеет только X11 (в Wayland — через XWayland).
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
