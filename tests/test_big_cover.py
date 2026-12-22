"""Большая обложка и видеодорожка из ответа на запрос звука."""
from player.sources.ytmusic import YouTubeMusicSource
from player.ui.images import large_covers


def test_large_covers():
    small = "https://i.ytimg.com/vi/abc-_1/hqdefault.jpg?sqp=x&rs=y"
    assert large_covers(small) == ["https://i.ytimg.com/vi/abc-_1/hq720.jpg", "https://i.ytimg.com/vi/abc-_1/sddefault.jpg", small]
    google = "https://yt3.googleusercontent.com/xx=w120-h120-l90-rj"
    assert large_covers(google) == ["https://yt3.googleusercontent.com/xx=w1200-h1200-l90-rj", google]
    assert large_covers("C:/cover.jpg") == ["C:/cover.jpg"]
    assert large_covers("") == []


def _format(url, height, vcodec="avc1.64", acodec="none", protocol="https"):
    return {"url": f"https://v/{url}?expire=9999999999", "height": height, "vcodec": vcodec, "acodec": acodec,
            "protocol": protocol, "http_headers": {"User-Agent": "x"}}


def test_video_is_remembered_from_audio_answer():
    source = YouTubeMusicSource()
    audio = "https://a/?expire=9999999999"
    source._remember_video("id1", {"formats": [
        _format("360", 360), _format("720", 720), _format("1080", 1080), _format("vp9", 720, vcodec="vp9"),
        _format("mix", 720, acodec="mp4a"), _format("hls", 720, protocol="m3u8_native")]}, audio)
    stream, _ = source._cache[("id1", True)]
    assert stream.video and "/720?" in stream.uri and stream.audio_uri == audio
    source._remember_video("id2", {"formats": [_format("vp9", 720, vcodec="vp9")]}, audio)
    assert ("id2", True) not in source._cache
