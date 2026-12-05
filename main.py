"""Запуск оконного плеера.

    .venv\\Scripts\\python main.py              — поиск в YouTube Music
    .venv\\Scripts\\python main.py песня.mp3    — сразу играть локальный файл
"""
import sys

from PySide6.QtWidgets import QApplication

from player.engine import Engine
from player.sources import LocalFileSource
from player.sources.ytmusic import YouTubeMusicSource
from player.ui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    # Имя приложения Qt использует для путей: кэш обложек ляжет в
    # %LOCALAPPDATA%\MusicPlayer\cache, а не в безымянную общую папку.
    app.setApplicationName("MusicPlayer")
    # Источники создаём ДО движка: YTMusic() меняет локаль процесса,
    # а Engine при создании возвращает нужную mpv.
    sources = {s.name: s for s in (LocalFileSource(), YouTubeMusicSource())}
    window = MainWindow(Engine(), sources)
    window.show()
    if len(sys.argv) > 1:
        window.open_path(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
