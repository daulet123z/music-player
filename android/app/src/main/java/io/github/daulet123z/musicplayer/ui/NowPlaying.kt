package io.github.daulet123z.musicplayer.ui

import android.content.ComponentName
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import io.github.daulet123z.musicplayer.playback.MediaItems
import io.github.daulet123z.musicplayer.playback.PlaybackService

/**
 * Связь экранов с сервисом воспроизведения (через MediaController).
 *
 * Здесь — копия состояния плеера для Compose: экраны просто читают поля,
 * а при изменениях в плеере (в том числе из шторки или с наушников) поля
 * обновляются сами. Команды — play/toggle/next/... — уходят в сервис.
 */
object NowPlaying {
    private var controller: MediaController? = null
    private var connecting: com.google.common.util.concurrent.ListenableFuture<MediaController>? = null

    var queue by mutableStateOf<List<Track>>(emptyList())
        private set
    var index by mutableIntStateOf(-1)
        private set
    var playing by mutableStateOf(false)
        private set
    var buffering by mutableStateOf(false)
        private set
    var position by mutableDoubleStateOf(0.0)
        private set
    var duration by mutableDoubleStateOf(0.0)
        private set
    var shuffle by mutableStateOf(false)
        private set
    /** Player.REPEAT_MODE_OFF / _ALL / _ONE */
    var repeat by mutableIntStateOf(Player.REPEAT_MODE_OFF)
        private set
    var error by mutableStateOf("")
        private set
    /** Автоплей: похожие после очереди. Настройка общая с ПК по имени — «autoplay». */
    var autoplay by mutableStateOf(true)
        private set

    val track: Track? get() = queue.getOrNull(index)

    // --- Подключение ---------------------------------------------------------

    /** Подключиться к сервису (экран открыли). Сервис запустится, если ещё не. */
    fun connect(context: Context) {
        if (controller != null || connecting != null) return
        val token = SessionToken(context, ComponentName(context, PlaybackService::class.java))
        val future = MediaController.Builder(context, token).buildAsync()
        connecting = future
        future.addListener({
            connecting = null
            val c = runCatching { future.get() }.getOrNull() ?: return@addListener
            controller = c
            c.addListener(listener)
            syncQueue(c)
            sync(c)
            pending?.let { (tracks, start) -> pending = null; play(tracks, start) }
        }, ContextCompat.getMainExecutor(context))
    }

    /** Экран закрыли — отключиться (музыка при этом играет дальше). */
    fun disconnect() {
        connecting?.let { MediaController.releaseFuture(it) }
        connecting = null
        controller?.release()
        controller = null
    }

    private val listener = object : Player.Listener {
        override fun onEvents(player: Player, events: Player.Events) {
            if (events.contains(Player.EVENT_TIMELINE_CHANGED)) syncQueue(player)
            sync(player)
        }

        override fun onPlayerError(e: PlaybackException) {
            error = e.cause?.message?.takeIf { it.isNotBlank() } ?: "Не удалось воспроизвести"
        }
    }

    private fun syncQueue(p: Player) {
        queue = (0 until p.mediaItemCount).map { MediaItems.track(p.getMediaItemAt(it)) }
    }

    private fun sync(p: Player) {
        index = if (p.mediaItemCount == 0) -1 else p.currentMediaItemIndex
        playing = p.isPlaying
        buffering = p.playbackState == Player.STATE_BUFFERING
        if (p.isPlaying) error = ""
        shuffle = p.shuffleModeEnabled
        repeat = p.repeatMode
        duration = p.duration.takeIf { it != C.TIME_UNSET }?.div(1000.0) ?: (track?.duration ?: 0.0)
        position = p.currentPosition / 1000.0
    }

    /** Позиция в плеере идёт сама, события о ней не приходят — экран спрашивает раз в полсекунды. */
    fun tick() {
        controller?.let { position = it.currentPosition / 1000.0 }
    }

    /** Точная позиция прямо сейчас, мс — по ней подстраивается клип. */
    fun positionMs(): Long = controller?.currentPosition ?: 0

    // --- Команды -------------------------------------------------------------

    suspend fun loadSettings() {
        autoplay = runCatching { Core.setting("autoplay") }.getOrDefault("null") != "false"
    }

    suspend fun setAutoplay(on: Boolean) {
        autoplay = on
        Core.setSetting("autoplay", on.toString())  // сервис читает её сам при подходе к концу очереди
    }

    /** Что сыграть, как только подключимся к сервису (ссылка «Поделиться» при холодном запуске). */
    private var pending: Pair<List<Track>, Int>? = null

    fun play(tracks: List<Track>, start: Int) {
        val c = controller ?: run { pending = tracks to start; return }
        error = ""
        // Только mediaId: полный элемент (адрес, обложку) сервис достроит сам.
        c.setMediaItems(tracks.map { MediaItem.Builder().setMediaId(it.toJson().toString()).build() }, start, 0)
        c.prepare()
        c.play()
    }

    private fun item(track: Track) = MediaItem.Builder().setMediaId(track.toJson().toString()).build()

    /** Сразу после текущей. Очередь пуста — просто сыграть. */
    fun playNext(track: Track) {
        val c = controller ?: return
        if (c.mediaItemCount == 0) return play(listOf(track), 0)
        c.addMediaItem(c.currentMediaItemIndex + 1, item(track))
    }

    /** В конец очереди. */
    fun addToQueue(track: Track) {
        val c = controller ?: return
        if (c.mediaItemCount == 0) return play(listOf(track), 0)
        c.addMediaItem(item(track))
    }

    /** Песне Spotify выбрали другую запись: играет — открыть заново, уже её. */
    fun reload(changed: Track) {
        val c = controller ?: return
        if (track != changed) return
        val i = c.currentMediaItemIndex
        // Новый элемент рядом, а не замена: на том же адресе плеер доиграл бы прежнюю запись.
        c.addMediaItem(i + 1, item(changed))
        c.seekTo(i + 1, 0)
        c.removeMediaItem(i)
        c.wake()
        c.play()
    }

    fun toggle() {
        val c = controller ?: return
        if (c.isPlaying) c.pause()
        else {
            if (c.playbackState == Player.STATE_IDLE) c.prepare()  // после ошибки
            if (c.playbackState == Player.STATE_ENDED) c.seekTo(c.currentMediaItemIndex, 0)
            c.play()
        }
    }

    /** После ошибки (не было сети) плеер стоит «выключенным» — без prepare другая песня не заиграет. */
    private fun MediaController.wake() { if (playbackState == Player.STATE_IDLE) prepare() }

    fun next() { controller?.run { seekToNext(); wake() } }

    /** Как на ПК: в начале песни — к предыдущей, дальше 3 с — в начало этой. */
    fun previous() { controller?.run { seekToPrevious(); wake() } }

    fun seek(seconds: Double) {
        controller?.seekTo((seconds * 1000).toLong())
        position = seconds
    }

    fun skipTo(i: Int) { controller?.run { seekTo(i, 0); wake(); play() } }

    fun toggleShuffle() { controller?.run { shuffleModeEnabled = !shuffleModeEnabled } }

    /** Повтор: выкл -> вся очередь -> одна песня -> выкл. */
    fun cycleRepeat() {
        controller?.run {
            repeatMode = when (repeatMode) {
                Player.REPEAT_MODE_OFF -> Player.REPEAT_MODE_ALL
                Player.REPEAT_MODE_ALL -> Player.REPEAT_MODE_ONE
                else -> Player.REPEAT_MODE_OFF
            }
        }
    }
}
