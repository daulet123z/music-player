"""Запуск оконного плеера.

    .venv\\Scripts\\python main.py              — поиск в YouTube Music
    .venv\\Scripts\\python main.py песня.mp3    — сразу играть локальный файл
"""
import sys
from pathlib import Path

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from player.engine import Engine
from player.library import Library
from player.sources import LocalFileSource
from player.sources.ytmusic import YouTubeMusicSource
from player.ui.main_window import MainWindow
from player.ui.theme import apply_dark_theme


def main() -> None:
    app = QApplication(sys.argv)
    # Имя приложения Qt использует для путей: кэш обложек ляжет в
    # %LOCALAPPDATA%\MusicPlayer\cache, а библиотека — в %APPDATA%\MusicPlayer.
    app.setApplicationName("MusicPlayer")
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
