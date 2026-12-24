"""Сайт Spotify в скрытом окне браузера (ПК): прочитать свою библиотеку.

Зачем так. Официальный доступ Spotify даёт программе владельца с Premium и ещё
пяти людям — друзьям плеер так не раздать. Поэтому открываем обычный сайт
open.spotify.com под входом человека, в настоящем Chrome или Edge, только без
окна. Сайт сам получает доступ и сам спрашивает у Spotify плейлисты; мы
запоминаем эти его запросы и повторяем их со следующей страницей списка или с
другим плейлистом. Ничего не подделываем: ни ключей сайта, ни его кодов.
Только читаем. Музыку отсюда не берём.

Вход живёт в окне инкогнито — на диск не попадает; ключ доступа, который сайт
получает на час, не покидает страницу.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import tempfile
import time
from ctypes import wintypes
from typing import Any

import requests

from .browser_login import _free_port, _remove, _remove_old_profiles, find_browser
from .spotify_page import PAGE_TIMEOUT, QUERY_TIMEOUT, SITE, SignedOut, SpotifyPage, SpotifyWebError  # noqa: F401

PROFILE_PREFIX = "musicplayer-web-"
START_TIMEOUT = 20.0   # запуск браузера
# Картинки и шрифты не нужны. Через track-playback сайт объявляет себя ещё одним
# проигрывателем: без него в приложении Spotify не появится лишнее устройство.
BLOCKED = ["*i.scdn.co*", "*.woff2*", "*.png*", "*.jpg*", "*.mp4*", "*dealer*", "*track-playback*", "*/service-worker.js*",
           "*googletagmanager*", "*google-analytics*", "*doubleclick*"]
_HEADERS = {"accept", "accept-language", "app-platform", "authorization", "client-token", "content-type",
            "spotify-app-version"}


class SpotifyWeb(SpotifyPage):
    """with SpotifyWeb(cookies) as web: web.open("/collection/tracks"); web.query("libraryV3", offset=50)

    Медленно (браузер запускается несколько секунд) — только из фона и из одного потока."""

    def __init__(self, cookies: dict[str, str]) -> None:
        super().__init__(cookies)
        self._process: subprocess.Popen | None = None
        self._job: Any = None
        self._ws: Any = None
        self._profile = ""
        self._number = 0
        self._requests: dict[str, dict] = {}   # имя запроса сайта -> сам запрос (последний)
        self._answers: dict[int, dict] = {}    # ответы браузера, пришедшие раньше, чем их ждали
        self._token_request = ""               # запрос сайта за доступом: в ответе видно, гость ли мы

    # --- Браузер -----------------------------------------------------------------------

    def __enter__(self) -> SpotifyWeb:
        try:
            self._start()
        except BaseException:
            self.close()
            raise
        return self

    def _start(self) -> None:
        from websockets.sync.client import connect
        browser = find_browser()
        if browser is None:
            raise SpotifyWebError("Для Spotify нужен Chrome или Edge — на этом компьютере их нет")
        _remove_old_profiles(PROFILE_PREFIX)
        self._profile = tempfile.mkdtemp(prefix=PROFILE_PREFIX)
        port = _free_port()
        private = "--inprivate" if browser.lower().endswith("msedge.exe") else "--incognito"
        try:
            self._process = subprocess.Popen([
                browser, "--headless=new", private, f"--user-data-dir={self._profile}",
                f"--remote-debugging-port={port}", "--remote-debugging-address=127.0.0.1", "--no-first-run",
                "--no-default-browser-check", "--mute-audio", "--window-size=1200,900", "about:blank"])
        except OSError as err:
            raise SpotifyWebError("Не получилось запустить браузер") from err
        self._job = _die_with_us(self._process)
        http = requests.Session()
        http.trust_env = False   # к своему же компьютеру — мимо системного прокси
        end, address = time.monotonic() + START_TIMEOUT, ""
        while not address:
            if time.monotonic() > end:
                raise SpotifyWebError("Браузер не запустился. Попробуй ещё раз")
            try:
                targets = http.get(f"http://127.0.0.1:{port}/json/list", timeout=2).json()
                address = next((t["webSocketDebuggerUrl"] for t in targets if t.get("type") == "page"), "")
            except (requests.RequestException, ValueError):
                pass
            if not address:
                time.sleep(0.15)
        self._ws = connect(address, proxy=None, open_timeout=5, close_timeout=1, max_size=None).__enter__()
        self._ask("Network.enable", maxPostDataSize=1_000_000)
        self._ask("Network.setBlockedURLs", urls=BLOCKED)
        self._ask("Network.setCookies", cookies=[
            {"name": name, "value": value, "domain": ".spotify.com", "path": "/", "secure": True}
            for name, value in self._cookies.items()])

    def stop(self) -> None:
        """Бросить работу — из любого потока. Разговор с браузером оборвётся, with закончится ошибкой."""
        super().stop()
        process = self._process
        if process is not None:
            process.terminate()

    def close(self) -> None:
        if self._ws is not None:
            try:
                self._send("Browser.close")
                self._ws.close()
            except Exception:  # браузер уже закрылся
                pass
            self._ws = None
        if self._process is not None:
            try:
                self._process.wait(5)
            except subprocess.TimeoutExpired:
                self._process.terminate()   # наш, с временным профилем
            self._process = None
        if self._job:
            ctypes.windll.kernel32.CloseHandle(self._job)
            self._job = None
        if self._profile:
            _remove(self._profile)
            self._profile = ""

    # --- Разговор с браузером ------------------------------------------------------------

    def _send(self, method: str, **params) -> int:
        self._number += 1
        self._ws.send(json.dumps({"id": self._number, "method": method, "params": params}))
        return self._number

    def _receive(self, timeout: float) -> bool:
        """Принять одно сообщение браузера. False — за это время ничего не пришло."""
        from websockets.exceptions import ConnectionClosed
        try:
            message = json.loads(self._ws.recv(timeout=max(0.01, timeout)))
        except TimeoutError:
            return False
        except ConnectionClosed as err:
            raise SpotifyWebError("Браузер закрылся посреди работы. Попробуй ещё раз") from err
        if "id" in message:
            self._answers[message["id"]] = message
        elif message.get("method") == "Network.requestWillBeSent":
            self._on_request(message["params"])
        elif message.get("method") == "Network.loadingFinished" and \
                message["params"]["requestId"] == self._token_request:
            self._token_request = ""
            self._read_token_answer(message["params"]["requestId"])
        return True

    def _wait(self, number: int, timeout: float) -> dict:
        end = time.monotonic() + timeout
        while number not in self._answers:
            left = end - time.monotonic()
            if left <= 0:
                raise SpotifyWebError("Spotify не отвечает. Попробуй позже")
            self._receive(left)
        answer = self._answers.pop(number)
        return answer.get("result") or {}

    def _ask(self, method: str, timeout: float = 10.0, **params) -> dict:
        return self._wait(self._send(method, **params), timeout)

    def _on_request(self, params: dict) -> None:
        request = params["request"]
        url = request["url"]
        if url.startswith(SITE + "/api/token"):
            self._token_request = params["requestId"]
        if "/pathfinder/" not in url or request.get("method") != "POST":
            return
        try:
            body = json.loads(request.get("postData") or "")
            name = body["operationName"]
        except (ValueError, KeyError, TypeError):
            return
        headers = {k: v for k, v in request["headers"].items() if k.lower() in _HEADERS}
        self._requests[name] = {"url": url, "headers": headers, "body": body}

    def _read_token_answer(self, request_id: str) -> None:
        # В ответе — и сам ключ доступа; нам нужно только, гость это или вошедший.
        try:
            body = json.loads(self._ask("Network.getResponseBody", requestId=request_id).get("body") or "")
        except ValueError:
            return
        if isinstance(body.get("isAnonymous"), bool):
            self._signed_in = not body["isAnonymous"]

    # --- Сайт ---------------------------------------------------------------------------

    def open(self, path: str) -> None:
        self._ask("Page.navigate", timeout=PAGE_TIMEOUT, url=SITE + path)

    def asked(self, name: str) -> dict:
        return dict(self._requests[name]["body"].get("variables") or {})

    def _names(self) -> dict:
        return self._requests

    def _listen(self, timeout: float) -> None:
        self._receive(timeout)

    def _ask_all(self, name: str, variables: list[dict]) -> list[tuple[int, str]]:
        return [self._fetched(number) for number in [self._fetch(name, v) for v in variables]]

    def _fetch(self, name: str, variables: dict) -> int:
        request = self._requests[name]
        body = {**request["body"], "variables": {**(request["body"].get("variables") or {}), **variables}}
        code = ("fetch(%s,{method:'POST',headers:%s,body:%s}).then(async r=>JSON.stringify([r.status,await r.text()]))"
                % (json.dumps(request["url"]), json.dumps(request["headers"]), json.dumps(json.dumps(body))))
        return self._send("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)

    def _fetched(self, number: int) -> tuple[int, str]:
        value = (self._wait(number, QUERY_TIMEOUT).get("result") or {}).get("value")
        if not isinstance(value, str):
            return 503, ""   # fetch не удался: сеть пропала или страница как раз перешла дальше
        status, text = json.loads(value)
        return status, text

    def cookies(self) -> dict[str, str]:
        """Те же cookie, что нам дали, — в нынешнем виде: сайт их иногда продлевает."""
        found = {c["name"]: c["value"] for c in self._ask("Network.getCookies", urls=[SITE]).get("cookies") or []}
        return {name: found.get(name) or value for name, value in self._cookies.items()}


# --- Чтобы невидимый браузер не остался без хозяина ---------------------------------------

class _BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("Basic", _BasicLimits), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _die_with_us(process: subprocess.Popen):
    """Плеер закрыли или он упал — Windows сама закроет и этот браузер: он в «задании»
    (job object), которое держим мы. Окна у него нет, руками его не закрыть."""
    if os.name != "nt":
        return None
    kernel = ctypes.windll.kernel32
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limits = _ExtendedLimits()
    limits.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if job and kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)) \
            and kernel.AssignProcessToJobObject(job, int(process._handle)):
        return job
    if job:
        kernel.CloseHandle(job)
    return None
