package io.github.daulet123z.musicplayer.playback

import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.MimeTypes
import io.github.daulet123z.musicplayer.core.Track
import org.json.JSONObject

/**
 * Трек <-> элемент очереди ExoPlayer.
 *
 * В очереди нет настоящей ссылки на звук: она протухает через несколько
 * часов. Вместо неё — адрес musicplayer://track?t=<трек в JSON>, а настоящую
 * ссылку StreamResolver берёт у ядра в момент, когда плеер открывает трек.
 * mediaId — тоже трек в JSON: по нему экран узнаёт, что играет.
 */
object MediaItems {
    const val SCHEME = "musicplayer"

    fun build(track: Track): MediaItem {
        val json = track.toJson().toString()
        return MediaItem.Builder()
            .setMediaId(json)
            .setUri(Uri.Builder().scheme(SCHEME).authority("track").appendQueryParameter("t", json).build())
            // SoundCloud отдаёт HLS (плейлист из кусочков) — по адресу этого не видно, говорим заранее.
            .setMimeType(if (track.source == "soundcloud") MimeTypes.APPLICATION_M3U8 else null)
            .setMediaMetadata(
                MediaMetadata.Builder()
                    .setTitle(track.title)
                    .setArtist(track.artist)
                    .setAlbumTitle(track.album.ifEmpty { null })
                    .setArtworkUri(artwork(track.thumbnail).takeIf { it.isNotEmpty() }?.let(Uri::parse))
                    .setDurationMs(track.duration?.let { (it * 1000).toLong() })
                    .setIsPlayable(true)
                    .setIsBrowsable(false)
                    .build()
            )
            .build()
    }

    /** Обложка для шторки и экрана блокировки: сохранённая — 120 точек, там она мыльная. */
    private fun artwork(url: String) = url.replaceFirst(Regex("""=w\d+-h\d+"""), "=w544-h544")

    /**
     * Тот же трек, но как обычный файл, а не HLS-плейлист: скачанное с SoundCloud
     * лежит одним .m4a. Адрес чуть меняем (p=1), иначе плеер решит, что элемент
     * тот же, и оставит старый способ чтения.
     */
    fun progressive(item: MediaItem): MediaItem {
        val uri = item.localConfiguration?.uri ?: return item
        return item.buildUpon().setMimeType(null)
            .setUri(uri.buildUpon().appendQueryParameter("p", "1").build()).build()
    }

    /**
     * Наоборот: песня Spotify, для которой нашлась запись в SoundCloud, — это HLS.
     * Заранее не узнать: запись подбирается, когда песню открывают.
     */
    fun hls(item: MediaItem): MediaItem {
        val uri = item.localConfiguration?.uri ?: return item
        return item.buildUpon().setMimeType(MimeTypes.APPLICATION_M3U8)
            .setUri(uri.buildUpon().appendQueryParameter("h", "1").build()).build()
    }

    /** Элемент от экрана (у него только mediaId) -> полный элемент. */
    fun complete(item: MediaItem): MediaItem = build(track(item))

    fun track(item: MediaItem): Track = Track.from(JSONObject(item.mediaId))

    fun track(uri: Uri): Track = Track.from(JSONObject(uri.getQueryParameter("t")!!))
}
