"""Запуск оконного плеера.

    .venv\\Scripts\\python main.py              — поиск в YouTube Music
    .venv\\Scripts\\python main.py песня.mp3    — сразу играть локальный файл
    .venv\\Scripts\\python main.py --check      — проверить путь до звука без окна

Собрать exe и ярлык на рабочем столе: build.ps1 (как — в его начале).
У exe итог --check и ошибки пишутся в %LOCALAPPDATA%\\MusicPlayer\\player.log.
"""
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from player.engine import Engine
from player.library import Library
from player.sources import LocalFileSource
from player.sources.ytmusic import YouTubeMusicSource
from player.ui.main_window import MainWindow
from player.ui.theme import apply_dark_theme


# Где лежат файлы программы: в собранном exe — во временной папке сборки
# (_MEIPASS), при запуске из исходников — рядом с main.py.
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def redirect_output_to_log() -> None:
    """В exe без консоли sys.stdout/stderr = None, и любой print внутри
    библиотек (yt-dlp пишет предупреждения) уронил бы программу. Пишем всё
    в файл журнала — там же потом искать причину, если что-то сломалось."""
    if sys.stderr is not None:
        return
    log_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "player.log", "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log


def self_check() -> int:
    """MusicPlayer.exe --check: пройти весь путь до звука без окна и записать
    итог в журнал. Нужен, чтобы проверить сборку (не потерялись ли файлы)
    и понять, что сломалось, если YouTube вдруг перестал отдавать треки."""
    try:
        yt = YouTubeMusicSource()
        track = yt.search("MACAN Май")[0]
        print("поиск: ok —", track.title, "/", track.artist)
        stream = yt.resolve(track)
        print("ссылка на звук: ok")
        if yt.has_video(track):
            yt.resolve(track, video=True)
            print("ссылка на клип: ok")
        Engine().close()
        print("mpv: ok")
        print("ПРОВЕРКА ПРОЙДЕНА")
        return 0
    except Exception:
        import traceback
        traceback.print_exc()
        print("ПРОВЕРКА НЕ ПРОЙДЕНА")
        return 1


def main() -> None:
    app = QApplication(sys.argv)
    # Имя приложения Qt использует для путей: кэш обложек ляжет в
    # %LOCALAPPDATA%\MusicPlayer\cache, а библиотека — в %APPDATA%\MusicPlayer.
    app.setApplicationName("MusicPlayer")
    redirect_output_to_log()  # после имени: от него зависит папка журнала
    app.setWindowIcon(QIcon(str(BASE_DIR / "assets" / "icon.png")))
    if "--check" in sys.argv:
        sys.exit(self_check())
    apply_dark_theme(app)
    data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    library = Library(data_dir / "library.db")

    # Источники создаём ДО движка: YTMusic() меняет локаль процесса,
    # а Engine при создании возвращает нужную mpv.
    sources = {s.name: s for s in (LocalFileSource(), YouTubeMusicSource())}
    window = MainWindow(Engine(), sources, library)
    window.show()
    if len(sys.argv) > 1:
        window.open_path(sys.argv[1])
    code = app.exec()
    library.close()
    sys.exit(code)


if __name__ == "__main__":
    main()
