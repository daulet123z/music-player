package io.github.daulet123z.musicplayer.downloads

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.os.Build
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.app.NotificationCompat
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.first
import org.json.JSONObject

/**
 * Скачивание для офлайна.
 *
 * Очередь — цепочка задач WorkManager «downloads»: качается по одному треку,
 * переживает закрытие приложения и перезагрузку телефона; «Только по Wi-Fi» —
 * условие задачи (ждёт сети без оплаты за трафик). Пока качается — уведомление
 * с прогрессом. Сами файлы и учёт — в общем ядре (как на ПК).
 *
 * Состояние для экрана: done — скачанные, queued — в очереди (доля 0..1).
 */
object Downloads {
    private const val WORK = "downloads"
    private const val TAG = "download"
    private const val TRACK_TAG = "t:"  // тег с треком (JSON) — показать очередь после перезапуска
    private const val CHANNEL = "downloads"
    const val NOTIFICATION_ID = 2

    var done by mutableStateOf<Set<String>>(emptySet())
        private set
    var queued by mutableStateOf<Map<String, Pair<Track, Float>>>(emptyMap())
        private set
    var lastError by mutableStateOf("")
    var wifiOnly by mutableStateOf(true)
        private set

    /** Попросить разрешение на уведомления (Android 13+) — ставит MainActivity. */
    var askNotifications: (() -> Unit)? = null

    fun key(t: Track) = "${t.source}:${t.id}"

    /** Прочитать скачанное, настройку и очередь (после перезапуска приложения). */
    suspend fun load(context: Context) {
        done = Core.downloadedKeys()
        wifiOnly = Core.setting("download_wifi_only") != "false"
        val infos = WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(WORK).first()
        val waiting = infos.filter { !it.state.isFinished }.mapNotNull { info ->
            info.tags.firstOrNull { it.startsWith(TRACK_TAG) }?.let { Track.from(JSONObject(it.removePrefix(TRACK_TAG))) }
        }
        synchronized(this) { queued = waiting.associate { key(it) to (it to 0f) } }
    }

    suspend fun setWifiOnly(on: Boolean) {
        wifiOnly = on
        Core.setSetting("download_wifi_only", on.toString())
    }

    /** Поставить в очередь (уже скачанные и стоящие в очереди — пропускаются). Сколько добавлено. */
    fun enqueue(context: Context, tracks: List<Track>): Int {
        val fresh = tracks.distinctBy(::key).filter { key(it) !in done && key(it) !in queued }
        if (fresh.isEmpty()) return 0
        askNotifications?.invoke()
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(if (wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED).build()
        val requests = fresh.map { t ->
            OneTimeWorkRequestBuilder<DownloadWorker>()
                .setConstraints(constraints)
                .setInputData(workDataOf("track" to t.toJson().toString()))
                .addTag(TAG).addTag(TRACK_TAG + t.toJson())
                .build()
        }
        synchronized(this) { queued = queued + fresh.associate { key(it) to (it to 0f) } }
        lastError = ""
        // APPEND_OR_REPLACE: упавшая раньше цепочка не мешает новой.
        WorkManager.getInstance(context).beginUniqueWork(WORK, ExistingWorkPolicy.APPEND_OR_REPLACE, requests).enqueue()
        return fresh.size
    }

    /** Отменить всё, что ещё не скачано (уже начатый трек докачается). */
    fun cancelAll(context: Context) {
        WorkManager.getInstance(context).cancelUniqueWork(WORK)
        synchronized(this) { queued = emptyMap() }
    }

    suspend fun delete(track: Track) {
        Core.deleteDownload(track)
        done = done - key(track)
    }

    suspend fun deleteAll(): Int {
        val n = Core.deleteAllDownloads()
        done = emptySet()
        return n
    }

    /** Ждёт Wi-Fi: в очереди что-то есть, а сеть сейчас платная (мобильная). */
    fun waitingForWifi(context: Context): Boolean {
        if (!wifiOnly || queued.isEmpty()) return false
        return context.getSystemService(ConnectivityManager::class.java).isActiveNetworkMetered
    }

    internal fun progress(k: String, fraction: Float) = synchronized(this) {
        queued[k]?.let { (t, _) -> queued = queued + (k to (t to fraction)) }
    }

    internal fun finished(k: String, ok: Boolean) = synchronized(this) {
        queued = queued - k
        if (ok) done = done + k
    }

    // --- Уведомление ---------------------------------------------------------

    internal fun foregroundInfo(context: Context, track: Track?, fraction: Float): ForegroundInfo {
        val manager = context.getSystemService(NotificationManager::class.java)
        if (manager.getNotificationChannel(CHANNEL) == null) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL, "Скачивание", NotificationManager.IMPORTANCE_LOW))
        }
        val more = (queued.size - 1).coerceAtLeast(0)
        val notification = NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_download)
            .setContentTitle(track?.let { "Скачиваю «${it.title}»" } ?: "Скачиваю музыку")
            .setContentText(if (more > 0) "Ещё в очереди: $more" else track?.artist ?: "")
            .setProgress(100, (fraction * 100).toInt(), fraction <= 0f)
            .setOngoing(true).setSilent(true)
            .build()
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q)
            ForegroundInfo(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC)
        else ForegroundInfo(NOTIFICATION_ID, notification)
    }
}

/** Скачивает один трек. Ошибка не рвёт цепочку: отмечаем её и идём дальше. */
class DownloadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun getForegroundInfo(): ForegroundInfo = Downloads.foregroundInfo(applicationContext, null, 0f)

    override suspend fun doWork(): Result {
        val track = Track.from(JSONObject(inputData.getString("track") ?: return Result.success()))
        val key = Downloads.key(track)
        val manager = applicationContext.getSystemService(NotificationManager::class.java)
        runCatching { setForeground(Downloads.foregroundInfo(applicationContext, track, 0f)) }
        try {
            Core.start(applicationContext)
            var shown = 0L
            Core.download(track) { fraction ->
                Downloads.progress(key, fraction.toFloat())
                val now = System.currentTimeMillis()
                if (now - shown > 700) {  // не чаще: уведомления система душит
                    shown = now
                    manager.notify(Downloads.NOTIFICATION_ID,
                                   Downloads.foregroundInfo(applicationContext, track, fraction.toFloat()).notification)
                }
            }
            Downloads.finished(key, ok = true)
        } catch (err: CancellationException) {
            Downloads.finished(key, ok = false)
            throw err
        } catch (err: Exception) {
            Downloads.finished(key, ok = false)
            Downloads.lastError = "«${track.title}» не скачалась: ${err.message}"
        }
        return Result.success()
    }
}
