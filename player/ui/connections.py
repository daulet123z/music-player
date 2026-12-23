"""Страница «Подключения»: какие площадки подключены, вход и выход.

Вход — на сайте площадки, в отдельном окне браузера (player/browser_login.py),
а не логином и паролем в окне плеера: пароль плеер вообще не видит, он берёт
оттуда только cookie (как это делают ytmusicapi и yt-dlp). Запасной путь, если
нет Chrome и Edge или площадка не пустила, — скопировать их руками из DevTools.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..browser_login import SITES, BrowserLogin, find_browser
from ..login_transfer import make_payload
from ..sources import Source
from ..sources.soundcloud import LoginError, parse_credentials
from .tasks import run_in_background


@dataclass
class Platform:
    name: str          # имя источника ("ytmusic")
    title: str         # «YouTube Music»
    description: str   # что даёт подключение
    available: bool = True  # False — площадка ещё не сделана («скоро»)
    several_accounts: bool = False  # с одним входом доступны несколько аккаунтов


def fit_buttons(row: QBoxLayout, width: int) -> None:
    """Кнопки в ряд, а если не помещаются по ширине — столбиком."""
    buttons = [w for i in range(row.count()) if (w := row.itemAt(i).widget()) is not None and not w.isHidden()]
    need = sum(b.sizeHint().width() for b in buttons) + row.spacing() * len(buttons)
    row.setDirection(QBoxLayout.Direction.TopToBottom if need > width else QBoxLayout.Direction.LeftToRight)


class ConnectionCard(QFrame):
    def __init__(self, platform: Platform) -> None:
        super().__init__(objectName="ConnectionCard")
        self.platform = platform
        title = QLabel(platform.title, objectName="ConnectionTitle")
        about = QLabel(platform.description, objectName="ConnectionAbout")
        about.setWordWrap(True)
        self.status = QLabel(objectName="ConnectionStatus")
        self.status.setWordWrap(True)

        self.connect_btn = QPushButton("Подключить", objectName="PrimaryButton")
        self.sync_btn = QPushButton("⟳  Синхронизировать", objectName="PillButton")
        self.disconnect_btn = QPushButton("Отключить", objectName="PillButton")
        self.phone_btn = QPushButton("QR для телефона", objectName="PillButton")
        self.phone_btn.setToolTip("Передать вход в приложение Music Player на телефоне")
        self.switch_btn = QPushButton("Сменить аккаунт", objectName="PillButton")
        self.switch_btn.setToolTip("В браузере несколько аккаунтов — выбрать, чьи плейлисты показывать")
        for btn in (self.connect_btn, self.sync_btn, self.disconnect_btn, self.phone_btn, self.switch_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(title)
        text.addWidget(about)
        text.addWidget(self.status)
        buttons = self.buttons = QHBoxLayout()
        buttons.addWidget(self.phone_btn)
        buttons.addStretch(1)
        for btn in (self.connect_btn, self.sync_btn, self.switch_btn, self.disconnect_btn):
            buttons.addWidget(btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.addLayout(text)
        layout.addLayout(buttons)

        if not platform.available:
            self.status.setText("Скоро")
            for btn in (self.connect_btn, self.sync_btn, self.disconnect_btn, self.phone_btn, self.switch_btn):
                btn.hide()
        else:
            self.set_state("", "", busy=False)

    def set_state(self, account: str, detail: str, busy: bool, dead: bool = False) -> None:
        """account — имя аккаунта ("" — не подключено); detail — вторая строка статуса;
        dead — площадка больше не принимает сохранённый вход."""
        connected = bool(account)
        status = (f"Нужно войти заново: {account}" if dead else f"Подключено: {account}") if connected else "Не подключено"
        self.status.setText(status + (f"\n{detail}" if detail else ""))
        self.status.setProperty("connected", connected and not dead)
        self.status.setProperty("dead", connected and dead)
        self.status.style().polish(self.status)  # перечитать стиль: зависит от свойства connected
        self.connect_btn.setVisible(not connected or dead)
        self.connect_btn.setText("Войти заново" if connected else "Подключить")
        self.sync_btn.setVisible(connected and not dead)
        self.disconnect_btn.setVisible(connected)
        # YouTube Music передаёт свой сохранённый вход — только когда подключён.
        # SoundCloud — всегда: телефону нужен отдельный вход (токен одноразовый).
        self.phone_btn.setVisible(connected and not dead or self.platform.name == "soundcloud")
        self.switch_btn.setVisible(connected and not dead and self.platform.several_accounts)
        self.switch_btn.setEnabled(not busy)
        self.sync_btn.setEnabled(not busy)
        self.sync_btn.setText("Синхронизирую…" if busy else "⟳  Синхронизировать")
        fit_buttons(self.buttons, self.contentsRect().width() - 36)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        fit_buttons(self.buttons, self.contentsRect().width() - 36)


class ConnectionsPage(QWidget):
    connect_requested = Signal(str)
    sync_requested = Signal(str)
    disconnect_requested = Signal(str)
    phone_requested = Signal(str)
    switch_requested = Signal(str)

    def __init__(self, platforms: list[Platform], extra: QWidget | None = None) -> None:
        """extra — карточка самого плеера под площадками."""
        super().__init__()
        self.cards: dict[str, ConnectionCard] = {}
        # Прокрутка: в маленьком окне карточки иначе сплющиваются.
        body = QWidget(objectName="ConnectionsBody")
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        body.setMinimumWidth(1)  # ширина — по окну, а не по кнопкам
        scroll.setWidget(body)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(QLabel("Подключения", objectName="PageTitle"))
        hint = QLabel("Подключи площадки — их плейлисты сами появятся слева и будут "
                      "обновляться: при запуске и каждые 3 часа.", objectName="ConnectionAbout")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        for platform in platforms:
            card = self.cards[platform.name] = ConnectionCard(platform)
            name = platform.name
            card.connect_btn.clicked.connect(lambda _=False, n=name: self.connect_requested.emit(n))
            card.sync_btn.clicked.connect(lambda _=False, n=name: self.sync_requested.emit(n))
            card.disconnect_btn.clicked.connect(lambda _=False, n=name: self.disconnect_requested.emit(n))
            card.phone_btn.clicked.connect(lambda _=False, n=name: self.phone_requested.emit(n))
            card.switch_btn.clicked.connect(lambda _=False, n=name: self.switch_requested.emit(n))
            layout.addWidget(card)
        if extra is not None:
            layout.addWidget(extra)
        layout.addStretch(1)

    def set_state(self, name: str, account: str, detail: str = "", busy: bool = False, dead: bool = False) -> None:
        self.cards[name].set_state(account, detail, busy, dead)


YTM_HELP = """<ol style="margin-left:-20px">
<li>Открой окно <b>инкогнито</b> (Ctrl+Shift+N), зайди на <b>music.youtube.com</b> и войди в аккаунт.</li>
<li>Нажми <b>F12</b> → вкладка <b>Network</b> («Сеть»), в поле фильтра впиши <b>browse</b>.
    Теперь на сайте слева нажми <b>«Библиотека»</b> (или «Главная») — появятся строки browse.
    Если не появились — нажми другой пункт меню.</li>
<li><b>Chrome / Edge:</b> правый клик по строке browse → Копировать →
    <b>Копировать как cURL (bash)</b>.<br>
    <b>Firefox:</b> правый клик → Копировать значение → <b>Копировать как cURL (POSIX)</b>.</li>
<li>Вставь сюда (Ctrl+V) и нажми «Войти». Потом просто <b>закрой окно инкогнито</b> — «Выйти» не нажимай.</li>
</ol>
<p style="color:#9a9a9a">Почему инкогнито: открытый сайт сам время от времени меняет cookie входа,
и скопированные из обычного окна быстро перестают работать. Закрытое окно инкогнито их уже не меняет.</p>"""

SOUNDCLOUD_HELP = """\
<ol style="margin-left:-20px">
<li>Открой окно <b>инкогнито</b> (Ctrl+Shift+N), зайди на <b>soundcloud.com</b> и войди в аккаунт.</li>
<li>Нажми <b>F12</b> → вкладка <b>Application</b> («Приложение»; в Firefox — «Хранилище»).
    Если её не видно — она за кнопкой <b>&gt;&gt;</b>.</li>
<li>Слева: <b>Cookies</b> → <b>https://soundcloud.com</b>. Нужны <b>два</b> значения:
    кликни строку <b>oauth_token</b>, внизу в «Cookie Value» выдели всё и скопируй — вставь сюда;
    затем так же <b>oauth_refresh_token</b> — вставь <b>с новой строки</b>.</li>
<li>Нажми «Войти». Потом просто <b>закрой окно инкогнито</b> — на сайте «Выйти» не нажимай.</li>
</ol>
<p style="color:#9a9a9a">Почему инкогнито: SoundCloud выдаёт входу одноразовый токен обновления,
и плеер с браузером не могут делить один — браузер бы тебя разлогинил. В инкогнито у плеера
будет свой вход. Вместо двух значений подойдёт и cURL любой строки api-v2 из вкладки «Сеть».</p>"""

PRIVACY_NOTE = """<p style="color:#9a9a9a">Данные входа шифруются и хранятся только на этом
компьютере. Пароль плееру не нужен. Если выйдешь из аккаунта в этом браузере, вход здесь
перестанет работать — тогда подключись заново.</p>"""

# Инструкция и подсказка в поле ввода — для каждой площадки свои.
LOGIN_HELP = {
    "ytmusic": (YTM_HELP, "curl 'https://music.youtube.com/youtubei/v1/browse…' \\\n  -H …\n\n"
                          "(или заголовки запроса, или только cookie)"),
    "soundcloud": (SOUNDCLOUD_HELP, "eyJ…  (значение oauth_token)\nAbCd…  (значение oauth_refresh_token)"),
}


class LoginDialog(QDialog):
    """Вход на площадку: в окне браузера или — запасной путь — данными, вставленными вручную.
    После accept() в .secret — то, что надо сохранить в хранилище."""
    _window_status = Signal(str)   # из потока, который ждёт окно браузера

    def __init__(self, source: Source, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source = source
        self.secret: dict | None = None
        self._busy = False                         # идёт проверка входа
        self._window: BrowserLogin | None = None   # открыто окно браузера
        self._site = SITES.get(source.name)
        self._browser = find_browser() if self._site else None
        self.setWindowTitle(f"Вход в {source.title}")

        # Вход в окне браузера.
        self.easy = QWidget()
        about = QLabel(f"Откроется окно браузера со страницей входа в {source.title}. Войди в аккаунт как обычно — "
                       "окно закроется само, а плейлисты загрузятся.")
        note = QLabel("Пароль вводится на сайте, плеер его не видит. Данные входа шифруются и хранятся только на этом "
                      "компьютере.", objectName="ConnectionAbout")
        self.browser_btn = QPushButton("Войти через браузер", objectName="PrimaryButton")
        self.browser_btn.clicked.connect(self._open_browser)
        self.status = QLabel(wordWrap=True)
        self.status.hide()
        self._window_status.connect(self._show_status)
        easy = QVBoxLayout(self.easy)
        easy.setContentsMargins(0, 0, 0, 0)
        easy.setSpacing(12)
        for label in (about, note):
            label.setWordWrap(True)
            easy.addWidget(label)
        easy.addWidget(self.browser_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        easy.addWidget(self.status)

        # Вручную: из DevTools любого браузера.
        self.manual = QWidget()
        help_html, placeholder = LOGIN_HELP.get(source.name, ("", ""))
        steps = QLabel(help_html + PRIVACY_NOTE)
        steps.setWordWrap(True)
        steps.setTextFormat(Qt.TextFormat.RichText)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(placeholder)
        manual = QVBoxLayout(self.manual)
        manual.setContentsMargins(0, 0, 0, 0)
        manual.addWidget(steps)
        manual.addWidget(self.edit, stretch=1)

        self.error = QLabel(objectName="ErrorText")
        self.error.setWordWrap(True)
        self.error.hide()
        self.manual_btn = QPushButton("Вставить данные вручную", objectName="PillButton")
        self.manual_btn.clicked.connect(self._show_manual)
        self.login_btn = QPushButton("Войти", objectName="PrimaryButton")
        self.login_btn.clicked.connect(lambda: self._login(self.edit.toPlainText()))
        self.cancel_btn = QPushButton("Отмена", objectName="PillButton")
        self.cancel_btn.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.manual_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.login_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(self.easy)
        layout.addWidget(self.manual, stretch=1)
        layout.addWidget(self.error)
        layout.addStretch(0)
        layout.addLayout(buttons)
        if self._browser:
            self.manual.hide()
            self.login_btn.hide()
            self.browser_btn.setDefault(True)
            self.resize(520, 250)
        else:
            self._show_manual()
        # Плеер закрывают посреди входа — окно браузера закрыть, иначе он будет его ждать.
        QApplication.instance().aboutToQuit.connect(self._close_window)

    def _show_manual(self) -> None:
        self._close_window()
        self.easy.hide()
        self.manual_btn.hide()
        self.manual.show()
        self.login_btn.show()
        self.login_btn.setDefault(True)
        self.resize(620, 560)

    # --- Окно браузера ---

    def _open_browser(self) -> None:
        self.error.hide()
        self._window = window = BrowserLogin(self._site, self._browser)
        self.browser_btn.setEnabled(False)
        self._show_status("Открываю браузер…")

        def done(text: str) -> None:
            if window is self._window:
                self._window = None
                self._show_status("Вход выполнен, проверяю…")
                self.raise_()
                self.activateWindow()
                self._login(text)

        def failed(error: str) -> None:
            if window is self._window:
                self._window = None
                self.browser_btn.setEnabled(True)
                self.status.hide()
                self._show_error("Окно входа закрыто — вход не выполнен." if error.startswith("Cancelled")
                                 else error.split(": ", 1)[-1])
        run_in_background(lambda: window.run(self._window_status.emit), done, failed)

    def _close_window(self) -> None:
        window, self._window = self._window, None  # его ответ больше не ждём
        if window is not None:
            window.cancel()

    def _show_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.show()

    def _show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.show()

    # --- Проверка ---

    def _login(self, text: str) -> None:
        self._set_busy(True)
        self.error.hide()
        run_in_background(lambda: self.source.login(text), self._on_ok, self._on_failed)

    def _on_ok(self, secret: dict) -> None:
        self._set_busy(False)
        self.secret = secret
        self.accept()

    def _on_failed(self, error: str) -> None:
        self._set_busy(False)
        if self.manual.isHidden():
            # Текст ошибки у площадки — про то, что скопировано вручную; здесь не копировали.
            print(f"Вход через браузер, {self.source.name}: {error}")
            self.status.hide()
            self._show_error(f"{self.source.title} не подтвердил вход. Проверь интернет и войди ещё раз.")
            return
        # run_in_background присылает «ИмяОшибки: текст» — имя людям ни к чему.
        self._show_error(error.split(": ", 1)[-1] if error.startswith(("LoginError", "Exception")) else error)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for btn in (self.login_btn, self.cancel_btn, self.manual_btn, self.browser_btn):
            btn.setEnabled(not busy)
        self.edit.setReadOnly(busy)
        self.login_btn.setText("Проверяю…" if busy else "Войти")

    def reject(self) -> None:
        # Пока идёт проверка, не закрываемся: иначе вход завершится «в пустоту» —
        # источник войдёт, а данные не сохранятся.
        if not self._busy:
            self._close_window()
            super().reject()


def qr_image(payload: str, scale: int) -> QImage:
    """QR-код: каждая клетка — ровно scale×scale пикселей, чёрное на белом,
    с белой рамкой в 4 клетки (без неё камера код не находит).

    Ровные клетки важны: код плотный (≈145×145), и размытые или неодинаковые
    клетки камера с монитора не читает.
    """
    import segno  # только здесь: больше нигде не нужен
    matrix = list(segno.make(payload, error="l", micro=False).matrix_iter(scale=1, border=4))
    size = len(matrix) * scale
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    for y, row in enumerate(matrix):
        for x, dark in enumerate(row):
            if dark:
                painter.fillRect(x * scale, y * scale, scale, scale, QColor("black"))
    painter.end()
    return image


def qr_pixmap(payload: str, widget: QWidget) -> QPixmap:
    """QR для экрана: клетки в целых *физических* пикселях (масштаб Windows
    125% иначе размазал бы каждую клетку на 1¼ пикселя) и как можно крупнее,
    но не выше ~75% экрана."""
    import segno
    cells = segno.make(payload, error="l", micro=False).symbol_size(border=4)[0]
    screen = widget.screen()
    ratio = screen.devicePixelRatio()
    height = screen.availableGeometry().height() * ratio  # в физических пикселях
    scale = max(3, min(8, int(height * 0.75 // cells)))
    pixmap = QPixmap.fromImage(qr_image(payload, scale))
    pixmap.setDevicePixelRatio(ratio)  # не растягивать: 1 пиксель картинки = 1 пиксель экрана
    return pixmap


PHONE_SC_HELP = """<p>Обычно SoundCloud проще подключить прямо на телефоне: <b>Подключения → SoundCloud →
Войти</b>. Этот способ — запасной, если вход на телефоне не получается (например, ты входишь
в SoundCloud через Google).</p>
<ol style="margin-left:-20px">
<li>Открой <b>новое</b> окно инкогнито (Ctrl+Shift+N), войди на <b>soundcloud.com</b>.</li>
<li>F12 → Application → Cookies → https://soundcloud.com: скопируй сюда <b>oauth_token</b>
    и с новой строки <b>oauth_refresh_token</b>.</li>
<li>Нажми «Показать QR», отсканируй телефоном, потом <b>закрой окно инкогнито</b> («Выйти» не нажимай).</li>
</ol>
<p style="color:#9a9a9a">Новое окно инкогнито — это отдельный вход только для телефона: плеер на ПК
при этом не разлогинится.</p>"""


class PhoneQrDialog(QDialog):
    """QR со входом для телефона. text=None — сначала спросить текст входа (SoundCloud)."""

    SECONDS = 90

    def __init__(self, source: Source, text: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source = source
        self.setWindowTitle(f"{source.title}: вход на телефоне")
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(8)
        self.info = QLabel(wordWrap=True)
        self.info.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.info)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("eyJ…  (oauth_token)\nAbCd…  (oauth_refresh_token)")
        self.edit.setFixedHeight(90)
        layout.addWidget(self.edit)
        self.qr = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.qr)
        self.error = QLabel(wordWrap=True, styleSheet="color: #ff4e45;")
        self.error.hide()
        layout.addWidget(self.error)
        self.timer_label = QLabel(objectName="ConnectionAbout", alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.timer_label)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.show_btn = QPushButton("Показать QR", objectName="PrimaryButton")
        self.show_btn.clicked.connect(self._show_pasted)
        close_btn = QPushButton("Закрыть", objectName="PillButton")
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(self.show_btn)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)
        self._left = self.SECONDS
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._tick)
        if text is None:
            self.info.setText(PHONE_SC_HELP)
            self.qr.hide()
        else:
            self._show_qr(text)

    def _show_pasted(self) -> None:
        """Проверить вставленное (как окно входа на ПК) и только тогда показать QR."""
        text = self.edit.toPlainText().strip()
        try:
            if not text:
                raise LoginError("Сначала вставь сюда oauth_token и oauth_refresh_token из нового окна инкогнито "
                                 "(шаги выше) — QR строится из них.")
            if self.source.name == "soundcloud":
                _access, refresh = parse_credentials(text)
                if not refresh:
                    raise LoginError("Нужен ещё oauth_refresh_token — без него вход на телефоне "
                                     "проживёт меньше суток. Вставь его с новой строки.")
        except LoginError as err:
            self.error.setText(str(err))
            self.error.show()
            return
        self.error.hide()
        self._show_qr(text)

    def _show_qr(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        self.edit.hide()
        self.show_btn.hide()
        self.info.setText(
            f"На телефоне: <b>Подключения → {self.source.title} → «Сканировать QR с ПК»</b>, "
            "держи телефон в 20–30 см, чтобы код занял почти весь кадр. "
            "<span style='color:#ff4e45'>В коде — вход в аккаунт: не показывай его никому.</span>")
        self.qr.setPixmap(qr_pixmap(make_payload(self.source.name, text), self))
        self.qr.show()
        self._timer.start()
        self._tick()
        self.adjustSize()

    def _tick(self) -> None:
        if self._left <= 0:
            self.reject()  # QR живёт полторы минуты
            return
        self.timer_label.setText(f"Закроется через {self._left} с")
        self._left -= 1
