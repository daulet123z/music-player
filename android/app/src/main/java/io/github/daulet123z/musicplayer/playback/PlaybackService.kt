package io.github.daulet123z.musicplayer.playback

import android.app.PendingIntent
import android.content.Intent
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
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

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
        player.addListener(ResumeSaver(this))
        // Сервис мог подняться без экрана (виджет, наушники) — ядро запускаем сами.
        scope.launch {
            runCatching { Core.start(this@PlaybackService); Sound.load() }
            if (io.github.daulet123z.musicplayer.downloads.Downloads.done.isEmpty())
                runCatching { io.github.daulet123z.musicplayer.downloads.Downloads.load(this@PlaybackService) }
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
        network.cancel()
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
        ): ListenableFuture<MutableList<MediaItem>> =
            Futures.immediateFuture(mediaItems.map(MediaItems::complete).toMutableList())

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
     *  - ссылка протухла (403/404/410) — забыть её и открыть трек заново (один раз);
     *  - SoundCloud прислал не HLS, а обычный файл — переоткрыть как файл; песня
     *    Spotify нашлась в SoundCloud — наоборот, как HLS;
     *  - нет сети — остаться на этой песне и продолжить, когда сеть появится
     *    (не позже чем через 10 минут: музыка не должна внезапно заиграть через час);
     *  - остальное (трек недоступен) — перейти к следующему, но не больше трёх подряд.
     */
    private inner class Recovery(private val player: ExoPlayer) : Player.Listener {
        private val retried = mutableSetOf<String>()
        private var skipped = 0  // сколько треков подряд пропустили из-за ошибок

        override fun onIsPlayingChanged(isPlaying: Boolean) {
            if (isPlaying) { retried.clear(); skipped = 0; network.cancel() }
        }

        override fun onPlayerError(error: PlaybackException) {
            val item = player.currentMediaItem ?: return
            MediaItems.track(item).let { LastError.save(this@PlaybackService, "Песня ${it.source}:${it.id}", error) }
            val index = player.currentMediaItemIndex
            val position = player.currentPosition
            val http = generateSequence(error.cause) { it.cause }
                .filterIsInstance<HttpDataSource.InvalidResponseCodeException>().firstOrNull()
            when {
                http != null && http.responseCode in EXPIRED_LINK && retried.add(item.mediaId) -> scope.launch {
                    withContext(Dispatchers.IO) { Core.forget(MediaItems.track(item)) }
                    // Пока забывали, могли включить другую песню — назад не возвращаем.
                    if (player.currentMediaItem?.mediaId == item.mediaId) player.seekTo(player.currentMediaItemIndex, position)
                    player.prepare()
                }
                http == null && !network.online() -> waitForNetwork(item)
                error.errorCode in PARSE_ERRORS && item.localConfiguration?.mimeType == MimeTypes.APPLICATION_M3U8 -> {
                    player.replaceMediaItem(index, MediaItems.progressive(item))
                    player.seekTo(index, position)
                    player.prepare()
                }
                error.errorCode in PARSE_ERRORS && item.localConfiguration?.mimeType == null
                    && MediaItems.track(item).source == "spotify" -> {
                    player.replaceMediaItem(index, MediaItems.hls(item))
                    player.seekTo(index, position)
                    player.prepare()
                }
                error.errorCode in NETWORK_ERRORS -> Unit  // экран покажет ошибку; «играть» — попробует снова
                // Три подряд не открылись — дело, скорее всего, не в треках (нет сети в ядре и т.п.).
                player.hasNextMediaItem() && skipped++ < 3 -> {
                    player.seekToNextMediaItem()
                    player.prepare()
                    player.play()
                }
            }
        }

        private fun waitForNetwork(item: MediaItem) {
            val since = SystemClock.elapsedRealtime()
            network.await {
                scope.launch {
                    network.cancel()
                    // Плеер сам помнит песню и место; трогаем, только если он всё ещё стоит на той же ошибке.
                    if (player.playbackState == Player.STATE_IDLE && player.currentMediaItem?.mediaId == item.mediaId
                        && SystemClock.elapsedRealtime() - since < NETWORK_WAIT_MS) player.prepare()
                }
            }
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
            if (player.hasNextMediaItem() || player.repeatMode != Player.REPEAT_MODE_OFF || seed == item.mediaId) return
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
        val NETWORK_ERRORS = setOf(
            PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_FAILED,
            PlaybackException.ERROR_CODE_IO_NETWORK_CONNECTION_TIMEOUT,
        )
    }
}
