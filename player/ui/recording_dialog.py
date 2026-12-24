"""«Выбрать другую запись»: какой песней YouTube Music или SoundCloud играть песню Spotify.

Плеер подбирает запись сам (player/matching.py), но иногда ошибается или не
находит. Здесь человек ищет и выбирает её — выбор запоминается навсегда.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout, QWidget)

from ..sources import Track
from ..sources.spotify import SpotifySource
from .tasks import run_in_background
from .track_list import fmt


class RecordingDialog(QDialog):
    """После accept() в .chosen — выбранная запись."""

    def __init__(self, source: SpotifySource, track: Track, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.source, self.track = source, track
        self.chosen: Track | None = None
        self._current = source.known_match(track)
        self._request = 0
        self.setWindowTitle("Выбрать другую запись")
        self.resize(560, 460)

        length = f"  •  {fmt(track.duration)}" if track.duration else ""
        about = QLabel(f"В Spotify: {track.artist} — {track.title}{length}")
        about.setTextFormat(Qt.TextFormat.PlainText)
        hint = QLabel("Выбери, какой записью из YouTube Music или SoundCloud её играть. Плеер запомнит выбор.", objectName="ConnectionAbout")
        self.edit = QLineEdit(f"{track.artist} {track.title}")
        self.edit.returnPressed.connect(self.search)
        self.list = QListWidget()
        self.list.setSpacing(4)
        self.list.itemActivated.connect(lambda _item: self._pick())
        self.list.currentRowChanged.connect(lambda row: self.pick_btn.setEnabled(row >= 0))
        self.status = QLabel(objectName="ConnectionAbout")
        self.status.setWordWrap(True)
        self.pick_btn = QPushButton("Выбрать", objectName="PrimaryButton", enabled=False)
        self.pick_btn.setAutoDefault(False)   # Enter в поле — это поиск
        self.pick_btn.clicked.connect(self._pick)
        cancel = QPushButton("Отмена", objectName="PillButton")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addWidget(self.status, stretch=1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.pick_btn)
        layout = QVBoxLayout(self)
        for label in (about, hint):
            label.setWordWrap(True)
            layout.addWidget(label)
        layout.addWidget(self.edit)
        layout.addWidget(self.list, stretch=1)
        layout.addLayout(buttons)
        self._tracks: list[Track] = []
        self.search()

    def search(self) -> None:
        query = self.edit.text().strip()
        if not query:
            return
        self._request += 1
        request = self._request
        self.status.setText("Ищу…")

        def done(tracks: list[Track]) -> None:
            if request == self._request:
                self._show(tracks)

        def failed(error: str) -> None:
            if request == self._request:
                self.status.setText(f"Поиск не удался: {error.split(': ', 1)[-1][:120]}")
        run_in_background(lambda: self.source.candidates(query), done, failed)

    def _show(self, tracks: list[Track]) -> None:
        self._tracks = tracks
        self.list.clear()
        for track in tracks:
            notes = [fmt(track.duration)] if track.duration else []
            if track.kind == "video":
                notes.append("видео")
            if track.source == "soundcloud":
                notes.append("SoundCloud")
            if self._current and (track.source, track.id) == (self._current.source, self._current.id):
                notes.append("сейчас играет эта")
            self.list.addItem(QListWidgetItem(f"{track.title}\n{track.artist}" + "".join(f"  •  {n}" for n in notes)))
        self.status.setText("" if tracks else "Ничего не нашлось. Попробуй написать иначе.")

    def _pick(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._tracks):
            self.chosen = self._tracks[row]
            self.accept()
