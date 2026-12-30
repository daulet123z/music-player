"""«Сообщить о проблеме», «Мои обращения» и «Вышла новая версия» — те же окна, что на телефоне.

Вся работа с сервером — в player/support.py; здесь только окна.
"""
from __future__ import annotations

import platform
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, QStandardPaths, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ..support import Support, redact
from .connections import fit_buttons
from .tasks import run_in_background

# Виды и колонки — те же, что на доске в боте (server/feedback/worker.js).
KINDS = [("broken", "🛠️ Что-то сломалось"), ("not_working", "⚠️ Не работает"), ("idea", "💡 Идея")]
STAGES = {"new": "📥 Отправлено", "progress": "🔧 В работе", "review": "🧪 Исправлено, ждёт обновления", "done": "✅ Решено"}
MAX_PHOTOS = 5
PHOTO_SIDE = 1920
LOG_LINES = 200
IMAGES = "Картинки (*.png *.jpg *.jpeg *.webp *.bmp)"


def error_text(error: str) -> str:
    return error.split(": ", 1)[-1]  # run_in_background присылает «ИмяОшибки: текст»


def report_info(version: str) -> str:
    """Что уйдёт вместе с сообщением. Ни входов, ни плейлистов."""
    from yt_dlp.version import __version__ as engine
    build = sys.getwindowsversion().build if sys.platform == "win32" else 0
    system = f"Windows {'11' if build >= 22000 else '10'} ({build})" if build else platform.platform()
    return f"Music Player {version} для ПК, yt-dlp {engine}\n{system}"


def log_tail(path: Path | None = None) -> str:
    """Конец журнала плеера (и прошлого запуска) без личного. Из исходников журнала нет — всё в консоли."""
    if path is None:
        path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)) / "player.log"
    lines: list[str] = []
    for title, file in (("--- прошлый запуск ---", path.with_name(f"previous-{path.name}")), ("--- этот запуск ---", path)):
        try:
            with open(file, "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 128 * 1024))
                text = f.read().decode("utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            lines += [title, *text.splitlines()[-LOG_LINES:]]
    return redact("\n".join(lines))[-40_000:].strip()


def to_jpeg(image: QImage) -> bytes:
    """Сжатая копия. Заново записанный JPEG не несёт с собой место съёмки."""
    if max(image.width(), image.height()) > PHOTO_SIDE:
        image = image.scaled(PHOTO_SIDE, PHOTO_SIDE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    flat = QImage(image.size(), QImage.Format.Format_RGB32)  # прозрачность в JPEG стала бы чёрной
    flat.fill(Qt.GlobalColor.white)
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    flat.save(buffer, "JPEG", 82)
    return bytes(data)


def images_from(mime) -> list[QImage]:
    """Картинки из буфера обмена или перетащенных файлов."""
    if mime.hasUrls():
        found = [read_image(url.toLocalFile()) for url in mime.urls() if url.isLocalFile()]
        found = [image for image in found if not image.isNull()]
        if found:
            return found
    image = QImage(mime.imageData()) if mime.hasImage() else QImage()
    return [] if image.isNull() else [image]


def read_image(path: str) -> QImage:
    reader = QImageReader(path)
    reader.setAutoTransform(True)  # снимок с телефона может лежать на боку
    return reader.read()


class _TextEdit(QPlainTextEdit):
    """Поле текста: Ctrl+V со снимком экрана добавляет фото, а не пропадает."""
    images = Signal(list)

    def canInsertFromMimeData(self, mime) -> bool:
        return mime.hasImage() or mime.hasUrls() or super().canInsertFromMimeData(mime)

    def insertFromMimeData(self, mime) -> None:
        found = images_from(mime)
        if found:
            self.images.emit(found)
        else:
            super().insertFromMimeData(mime)


class ReportDialog(QDialog):
    """Обращение автору плеера. После отправки окно закрывается само (accept)."""

    def __init__(self, support: Support, version: str, parent: QWidget | None = None, log: str | None = None) -> None:
        super().__init__(parent)
        self.support = support
        self.info = report_info(version)
        self.log = log_tail() if log is None else log
        self.photos: list[bytes] = []
        self._busy = False
        self.setWindowTitle("Сообщить о проблеме")
        self.setAcceptDrops(True)
        self.resize(560, 560)

        self.kinds = QButtonGroup(self)
        kinds = QHBoxLayout()
        for i, (_, title) in enumerate(KINDS):
            btn = QPushButton(title, objectName="ChoiceButton", checkable=True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.kinds.addButton(btn, i)
            kinds.addWidget(btn)
        kinds.addStretch(1)
        self.kinds.button(0).setChecked(True)
        self.kinds.idClicked.connect(self._kind_changed)

        self.edit = _TextEdit()
        self.edit.setTabChangesFocus(True)
        self.edit.images.connect(self.add_images)
        self.edit.textChanged.connect(self._update)
        self.contact = QLineEdit(maxLength=200)
        self.contact.setPlaceholderText("Твой Telegram (не обязательно)")

        self.photo_row = QHBoxLayout()
        self.photo_row.setSpacing(8)
        self.photo_btn = QPushButton("＋  Фото", objectName="PillButton")
        self.photo_btn.setToolTip("Ещё можно вставить снимок экрана (Ctrl+V) или перетащить файл сюда")
        self.photo_btn.clicked.connect(self._choose_photos)

        self.with_log = QCheckBox("Приложить журнал плеера")
        self.with_log.setChecked(True)
        self.with_log.setVisible(bool(self.log))
        self.with_log.toggled.connect(self._update)
        about = QLabel(f"Вместе с сообщением уйдёт:\n{self.info}", objectName="ConnectionAbout")
        self.log_btn = QPushButton("Посмотреть журнал", objectName="PillButton", checkable=True)
        self.log_view = QPlainTextEdit(self.log, readOnly=True)
        self.log_view.hide()
        self.log_btn.toggled.connect(self._show_log)
        log_row = QHBoxLayout()
        log_row.addWidget(self.with_log)
        log_row.addWidget(self.log_btn)
        log_row.addStretch(1)

        self.error = QLabel(objectName="ErrorText")
        self.error.setWordWrap(True)
        self.error.hide()
        self.send_btn = QPushButton("Отправить", objectName="PrimaryButton")
        self.send_btn.clicked.connect(self._send)
        self.cancel_btn = QPushButton("Отмена", objectName="PillButton")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(QLabel("Ответ увидишь здесь, в плеере.", objectName="ConnectionAbout"))
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.send_btn)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(kinds)
        layout.addWidget(self.edit, stretch=1)
        layout.addWidget(self.contact)
        layout.addLayout(self.photo_row)
        layout.addWidget(about)
        layout.addLayout(log_row)
        layout.addWidget(self.log_view, stretch=1)
        layout.addWidget(self.error)
        layout.addLayout(buttons)
        self._render_photos()
        self._kind_changed(0)
        self.edit.setFocus()

    @property
    def kind(self) -> str:
        return KINDS[self.kinds.checkedId()][0]

    def _kind_changed(self, _index: int) -> None:
        idea = self.kind == "idea"
        self.edit.setPlaceholderText("Что добавить или изменить?" if idea else "Что случилось и что ты делал перед этим?")
        self.with_log.setChecked(not idea)  # к идее журнал ни к чему
        self._update()

    def _update(self) -> None:
        self.send_btn.setEnabled(bool(self.edit.toPlainText().strip()) and not self._busy)
        self.send_btn.setText("Отправляю…" if self._busy else "Отправить")
        self.log_btn.setVisible(bool(self.log) and self.with_log.isChecked())
        if not self.with_log.isChecked():
            self.log_btn.setChecked(False)

    def _show_log(self, on: bool) -> None:
        self.log_view.setVisible(on)
        self.log_btn.setText("Скрыть журнал" if on else "Посмотреть журнал")

    def _fail(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    # --- Фото ---

    def add_images(self, images: list[QImage]) -> None:
        if self._busy:
            return
        room = MAX_PHOTOS - len(self.photos)
        self.photos += [to_jpeg(image) for image in images[:room]]
        self._fail(f"Не больше {MAX_PHOTOS} фото" if len(images) > room else "")
        self._render_photos()

    def _choose_photos(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Выбери фото", "", IMAGES)
        images = [read_image(p) for p in paths]
        if images:
            self.add_images([i for i in images if not i.isNull()])
        if any(i.isNull() for i in images):
            self._fail("Не получилось открыть фото")

    def _remove_photo(self, index: int) -> None:
        if not self._busy:
            del self.photos[index]
            self._render_photos()

    def _render_photos(self) -> None:
        while self.photo_row.count():
            widget = self.photo_row.takeAt(0).widget()
            if widget is not None and widget is not self.photo_btn:
                widget.deleteLater()
        for i, data in enumerate(self.photos):
            pixmap = QPixmap()
            pixmap.loadFromData(data)
            btn = QPushButton(objectName="PhotoThumb", toolTip="Убрать фото")
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(84, 64))
            btn.setAutoDefault(False)
            btn.clicked.connect(lambda _=False, n=i: self._remove_photo(n))
            self.photo_row.addWidget(btn)
        self.photo_row.addWidget(self.photo_btn)
        self.photo_btn.setVisible(len(self.photos) < MAX_PHOTOS)
        self.photo_row.addStretch(1)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() or event.mimeData().hasImage():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        images = images_from(event.mimeData())
        self.add_images(images) if images else self._fail("Это не картинка")
        event.acceptProposedAction()

    # --- Отправка ---

    def _send(self) -> None:
        text = self.edit.toPlainText().strip()
        if len(text) > 2000:   # столько принимает сервер; молча отрезать конец нельзя
            self._fail(f"Слишком длинно: {len(text)} из 2000 знаков. Сократи или отправь двумя обращениями")
            return
        kind, contact, photos = self.kind, self.contact.text().strip(), list(self.photos)
        log = self.log if self.with_log.isChecked() else ""
        self._set_busy(True)
        self._fail("")
        run_in_background(lambda: self.support.send(kind, text, contact, self.info, log, photos),
                          self._sent, self._not_sent)

    def _sent(self, _result) -> None:
        self._set_busy(False)
        self.accept()

    def _not_sent(self, error: str) -> None:
        self._set_busy(False)
        self._fail(error_text(error))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.cancel_btn.setEnabled(not busy)
        self.edit.setReadOnly(busy)
        self._update()

    def reject(self) -> None:
        if not self._busy:  # закрыли бы посреди отправки — не узнали бы, ушло ли
            super().reject()


def _report_block(report: dict, lines: list[str], stage: str = "") -> QFrame:
    frame = QFrame(objectName="ConnectionCard")
    layout = QVBoxLayout(frame)
    short = report["text"] if len(report["text"]) <= 200 else report["text"][:200] + "…"
    rows = [(f"№{report['id']} · {short}", "ConnectionAbout")] + [(t, "") for t in ([stage] if stage else []) + lines]
    for text, name in rows:
        label = QLabel(text, objectName=name)
        label.setTextFormat(Qt.TextFormat.PlainText)  # чужой текст — просто текст
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)
        layout.addWidget(label)
    return frame


class ReportsDialog(QDialog):
    """Мои обращения (news=False) или только новости по ним (news=True)."""

    def __init__(self, reports: list[dict], news: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ответ по обращению" if news else "Мои обращения")
        self.resize(520, 300 if news else 460)
        body = QWidget()
        self.rows = QVBoxLayout(body)
        self.news = news
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        scroll.setWidget(body)
        close = QPushButton("Понятно" if news else "Закрыть", objectName="PrimaryButton")
        close.clicked.connect(self.accept)
        layout = QVBoxLayout(self)
        layout.addWidget(scroll, stretch=1)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self.show_reports(reports)

    def show_reports(self, reports: list[dict]) -> None:
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        for r in reports:
            if self.news and r["news"]:
                self.rows.addWidget(_report_block(r, r["news"]))
            elif not self.news:
                self.rows.addWidget(_report_block(r, [f"💬 {a}" for a in r["answers"]], STAGES[r["status"]]))
        self.rows.addStretch(1)


class UpdateDialog(QDialog):
    """«Вышла новая версия»: accept — «Скачать», reject — «Позже»."""

    def __init__(self, update: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Вышла новая версия")
        self.setMinimumWidth(440)
        title = QLabel(f"Вышла новая версия {update['version']}", objectName="ConnectionTitle")
        notes = QLabel(update["notes"])
        notes.setTextFormat(Qt.TextFormat.PlainText)
        steps = "открой его — он обновит плеер" if sys.platform == "win32" else "установи его вместо прежнего"
        how = QLabel(f"Файл скачает браузер. Выйди из плеера (значок в трее → «Выход») и {steps}: "
                     "плейлисты, входы и скачанное останутся.", objectName="ConnectionAbout")
        for label in (notes, how):
            label.setWordWrap(True)
        later = QPushButton("Позже", objectName="PillButton")
        later.clicked.connect(self.reject)
        download = QPushButton("Скачать", objectName="PrimaryButton", default=True)
        download.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(later)
        buttons.addWidget(download)
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        for widget in (title, notes, how):
            layout.addWidget(widget)
        layout.addLayout(buttons)


def open_download(update: dict) -> None:
    QDesktopServices.openUrl(QUrl(update["url"]))


class AppCard(QFrame):
    """Карточка в «Подключениях»: версия, обновление, обращения."""

    def __init__(self, version: str) -> None:
        super().__init__(objectName="ConnectionCard")
        self.status = QLabel(objectName="ConnectionStatus")
        self.status.setWordWrap(True)
        self.update_btn = QPushButton(objectName="PillButton")
        self.report_btn = QPushButton("Сообщить о проблеме", objectName="PillButton")
        self.mine_btn = QPushButton("Мои обращения", objectName="PillButton")
        self.mine_btn.hide()
        buttons = self.buttons = QHBoxLayout()
        for btn in (self.report_btn, self.mine_btn):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        buttons.addWidget(self.update_btn)
        for btn in (self.report_btn, self.mine_btn, self.update_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(4)
        layout.addWidget(QLabel("Music Player", objectName="ConnectionTitle"))
        layout.addWidget(QLabel(f"Версия {version}", objectName="ConnectionAbout"))
        layout.addWidget(self.status)
        layout.addLayout(buttons)
        self.set_update(None)

    def set_update(self, update: dict | None, status: str = "", busy: bool = False) -> None:
        text = f"Вышла новая: {update['version']}" if update else status
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.status.setProperty("connected", bool(update))
        self.status.style().polish(self.status)
        self.update_btn.setText("Проверяю…" if busy else f"Скачать {update['version']}" if update else "Проверить обновление")
        self.update_btn.setEnabled(not busy)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        fit_buttons(self.buttons, self.contentsRect().width() - 36)
