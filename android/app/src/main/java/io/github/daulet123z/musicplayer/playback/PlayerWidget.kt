package io.github.daulet123z.musicplayer.playback

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.widget.RemoteViews
import androidx.core.content.ContextCompat
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import coil3.imageLoader
import coil3.request.ImageRequest
import coil3.request.SuccessResult
import coil3.request.allowHardware
import coil3.toBitmap
import io.github.daulet123z.musicplayer.MainActivity
import io.github.daulet123z.musicplayer.R
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/** Играет или вот-вот заиграет: грузится, ждёт сеть. Тогда кнопка — «пауза». */
val Player.active get() = playWhenReady && playbackState != Player.STATE_ENDED && mediaItemCount > 0

fun Player.playOrPause() {
    if (active) return pause()
    if (playbackState == Player.STATE_IDLE) prepare()  // после ошибки
    if (playbackState == Player.STATE_ENDED) seekTo(currentMediaItemIndex, 0)
    play()
}

/**
 * Виджет на рабочий стол: обложка, что играет, ⏮ ⏯ ⏭.
 *
 * Рисует его сервис воспроизведения (WidgetUpdater) — когда меняется песня
 * или пауза. Кнопки шлют сигнал сюда же, а отсюда — команду плееру через
 * MediaController, как пульт в шторке. Пока сервиса нет (ничего не играло),
 * любое нажатие просто открывает приложение.
 */
@UnstableApi
class PlayerWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) = render(context)

    override fun onReceive(context: Context, intent: Intent) {
        val action = intent.action
        if (action !in COMMANDS) return super.onReceive(context, intent)
        val pending = goAsync()
        // Из приёмника сигналов подключаться к сервису нельзя (Android роняет
        // приложение) — подключаемся от имени всего приложения.
        val app = context.applicationContext
        val token = SessionToken(app, ComponentName(app, PlaybackService::class.java))
        val future = MediaController.Builder(app, token).buildAsync()
        future.addListener({
            val controller = runCatching { future.get() }.getOrNull()
            CoroutineScope(Dispatchers.Main).launch {
                controller?.run {
                    // Сервис успели остановить (долго стояло на паузе) — очередь пуста:
                    // возвращаем сохранённую, ту же песню с того же места.
                    if (mediaItemCount == 0) {
                        val state = runCatching { Resume.load(app) }.getOrNull()
                        if (state != null) setMediaItems(state.items, state.index, state.positionMs)
                    }
                    when (action) {
                        PLAY_PAUSE -> playOrPause()
                        PREV -> { if (playbackState == Player.STATE_IDLE) prepare(); seekToPrevious() }
                        NEXT -> { if (playbackState == Player.STATE_IDLE) prepare(); seekToNext() }
                    }
                }
                // Команда уходит в сервис не мгновенно — отпускаем пульт чуть позже.
                Handler(Looper.getMainLooper()).postDelayed({ controller?.release(); pending.finish() }, 400)
            }
        }, ContextCompat.getMainExecutor(app))
    }

    companion object {
        private const val PLAY_PAUSE = "io.github.daulet123z.musicplayer.widget.PLAY_PAUSE"
        private const val PREV = "io.github.daulet123z.musicplayer.widget.PREV"
        private const val NEXT = "io.github.daulet123z.musicplayer.widget.NEXT"
        private val COMMANDS = setOf(PLAY_PAUSE, PREV, NEXT)

        // Что показывать — помнит процесс приложения (сервис и виджет в одном процессе);
        // название и исполнителя — ещё и в настройках, на случай если процесс закрыли.
        private var title: String? = null
        private var artist: String = ""
        private var cover: Bitmap? = null
        private var playing = false

        fun update(context: Context, title: String?, artist: String, cover: Bitmap?, playing: Boolean) {
            this.title = title; this.artist = artist; this.cover = cover; this.playing = playing
            context.getSharedPreferences("widget", Context.MODE_PRIVATE).edit()
                .putString("title", title).putString("artist", artist).apply()
            render(context)
        }

        /** Сервис остановился: песню не стираем, только показываем ▶. */
        fun paused(context: Context) {
            playing = false
            render(context)
        }

        fun render(context: Context) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, PlayerWidget::class.java))
            if (ids.isEmpty()) return
            val views = RemoteViews(context.packageName, R.layout.widget_player)
            val open = PendingIntent.getActivity(
                context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            if (title == null) {
                val saved = context.getSharedPreferences("widget", Context.MODE_PRIVATE)
                title = saved.getString("title", null)
                artist = saved.getString("artist", "") ?: ""
            }
            val shown = title != null
            views.setTextViewText(R.id.widget_title, if (shown) title else "Music Player")
            views.setTextViewText(R.id.widget_artist, if (shown) artist else "Нажми, чтобы открыть")
            if (shown && cover != null) views.setImageViewBitmap(R.id.widget_cover, cover)
            else views.setImageViewResource(R.id.widget_cover, R.drawable.widget_note)
            views.setImageViewResource(R.id.widget_play, if (shown && playing) R.drawable.widget_pause else R.drawable.widget_play)
            views.setOnClickPendingIntent(android.R.id.background, open)
            listOf(R.id.widget_prev to PREV, R.id.widget_play to PLAY_PAUSE, R.id.widget_next to NEXT).forEachIndexed { i, (id, action) ->
                val click = if (!shown) open else PendingIntent.getBroadcast(
                    context, i + 1, Intent(context, PlayerWidget::class.java).setAction(action),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
                views.setOnClickPendingIntent(id, click)
            }
            manager.updateAppWidget(ids, views)
        }
    }
}

/** Слушает плеер в сервисе и перерисовывает виджет: песня, обложка, пауза. */
@UnstableApi
class WidgetUpdater(private val context: Context, private val player: Player, private val scope: CoroutineScope) : Player.Listener {
    private var coverUri: Uri? = null
    private var cover: Bitmap? = null
    private var loading: Job? = null

    init { refresh() }

    override fun onEvents(player: Player, events: Player.Events) {
        if (events.containsAny(Player.EVENT_MEDIA_METADATA_CHANGED, Player.EVENT_IS_PLAYING_CHANGED,
                               Player.EVENT_PLAYBACK_STATE_CHANGED, Player.EVENT_PLAY_WHEN_READY_CHANGED, Player.EVENT_MEDIA_ITEM_TRANSITION)) refresh()
    }

    fun release() = PlayerWidget.paused(context)

    private fun refresh() {
        val meta = player.mediaMetadata
        val uri = meta.artworkUri
        if (uri != coverUri) {
            coverUri = uri
            cover = null
            loading?.cancel()
            if (uri != null) loading = scope.launch {
                val result = context.imageLoader.execute(
                    ImageRequest.Builder(context).data(uri.toString()).size(256).allowHardware(false).build())
                cover = (result as? SuccessResult)?.image?.toBitmap()
                show()
            }
        }
        show()
    }

    private fun show() {
        val meta = player.mediaMetadata
        if (player.mediaItemCount == 0) return PlayerWidget.paused(context)  // пусто — оставляем прежнюю песню
        PlayerWidget.update(context, meta.title?.toString(), meta.artist?.toString() ?: "", cover, playing = player.active)
    }
}
