from .base import RemotePlaylist, Source, Stream, Track
from .local import LocalFileSource

# YouTubeMusicSource не импортируем здесь: он тянет ytmusicapi и yt-dlp,
# а консольному play_one.py они не нужны. Импорт: from player.sources.ytmusic import ...

__all__ = ["RemotePlaylist", "Source", "Stream", "Track", "LocalFileSource"]
