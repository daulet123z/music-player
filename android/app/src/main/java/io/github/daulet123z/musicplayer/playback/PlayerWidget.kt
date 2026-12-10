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
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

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
        val token = SessionToken(context, ComponentName(context, PlaybackService::class.java))
        val future = MediaController.Builder(context, token).buildAsync()
        future.addListener({
            val controller = runCatching { future.get() }.getOrNull()
            controller?.run {
                when (action) {
                    PLAY_PAUSE -> if (isPlaying) pause() else {
                        if (playbackState == Player.STATE_IDLE) prepare()
                        play()
                    }
                    PREV -> seekToPrevious()
                    NEXT -> seekToNext()
                }
            }
            // Команда уходит в сервис не мгновенно — отпускаем пульт чуть позже.
            Handler(Looper.getMainLooper()).postDelayed({ controller?.release(); pending.finish() }, 400)
        }, ContextCompat.getMainExecutor(context))
    }

    companion object {
        private const val PLAY_PAUSE = "io.github.daulet123z.musicplayer.widget.PLAY_PAUSE"
        private const val PREV = "io.github.daulet123z.musicplayer.widget.PREV"
        private const val NEXT = "io.github.daulet123z.musicplayer.widget.NEXT"
        private val COMMANDS = setOf(PLAY_PAUSE, PREV, NEXT)

        // Что показывать — помнит процесс приложения (сервис и виджет в одном процессе).
        private var title: String? = null
        private var artist: String = ""
        private var cover: Bitmap? = null
        private var playing = false
        private var alive = false

        fun update(context: Context, title: String?, artist: String, cover: Bitmap?, playing: Boolean, alive: Boolean) {
            this.title = title; this.artist = artist; this.cover = cover; this.playing = playing; this.alive = alive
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
            val shown = alive && title != null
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
                               Player.EVENT_PLAY_WHEN_READY_CHANGED, Player.EVENT_MEDIA_ITEM_TRANSITION)) refresh()
    }

    fun release() = PlayerWidget.update(context, null, "", null, playing = false, alive = false)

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
        PlayerWidget.update(
            context, meta.title?.toString()?.takeIf { player.mediaItemCount > 0 }, meta.artist?.toString() ?: "",
            cover, playing = player.playWhenReady, alive = true,
        )
    }
}
