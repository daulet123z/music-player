package io.github.daulet123z.musicplayer.playback

import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.source.MediaSource
import io.github.daulet123z.musicplayer.downloads.Downloads

/**
 * Как читать трек, решаем в момент запуска: SoundCloud онлайн — HLS-плейлист,
 * а скачанный с SoundCloud — обычный файл .m4a (иначе «Input does not start
 * with the #EXTM3U header»).
 */
@UnstableApi
class SourceFactory(private val inner: MediaSource.Factory) : MediaSource.Factory by inner {
    override fun createMediaSource(mediaItem: MediaItem): MediaSource {
        val hls = mediaItem.localConfiguration?.mimeType == MimeTypes.APPLICATION_M3U8
        val downloaded = hls && runCatching { Downloads.key(MediaItems.track(mediaItem)) in Downloads.done }.getOrDefault(false)
        return inner.createMediaSource(if (downloaded) MediaItems.progressive(mediaItem) else mediaItem)
    }
}
