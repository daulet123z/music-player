"""Мини-плеер: показывает то же, что большое окно, кнопки шлют сигналы."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from player.ui.icons import icon
from player.ui.mini_player import MiniPlayer

app = QApplication.instance() or QApplication([])


def test_state_and_signals():
    play, pause = icon("play", 30), icon("pause", 30)
    mini = MiniPlayer(play, pause)
    mini.show()
    mini.set_track("Май", "MACAN")
    mini.set_cover(QPixmap(300, 300))
    mini.set_duration(200)
    mini.set_position(50.5)
    mini.set_playing(True)
    assert (mini.title.text(), mini.artist.text()) == ("Май", "MACAN")
    assert mini.progress.isEnabled() and mini.progress.value() == 50500
    assert mini.play_btn.icon().cacheKey() == pause.cacheKey()

    got = []
    for name in ("play_pause", "next_track", "previous_track", "expand", "closed"):
        getattr(mini, name).connect(lambda name=name: got.append(name))
    mini.play_btn.click()
    mini.next_btn.click()
    mini.prev_btn.click()
    mini.expand_btn.click()
    mini.close_btn.click()
    assert got == ["play_pause", "next_track", "previous_track", "expand", "closed"]
    assert not mini.isVisible()                  # крестик прячет окошко
