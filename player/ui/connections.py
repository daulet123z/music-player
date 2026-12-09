"""Страница «Подключения»: какие площадки подключены, вход и выход.

Вход — данными из браузера, а не логином/паролем в окне плеера:
- Google не пускает вход через встроенные в программы браузеры («небезопасный
  браузер»), а свой OAuth-клиент для YouTube Music требует регистрации
  приложения в Google Cloud — для личного плеера это перебор;
- пароль плеер вообще не видит: в браузере ты уже вошёл, мы берём оттуда
  только cookie (как это делают ytmusicapi и yt-dlp).
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from ..sources import Source
from .tasks import run_in_background


@dataclass
class Platform:
    name: str          # имя источника ("ytmusic")
    title: str         # «YouTube Music»
    description: str   # что даёт подключение
    available: bool = True  # False — площадка ещё не сделана («скоро»)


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
        for btn in (self.connect_btn, self.sync_btn, self.disconnect_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)

        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(title)
        text.addWidget(about)
        text.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        for btn in (self.connect_btn, self.sync_btn, self.disconnect_btn):
            buttons.addWidget(btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.addLayout(text)
        layout.addLayout(buttons)

        if not platform.available:
            self.status.setText("Скоро")
            for btn in (self.connect_btn, self.sync_btn, self.disconnect_btn):
                btn.hide()
        else:
            self.set_state("", "", busy=False)

    def set_state(self, account: str, detail: str, busy: bool) -> None:
        """account — имя аккаунта ("" — не подключено); detail — вторая строка статуса."""
        connected = bool(account)
        status = f"Подключено: {account}" if connected else "Не подключено"
        self.status.setText(status + (f"\n{detail}" if detail else ""))
        self.status.setProperty("connected", connected)
        self.status.style().polish(self.status)  # перечитать стиль: зависит от свойства connected
        self.connect_btn.setVisible(not connected)
        self.sync_btn.setVisible(connected)
        self.disconnect_btn.setVisible(connected)
        self.sync_btn.setEnabled(not busy)
        self.sync_btn.setText("Синхронизирую…" if busy else "⟳  Синхронизировать")


class ConnectionsPage(QWidget):
    connect_requested = Signal(str)
    sync_requested = Signal(str)
    disconnect_requested = Signal(str)

    def __init__(self, platforms: list[Platform]) -> None:
        super().__init__()
        self.cards: dict[str, ConnectionCard] = {}
        layout = QVBoxLayout(self)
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
            layout.addWidget(card)
        layout.addStretch(1)

    def set_state(self, name: str, account: str, detail: str = "", busy: bool = False) -> None:
        self.cards[name].set_state(account, detail, busy)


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
    """Вставить заголовки запроса из браузера и проверить вход.
    После accept() в .secret — то, что надо сохранить в хранилище."""

    def __init__(self, source: Source, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source = source
        self.secret: dict | None = None
        self._busy = False
        self.setWindowTitle(f"Вход в {source.title}")
        self.resize(620, 560)

        help_html, placeholder = LOGIN_HELP.get(source.name, ("", ""))
        steps = QLabel(help_html + PRIVACY_NOTE)
        steps.setWordWrap(True)
        steps.setTextFormat(Qt.TextFormat.RichText)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(placeholder)
        self.error = QLabel(objectName="ErrorText")
        self.error.setWordWrap(True)
        self.error.hide()

        self.login_btn = QPushButton("Войти", objectName="PrimaryButton")
        self.login_btn.setDefault(True)
        self.login_btn.clicked.connect(self._login)
        self.cancel_btn = QPushButton("Отмена", objectName="PillButton")
        self.cancel_btn.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.login_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(steps)
        layout.addWidget(self.edit, stretch=1)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _login(self) -> None:
        text = self.edit.toPlainText()
        self._set_busy(True)
        self.error.hide()
        run_in_background(lambda: self.source.login(text), self._on_ok, self._on_failed)

    def _on_ok(self, secret: dict) -> None:
        self._set_busy(False)
        self.secret = secret
        self.accept()

    def _on_failed(self, error: str) -> None:
        self._set_busy(False)
        # run_in_background присылает «ИмяОшибки: текст» — имя людям ни к чему.
        self.error.setText(error.split(": ", 1)[-1] if error.startswith(("LoginError", "Exception")) else error)
        self.error.show()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.login_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(not busy)
        self.edit.setReadOnly(busy)
        self.login_btn.setText("Проверяю…" if busy else "Войти")

    def reject(self) -> None:
        # Пока идёт проверка, не закрываемся: иначе вход завершится «в пустоту» —
        # источник войдёт, а данные не сохранятся.
        if not self._busy:
            super().reject()
