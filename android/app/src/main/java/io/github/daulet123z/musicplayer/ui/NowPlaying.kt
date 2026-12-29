package io.github.daulet123z.musicplayer.ui

import io.github.daulet123z.musicplayer.core.CoreError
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
import io.github.daulet123z.musicplayer.playback.Resume
import io.github.daulet123z.musicplayer.playback.active
import io.github.daulet123z.musicplayer.playback.playOrPause
import kotlinx.coroutines.launch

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
    /** Должно играть: и пока грузится, и пока звук придержал звонок. Нажатие поставит паузу. */
    var active by mutableStateOf(false)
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
            pending?.let { (tracks, start) -> pending = null; play(tracks, start) } ?: restore(context.applicationContext)
        }, ContextCompat.getMainExecutor(context))
    }

    /** Сервис начал заново (система его останавливала) — вернуть прошлую очередь. Сама не играет. */
    private fun restore(context: Context) {
        if (controller?.mediaItemCount != 0) return
        LibraryStore.scope.launch {
            val saved = runCatching { Resume.load(context) }.getOrNull() ?: return@launch
            val c = controller ?: return@launch
            if (c.mediaItemCount == 0) c.setMediaItems(saved.items, saved.index, saved.positionMs)
        }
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
        active = p.active
        // Грузится или ждёт сеть. Во время звонка звук придержан, но ждать нечего.
        buffering = p.active && !p.isPlaying && p.playbackSuppressionReason == Player.PLAYBACK_SUPPRESSION_REASON_NONE
        if (p.isPlaying) error = ""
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

    /** Не в области экрана: очередь могут закрыть, пока записывается. Сервис читает настройку сам, подходя к концу очереди. */
    fun switchAutoplay(on: Boolean) {
        autoplay = on
        LibraryStore.scope.launch {
            // Память заполнена — не записалось: переключатель вернётся на место.
            try { Core.setSetting("autoplay", on.toString()) } catch (err: CoreError) { autoplay = !on }
        }
    }

    /** Что сыграть, как только подключимся к сервису (ссылка «Поделиться» при холодном запуске). */
    private var pending: Pair<List<Track>, Int>? = null

    fun play(tracks: List<Track>, start: Int) {
        val c = controller ?: run { pending = tracks to start; return }
        error = ""
        original = null
        shuffle = false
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
        controller?.playOrPause()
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

    /** Очередь до «вперемешку»; null — играем по порядку. */
    private var original: List<Track>? = null

    /**
     * Вперемешку: переставляем саму очередь, а играющую не трогаем. Режим ExoPlayer не годится:
     * он ставит её на случайное место, и всё, что оказалось перед ней, не играет вовсе.
     */
    fun toggleShuffle() {
        val c = controller ?: return
        val now = queue
        val i = c.currentMediaItemIndex
        val current = now.getOrNull(i) ?: return
        val before = original
        if (before == null) {
            original = now
            arrange(c, emptyList(), (now.take(i) + now.drop(i + 1)).shuffled())
        } else {
            // Прежний порядок; добавленное после — в конец.
            val left = now.toMutableList()
            val back = before.filter { left.remove(it) } + left
            val place = back.indexOf(current).coerceAtLeast(0)
            original = null
            arrange(c, back.take(place), back.drop(place + 1))
        }
        shuffle = original != null
    }

    /** Сначала то, что после: останься играющая хоть на миг последней — сработал бы автоплей. */
    private fun arrange(c: MediaController, before: List<Track>, after: List<Track>) {
        val i = c.currentMediaItemIndex
        c.replaceMediaItems(i + 1, c.mediaItemCount, after.map(::item))
        c.removeMediaItems(0, i)
        if (before.isNotEmpty()) c.addMediaItems(0, before.map(::item))
    }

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
