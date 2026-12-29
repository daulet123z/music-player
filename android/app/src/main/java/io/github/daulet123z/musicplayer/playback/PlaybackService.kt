package io.github.daulet123z.musicplayer.playback

import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.CoroutineStart
import android.media.AudioManager
import android.app.PendingIntent
import android.content.Intent
import android.os.PowerManager
import android.os.SystemClock
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.datasource.HttpDataSource
import androidx.media3.datasource.ResolvingDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaSession
import androidx.media3.session.MediaSessionService
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import io.github.daulet123z.musicplayer.MainActivity
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.LastError
import io.github.daulet123z.musicplayer.downloads.Downloads
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/**
 * Сервис воспроизведения: играет, пока экран выключен или приложение свёрнуто.
 *
 * MediaSession — то, через что музыкой управляет вся система: уведомление
 * в шторке с обложкой, экран блокировки, кнопки Bluetooth-наушников, часы.
 * Уведомление Media3 рисует само.
 *
 * Звонок и другие приложения со звуком ставят на паузу (аудиофокус),
 * выдернули наушники — пауза (becoming noisy).
 */
@UnstableApi
class PlaybackService : MediaSessionService() {
    private var session: MediaSession? = null
    private var effects: SoundEffects? = null
    private var widget: WidgetUpdater? = null
    private val network by lazy { NetworkWaiter(this) }
    internal val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate() {
        super.onCreate()
        val http = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(true)
            .setConnectTimeoutMs(15_000)
            .setReadTimeoutMs(20_000)
        val dataSource = ResolvingDataSource.Factory(DefaultDataSource.Factory(this, http), StreamResolver(this))
        val player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(SourceFactory(DefaultMediaSourceFactory(dataSource).setLoadErrorHandlingPolicy(LinkErrorPolicy())))
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build(),
                /* handleAudioFocus = */ true,
            )
            .setHandleAudioBecomingNoisy(true)
            .setWakeMode(C.WAKE_MODE_NETWORK)
            .build()
        player.addListener(Recovery(player))
        player.addListener(Autoplay(player))
        player.addListener(NextLink(player))
        player.addListener(History(player))
        effects = SoundEffects(player, scope).also(player::addListener)
        widget = WidgetUpdater(this, player, scope).also(player::addListener)
        player.addListener(ResumeSaver(this, player, scope))
        // Сервис мог подняться без экрана (виджет, наушники) — ядро запускаем сами.
        scope.launch {
            runCatching { Core.start(this@PlaybackService); Sound.load() }
            runCatching { Downloads.load(this@PlaybackService) }
        }
        val openApp = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        session = MediaSession.Builder(this, player)
            .setCallback(Callback(this))
            .setSessionActivity(openApp)  // нажатие на уведомление открывает приложение
            .build()
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaSession? = session

    /** Смахнули приложение из списка недавних: если музыка не играет — сервис больше не нужен. */
    override fun onTaskRemoved(rootIntent: Intent?) {
        val player = session?.player
        if (player == null || !player.playWhenReady || player.mediaItemCount == 0) stopSelf()
    }

    override fun onDestroy() {
        session?.player?.let { Resume.save(this, it) }
        scope.cancel()
        effects?.release()
        effects = null
        widget?.release()
        widget = null
        session?.run {
            player.release()
            release()
        }
        session = null
        super.onDestroy()
    }

    /** Экран присылает треки только с mediaId — здесь достраиваем полные элементы. */
    private class Callback(private val service: PlaybackService) : MediaSession.Callback {
        override fun onAddMediaItems(
            mediaSession: MediaSession, controller: MediaSession.ControllerInfo, mediaItems: MutableList<MediaItem>,
        ): ListenableFuture<MutableList<MediaItem>> {
            // Голосовая команда «включи …» приходит сюда же, но без трека: её не понимаем — пусть играет что играло.
            val items = mediaItems.mapNotNull { runCatching { MediaItems.complete(it) }.getOrNull() }
            return if (items.isEmpty() && mediaItems.isNotEmpty()) Futures.immediateFailedFuture(UnsupportedOperationException())
                   else Futures.immediateFuture(items.toMutableList())
        }

        /** Экран блокировки, наушники, Now Bar просят продолжить, а очередь пуста — берём сохранённую. */
        override fun onPlaybackResumption(
            mediaSession: MediaSession, controller: MediaSession.ControllerInfo,
        ): ListenableFuture<MediaSession.MediaItemsWithStartPosition> {
            val future = com.google.common.util.concurrent.SettableFuture.create<MediaSession.MediaItemsWithStartPosition>()
            service.scope.launch {
                try {
                    val state = Resume.load(service) ?: throw UnsupportedOperationException("Нечего продолжать")
                    future.set(MediaSession.MediaItemsWithStartPosition(state.items, state.index, state.positionMs))
                } catch (err: Exception) {
                    future.setException(err)
                }
            }
            return future
        }
    }

    /**
     * Что делать при ошибке:
     *  - SoundCloud прислал не HLS, а обычный файл — переоткрыть как файл; песня
     *    Spotify нашлась в SoundCloud или скачанное удалили — наоборот, как HLS;
     *  - нет связи — остаться на этой песне и продолжить, когда она появится
     *    (не позже чем через 10 минут: музыка не должна внезапно заиграть через час);
     *  - связь есть — забыть ссылку (она могла протухнуть) и один раз открыть песню заново;
     *  - не помогло (трек недоступен) — перейти к следующему, но не больше трёх подряд.
     * Нажатая пауза остаётся в силе: сами ничего не включаем.
     */
    private inner class Recovery(private val player: ExoPlayer) : Player.Listener {
        private val retried = mutableSetOf<String>()
        private var skipped = 0  // сколько треков подряд пропустили из-за ошибок
        private var calm: Job? = null
        private var waiting: Job? = null

        override fun onIsPlayingChanged(isPlaying: Boolean) {
            calm?.cancel()
            if (!isPlaying) return
            skipped = 0
            waiting?.cancel()
            // Играет уже полминуты — следующий сбой снова заслуживает второй попытки. Сразу нельзя:
            // файл, битый в одном месте, открывался бы заново без конца.
            calm = scope.launch { delay(30_000); retried.clear() }
        }

        override fun onPlayerError(error: PlaybackException) {
            val item = player.currentMediaItem ?: return
            MediaItems.track(item).let { LastError.save(this@PlaybackService, "Песня ${it.source}:${it.id}", error) }
            val index = player.currentMediaItemIndex
            val position = player.currentPosition
            val hls = item.localConfiguration?.mimeType == MimeTypes.APPLICATION_M3U8
            val other = when {
                error.errorCode !in PARSE_ERRORS -> null
                hls -> MediaItems.progressive(item)
                MediaItems.track(item).source in setOf("spotify", "soundcloud") && retried.add("hls:" + item.mediaId) -> MediaItems.hls(item)
                else -> null
            }
            if (other != null) {
                player.replaceMediaItem(index, other)
                player.seekTo(index, position)
                player.prepare()
            } else {
                val answered = generateSequence(error.cause) { it.cause }.any { it is HttpDataSource.InvalidResponseCodeException }
                waiting?.cancel()
                waiting = scope.launch(start = CoroutineStart.UNDISPATCHED) { recover(item, answered) }
            }
        }

        /** Плеер всё ещё стоит на этой ошибке: песню не сменили и не открыли заново. */
        private fun stuck(item: MediaItem) =
            player.playbackState == Player.STATE_IDLE && player.currentMediaItem?.mediaId == item.mediaId

        /** Идёт одной задачей: новая ошибка отменяет прежнюю. answered — сервер ответил отказом, то есть связь есть. */
        private suspend fun recover(item: MediaItem, answered: Boolean) {
            // Звука нет, и телефон с погашенным экраном уснул бы — вместе с проверкой связи и ожиданием.
            val awake = getSystemService(PowerManager::class.java)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "MusicPlayer:network").apply { setReferenceCounted(false) }
            if (player.playWhenReady) awake.acquire(NETWORK_WAIT_MS)
            try {
                val start = SystemClock.elapsedRealtime()
                val local = Downloads.key(MediaItems.track(item)) in Downloads.done   // скачанной сеть не нужна
                if (!answered && !local && !network.works()) return waitForNetwork(item, start)
                if (!stuck(item)) return
                if (retried.add(item.mediaId)) {
                    runCatching { Core.forget(MediaItems.track(item)) }
                    currentCoroutineContext().ensureActive()
                    if (stuck(item)) resume(start)
                } else if (player.playWhenReady) {
                    // Три подряд не открылись — дело, скорее всего, не в треках.
                    if (player.hasNextMediaItem() && skipped++ < 3) { player.seekToNextMediaItem(); player.prepare() }
                    else player.pause()
                }
            } finally {
                if (awake.isHeld) awake.release()
            }
        }

        private suspend fun waitForNetwork(item: MediaItem, start: Long) {
            while (stuck(item) && player.playWhenReady) {
                if (SystemClock.elapsedRealtime() - start > NETWORK_WAIT_MS) return player.pause()
                withTimeoutOrNull(15_000) { network.appeared() }
                if (!stuck(item) || !player.playWhenReady) return
                val works = network.works()
                if (!stuck(item) || !player.playWhenReady) return
                if (works) return resume(start)
                delay(5_000)
            }
        }

        /**
         * Открыть песню заново. Но если за это время человек включил что-то другое — не перебивать:
         * встать на паузу, продолжит сам. Первые секунды не смотрим: там ещё наш собственный звук.
         */
        private fun resume(start: Long) {
            val busy = SystemClock.elapsedRealtime() - start > 3_000 && getSystemService(AudioManager::class.java).isMusicActive
            if (busy && player.playWhenReady) player.pause() else player.prepare()
        }

        /** «Дальше» с наушников или шторки, пока ждём сеть: сама Media3 после ошибки песню не открывает. */
        override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
            if (reason == Player.MEDIA_ITEM_TRANSITION_REASON_SEEK && player.playbackState == Player.STATE_IDLE &&
                player.playWhenReady) player.prepare()
        }
    }

    /**
     * Автоплей, как на ПК: заиграл последний трек очереди — заранее подбираем
     * похожие и дописываем в конец (без повторов). Если очередь успела
     * кончиться, пока подбирали, — играем дальше сразу. Живёт в сервисе,
     * поэтому работает и с выключенным экраном. Выключатель — настройка
     * «autoplay» в базе (по умолчанию включён); с повтором не нужен.
     */
    private inner class Autoplay(private val player: ExoPlayer) : Player.Listener {
        private var seed: String? = null  // для какого трека уже подбирали

        override fun onEvents(p: Player, events: Player.Events) {
            if (!events.containsAny(Player.EVENT_MEDIA_ITEM_TRANSITION, Player.EVENT_TIMELINE_CHANGED,
                                    Player.EVENT_PLAYBACK_STATE_CHANGED, Player.EVENT_REPEAT_MODE_CHANGED)) return
            val item = player.currentMediaItem ?: return
            if (player.hasNextMediaItem()) { seed = null; return }  // к этой песне могут вернуться — подберём снова
            if (player.repeatMode != Player.REPEAT_MODE_OFF || seed == item.mediaId) return
            seed = item.mediaId
            scope.launch {
                val enabled = runCatching { Core.setting("autoplay") }.getOrDefault("null") != "false"
                val found = if (enabled) runCatching { Core.related(MediaItems.track(item)) }.getOrNull() else null
                if (found == null) { seed = null; return@launch }  // выключен или ошибка — спросим в следующий раз
                val queue = (0 until player.mediaItemCount).map { player.getMediaItemAt(it) }
                if (queue.none { it.mediaId == item.mediaId }) return@launch  // пока подбирали, очередь заменили
                val known = queue.map { MediaItems.track(it).let { t -> t.source + t.id } }.toSet()
                val fresh = found.filter { it.source + it.id !in known }.distinctBy { it.source + it.id }
                if (fresh.isEmpty()) return@launch
                val ended = player.playbackState == Player.STATE_ENDED
                player.addMediaItems(fresh.map(MediaItems::build))
                if (ended) {
                    player.seekToNextMediaItem()
                    player.play()
                }
            }
        }
    }

    /**
     * Ссылку на следующую песню берём, как только заиграла текущая: сам ExoPlayer
     * делает это лишь ближе к концу песни, и «Дальше» в её начале ждало бы ссылку
     * с YouTube секунд пять. Ядро хранит ссылку у себя, а если она ещё грузится —
     * «Дальше» дождётся остатка, а не начнёт заново. Не получилось — не беда:
     * плеер возьмёт ссылку сам, когда дойдёт до песни.
     */
    private inner class NextLink(private val player: ExoPlayer) : Player.Listener {
        private var asked: String? = null  // для какой песни уже спросили

        override fun onEvents(p: Player, events: Player.Events) {
            if (!events.containsAny(Player.EVENT_IS_PLAYING_CHANGED, Player.EVENT_MEDIA_ITEM_TRANSITION,
                                    Player.EVENT_TIMELINE_CHANGED, Player.EVENT_SHUFFLE_MODE_ENABLED_CHANGED,
                                    Player.EVENT_REPEAT_MODE_CHANGED)) return
            // Только когда текущая уже играет: её запуск важнее, и быстрое пролистывание не копит запросы.
            if (!player.isPlaying || !player.hasNextMediaItem()) return
            val next = player.getMediaItemAt(player.nextMediaItemIndex)  // с учётом «вперемешку»
            if (next.mediaId == asked) return
            asked = next.mediaId
            scope.launch {
                runCatching { Core.resolve(MediaItems.track(next)) }
                    .onFailure { if (asked == next.mediaId) asked = null }  // спросим при следующем событии
            }
        }
    }

    /**
     * История: песню слушали полминуты (или половину, если она короткая) — записываем.
     * То же правило, что на ПК (player/history.py). Живёт в сервисе — считает и с выключенным экраном.
     */
    private inner class History(private val player: ExoPlayer) : Player.Listener {
        private var noted = false  // этот запуск песни уже записан
        private var watching: kotlinx.coroutines.Job? = null

        override fun onMediaItemTransition(item: MediaItem?, reason: Int) { noted = false }  // и повтор — новый запуск

        override fun onIsPlayingChanged(isPlaying: Boolean) {
            watching?.cancel()
            if (!isPlaying) return
            watching = scope.launch {
                while (true) {
                    kotlinx.coroutines.delay(3000)
                    val item = player.currentMediaItem ?: continue
                    val half = player.duration.takeIf { it != C.TIME_UNSET }?.div(2) ?: LISTENED_MS
                    if (noted || player.currentPosition < minOf(LISTENED_MS, half)) continue
                    noted = true
                    runCatching { Core.addPlay(MediaItems.track(item)) }
                }
            }
        }
    }

    private companion object {
        const val LISTENED_MS = 30_000L
        const val NETWORK_WAIT_MS = 10 * 60_000L
        val PARSE_ERRORS = setOf(
            PlaybackException.ERROR_CODE_PARSING_CONTAINER_MALFORMED,
            PlaybackException.ERROR_CODE_PARSING_MANIFEST_MALFORMED,
            PlaybackException.ERROR_CODE_PARSING_CONTAINER_UNSUPPORTED,
            PlaybackException.ERROR_CODE_PARSING_MANIFEST_UNSUPPORTED,
        )
    }
}
