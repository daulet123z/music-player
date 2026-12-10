package io.github.daulet123z.musicplayer.playback

import android.content.Context
import android.net.Uri
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSpec
import androidx.media3.datasource.ResolvingDataSource
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.runBlocking
import java.io.File
import java.io.IOException

/**
 * Подменяет musicplayer://track?... настоящей ссылкой на звук — в момент,
 * когда ExoPlayer открывает трек (в своём фоновом потоке загрузки).
 *
 * Перемотка открывает трек заново — ядро отдаёт ссылку из кэша мгновенно.
 * Кусочки HLS (SoundCloud) идут с обычными https-адресами и проходят как есть.
 */
@UnstableApi
class StreamResolver(private val context: Context) : ResolvingDataSource.Resolver {
    override fun resolveDataSpec(dataSpec: DataSpec): DataSpec {
        if (dataSpec.uri.scheme != MediaItems.SCHEME) return dataSpec
        val track = MediaItems.track(dataSpec.uri)
        val stream = try {
            runBlocking {
                Core.start(context)  // сервис мог подняться без экрана
                Core.resolve(track)
            }
        } catch (err: Exception) {
            throw IOException(err.message ?: "Не удалось получить ссылку на звук", err)
        }
        val uri = if (stream.offline) Uri.fromFile(File(stream.uri)) else Uri.parse(stream.uri)
        return dataSpec.buildUpon()
            .setUri(uri)
            .setHttpRequestHeaders(dataSpec.httpRequestHeaders + stream.headers)
            .build()
    }
}
