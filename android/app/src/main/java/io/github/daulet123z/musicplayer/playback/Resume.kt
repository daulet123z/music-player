package io.github.daulet123z.musicplayer.playback

import android.content.Context
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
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

    suspend fun load(context: Context): State? {
        Core.start(context.applicationContext)
        val tracks = Core.loadQueue()
        if (tracks.isEmpty()) return null
        val saved = runCatching { JSONObject(Core.setting(KEY)) }.getOrNull()
        val index = (saved?.optInt("index") ?: 0).coerceIn(0, tracks.size - 1)
        return State(tracks.map(MediaItems::build), index, saved?.optLong("position_ms") ?: 0L)
    }
}

/** Слушает плеер в сервисе: пауза, другая песня, изменилась очередь — сохраняем. */
class ResumeSaver(private val context: Context) : Player.Listener {
    override fun onEvents(player: Player, events: Player.Events) {
        if (events.containsAny(Player.EVENT_TIMELINE_CHANGED, Player.EVENT_MEDIA_ITEM_TRANSITION,
                               Player.EVENT_PLAY_WHEN_READY_CHANGED)) Resume.save(context, player)
    }
}
