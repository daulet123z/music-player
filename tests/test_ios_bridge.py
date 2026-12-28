"""Мост iPhone-приложения (ios/python/bridge.py) — на ПК, без сети."""
import importlib
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = [str(ROOT / "ios" / "python"), str(ROOT / "android" / "app" / "src" / "main" / "python")]


@pytest.fixture
def bridge(monkeypatch):
    for folder in FOLDERS:
        monkeypatch.syspath_prepend(folder)
    importlib.reload(importlib.import_module("core"))
    return importlib.reload(importlib.import_module("bridge"))


def test_call(bridge, tmp_path, monkeypatch):
    from player.sources.ytmusic import YouTubeMusicSource
    monkeypatch.setattr(YouTubeMusicSource, "audio_format", YouTubeMusicSource.audio_format)   # вернуть после теста
    assert json.loads(bridge.call("start", json.dumps([str(tmp_path)]))) == {"ok": sys.version.split()[0]}
    assert "m4a" in YouTubeMusicSource.audio_format and (tmp_path / "library.db").is_file()
    assert json.loads(json.loads(bridge.call("playlists", "[]"))["ok"]) == []
    assert json.loads(bridge.call("create_playlist", '["Дорога"]')) == {"ok": 1}
    assert "Неизвестная площадка" in json.loads(bridge.call("search", '["нет", "x"]'))["error"]
    assert json.loads(bridge.call("нет_такой", "[]"))["kind"] == "AttributeError"


def test_vault_goes_through_the_app(bridge, tmp_path, monkeypatch):
    """Шифрует само приложение: в файле — не то, что сохраняли; отказ — вход не записан открыто."""
    from player.vault import Vault
    native = types.ModuleType("_native")
    native.protect = native.unprotect = lambda data: bytes(b ^ 0x5A for b in data)
    monkeypatch.setitem(sys.modules, "_native", native)
    vault = Vault(tmp_path, bridge.KeychainCipher())
    vault.save("x", {"token": "секрет"})
    assert vault.load("x") == {"token": "секрет"} and "секрет".encode() not in (tmp_path / "x.bin").read_bytes()

    def refuse(data):
        raise RuntimeError("Keychain не ответил")
    native.protect = refuse
    with pytest.raises(RuntimeError):
        vault.save("y", {"token": "секрет"})
    assert not (tmp_path / "y.bin").exists()
