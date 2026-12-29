"""Вход через окно браузера: сам браузер и сеть подменные."""
import os
import threading
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from player import browser_login as bl
from player.browser_login import SITES, BrowserLogin, BrowserLoginError, Cancelled
from player.sources.soundcloud import parse_credentials
from player.sources.ytmusic import parse_login_text


class Process:
    def __init__(self):
        self.code, self.killed = None, False

    def poll(self):
        return self.code

    def wait(self, timeout):
        return 0

    def terminate(self):
        self.killed = True


@pytest.fixture
def browser(monkeypatch, tmp_path):
    """Подменный браузер: script — что ответит на каждый опрос (страницы, cookie)."""
    monkeypatch.setattr(bl.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(bl.tempfile, "mkdtemp", lambda prefix: str((tmp_path / (prefix + "1")).mkdir() or tmp_path / (prefix + "1")))
    started = []
    monkeypatch.setattr(bl.subprocess, "Popen", lambda args: started.append(args) or Process())
    monkeypatch.setattr(bl, "_die_with_us", lambda process: None)

    def make(source, script):
        window = BrowserLogin(SITES[source], r"C:\x\chrome.exe", poll=0.001)
        steps, cookies = iter(script), {}

        def pages():
            url, now = next(steps, script[-1])
            cookies.clear()
            cookies.update(now)
            return [{"type": "page", "url": url}] if url else []
        window._pages = pages
        window._cookies = lambda page: dict(cookies)
        window._http = None    # закрыть «по-хорошему» некого — это не должно мешать
        return window
    yield make, started, tmp_path
    assert not list(tmp_path.glob(bl.PROFILE_PREFIX + "*"))   # профиль стёрт в любом случае


GOOGLE = "https://accounts.google.com/v3/signin/identifier"
YTM = "https://music.youtube.com/"
SIGNED = {"__Secure-3PAPISID": "p", "__Secure-3PSID": "s", "VISITOR": "v"}


def test_youtube_waits_for_sign_in(browser):
    make, started, tmp_path = browser
    (tmp_path / (bl.PROFILE_PREFIX + "старый")).mkdir()       # остался от прошлого раза
    said = []
    # cookie на странице Google ещё не считаются: вход закончен, когда вернуло на YouTube Music.
    text = make("ytmusic", [(None, {}), (GOOGLE, SIGNED), (YTM, {"VISITOR": "v"}), (YTM, SIGNED)]).run(said.append)
    assert parse_login_text(text)["cookie"] == "__Secure-3PAPISID=p; __Secure-3PSID=s; VISITOR=v"
    assert "--incognito" in started[0] and started[0][-1].startswith("https://accounts.google.com/")
    assert "--remote-debugging-port=0" not in started[0] and len(said) == 1


def test_soundcloud_needs_both_tokens(browser):
    make, *_ = browser
    page = "https://soundcloud.com/discover"
    token = "2-290000-1-abcdefghijk"
    text = make("soundcloud", [(page, {"oauth_token": token}),
                               (page, {"oauth_token": token, "oauth_refresh_token": "AbCdEf0123456789AbCdEf"})]).run()
    assert parse_credentials(text) == (token, "AbCdEf0123456789AbCdEf")


def test_fake_site_is_not_asked_for_cookies(browser):
    make, *_ = browser
    window = make("ytmusic", [("https://music.youtube.com.evil.test/", SIGNED)])
    threading.Timer(0.1, window.cancel).start()
    with pytest.raises(Cancelled):
        window.run()


def test_google_rejected_and_window_closed(browser):
    make, *_ = browser
    said = []
    window = make("ytmusic", [("https://accounts.google.com/v3/signin/rejected", {}), (None, {})])
    threading.Timer(0.05, lambda: setattr(window._process, "code", 0)).start()
    with pytest.raises(Cancelled, match="закрыто"):
        window.run(said.append)
    assert "не разрешил" in said[0]


def test_browser_does_not_start(browser, monkeypatch):
    make, *_ = browser
    monkeypatch.setattr(bl.subprocess, "Popen", lambda args: (_ for _ in ()).throw(FileNotFoundError()))
    with pytest.raises(BrowserLoginError, match="открыть браузер"):
        make("ytmusic", [(None, {})]).run()


# --- Окно «Вход» ---

class Source:
    name, title = "ytmusic", "YouTube Music"
    fail = False

    def login(self, text):
        if self.fail:
            raise ValueError("cookie устарели или скопированы не со страницы")
        return {"text": text}


@pytest.fixture
def dialog(monkeypatch):
    from player.ui import connections as ui
    app = QApplication.instance() or QApplication([])

    class Window:
        result = None

        def __init__(self, site, exe):
            self.cancelled = threading.Event()
            Window.last = self

        def cancel(self):
            self.cancelled.set()

        def run(self, status):
            status("Войди в аккаунт")
            while Window.result is None:
                if self.cancelled.wait(0.005):
                    raise Cancelled("Вход отменён")
            return Window.result
    monkeypatch.setattr(ui, "BrowserLogin", Window)
    monkeypatch.setattr(ui, "find_browser", lambda: "chrome.exe")

    def until(condition):
        end = time.monotonic() + 5
        while not condition() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)
        assert condition()
    source = Source()
    d = ui.LoginDialog(source)
    d.show()
    yield d, source, Window, until, ui
    d.reject()


def test_dialog_browser_login(dialog):
    d, source, window, until, _ui = dialog
    assert d.manual.isHidden() and d.login_btn.isHidden()
    d.browser_btn.click()
    until(lambda: d.status.text() == "Войди в аккаунт")
    assert not d.browser_btn.isEnabled()
    source.fail, window.result = True, "cookie"
    until(lambda: not d.error.isHidden())
    assert "скопированы" not in d.error.text() and d.browser_btn.isEnabled()   # про копирование — не сюда
    source.fail = False
    d.browser_btn.click()
    until(lambda: d.secret is not None)
    assert d.secret == {"text": "cookie"} and d.result() == d.DialogCode.Accepted


def test_dialog_cancel_closes_browser(dialog):
    d, _source, window, until, _ui = dialog
    d.browser_btn.click()
    until(lambda: d.status.text() == "Войди в аккаунт")
    d.cancel_btn.click()
    assert window.last.cancelled.is_set() and not d.isVisible() and d.secret is None


def test_dialog_without_browser_is_manual(dialog, monkeypatch):
    *_, until, ui = dialog
    monkeypatch.setattr(ui, "find_browser", lambda: None)
    d = ui.LoginDialog(Source())
    assert not d.manual.isHidden() and d.easy.isHidden() and not d.login_btn.isHidden()
    d.edit.setPlainText("вставил")
    d.login_btn.click()
    until(lambda: d.secret is not None)
    assert d.secret == {"text": "вставил"}
