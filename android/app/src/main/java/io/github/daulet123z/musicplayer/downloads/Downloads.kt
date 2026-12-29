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
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject

/**
 * Скачивание для офлайна.
 *
 * Очередь — список песен в настройках, а качает её одна задача WorkManager: по одной песне,
 * пока список не кончится. Задача переживает закрытие приложения и перезагрузку телефона;
 * «Только по Wi-Fi» — её условие (ждёт сети без оплаты за трафик). Пропала связь — песня
 * остаётся первой в очереди. Пока качается — уведомление с прогрессом. Сами файлы и учёт —
 * в общем ядре (как на ПК).
 *
 * Состояние для экрана: done — скачанные, queued — в очереди (доля 0..1).
 */
object Downloads {
    private const val WORK = "downloads"
    private const val OLD_TAG = "t:"  // до 0.12.120 песня лежала в самой задаче, в теге
    private const val QUEUE = "download_queue"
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

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val loading = Mutex()
    private val saving = Mutex()
    private var loaded = false

    /** Качаем строго по одной: начатый вызов Python не прервать, и новая задача дождётся прежнего. */
    internal val one = Mutex()

    fun key(t: Track) = "${t.source}:${t.id}"

    /** Прочитать скачанное, настройку и очередь — один раз за жизнь процесса; зовут экран, сервис и сама задача. */
    suspend fun load(context: Context) = loading.withLock {
        if (loaded) return@withLock
        done = Core.downloadedKeys()
        wifiOnly = Core.setting("download_wifi_only") != "false"
        val saved = Core.setting(QUEUE).takeIf { it != "null" }?.let(Track::list).orEmpty()
        val old = WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(WORK).first()
            .filter { !it.state.isFinished }
            .mapNotNull { info -> info.tags.firstOrNull { it.startsWith(OLD_TAG) }?.let { Track.from(JSONObject(it.removePrefix(OLD_TAG))) } }
        synchronized(this) { queued = (saved + old).filter { key(it) !in done }.associate { key(it) to (it to 0f) } + queued }
        loaded = true
        if (old.isNotEmpty()) save()
        // Прежние задачи — одной новой. А после переезда на новый телефон очередь есть, задачи же нет: KEEP её заведёт.
        if (queued.isNotEmpty()) start(context, if (old.isNotEmpty()) ExistingWorkPolicy.REPLACE else ExistingWorkPolicy.KEEP)
    }

    /** Пишем всегда самое свежее: записи подряд могли бы обогнать друг друга. */
    private fun save() {
        scope.launch { saving.withLock { runCatching { Core.setSetting(QUEUE, Track.listJson(queued.values.map { it.first })) } } }
    }

    private fun start(context: Context, policy: ExistingWorkPolicy) {
        val constraints = Constraints.Builder()
            .setRequiredNetworkType(if (wifiOnly) NetworkType.UNMETERED else NetworkType.CONNECTED).build()
        val request = OneTimeWorkRequestBuilder<DownloadWorker>().setConstraints(constraints)
            .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS).build()
        WorkManager.getInstance(context).enqueueUniqueWork(WORK, policy, request)
    }

    /** Условие сети — у всей очереди сразу: и у тех песен, что уже ждут. */
    fun setWifiOnly(context: Context, on: Boolean) {
        wifiOnly = on
        scope.launch { runCatching { Core.setSetting("download_wifi_only", on.toString()) } }
        if (queued.isNotEmpty()) start(context, ExistingWorkPolicy.REPLACE)
    }

    /** Поставить в очередь (уже скачанные и стоящие в очереди — пропускаются). Сколько добавлено. */
    fun enqueue(context: Context, tracks: List<Track>): Int {
        val fresh = tracks.distinctBy(::key).filter { key(it) !in done && key(it) !in queued }
        if (fresh.isEmpty()) return 0
        askNotifications?.invoke()
        synchronized(this) { queued = queued + fresh.associate { key(it) to (it to 0f) } }
        lastError = ""
        save()
        // Прежняя задача, возможно, как раз увидела пустой список и заканчивает — поэтому новая встаёт за ней.
        start(context, ExistingWorkPolicy.APPEND_OR_REPLACE)
        return fresh.size
    }

    /** Отменить всё, что ещё не скачано (уже начатый трек докачается). */
    fun cancelAll(context: Context) {
        synchronized(this) { queued = emptyMap() }
        save()
        WorkManager.getInstance(context).cancelUniqueWork(WORK)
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

    internal fun next(): Track? = queued.values.firstOrNull()?.first

    internal fun progress(k: String, fraction: Float) = synchronized(this) {
        queued[k]?.let { (t, _) -> queued = queued + (k to (t to fraction)) }
    }

    internal fun finished(k: String, ok: Boolean) {
        synchronized(this) {
            queued = queued - k
            if (ok) done = done + k
        }
        save()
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

/** Качает очередь песню за песней. Не скачалась одна — отмечаем и идём дальше; пропала связь — ждём её. */
class DownloadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun getForegroundInfo(): ForegroundInfo = Downloads.foregroundInfo(applicationContext, null, 0f)

    override suspend fun doWork(): Result {
        Core.start(applicationContext)
        Downloads.load(applicationContext)
        Downloads.one.withLock {
            try {
                while (true) {
                    val track = Downloads.next() ?: return Result.success()
                    if (!download(track)) return Result.retry()
                }
            } finally {
                // Начали из фона — уведомление показали сами, и WorkManager его не уберёт.
                applicationContext.getSystemService(NotificationManager::class.java).cancel(Downloads.NOTIFICATION_ID)
            }
        }
    }

    /** false — нет связи: песня остаётся в очереди, задачу повторить позже. */
    private suspend fun download(track: Track): Boolean {
        val key = Downloads.key(track)
        if (key !in Downloads.queued) return true  // пока ждали прежнюю задачу, скачала она
        val manager = applicationContext.getSystemService(NotificationManager::class.java)
        runCatching { setForeground(Downloads.foregroundInfo(applicationContext, track, 0f)) }
        try {
            var shown = 0L
            Core.download(track) { fraction ->
                if (isStopped) return@download  // уведомление уже убрано — не возвращать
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
            // Остановили нас, а Python песню докачал — это видно только по базе. Не докачал — она первая в очереди.
            val saved = withContext(NonCancellable) { runCatching { key in Core.downloadedKeys() }.getOrDefault(false) }
            if (saved) Downloads.finished(key, ok = true)
            throw err
        } catch (err: Exception) {
            val online = runCatching { Core.online() }.getOrDefault(true)
            currentCoroutineContext().ensureActive()   // пропала сеть — задачу остановила система: песня остаётся в очереди
            if (!online) return false
            Downloads.finished(key, ok = false)
            Downloads.lastError = "«${track.title}» не скачалась: ${err.message}"
        }
        return true
    }
}
