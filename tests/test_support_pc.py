"""Обращения и новая версия на ПК: хранилище, журнал без личного, окна (offscreen, без сети)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QMimeData, Qt, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel

from player.support import JsonStore, Support, redact, version_key
from player.ui import support_dialogs as ui
from player.version import app_version, from_git


@pytest.fixture(autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def now(monkeypatch):
    """Фоновые задачи — сразу, на месте."""
    def run(fn, on_done, on_error):
        try:
            result = fn()
        except Exception as err:
            on_error(f"{type(err).__name__}: {err}")
        else:
            on_done(result)
    monkeypatch.setattr(ui, "run_in_background", run)


class FakeSupport:
    def __init__(self):
        self.sent, self.error = [], ""

    def send(self, *args):
        if self.error:
            raise RuntimeError(self.error)
        self.sent.append(args)


def picture(w=3000, h=2000):
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    return image


def test_store_survives_broken_file(tmp_path):
    store = JsonStore(tmp_path / "sub" / "support.json")
    assert store.get("reports") is None
    store.set("reports", [{"text": "Привет"}])
    store.set("x", 1)
    assert JsonStore(tmp_path / "sub" / "support.json").get("reports") == [{"text": "Привет"}]
    (tmp_path / "sub" / "support.json").write_text("{обрыв", encoding="utf-8")
    assert store.get("reports") is None
    store.set("x", 2)
    assert store.get("x") == 2


def test_report_sent_during_check_is_not_lost(tmp_path, monkeypatch):
    store = JsonStore(tmp_path / "s.json")
    support = Support(store.get, store.set, "a.zip")
    ids = iter([1, 2])

    def ask(path, **kwargs):
        if path == "/":
            return {"id": next(ids), "key": "k"}
        support.send("idea", "второе", "", "")   # отправили, пока ждали ответ сервера
        return {"tickets": [{"id": 1, "status": "done", "answers": []}]}
    monkeypatch.setattr(support, "_ask", ask)
    support.send("broken", "первое", "", "")
    assert [(r["id"], r["status"]) for r in support.check(force=True)] == [(2, "new"), (1, "done")]


def test_log_has_nothing_private(tmp_path):
    log = tmp_path / "player.log"
    log.write_text("старое\n" * 300 + "\n".join([
        r"File C:\Users\Имя Фамилия\AppData\x.py, line 5", "GET https://rr1.googlevideo.com/videoplayback?ip=1.2.3.4&sig=abc",
        "me@example.com с 192.168.3.11", "Authorization: Bearer abc.def", "token " + "aB3" * 12, "Ошибка: трек не найден"]), encoding="utf-8")
    text = ui.log_tail(log)
    for private in ("Фамилия", "googlevideo", "1.2.3.4", "example", "192.168", "abc.def", "aB3aB3"):
        assert private not in text
    assert "Ошибка: трек не найден" in text and "line 5" in text and len(text.splitlines()) == ui.LOG_LINES + 1
    (tmp_path / "previous-player.log").write_text("Упал", encoding="utf-8")
    assert ui.log_tail(log).startswith("--- прошлый запуск ---\nУпал\n--- этот запуск ---\n")
    assert ui.log_tail(tmp_path / "нет.log") == ""


def test_photo_is_small_jpeg_without_black_background():
    data = ui.to_jpeg(picture())
    image = QImage.fromData(data)
    assert data[:3] == b"\xff\xd8\xff" and (image.width(), image.height()) == (1920, 1280)
    assert image.pixelColor(5, 5).lightness() > 250


def test_report_dialog(now, tmp_path):
    support = FakeSupport()
    d = ui.ReportDialog(support, "0.12.90", log="строка журнала")
    assert not d.send_btn.isEnabled()                    # пустое не отправить
    d.edit.setPlainText("  Не играет ")
    mime = QMimeData()
    mime.setImageData(picture(100, 50))
    assert d.edit.canInsertFromMimeData(mime)
    d.edit.insertFromMimeData(mime)                       # Ctrl+V со снимком экрана
    path = str(tmp_path / "a.png")
    picture(60, 60).save(path)
    files = QMimeData()
    files.setUrls([QUrl.fromLocalFile(path)])
    d.add_images(ui.images_from(files))                   # перетащили файл
    assert len(d.photos) == 2 and d.edit.toPlainText() == "  Не играет "
    support.error = "Слишком часто"
    d.send_btn.click()
    assert d.error.text() == "Слишком часто" and d.edit.toPlainText()   # написанное не пропало
    support.error = ""
    d.send_btn.click()
    kind, text, contact, info, log, photos = support.sent[0]
    assert (kind, text, log, len(photos)) == ("broken", "Не играет", "строка журнала", 2)
    assert "0.12.90 для ПК" in info and d.result()


def test_idea_goes_without_log_and_photo_limit(now):
    support = FakeSupport()
    d = ui.ReportDialog(support, "1", log="журнал")
    d.kinds.button(2).click()
    d.edit.setPlainText("Тема")
    d.add_images([picture(10, 10)] * 7)
    assert len(d.photos) == ui.MAX_PHOTOS and "Не больше" in d.error.text()
    d._remove_photo(0)
    d.send_btn.click()
    assert support.sent[0][0] == "idea" and support.sent[0][4] == "" and len(support.sent[0][5]) == 4


def test_reports_dialog_shows_text_as_text():
    r = {"id": 3, "kind": "idea", "text": "<b>x</b>", "created": 0, "status": "progress", "answers": ["да"], "news": ["💬 да"]}
    seen = {"id": 2, "kind": "idea", "text": "старое", "created": 0, "status": "done", "answers": [], "news": []}
    mine = ui.ReportsDialog([r, seen], news=False)   # держим окно: без ссылки Qt его удалит
    texts = [w.text() for w in mine.findChildren(QLabel)]
    assert texts == ["№3 · <b>x</b>", "🔧 В работе", "💬 да", "№2 · старое", "✅ Решено"]
    fresh = ui.ReportsDialog([r, seen], news=True)
    labels = fresh.findChildren(QLabel)
    assert [w.text() for w in labels] == ["№3 · <b>x</b>", "💬 да"]
    assert all(w.textFormat() == Qt.TextFormat.PlainText for w in labels)


def test_version():
    assert version_key(from_git())[:2] == (0, 12) and app_version() == from_git()
    assert redact("обычная строка") == "обычная строка"


def test_main_window_shows_news_then_update(monkeypatch, tmp_path):
    from PySide6.QtCore import QStandardPaths
    from player.engine import Engine
    from player.library import Library
    from player.sources.local import LocalFileSource
    from player.ui import main_window as mw
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance()
    w = mw.MainWindow(Engine(), {"local": LocalFileSource()}, Library(tmp_path / "l.db"))
    store = JsonStore(tmp_path / "support.json")
    w.support = Support(store.get, store.set, "MusicPlayer-windows.zip")
    monkeypatch.setattr(w.support, "_ask", lambda path, **k: {"id": 1, "key": "k"} if path == "/" else
                        {"tickets": [{"id": 1, "status": "done", "answers": [{"text": "Починил"}]}]})
    monkeypatch.setattr(w.support, "_fetch_release", lambda: {"version": "99.0", "url": "https://x/a.zip", "notes": "• Новое"})
    monkeypatch.setattr(mw, "run_in_background", lambda fn, done, failed: done(fn()))
    opened = []
    monkeypatch.setattr(mw, "open_download", lambda update: opened.append(update["version"]))
    try:
        w.support.send("broken", "Не играет", "", "")
        w._check_support()
        assert w._support_window is None                    # плеер в трее — не всплываем
        w.show()
        app.processEvents()
        assert isinstance(w._support_window, ui.ReportsDialog) and not w.app_card.mine_btn.isHidden()
        w._support_window.accept()
        app.processEvents()
        assert isinstance(w._support_window, ui.UpdateDialog)   # окна по одному
        w._support_window.reject()                              # «Позже»
        app.processEvents()
        w._check_support()
        assert w._support_window is None and w.support.reports()[0]["news"] == []
        assert w.app_card.update_btn.text() == "Скачать 99.0"   # на карточке — остаётся
        w.app_card.update_btn.click()
        assert opened == ["99.0"]
    finally:
        w._quitting = True
        monkeypatch.setattr(app, "quit", lambda: None, raising=False)
        w.close()
