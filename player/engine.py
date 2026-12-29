"""Обёртка над libmpv: всё, что плеер умеет делать со звуком.

Зачем обёртка, а не mpv напрямую везде: если когда-нибудь сменим движок
(например, на VLC), переписать придётся только этот файл.

Плавный переход (кроссфейд). Один mpv играет один файл, а при переходе
нужно звучать двум трекам сразу. Поэтому плееров mpv два: «активный» — тот,
что играет текущий трек, и запасной. При переходе следующий трек запускается
в запасном, и он становится активным, а старый в это время затихает и
останавливается. Всё остальное окно видит только у активного плеера:
позицию, длительность, конец трека — события затихающего отбрасываются.
Второй плеер создаётся при первом переходе: кто переходы выключил, за него не платит.
"""
from __future__ import annotations

import locale
import math
import threading
from typing import Callable

import mpv  # libmpv-2.dll ищется в libs/ — путь настроен в player/__init__.py

from .equalizer import EqualizerSettings, audio_filters
from .sources import Stream

FADE_STEP = 0.05     # с: громкость при переходе меняем 20 раз в секунду
AUDIO_FAILED = -14   # MPV_ERROR_AO_INIT_FAILED
SILENT_DB = -90.0    # ниже этого — уже не слышно


def fade_gains(t: float) -> tuple[float, float]:
    """Усиление (дБ) уходящего и приходящего трека в момент t ∈ [0, 1].

    Кривые «равной мощности» (cos/sin): в середине оба трека по −3 дБ, и
    суммарная громкость не проваливается, как при простой линейной смене.
    """
    t = min(1.0, max(0.0, t))
    def db(amplitude: float) -> float:
        return SILENT_DB if amplitude <= 1e-4 else max(SILENT_DB, 20 * math.log10(amplitude))
    return db(math.cos(t * math.pi / 2)), db(math.sin(t * math.pi / 2))


class Engine:
    def __init__(self) -> None:
        # libmpv отказывается работать, если числа в локали пишутся не через
        # точку (LC_NUMERIC != "C"), а некоторые библиотеки её меняют.
        locale.setlocale(locale.LC_NUMERIC, "C")
        self._observers: list[tuple[str, Callable]] = []
        self._end_callbacks: list[Callable[[str], None]] = []
        self._wid: int | None = None
        self._af = ""
        self._equalizer = EqualizerSettings()
        self._normalize = False
        self._volume: float | None = None
        self._players = [self._new_player()]
        self._active = 0
        self._fade_stop: threading.Event | None = None
        self._fade_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.serial = 0   # номер запущенного файла: место прежнего, пришедшее с опозданием, — не место нового

    def _new_player(self) -> mpv.MPV:
        # video=False: нам нужен только звук, окно видео mpv не откроет.
        # ytdl=False: ссылки на YouTube получаем сами (см. sources/ytmusic.py),
        # mpv их сам не разрешает — так быстрее и под нашим контролем.
        # hwdec: видео (клипы) декодирует видеокарта, а не процессор.
        player = mpv.MPV(video=False, ytdl=False, hwdec="auto-safe")
        if self._wid is not None:
            player.wid = self._wid
        if self._af:
            player.af = self._af
        if self._volume is not None:
            player.volume = self._volume
        for prop, callback in self._observers:
            self._attach_observer(player, prop, callback)
        self._attach_end(player)
        return player

    @property
    def _mpv(self) -> mpv.MPV:
        return self._players[self._active]

    def set_video_window(self, window_id: int) -> None:
        """Куда рисовать видео: id (HWND) нативного окна Qt. mpv создаст в нём
        свою картинку сам. Задаём один раз — окно потом только прячут/показывают."""
        self._wid = window_id
        for player in self._players:
            player.wid = window_id

    def play(self, stream: Stream, start: float | None = None) -> None:
        """start — с какой секунды начать (продолжить после перезапуска плеера)."""
        self.finish_fade()
        self._load(self._mpv, stream, start)
        self.serial += 1

    def stop(self) -> None:
        """Замолчать: новая песня не открылась, а прежняя уже не та, что на экране."""
        self.finish_fade()
        self._mpv.command("stop")

    def set_paused(self, on: bool) -> None:
        self.finish_fade()
        self._mpv.pause = on

    def crossfade(self, stream: Stream, seconds: float) -> None:
        """Запустить stream, плавно сменив им текущий трек за seconds секунд.
        Если сейчас ничего не играет (или это клип) — просто запустить."""
        if self.finished or stream.video or seconds <= 0 or self.paused:
            self.play(stream)
            return
        self.finish_fade()
        if len(self._players) == 1:
            self._players.append(self._new_player())
        old, self._active = self._mpv, 1 - self._active
        new = self._mpv
        out_db, in_db = fade_gains(0)
        new.volume_gain = in_db
        new.pause = False
        self._load(new, stream, None)
        self.serial += 1
        stop = threading.Event()
        self._fade_stop = stop
        self._fade_thread = threading.Thread(
            target=self._run_fade, args=(old, new, seconds, stop), daemon=True, name="crossfade")
        self._fade_thread.start()

    def _run_fade(self, old: mpv.MPV, new: mpv.MPV, seconds: float, stop: threading.Event) -> None:
        steps = max(1, round(seconds / FADE_STEP))
        try:
            for i in range(1, steps + 1):
                if stop.wait(FADE_STEP):
                    return  # переход прервали (пауза, перемотка, другой трек) — доделает finish_fade
                out_db, in_db = fade_gains(i / steps)
                old.volume_gain = out_db
                new.volume_gain = in_db
            self._end_fade(old, new)
        except (mpv.ShutdownError, SystemError):
            pass  # плеер закрывают

    def _end_fade(self, old: mpv.MPV, new: mpv.MPV) -> None:
        with self._lock:
            try:
                old.command("stop")
                old.volume_gain = 0.0
                new.volume_gain = 0.0
            except (mpv.ShutdownError, SystemError):
                pass

    def finish_fade(self) -> None:
        """Прервать переход: старый трек — остановить, новый — на полную громкость."""
        stop, thread = self._fade_stop, self._fade_thread
        if stop is None:
            return
        self._fade_stop = self._fade_thread = None
        stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1)
        self._end_fade(self._players[1 - self._active], self._mpv)

    @property
    def fading(self) -> bool:
        return self._fade_thread is not None and self._fade_thread.is_alive()

    @staticmethod
    def _load(player: mpv.MPV, stream: Stream, start: float | None) -> None:
        # Заголовки задаём перед каждым треком: у онлайн-потока они свои,
        # у локального файла их нет (пустой список).
        player.http_header_fields = [f"{k}: {v}" for k, v in stream.headers.items()]
        # Опции loadfile действуют только на этот файл. start лучше, чем
        # запустить с начала и сразу перемотать: не будет слышно первых долей секунды.
        options = {"start": f"{start:.2f}"} if start else {}
        # Плеер создан без видео (video=False); для клипа включаем картинку
        # только на этот файл. Звук YouTube отдаёт отдельно — audio-file.
        if stream.video:
            options["vid"] = "auto"
            if stream.audio_uri:
                options["audio_file"] = stream.audio_uri
        player.loadfile(stream.uri, **options)

    def add_video(self, stream: Stream) -> None:
        """Подключить картинку клипа к уже играющему звуку (куда рисовать — задано
        в set_video_window). Песня не перезапускается. Ждёт сеть — только из
        фона; не вышло или трек тем временем сменился — исключение."""
        player = self._mpv
        player.http_header_fields = [f"{k}: {v}" for k, v in stream.headers.items()]
        player.command("video-add", stream.uri, "select")

    def show_video(self, window_id: int) -> None:
        """Показать картинку играющего клипа в окне window_id (в том числе перенести
        из другого окна), не прерывая звук. mpv создаёт картинку заново, поэтому
        сначала её выключаем: новое окно он берёт только при создании."""
        try:
            self._mpv.vid = "no"
            self.set_video_window(window_id)
            self._mpv.vid = "auto"
        except SystemError:
            pass  # ничего не играет

    def hide_video(self) -> None:
        """Выключить картинку у текущего файла, не прерывая звук."""
        try:
            self._mpv.vid = "no"
        except SystemError:
            pass  # ничего не играет — выключать нечего

    def toggle_pause(self) -> bool:
        """Переключить паузу, вернуть новое состояние (True = на паузе)."""
        self.finish_fade()  # на паузу посреди перехода — сразу к новому треку
        self._mpv.pause = not self._mpv.pause
        return self._mpv.pause

    def seek(self, seconds: float) -> None:
        """Относительная перемотка: +10 вперёд, -10 назад."""
        self._seek(seconds, "relative")

    def seek_to(self, seconds: float) -> None:
        """Абсолютная перемотка: на указанную секунду от начала."""
        self._seek(seconds, "absolute")

    def _seek(self, seconds: float, reference: str) -> None:
        self.finish_fade()
        try:
            self._mpv.seek(seconds, reference=reference)
        except SystemError:
            # mpv отказывает в перемотке, пока файл ещё открывается (первые доли
            # секунды после выбора трека) или когда ничего не играет. Для
            # пользователя это «нажал слишком рано» — просто ничего не делаем.
            pass

    # --- Фильтры: эквалайзер и выравнивание громкости ------------------------------

    def set_equalizer(self, settings: EqualizerSettings) -> None:
        """Применить эквалайзер. Свойство af — цепочка аудиофильтров mpv; она
        действует на все следующие треки, пока её не заменят. Замена во время
        игры занимает ~15 мс и воспроизведение не прерывает."""
        self._equalizer = settings
        self._apply_filters()

    def set_normalize(self, on: bool) -> None:
        """Выравнивать громкость треков (тихие громче, громкие тише)."""
        self._normalize = on
        self._apply_filters()

    def _apply_filters(self) -> None:
        self._af = audio_filters(self._equalizer, self._normalize)
        for player in self._players:
            player.af = self._af

    @property
    def volume(self) -> float:
        return self._mpv.volume

    @volume.setter
    def volume(self, value: float) -> None:
        # Громкость пользователя — на обоих плеерах; затухание при переходе
        # идёт отдельной ручкой (volume-gain), чтобы не дёргать ползунок.
        self._volume = max(0.0, min(100.0, value))
        for player in self._players:
            player.volume = self._volume

    @property
    def position(self) -> float | None:
        return self._mpv.time_pos  # None, пока файл не загружен

    @property
    def duration(self) -> float | None:
        return self._mpv.duration

    @property
    def finished(self) -> bool:
        return self._mpv.idle_active  # mpv ничего не играет

    @property
    def paused(self) -> bool:
        return self._mpv.pause

    # --- Подписки на события -------------------------------------------------
    # mpv сообщает об изменениях сам (вместо того чтобы мы спрашивали его
    # каждые N мс). ВАЖНО: callback вызывается из ВНУТРЕННЕГО потока mpv,
    # а не из главного. Поэтому в GUI их нельзя напрямую трогать виджеты —
    # см. player/ui/bridge.py.
    # Callback = функция одного аргумента (новое значение).
    # Доходят только события активного плеера: затухающий старый трек для
    # окна уже закончился.

    def on_position(self, callback: Callable[[float | None], None]) -> None:
        self._observe("time-pos", callback)

    def on_duration(self, callback: Callable[[float | None], None]) -> None:
        self._observe("duration", callback)

    def on_pause(self, callback: Callable[[bool], None]) -> None:
        self._observe("pause", callback)

    def on_volume(self, callback: Callable[[float], None]) -> None:
        self._observe("volume", callback)

    def on_idle(self, callback: Callable[[bool], None]) -> None:
        """True — ничего не играет (трек доиграл или ещё не открыт)."""
        self._observe("idle-active", callback)

    def on_track_end(self, callback: Callable[[str], None]) -> None:
        """Трек закончился сам: "eof" — доиграл, "error" — не смог играть, "audio" —
        играть некуда: наушники сели, монитор со звуком выключили.

        Почему не idle: idle ничего не говорит о ПРИЧИНЕ. А нам важно отличить
        «доиграл» (пора следующий) от «трек заменили новым» (ничего не делать).
        mpv сообщает причину в событии end-file.
        """
        self._end_callbacks.append(callback)

    def _attach_end(self, player: mpv.MPV) -> None:
        reasons = {
            mpv.MpvEventEndFile.EOF: "eof",
            mpv.MpvEventEndFile.ERROR: "error",
            # RESTARTED / ABORTED (заменили трек, stop) / QUIT — не наш случай
        }

        @player.event_callback("end-file")
        def handler(event) -> None:
            reason = reasons.get(event.data.reason)
            if reason == "error" and event.data.error == AUDIO_FAILED:
                reason = "audio"
            if reason and player is self._mpv:
                for callback in self._end_callbacks:
                    callback(reason)

    def _observe(self, prop: str, callback: Callable) -> None:
        self._observers.append((prop, callback))
        for player in self._players:
            self._attach_observer(player, prop, callback)

    def _attach_observer(self, player: mpv.MPV, prop: str, callback: Callable) -> None:
        # python-mpv передаёт (имя_свойства, значение); имя нам не нужно.
        def handler(_name, value) -> None:
            if player is self._mpv:
                callback(value)
        player.observe_property(prop, handler)

    def wait_until_loaded(self, timeout: float = 5.0) -> None:
        self._mpv.wait_until_playing(timeout=timeout)

    def close(self) -> None:
        stop = self._fade_stop
        if stop is not None:
            stop.set()
        for player in self._players:
            player.terminate()
