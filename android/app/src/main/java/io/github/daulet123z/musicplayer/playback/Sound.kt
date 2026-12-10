package io.github.daulet123z.musicplayer.playback

import android.media.audiofx.DynamicsProcessing
import android.os.Build
import android.util.Log
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.EqState
import io.github.daulet123z.musicplayer.core.SoundConfig
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.sqrt

/**
 * Настройки звука — общие для экрана и сервиса (один процесс). Экран меняет,
 * сервис тут же применяет (onChange); в базу — те же ключи, что на ПК.
 */
object Sound {
    var config by mutableStateOf<SoundConfig?>(null)
        private set
    private val listeners = mutableListOf<() -> Unit>()

    fun onChange(listener: () -> Unit) { listeners += listener }
    fun removeListener(listener: () -> Unit) { listeners -= listener }
    private fun changed() = listeners.toList().forEach { it() }

    suspend fun load() {
        if (config == null) config = Core.soundSettings()
        changed()
    }

    suspend fun setEqualizer(enabled: Boolean, preset: String = "", gains: List<Double>? = null) {
        val eq = Core.setEqualizer(enabled, preset, gains)
        config = config?.copy(eq = eq)
        changed()
    }

    /** Пока тянут ползунок — слышно сразу, а в базу — когда отпустили (setEqualizer). */
    fun preview(gains: List<Double>) {
        config = config?.let { it.copy(eq = EqState(true, gains, it.eq.preset)) }
        changed()
    }

    suspend fun setNormalize(on: Boolean) {
        Core.setSetting("normalize", on.toString())
        config = config?.copy(normalize = on)
        changed()
    }

    suspend fun setCrossfade(seconds: Int) {
        Core.setSetting("crossfade", seconds.toString())
        config = config?.copy(crossfade = seconds)
        changed()
    }
}

/**
 * Эффекты на звуке плеера — системный DynamicsProcessing Android (9+):
 *  - эквалайзер: те же 10 полос, что на ПК, и «предусилитель» — общий уровень
 *    опускаем на самый большой подъём полос, чтобы громкие места не хрипели;
 *  - выравнивание громкости: компрессор (тихое подтягивает, громкое
 *    придерживает) + ограничитель пиков — замена dynaudnorm с ПК;
 *  - плавный переход: последние секунды песни затихают, следующая нарастает
 *    (как на ПК — громкостью плеера, без наложения песен).
 */
class SoundEffects(private val player: ExoPlayer, private val scope: CoroutineScope) : Player.Listener {
    private var dp: DynamicsProcessing? = null
    private var fadeIn = false
    private val apply = { applyAll() }

    init {
        Sound.onChange(apply)
        attach(player.audioSessionId)
        scope.launch { fadeLoop() }
    }

    fun release() {
        Sound.removeListener(apply)
        dp?.release()
        dp = null
    }

    override fun onAudioSessionIdChanged(audioSessionId: Int) = attach(audioSessionId)

    override fun onMediaItemTransition(mediaItem: MediaItem?, reason: Int) {
        // Сама перешла на следующую (или повтор) — нарастаем; выбрал человек — сразу громко.
        fadeIn = reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO || reason == Player.MEDIA_ITEM_TRANSITION_REASON_REPEAT
    }

    private fun attach(session: Int) {
        dp?.release()
        dp = null
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.P || session == C.AUDIO_SESSION_ID_UNSET) return
        dp = runCatching {
            val config = DynamicsProcessing.Config.Builder(
                DynamicsProcessing.VARIANT_FAVOR_FREQUENCY_RESOLUTION, 2,
                /* preEq */ true, BANDS, /* mbc */ true, 1, /* postEq */ false, 0, /* limiter */ true,
            ).build()
            DynamicsProcessing(0, session, config)
        }.onFailure { Log.w("Sound", "эффекты недоступны: $it") }.getOrNull()
        applyAll()
    }

    private fun applyAll() {
        val c = Sound.config ?: return
        val d = dp ?: return
        runCatching {
            val eqOn = c.eq.enabled && c.eq.gains.any { it != 0.0 }
            // Граница полосы — посередине (в октавах) между соседними частотами.
            c.bands.forEachIndexed { i, freq ->
                val upper = c.bands.getOrNull(i + 1)?.let { sqrt(freq.toDouble() * it) } ?: 20000.0
                val gain = if (eqOn) c.eq.gains.getOrElse(i) { 0.0 } else 0.0
                d.setPreEqBandAllChannelsTo(i, DynamicsProcessing.EqBand(true, upper.toFloat(), gain.toFloat()))
            }
            val preamp = if (eqOn) -(c.eq.gains.maxOrNull() ?: 0.0).coerceAtLeast(0.0) else 0.0
            d.setInputGainAllChannelsTo(preamp.toFloat())
            // Компрессор на весь диапазон: тихое тянем (+9 дБ после), громкое жмём 3:1 выше −28 дБ.
            d.setMbcBandAllChannelsTo(0, DynamicsProcessing.MbcBand(
                c.normalize, 20000f, 10f, 300f, 3f, -28f, 6f, -90f, 1f, 0f, if (c.normalize) 9f else 0f))
            // Ограничитель — чтобы ни подъём, ни выравнивание не уходили в хрип.
            d.setLimiterAllChannelsTo(DynamicsProcessing.Limiter(true, eqOn || c.normalize, 0, 1f, 60f, 10f, -1f, 0f))
            d.enabled = eqOn || c.normalize
        }.onFailure { Log.w("Sound", "не применилось: $it") }
    }

    /** Плавный переход: громкость плеера по краям песни. */
    private suspend fun fadeLoop() {
        while (scope.isActive) {
            val fade = (Sound.config?.crossfade ?: 0) * 1000L
            var volume = 1f
            if (fade > 0 && player.isPlaying) {
                val pos = player.currentPosition
                val dur = player.duration
                if (dur != C.TIME_UNSET && dur > fade * 3) {  // короткие не трогаем
                    val left = dur - pos
                    if (left < fade && player.repeatMode != Player.REPEAT_MODE_ONE) volume = left.toFloat() / fade
                    if (fadeIn) {
                        if (pos < fade) volume = minOf(volume, pos.toFloat() / fade) else fadeIn = false
                    }
                }
            } else if (fade == 0L) {
                fadeIn = false
            }
            volume = volume.coerceIn(0f, 1f)
            if (player.volume != volume) player.volume = volume
            delay(if (fade > 0) 100 else 1000)
        }
    }

    companion object {
        private const val BANDS = 10
    }
}
