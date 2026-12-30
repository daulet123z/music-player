"""Вход на сайте площадки в отдельном окне браузера (ПК).

Открываем установленный Chrome или Edge с пустым временным профилем, в режиме
инкогнито, на странице входа площадки. Человек входит сам — пароль плеер не
видит. Когда вход выполнен, забираем из этого окна cookie (то же, что иначе
копируют руками из DevTools), закрываем окно и стираем профиль. Обычный браузер
с его закладками и аккаунтами не трогаем: у окна свой, пустой профиль.

С окном говорим по DevTools Protocol: порт слушает только этот компьютер и
живёт, пока окно открыто. На страницах ничего не нажимаем и не запускаем —
только спрашиваем адрес открытой страницы и cookie своей площадки.

Почему не браузер внутри плеера: Google такие окна ко входу не пускает, а ещё
это +150 МБ к программе.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote, urlparse

import requests

PROFILE_PREFIX = "musicplayer-login-"


class BrowserLoginError(Exception):
    """Текст — для человека."""


class Cancelled(BrowserLoginError):
    """Окно закрыли или нажали «Отмена»: это не ошибка."""


@dataclass(frozen=True)
class LoginSite:
    start_url: str
    hosts: tuple[str, ...]            # на страницах каких сайтов вход уже может быть готов
    cookie_urls: tuple[str, ...]      # чьи cookie смотреть
    read: Callable[[dict[str, str]], str | None]  # cookie -> текст для Source.login; None — ещё не вошли


def _youtube(cookies: dict[str, str]) -> str | None:
    if cookies.get("__Secure-3PAPISID") and cookies.get("__Secure-3PSID"):
        return "; ".join(f"{name}={value}" for name, value in cookies.items())
    return None


def _soundcloud(cookies: dict[str, str]) -> str | None:
    access, refresh = cookies.get("oauth_token"), cookies.get("oauth_refresh_token")
    return f"oauth_token={access}; oauth_refresh_token={refresh}" if access and refresh else None


def _spotify(cookies: dict[str, str]) -> str | None:
    # sp_dc сайт ставит только вошедшим. Берём ровно то, по чему он узнаёт аккаунт.
    keep = {name: cookies[name] for name in ("sp_dc", "sp_key") if cookies.get(name)}
    return "; ".join(f"{name}={value}" for name, value in keep.items()) if "sp_dc" in keep else None


SITES = {
    # Тот же адрес, что у кнопки «Войти» на music.youtube.com: Google → YouTube → YouTube Music.
    "ytmusic": LoginSite(
        "https://accounts.google.com/ServiceLogin?ltmpl=music&service=youtube&continue=" + quote(
            "https://www.youtube.com/signin?action_handle_signin=true&next="
            + quote("https://music.youtube.com/", safe=""), safe=""),
        ("music.youtube.com",), ("https://music.youtube.com",), _youtube),
    "soundcloud": LoginSite(
        "https://soundcloud.com/signin", ("soundcloud.com", "m.soundcloud.com"),
        ("https://soundcloud.com", "https://secure.soundcloud.com", "https://api-auth.soundcloud.com"), _soundcloud),
    "spotify": LoginSite(
        "https://accounts.spotify.com/login?continue=" + quote("https://open.spotify.com/", safe=""),
        ("open.spotify.com",), ("https://open.spotify.com",), _spotify),
}


# --- Какой браузер открыть ---------------------------------------------------------

def _installed(exe: str) -> str | None:
    import winreg
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            path = winreg.QueryValue(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}").strip('"')
        except OSError:
            continue
        if path and Path(path).is_file():
            return path
    return None


def _default_is_edge() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\Shell\Associations"
                                                      r"\UrlAssociations\https\UserChoice") as key:
            return winreg.QueryValueEx(key, "ProgId")[0].startswith("MSEdge")
    except OSError:
        return False


def _linux_browser() -> str | None:
    for name in ("google-chrome-stable", "google-chrome", "microsoft-edge-stable", "microsoft-edge", "chromium"):
        path = shutil.which(name)
        # Из snap не годится: ему не видна наша временная папка, и данные входа остались бы у него.
        if path and "/snap/" not in path and "/snap/" not in os.path.realpath(path):
            return path
    return None


def private_flag(browser: str) -> str:
    return "--inprivate" if "edge" in Path(browser).name.lower() else "--incognito"


def find_browser() -> str | None:
    """Путь к Chrome или Edge (первым — тот, что выбран основным). Firefox этот протокол не поддерживает."""
    if os.name != "nt":
        return _linux_browser()
    order = ["chrome.exe", "msedge.exe"]
    if _default_is_edge():
        order.reverse()
    return next((path for exe in order if (path := _installed(exe))), None)


# --- Окно --------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class BrowserLogin:
    """Одно окно входа. run() ждёт человека, поэтому — только из фона; cancel() — из любого потока."""

    def __init__(self, site: LoginSite, browser: str, poll: float = 1.0) -> None:
        self._site, self._browser, self._poll = site, browser, poll
        self._cancel = threading.Event()
        self._http = requests.Session()
        self._http.trust_env = False   # к своему же компьютеру — мимо системного прокси
        self._base = ""
        self._process: subprocess.Popen | None = None
        self._job = None

    def cancel(self) -> None:
        self._cancel.set()

    def run(self, status: Callable[[str], None] = lambda text: None) -> str:
        """Открыть окно и дождаться входа. Ответ — текст для Source.login; окно к этому времени закрыто."""
        _remove_old_profiles()
        profile = tempfile.mkdtemp(prefix=PROFILE_PREFIX)
        try:
            self._open(profile)
            return self._wait(status)
        finally:
            self._close()
            _remove(profile)

    def _open(self, profile: str) -> None:
        # Порт — настоящий номер, а не 0: с нулём Chrome помечает окно «управляется программой».
        port = _free_port()
        self._base = f"http://127.0.0.1:{port}"
        private = private_flag(self._browser)
        try:
            self._process = subprocess.Popen([
                self._browser, f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
                "--remote-debugging-address=127.0.0.1", "--no-first-run", "--no-default-browser-check",
                private, "--new-window", "--window-size=1000,800", self._site.start_url])
        except OSError as err:
            raise BrowserLoginError("Не получилось открыть браузер") from err
        self._job = _die_with_us(self._process)

    def _wait(self, status: Callable[[str], None]) -> str:
        opened, silent, said = False, time.monotonic(), ""
        while not self._cancel.wait(self._poll):
            pages = self._pages()
            if not pages:
                # Окна нет: ещё открывается, или его уже закрыли.
                # Ответа нет вовсе (None) — браузер задумался: ждём дольше, чем пустого списка.
                if opened and (self._process.poll() is not None or time.monotonic() - silent > (30 if pages is None else 3)):
                    raise Cancelled("Окно входа закрыто")
                if not opened and time.monotonic() - silent > 40:
                    raise BrowserLoginError("Браузер не открылся. Попробуй ещё раз")
                continue
            opened, silent = True, time.monotonic()
            text = "Войди в аккаунт в открывшемся окне — оно закроется само"
            for page in pages:
                url = urlparse(page.get("url") or "")
                if url.hostname == "accounts.google.com" and "/rejected" in url.path:
                    text = "Google не разрешил вход. Закрой это окно и попробуй ещё раз"
                if url.scheme == "https" and url.hostname in self._site.hosts:
                    login = self._site.read(self._cookies(page))
                    if login:
                        return login
            if text != said:
                said = text
                status(text)
        raise Cancelled("Вход отменён")

    def _pages(self) -> list[dict] | None:
        """Открытые страницы; None — браузер не ответил."""
        try:
            targets = self._http.get(self._base + "/json/list", timeout=3).json()
        except (requests.RequestException, ValueError):
            return None
        return [t for t in targets if t.get("type") == "page"]

    def _cookies(self, page: dict) -> dict[str, str]:
        """Cookie площадки. Спрашиваем у самой страницы: у инкогнито они свои."""
        try:
            answer = _command(page["webSocketDebuggerUrl"], "Network.getCookies", {"urls": list(self._site.cookie_urls)})
        except Exception as err:  # страница как раз перезагружается — спросим через секунду
            print(f"Вход через браузер: cookie пока не прочитать ({type(err).__name__})")
            return {}
        return {c["name"]: c["value"] for c in answer.get("cookies") or []}

    def _close(self) -> None:
        process = self._process
        if process is None:
            return
        try:
            info = self._http.get(self._base + "/json/version", timeout=2).json()
            _command(info["webSocketDebuggerUrl"], "Browser.close", {})
        except Exception:  # уже закрыт или закрылся, не успев ответить
            pass
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.terminate()  # это наш процесс с временным профилем, не браузер пользователя
        if self._job:
            ctypes.windll.kernel32.CloseHandle(self._job)
            self._job = None


def _command(url: str, method: str, params: dict) -> dict:
    from websockets.sync.client import connect
    with connect(url, proxy=None, open_timeout=5, close_timeout=1, max_size=None) as ws:
        ws.send(json.dumps({"id": 1, "method": method, "params": params}))
        while True:
            answer = json.loads(ws.recv(timeout=5))
            if answer.get("id") == 1:
                return answer.get("result") or {}


def _remove(profile: str | Path) -> None:
    for _ in range(20):  # закрываясь, браузер ещё пару секунд держит файлы
        shutil.rmtree(profile, ignore_errors=True)
        if not Path(profile).exists():
            return
        time.sleep(0.25)


def _remove_old_profiles(prefix: str = PROFILE_PREFIX) -> None:
    """Профили, оставшиеся, если плеер закрылся посреди входа (открытое окно свои файлы удалить не даст)."""
    for old in Path(tempfile.gettempdir()).glob(prefix + "*"):
        shutil.rmtree(old, ignore_errors=True)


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
    (job object), которое держим мы. Иначе остался бы открытым вместе с портом отладки."""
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
