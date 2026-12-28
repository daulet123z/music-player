"""Скачивание с SoundCloud: настоящий yt-dlp, а вместо площадки — сервер на этом же компьютере."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yt_dlp

from player.sources import Track, soundcloud
from player.sources.soundcloud import SoundCloudSource

PIECES = [bytes([65 + i]) * 5000 for i in range(6)]
SONG = Track("soundcloud", "42", "Песня")


@pytest.fixture
def server(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        broken: set[int] = set()   # какие кусочки «не доходят»
        hiccups = 0                # сколько следующих ответов сорвётся

        def do_GET(self):
            name = self.path.strip("/")
            if name == "list.m3u8":
                body = "\n".join(["#EXTM3U", "#EXT-X-TARGETDURATION:10", *(f"#EXTINF:10,\n{i}.m4s" for i in range(len(PIECES))),
                                  "#EXT-X-ENDLIST"]).encode()
            else:
                number = int(name.split(".")[0])
                if number == 3 and Handler.hiccups:
                    Handler.hiccups -= 1
                    self.connection.close()
                    return
                if number in self.broken:
                    self.send_error(503)
                    return
                body = PIECES[number]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{http.server_port}/list.m3u8"
    monkeypatch.setattr(yt_dlp.YoutubeDL, "extract_info", lambda ydl, url, download: ydl.process_ie_result(
        {"id": "42", "title": "x", "url": address, "ext": "m4a", "protocol": "m3u8_native", "extractor": "t", "extractor_key": "T"},
        download=download))
    monkeypatch.setattr("player.mp4fix.merge_sidx", lambda path: None)
    yield Handler
    http.shutdown()


def test_hiccup_is_retried(server, tmp_path, monkeypatch):
    pauses = []
    monkeypatch.setattr(soundcloud, "RETRIES", {**soundcloud.RETRIES, "retry_sleep_functions": {
        name: lambda n, pause=pause: pauses.append(pause(n)) or 0 for name, pause in soundcloud.RETRIES["retry_sleep_functions"].items()}})
    server.hiccups = 3
    path = object.__new__(SoundCloudSource).download(SONG, tmp_path, lambda part: None)
    assert path.read_bytes() == b"".join(PIECES)
    assert pauses == [1, 2, 3]   # между попытками ждём, и всё дольше


def test_break_is_an_error_and_the_next_try_is_whole(server, tmp_path, monkeypatch):
    monkeypatch.setattr(soundcloud, "RETRIES", {"retries": 1, "fragment_retries": 1})
    source = object.__new__(SoundCloudSource)
    server.broken = {3}
    for _ in range(2):   # раньше вторая попытка падала на Windows, а третья дописывала песню к обрывку
        with pytest.raises(RuntimeError):
            source.download(SONG, tmp_path, lambda part: None)
        assert not (tmp_path / "sc-42.m4a").exists()
    server.broken = set()
    parts = []
    path = source.download(SONG, tmp_path, parts.append)
    assert path.read_bytes() == b"".join(PIECES) and parts[-1] == 1.0
    assert [p.name for p in tmp_path.iterdir()] == ["sc-42.m4a"]
