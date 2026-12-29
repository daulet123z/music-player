package io.github.daulet123z.musicplayer.playback

import android.content.Context
import android.content.Intent
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaButtonReceiver
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.downloads.Downloads
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

/**
 * Продолжить, где остановился. Android останавливает сервис музыки, если она
 * долго на паузе в фоне, и вместе с ним пропадает очередь. Поэтому очередь,
 * номер песни и позицию сохраняем в базу при паузе и смене песни, а виджет,
 * экран блокировки и наушники через это продолжают ту же песню с того же места.
 */
object Resume {
    private const val KEY = "queue_position"
    // Сохранение не должно обрываться вместе с сервисом.
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    data class State(val items: List<MediaItem>, val index: Int, val positionMs: Long)

    fun save(context: Context, player: Player) {
        if (player.mediaItemCount == 0) return
        val tracks = (0 until player.mediaItemCount).map { MediaItems.track(player.getMediaItemAt(it)) }
        val index = player.currentMediaItemIndex
        val position = player.currentPosition.coerceAtLeast(0)
        val app = context.applicationContext
        scope.launch {
            runCatching {
                Core.start(app)
                Core.saveQueue(tracks)
                Core.setSetting(KEY, JSONObject().put("index", index).put("position_ms", position).toString())
            }
        }
    }

    /** Только место в песне — пока она играет: закрыть приложение могут и на середине. */
    fun savePlace(player: Player) {
        if (player.mediaItemCount == 0) return
        val place = JSONObject().put("index", player.currentMediaItemIndex).put("position_ms", player.currentPosition.coerceAtLeast(0))
        scope.launch { runCatching { Core.setSetting(KEY, place.toString()) } }
    }

    suspend fun load(context: Context): State? {
        Core.start(context.applicationContext)
        Downloads.load(context.applicationContext)   // скачанная песня читается иначе, чем из сети
        val tracks = Core.loadQueue()
        if (tracks.isEmpty()) return null
        val saved = runCatching { JSONObject(Core.setting(KEY)) }.getOrNull()
        val index = (saved?.optInt("index") ?: 0).coerceIn(0, tracks.size - 1)
        return State(tracks.map(MediaItems::build), index, saved?.optLong("position_ms") ?: 0L)
    }
}

/**
 * Кнопка «играть» на наушниках после того, как система остановила сервис: поднять его и продолжить
 * (очередь отдаст onPlaybackResumption). Продолжать нечего — сервис не трогаем.
 */
@androidx.annotation.OptIn(UnstableApi::class)
class ResumeButton : MediaButtonReceiver() {
    override fun shouldStartForegroundService(context: Context, intent: Intent): Boolean =
        context.getSharedPreferences("widget", Context.MODE_PRIVATE).contains("title")
}

/** Слушает плеер в сервисе: пауза, другая песня, изменилась очередь — сохраняем. */
class ResumeSaver(private val context: Context, private val player: Player, private val scope: CoroutineScope) : Player.Listener {
    private var watching: Job? = null

    override fun onIsPlayingChanged(isPlaying: Boolean) {
        watching?.cancel()
        if (isPlaying) watching = scope.launch { while (true) { delay(10_000); Resume.savePlace(player) } }
    }

    override fun onEvents(player: Player, events: Player.Events) {
        if (events.containsAny(Player.EVENT_TIMELINE_CHANGED, Player.EVENT_MEDIA_ITEM_TRANSITION,
                               Player.EVENT_PLAY_WHEN_READY_CHANGED)) Resume.save(context, player)
    }
}
