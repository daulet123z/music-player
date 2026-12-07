"""Обёртка над libmpv: всё, что плеер умеет делать со звуком.

Зачем обёртка, а не mpv напрямую везде: если когда-нибудь сменим движок
(например, на VLC), переписать придётся только этот файл.
"""
from __future__ import annotations

import locale
from typing import Callable

import mpv  # libmpv-2.dll ищется в libs/ — путь настроен в player/__init__.py

from .equalizer import EqualizerSettings, af_chain
from .sources import Stream


class Engine:
    def __init__(self) -> None:
        # libmpv отказывается работать, если числа в локали пишутся не через
        # точку (LC_NUMERIC != "C"), а некоторые библиотеки её меняют.
        locale.setlocale(locale.LC_NUMERIC, "C")
        # video=False: нам нужен только звук, окно видео mpv не откроет.
        # ytdl=False: ссылки на YouTube получаем сами (см. sources/ytmusic.py),
        # mpv их сам не разрешает — так быстрее и под нашим контролем.
        # hwdec: видео (клипы) декодирует видеокарта, а не процессор.
        self._mpv = mpv.MPV(video=False, ytdl=False, hwdec="auto-safe")

    def set_video_window(self, window_id: int) -> None:
        """Куда рисовать видео: id (HWND) нативного окна Qt. mpv создаст в нём
        свою картинку сам. Задаём один раз — окно потом только прячут/показывают."""
        self._mpv.wid = window_id

    def play(self, stream: Stream, start: float | None = None) -> None:
        """start — с какой секунды начать (продолжить после перезапуска плеера)."""
        # Заголовки задаём перед каждым треком: у онлайн-потока они свои,
        # у локального файла их нет (пустой список).
        self._mpv.http_header_fields = [f"{k}: {v}" for k, v in stream.headers.items()]
        # Опции loadfile действуют только на этот файл. start лучше, чем
        # запустить с начала и сразу перемотать: не будет слышно первых долей секунды.
        options = {"start": f"{start:.2f}"} if start else {}
        # Плеер создан без видео (video=False); для клипа включаем картинку
        # только на этот файл. Звук YouTube отдаёт отдельно — audio-file.
        if stream.video:
            options["vid"] = "auto"
            if stream.audio_uri:
                options["audio_file"] = stream.audio_uri
        self._mpv.loadfile(stream.uri, **options)

    def hide_video(self) -> None:
        """Выключить картинку у текущего файла, не прерывая звук."""
        try:
            self._mpv.vid = "no"
        except SystemError:
            pass  # ничего не играет — выключать нечего

    def toggle_pause(self) -> bool:
        """Переключить паузу, вернуть новое состояние (True = на паузе)."""
        self._mpv.pause = not self._mpv.pause
        return self._mpv.pause

    def seek(self, seconds: float) -> None:
        """Относительная перемотка: +10 вперёд, -10 назад."""
        self._seek(seconds, "relative")

    def seek_to(self, seconds: float) -> None:
        """Абсолютная перемотка: на указанную секунду от начала."""
        self._seek(seconds, "absolute")

    def _seek(self, seconds: float, reference: str) -> None:
        try:
            self._mpv.seek(seconds, reference=reference)
        except SystemError:
            # mpv отказывает в перемотке, пока файл ещё открывается (первые доли
            # секунды после выбора трека) или когда ничего не играет. Для
            # пользователя это «нажал слишком рано» — просто ничего не делаем.
            pass

    def set_equalizer(self, settings: EqualizerSettings) -> None:
        """Применить эквалайзер. Свойство af — цепочка аудиофильтров mpv; она
        действует на все следующие треки, пока её не заменят. Замена во время
        игры занимает ~15 мс и воспроизведение не прерывает."""
        self._mpv.af = af_chain(settings)

    @property
    def volume(self) -> float:
        return self._mpv.volume

    @volume.setter
    def volume(self, value: float) -> None:
        self._mpv.volume = max(0.0, min(100.0, value))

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
        """Трек закончился сам: "eof" — доиграл, "error" — не смог играть.

        Почему не idle: idle ничего не говорит о ПРИЧИНЕ. А нам важно отличить
        «доиграл» (пора следующий) от «трек заменили новым» (ничего не делать).
        mpv сообщает причину в событии end-file.
        """
        reasons = {
            mpv.MpvEventEndFile.EOF: "eof",
            mpv.MpvEventEndFile.ERROR: "error",
            # RESTARTED / ABORTED (заменили трек, stop) / QUIT — не наш случай
        }

        @self._mpv.event_callback("end-file")
        def handler(event) -> None:
            reason = reasons.get(event.data.reason)
            if reason:
                callback(reason)

    def _observe(self, prop: str, callback: Callable) -> None:
        # python-mpv передаёт (имя_свойства, значение); имя нам не нужно.
        self._mpv.observe_property(prop, lambda _name, value: callback(value))

    def wait_until_loaded(self, timeout: float = 5.0) -> None:
        self._mpv.wait_until_playing(timeout=timeout)

    def close(self) -> None:
        self._mpv.terminate()
