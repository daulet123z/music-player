package io.github.daulet123z.musicplayer

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.ui.LibraryStore
import java.util.concurrent.TimeUnit

/**
 * Плейлисты аккаунтов — раз в 3 часа, даже если приложение закрыто
 * (WorkManager: система сама выберет момент, когда есть сеть). Как на ПК.
 */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        Core.start(applicationContext)
        // Только тех, кого давно не обновляли: приложение могли открыть час назад.
        val synced = Core.syncAll(maxAge = 2 * 3600.0)
        if (synced.isNotEmpty()) LibraryStore.changed()
        return Result.success()
    }

    companion object {
        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<SyncWorker>(3, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            // KEEP — не сбивать расписание при каждом запуске приложения.
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("sync", ExistingPeriodicWorkPolicy.KEEP, request)
        }
    }
}
