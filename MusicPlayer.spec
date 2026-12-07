# Рецепт сборки exe для PyInstaller. Запускать через build.ps1.
#
# Сборка «папкой» (onedir), а не одним файлом: одиночный exe при КАЖДОМ
# запуске распаковывает ~150 МБ во временную папку (5–10 с ожидания),
# а папка стартует сразу. Результат: dist\MusicPlayer\MusicPlayer.exe.
from PyInstaller.utils.hooks import collect_data_files

datas = [
    # player/__init__.py ищет libs\ рядом с пакетом player — внутри сборки
    # это папка _internal, туда и кладём mpv и deno.
    ("libs/libmpv-2.dll", "libs"),
    ("libs/deno.exe", "libs"),
    ("assets/icon.png", "assets"),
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
