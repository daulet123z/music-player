import sys

import pytest

from player.vault import Vault, protect, unprotect

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI есть только в Windows")


def test_protect_roundtrip():
    data = "cookie: SAPISID=abc; ключ".encode()
    blob = protect(data)
    assert blob != data and b"SAPISID" not in blob  # на диске не открытым текстом
    assert unprotect(blob) == data


def test_vault_save_load_delete(tmp_path):
    vault = Vault(tmp_path / "accounts")
    assert vault.load("ytmusic") is None
    vault.save("ytmusic", {"headers": {"cookie": "a=1"}, "account": "Даулет"})
    assert b"a=1" not in (tmp_path / "accounts" / "ytmusic.bin").read_bytes()
    assert vault.load("ytmusic") == {"headers": {"cookie": "a=1"}, "account": "Даулет"}
    vault.delete("ytmusic")
    assert vault.load("ytmusic") is None


def test_vault_corrupted_file_is_none(tmp_path):
    vault = Vault(tmp_path)
    (tmp_path / "x.bin").write_bytes(b"not a dpapi blob")
    assert vault.load("x") is None


class XorCipher:
    """Подменный шифр — как тот, что на Android подставляет приложение."""

    def protect(self, data: bytes) -> bytes:
        return bytes(b ^ 0x5A for b in data)

    def unprotect(self, data: bytes) -> bytes:
        if not data.startswith(bytes([ord("{") ^ 0x5A])):
            raise RuntimeError("чужой ключ")  # Keystore бросает свои исключения, не OSError
        return self.protect(data)


def test_vault_with_custom_cipher(tmp_path):
    vault = Vault(tmp_path, XorCipher())
    vault.save("soundcloud", {"token": "секрет"})
    assert "секрет".encode() not in (tmp_path / "soundcloud.bin").read_bytes()
    assert vault.load("soundcloud") == {"token": "секрет"}
    (tmp_path / "soundcloud.bin").write_bytes(b"garbage")
    assert vault.load("soundcloud") is None
