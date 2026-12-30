"""Запуск оконного плеера.

    .venv\\Scripts\\python main.py              — поиск в YouTube Music
    .venv\\Scripts\\python main.py песня.mp3    — сразу играть локальный файл
    .venv\\Scripts\\python main.py --check      — проверить путь до звука без окна
    .venv\\Scripts\\python main.py --quit       — закрыть запущенный плеер (он может быть в трее)

Собрать exe и ярлык на рабочем столе: build.ps1 (как — в его начале).
У exe ошибки пишутся в %LOCALAPPDATA%\\MusicPlayer\\player.log, итог --check — в check.log.
"""
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QStandardPaths, QThreadPool
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from player.engine import Engine
from player.library import Library
from player.sources import LocalFileSource
from player.sources.soundcloud import SoundCloudSource
from player.sources.spotify import SpotifySource
from player.sources.ytmusic import YouTubeMusicSource
from player.spotify_web import SpotifyWeb
from player.support import JsonStore
from player.ui.main_window import MainWindow
from player.ui.single_instance import InstanceServer, is_first_instance, send_to_running
from player.ui.theme import apply_dark_theme


# Где лежат файлы программы: в собранном exe — во временной папке сборки
# (_MEIPASS), при запуске из исходников — рядом с main.py.
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def redirect_output_to_log(name: str) -> None:
    """В exe без консоли sys.stdout/stderr = None, и любой print внутри
    библиотек (yt-dlp пишет предупреждения) уронил бы программу. Пишем всё
    в файл журнала — там же потом искать причину, если что-то сломалось."""
    # В Linux вывод есть всегда; из меню его никто не видит — тоже в файл.
    unseen = sys.platform == "linux" and hasattr(sys, "_MEIPASS") and not (sys.stderr and sys.stderr.isatty())
    if sys.stderr is not None and not unseen:
        return
    log_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    log_dir.mkdir(parents=True, exist_ok=True)
    try:  # журнал прошлого запуска: плеер упал, его открыли снова и пишут о проблеме
        (log_dir / name).replace(log_dir / f"previous-{name}")
    except OSError:
        pass
    log = open(log_dir / name, "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = log


def finish(code: int) -> None:
    """Выйти, не дожидаясь начатых поисков и загрузок (бывало — по полминуты без окна).

    Всё нужное к этому времени сохранено. Несколько секунд даём только на то, что
    в фоне дописывает файлы: например, обновлённый вход SoundCloud — он одноразовый."""
    began = time.monotonic()
    done = QThreadPool.globalInstance().waitForDone(5000)
    print(f"Выход: фоновые дела {'закончены' if done else 'брошены'} за {time.monotonic() - began:.1f} с")
    if sys.stdout:
        sys.stdout.flush()
    os._exit(code)   # sys.exit ждал бы все потоки до конца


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
        sc = SoundCloudSource()
        track = sc.search("MACAN")[0]
        print("SoundCloud поиск: ok —", track.title, "/", track.artist)
        sc.resolve(track)
        print("SoundCloud ссылка на звук: ok")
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
    if sys.platform == "linux":
        app.setDesktopFileName("music-player")   # чтобы панель задач нашла наш значок
    app.setWindowIcon(QIcon(str(BASE_DIR / "assets" / "icon.png")))
    # Журнал --check — отдельный файл: проверка может идти при открытом плеере,
    # и player.log работающего плеера стирать нельзя.
    if "--check" in sys.argv:
        redirect_output_to_log("check.log")
        sys.exit(self_check())
    already_running = not is_first_instance()
    if "--quit" in sys.argv:
        # Закрыть запущенный плеер по-хорошему, с сохранением очереди и места
        # (так делает build.ps1 перед пересборкой).
        sys.exit(0 if already_running and send_to_running("quit", wait=20) else 1)
    file_arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if already_running:
        # Плеер уже работает (или ещё грузится, или спрятан в трее) — показываем
        # его, а файл из командной строки открываем в нём же. Второй не запускаем,
        # даже если не дождались ответа.
        # Прежний как раз закрывается — ждём, пока он уйдёт, и запускаемся сами.
        message, end = f"open\t{file_arg}" if file_arg else "show", time.monotonic() + 30
        while True:
            if send_to_running(message):
                sys.exit(0)
            if is_first_instance():
                break
            if time.monotonic() > end:
                sys.exit(0)
            time.sleep(0.3)
    # Только теперь, когда ясно, что мы — единственный плеер: журнал открывается
    # на перезапись, и второй запуск не должен стирать журнал первого.
    redirect_output_to_log("player.log")

    def on_message(message: str) -> None:
        if message == "quit":
            window.quit_app()
            return
        window.show_window()
        if message.startswith("open\t"):
            window.open_path(message.split("\t", 1)[1])
    # Канал открываем СРАЗУ, до долгой загрузки (~8 с): иначе двойной щелчок по
    # ярлыку, пока плеер грузится, запустил бы второй плеер. Пришедшие сейчас
    # сообщения Qt отдаст только в app.exec() — окно к тому времени уже есть
    # (on_message берёт window в момент вызова, а не создания).
    server = InstanceServer(on_message)

    # Фоновые дела почти всё время ждут сеть. По умолчанию их идёт не больше, чем ядер (четыре):
    # пока обновлялись плейлисты и качалась песня, выбранная ждала бы своей очереди.
    QThreadPool.globalInstance().setMaxThreadCount(32)
    apply_dark_theme(app)
    data_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation))
    library = Library(data_dir / "library.db")

    # Источники создаём ДО движка: YTMusic() меняет локаль процесса,
    # а Engine при создании возвращает нужную mpv.
    youtube, soundcloud = YouTubeMusicSource(), SoundCloudSource()
    local_dir = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    matches = JsonStore(local_dir / "spotify.json")   # какая запись подошла песне Spotify
    spotify = SpotifySource(youtube, SpotifyWeb, matches.get, matches.set, spare=soundcloud)
    sources = {s.name: s for s in (LocalFileSource(), youtube, soundcloud, spotify)}
    window = MainWindow(Engine(), sources, library)
    app.aboutToQuit.connect(spotify.stop)   # не ждать скрытый браузер
    window.show()
    window.start_support_checks()
    if file_arg:
        window.open_path(file_arg)

    code = app.exec()
    server.close()   # на сообщения отвечать уже некому: новый запуск пусть не ждёт ответа
    library.close()
    finish(code)


if __name__ == "__main__":
    main()
