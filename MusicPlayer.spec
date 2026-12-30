# Рецепт сборки exe для PyInstaller. Запускать через build.ps1.
#
# Сборка «папкой» (onedir), а не одним файлом: одиночный exe при КАЖДОМ
# запуске распаковывает ~150 МБ во временную папку (5–10 с ожидания),
# а папка стартует сразу. Результат: dist\MusicPlayer\MusicPlayer.exe.
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

# Номер версии — по git, как у версии для телефона. В exe git нет, поэтому кладём файлом.
sys.path.insert(0, SPECPATH)
from player.version import from_git

version_file = Path(SPECPATH) / "build" / "version.txt"
version_file.parent.mkdir(exist_ok=True)
version_file.write_text(from_git(), encoding="utf-8")

LINUX = sys.platform == "linux"
binaries = []
if LINUX:   # на чужом компьютере mpv может не быть; его библиотеки PyInstaller соберёт сам
    libs = sorted(Path("/usr/lib/x86_64-linux-gnu").glob("libmpv.so.?"))
    binaries = [(str(libs[-1]), ".")]

datas = [
    # player/__init__.py ищет libs\ рядом с пакетом player — внутри сборки
    # это папка _internal, туда и кладём mpv и deno.
    *([("libs/deno", "libs")] if LINUX else [("libs/libmpv-2.dll", "libs"), ("libs/deno.exe", "libs")]),
    ("assets/icon.png", "assets"),
    (str(version_file), "."),
    *([("libs/vulkan/vulkan-1.dll", "libs/vulkan")] if Path(SPECPATH, "libs/vulkan/vulkan-1.dll").exists() else []),
]
# Переводы ytmusicapi (locales/*.mo) — без них он падает при создании.
datas += collect_data_files("ytmusicapi")
# yt-dlp и его JS-решалка (yt_dlp_ejs) подключаются хуком из самого yt-dlp.

a = Analysis(
    ["main.py"],
    datas=datas,
    binaries=binaries,
    hiddenimports=["keyring.backends.SecretService", "keyring.backends.kwallet"] if LINUX else [],
    # Не тащить в сборку то, что нужно только для разработки.
    excludes=["pytest", "tkinter", "unittest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MusicPlayer",
    icon="assets/icon.ico",
    console=False,  # без чёрного окна консоли
)
spare = []
if LINUX:
    # Графические библиотеки PyInstaller не кладёт: рассчитывает на системные. Но на другом Linux части
    # из них может не быть, и mpv не загрузится. Кладём отдельно, запасом: см. player/__init__.py.
    import re
    import subprocess
    have = {Path(name).name for name, *_ in a.binaries}
    glibc = re.compile(r"(ld-linux|lib(c|m|dl|rt|pthread|resolv|util)\.so)")
    for line in subprocess.run(["ldd", binaries[0][0]], capture_output=True, text=True, check=True).stdout.splitlines():
        found = re.match(r"\s*(\S+) => (/\S+)", line)
        if found and found[1] not in have and not glibc.match(found[1]):
            spare.append((f"spare/{found[1]}", os.path.realpath(found[2]), "DATA"))
    print("запасные библиотеки:", [name for name, *_ in spare])
coll = COLLECT(exe, a.binaries, a.datas, spare, name="MusicPlayer")
