package io.github.daulet123z.musicplayer.playback

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.media3.common.C
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.HttpDataSource
import androidx.media3.exoplayer.upstream.DefaultLoadErrorHandlingPolicy
import androidx.media3.exoplayer.upstream.LoadErrorHandlingPolicy

/** Ответы сервера «эта ссылка не годится»: помогает только новая ссылка. */
val EXPIRED_LINK = setOf(403, 404, 410)

/**
 * Сколько раз пробовать ту же ссылку. Обычно ExoPlayer повторяет её трижды
 * (~3 с тишины), но если сервер ссылку отверг, повтор не поможет — сразу
 * отдаём ошибку, и Recovery берёт свежую.
 */
@UnstableApi
class LinkErrorPolicy : DefaultLoadErrorHandlingPolicy() {
    override fun getRetryDelayMsFor(loadErrorInfo: LoadErrorHandlingPolicy.LoadErrorInfo): Long {
        val refused = generateSequence<Throwable>(loadErrorInfo.exception) { it.cause }
            .filterIsInstance<HttpDataSource.InvalidResponseCodeException>().any { it.responseCode in EXPIRED_LINK }
        return if (refused) C.TIME_UNSET else super.getRetryDelayMsFor(loadErrorInfo)
    }
}

/** Есть ли интернет, и сигнал, когда он появится (одноразовый). */
class NetworkWaiter(context: Context) {
    private val manager = context.getSystemService(ConnectivityManager::class.java)
    private var callback: ConnectivityManager.NetworkCallback? = null

    fun online(): Boolean = manager.getNetworkCapabilities(manager.activeNetwork)
        ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true

    /** onOnline придёт из системного потока. */
    fun await(onOnline: () -> Unit) {
        cancel()
        val waiting = object : ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
                if (caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) onOnline()
            }
        }
        callback = waiting
        manager.registerDefaultNetworkCallback(waiting)
    }

    fun cancel() {
        callback?.let { runCatching { manager.unregisterNetworkCallback(it) } }
        callback = null
    }
}
