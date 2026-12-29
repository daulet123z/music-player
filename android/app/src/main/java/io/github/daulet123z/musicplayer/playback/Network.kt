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
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.CoreError
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.first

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
        // Ядро само уже пробовало по-всякому, а вторую попытку — проверив связь — даёт Recovery.
        val hopeless = generateSequence<Throwable>(loadErrorInfo.exception) { it.cause }.any { it is CoreError }
        return if (refused || hopeless) C.TIME_UNSET else super.getRetryDelayMsFor(loadErrorInfo)
    }
}

/** Есть ли интернет и когда он появится. */
class NetworkWaiter(context: Context) {
    private val manager = context.getSystemService(ConnectivityManager::class.java)

    private fun validated(): Boolean = manager.getNetworkCapabilities(manager.activeNetwork)
        ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true

    /** Работает ли он на деле: в метро и лифте значок сети есть ещё долго после того, как связь пропала. */
    suspend fun works(): Boolean {
        val works = validated() && runCatching { Core.online() }.getOrDefault(true)
        currentCoroutineContext().ensureActive()   // runCatching проглотил бы и отмену
        return works
    }

    /** Дождаться, пока система решит, что интернет есть. Есть уже сейчас — вернётся сразу. */
    suspend fun appeared() {
        callbackFlow {
            val waiting = object : ConnectivityManager.NetworkCallback() {
                override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
                    if (caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) trySend(Unit)
                }
            }
            manager.registerDefaultNetworkCallback(waiting)
            awaitClose { manager.unregisterNetworkCallback(waiting) }
        }.first()
    }
}
