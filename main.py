"""Запуск оконного плеера.

    .venv\\Scripts\\python main.py              — пустое окно, файл через «Открыть»
    .venv\\Scripts\\python main.py песня.mp3    — сразу играть файл
"""
import sys

from PySide6.QtWidgets import QApplication

from player.engine import Engine
from player.ui.main_window import MainWindow


def main() -> None:
    app = QApplication(sys.argv)
    window = MainWindow(Engine())
    window.show()
    if len(sys.argv) > 1:
        window.open_path(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
