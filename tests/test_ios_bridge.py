"""Мост iPhone-приложения (ios/python/bridge.py) — на ПК, без сети."""
import importlib
import json
import sys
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


def test_nothing_secret_without_cipher(bridge):
    with pytest.raises(RuntimeError):
        bridge.NoCipher().protect(b"x")
