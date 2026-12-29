package io.github.daulet123z.musicplayer.ui

import android.view.TextureView
import androidx.annotation.OptIn
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.VideoSize
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.HttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import io.github.daulet123z.musicplayer.playback.EXPIRED_LINK
import io.github.daulet123z.musicplayer.playback.LinkErrorPolicy
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlin.math.abs

/** Что показывать в большом плеере: обложку или клип. Не сохраняется — видео тратит трафик. */
object VideoMode {
    var on by mutableStateOf(false)
}

/**
 * Клип текущей песни. Звук как играл в сервисе, так и играет: здесь второй
 * плеер, только с картинкой, и он подстраивается под позицию песни. Поэтому
 * переключение не прерывает звук, а выключенный экран или свёрнутый плеер
 * просто убирают картинку — трафик на видео не идёт.
 */
@OptIn(UnstableApi::class)
@Composable
fun ClipView(track: Track, modifier: Modifier) {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val view = remember { TextureView(context) }
    var shown by remember(track) { mutableStateOf(false) }  // первый кадр уже на экране
    var error by remember(track) { mutableStateOf("") }
    var ratio by remember(track) { mutableFloatStateOf(16f / 9) }

    LaunchedEffect(NowPlaying.playing, error) { view.keepScreenOn = NowPlaying.playing && error.isEmpty() }  // клип смотрят — экран не гаснет
    LaunchedEffect(track) {
        // Свернули приложение или погасили экран — блок отменяется, вернулись — начинается снова.
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            error = ""
            try {
                val failure = playClip(context, view, track, onSize = { ratio = it }, onShown = { shown = it })
                if (failure.isExpiredLink()) {  // ссылка протухла — один раз берём свежую
                    Core.forget(track)
                    playClip(context, view, track, onSize = { ratio = it }, onShown = { shown = it })
                }
                error = "Видео не загрузилось"
            } catch (err: CancellationException) {
                throw err
            } catch (err: Exception) {
                error = err.message ?: "Видео не загрузилось"
            } finally {
                shown = false
            }
        }
    }

    Box(modifier.background(Color.Black), contentAlignment = Alignment.Center) {
        if (!shown) BigCover(track.thumbnail, Modifier.fillMaxSize())
        val size = if (ratio >= 1) Modifier.fillMaxWidth().aspectRatio(ratio)
                   else Modifier.fillMaxHeight().aspectRatio(ratio, matchHeightConstraintsFirst = true)
        AndroidView({ view }, size.alpha(if (shown) 1f else 0f))
        if (!shown) Row(
            Modifier.align(Alignment.BottomCenter).padding(12.dp).clip(RoundedCornerShape(14.dp))
                .background(Color.Black.copy(alpha = 0.7f)).padding(horizontal = 12.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (error.isEmpty()) {
                CircularProgressIndicator(Modifier.size(14.dp), color = Palette.Text, strokeWidth = 2.dp)
                Spacer(Modifier.width(8.dp))
            }
            Text(error.ifEmpty { "Загружаю видео…" }, color = Palette.Text, fontSize = 13.sp)
        }
    }
}

private fun PlaybackException.isExpiredLink() = generateSequence(cause) { it.cause }
    .filterIsInstance<HttpDataSource.InvalidResponseCodeException>().any { it.responseCode in EXPIRED_LINK }

/** Показывает клип, пока не отменят; вернулась — значит, плеер споткнулся об эту ошибку. */
@OptIn(UnstableApi::class)
private suspend fun playClip(
    context: android.content.Context, view: TextureView, track: Track,
    onSize: (Float) -> Unit, onShown: (Boolean) -> Unit,
): PlaybackException {
    val stream = Core.resolveVideo(track)
    val http = DefaultHttpDataSource.Factory().setAllowCrossProtocolRedirects(true)
        .setConnectTimeoutMs(15_000).setReadTimeoutMs(20_000).setDefaultRequestProperties(stream.headers)
    val player = ExoPlayer.Builder(context)
        .setMediaSourceFactory(DefaultMediaSourceFactory(http).setLoadErrorHandlingPolicy(LinkErrorPolicy())).build()
    try {
        var failure: PlaybackException? = null
        player.addListener(object : Player.Listener {
            override fun onVideoSizeChanged(size: VideoSize) {
                if (size.width > 0 && size.height > 0) onSize(size.width * size.pixelWidthHeightRatio / size.height)
            }
            override fun onRenderedFirstFrame() = onShown(true)
            override fun onPlayerError(error: PlaybackException) { failure = error }
        })
        player.trackSelectionParameters = player.trackSelectionParameters.buildUpon()
            .setTrackTypeDisabled(C.TRACK_TYPE_AUDIO, true).build()
        player.setVideoTextureView(view)
        player.setMediaItem(MediaItem.fromUri(stream.uri), NowPlaying.positionMs())
        player.prepare()
        follow(player) { failure == null }
        return failure!!
    } finally {
        onShown(false)
        player.release()
    }
}

/**
 * Держать картинку вровень со звуком. Небольшое расхождение догоняем скоростью
 * (на глаз незаметно), большое (перемотали песню) — перемоткой, с запасом на
 * то, сколько грузилась прошлая: иначе клип вечно опаздывал бы на загрузку.
 */
private suspend fun follow(player: Player, active: () -> Boolean) {
    var lead = 0L          // сколько мс заняла последняя перемотка
    var seekedAt = 0L      // когда перемотали и ещё не дождались; 0 — не ждём
    var speed = 1f
    while (active()) {
        val playing = NowPlaying.playing
        if (player.playWhenReady != playing) player.playWhenReady = playing
        if (player.playbackState == Player.STATE_READY) {
            val now = android.os.SystemClock.elapsedRealtime()
            if (seekedAt > 0) { lead = (now - seekedAt).coerceAtMost(8_000); seekedAt = 0 }
            val behind = NowPlaying.positionMs() - player.currentPosition  // > 0 — клип отстаёт
            val far = if (playing) behind > 3_000 || behind < -1_500 else abs(behind) > 250
            var wanted = 1f
            if (far) {
                player.seekTo(NowPlaying.positionMs() + if (playing) lead else 0)
                seekedAt = now
            } else if (playing && abs(behind) > 40) {
                wanted = 1f + (behind / 1000f).coerceIn(-0.5f, 1f)
            }
            if (wanted != speed) { speed = wanted; player.setPlaybackSpeed(wanted) }
        } else if (player.playbackState == Player.STATE_ENDED && NowPlaying.positionMs() < player.duration - 1_000) {
            player.seekTo(NowPlaying.positionMs())  // песню отмотали назад, а клип уже кончился
        }
        delay(200)
    }
}
