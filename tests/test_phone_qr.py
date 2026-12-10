"""Окно «QR для телефона» на ПК (offscreen)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from player.ui.connections import PhoneQrDialog, qr_image
from player.login_transfer import make_payload


class FakeSource:
    name = "soundcloud"
    title = "SoundCloud"


def app():
    return QApplication.instance() or QApplication([])


def test_qr_image_is_square_black_and_white():
    app()
    image = qr_image(make_payload("ytmusic", "cookie: a=1"), 300)
    assert image.width() == image.height() == 300
    assert image.pixelColor(2, 2).name() == "#ffffff"  # белая рамка вокруг кода


def test_dialog_asks_for_tokens_then_shows_qr():
    app()
    dialog = PhoneQrDialog(FakeSource(), None)
    assert dialog.qr.isHidden() and not dialog.edit.isHidden()
    dialog.edit.setPlainText("eyJ.token\nrefresh")
    dialog.show_btn.click()
    assert not dialog.qr.isHidden() and dialog.qr.pixmap() is not None
    assert dialog._timer.isActive()


def test_dialog_closes_by_itself():
    app()
    dialog = PhoneQrDialog(FakeSource(), "cookie: a=1")
    dialog._left = 0
    dialog._tick()
    assert dialog.result() == PhoneQrDialog.DialogCode.Rejected
