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


def test_downloads_survive_a_new_app_folder(tmp_path):
    """iPhone после переустановки даёт приложению папку с другим путём — скачанное не теряется."""
    from player.library import Library
    from player.sources import Track
    old, new = tmp_path / "old" / "downloads", tmp_path / "new" / "downloads"
    song, nested, lost = (Track("soundcloud", i, i) for i in ("1", "2", "3"))
    (new / "song").mkdir(parents=True)
    (new / "1.m4a").write_bytes(b"x")
    (new / "song" / "2.m4a").write_bytes(b"x")
    library = Library(tmp_path / "library.db")
    library.save_download(song, old / "1.m4a", 1)
    library.save_download(nested, old / "song" / "2.m4a", 1)
    library.save_download(lost, old / "3.m4a", 1)   # резервная копия вернула базу, но не файлы
    for _ in range(2):   # второй раз ничего не меняет
        library.downloads_moved(new)
        assert library.download_path(song) == new / "1.m4a"
        assert library.download_path(nested) == new / "song" / "2.m4a"
    assert library.downloaded_keys() == {("soundcloud", "1"), ("soundcloud", "2")}


def test_download_progress(bridge, monkeypatch):
    seen = []

    def download(track_json, listener):
        listener.onProgress(0.5)
        seen.append(bridge.call("download_progress", '["ytmusic:a"]'))
        return "{}"
    monkeypatch.setattr(sys.modules["core"], "download", download)
    track = json.dumps({"source": "ytmusic", "id": "a", "title": "А"})
    assert json.loads(bridge.call("download", json.dumps([track]))) == {"ok": "{}"}
    assert json.loads(seen[0]) == {"ok": 0.5}
    assert json.loads(bridge.call("download_progress", '["ytmusic:a"]')) == {"ok": 0.0}


def test_spotify_window_goes_through_the_app(bridge, monkeypatch):
    """Страница Spotify говорит с окном приложения через _native.web — теми же словами, что на Android."""
    from player.spotify_page import PhonePage
    calls = []

    def web(name, args):
        calls.append((name, json.loads(args)))
        if name == "run":
            return json.dumps([["libraryV3"], False])
        return json.dumps({"sp_dc": "новый", "лишний": "x"}) if name == "cookies" else ""
    native = types.ModuleType("_native")
    native.web = web
    monkeypatch.setitem(sys.modules, "_native", native)
    with PhonePage(bridge.SpotifyWindow(), {"sp_dc": "старый"}) as page:
        page.open("/collection")
        assert page.wait_for("libraryV3", timeout=5) == "libraryV3"
        assert page.cookies() == {"sp_dc": "новый"}
    assert [name for name, _ in calls] == ["start", "open", "run", "cookies", "close"]
    assert calls[1][1] == ["https://open.spotify.com/collection"] and calls[2][1][1] == 10_000
