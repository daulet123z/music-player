# Рецепт сборки exe для PyInstaller. Запускать через build.ps1.
#
# Сборка «папкой» (onedir), а не одним файлом: одиночный exe при КАЖДОМ
# запуске распаковывает ~150 МБ во временную папку (5–10 с ожидания),
# а папка стартует сразу. Результат: dist\MusicPlayer\MusicPlayer.exe.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

# Номер версии — по git, как у версии для телефона. В exe git нет, поэтому кладём файлом.
sys.path.insert(0, SPECPATH)
from player.version import from_git

version_file = Path(SPECPATH) / "build" / "version.txt"
version_file.parent.mkdir(exist_ok=True)
version_file.write_text(from_git(), encoding="utf-8")

datas = [
    # player/__init__.py ищет libs\ рядом с пакетом player — внутри сборки
    # это папка _internal, туда и кладём mpv и deno.
    ("libs/libmpv-2.dll", "libs"),
    ("libs/deno.exe", "libs"),
    ("assets/icon.png", "assets"),
    (str(version_file), "."),
]
# Переводы ytmusicapi (locales/*.mo) — без них он падает при создании.
datas += collect_data_files("ytmusicapi")
# yt-dlp и его JS-решалка (yt_dlp_ejs) подключаются хуком из самого yt-dlp.

a = Analysis(
    ["main.py"],
    datas=datas,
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
coll = COLLECT(exe, a.binaries, a.datas, name="MusicPlayer")
