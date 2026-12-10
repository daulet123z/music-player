package io.github.daulet123z.musicplayer

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.ui.App
import io.github.daulet123z.musicplayer.ui.AppIcons
import io.github.daulet123z.musicplayer.ui.MusicTheme
import io.github.daulet123z.musicplayer.ui.NowPlaying
import io.github.daulet123z.musicplayer.ui.Palette
import io.github.daulet123z.musicplayer.ui.SharedLink

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) takeShared(intent)  // после поворота экрана — не открывать повторно
        SyncWorker.schedule(this)
        setContent {
            MusicTheme {
                // Сначала запускаем ядро (Python, база, вход) — это доли секунды;
                // до тех пор — заставка с нотой.
                var ready by remember { mutableStateOf(false) }
                var error by remember { mutableStateOf("") }
                LaunchedEffect(Unit) {
                    try { Core.start(this@MainActivity); ready = true }
                    catch (err: Exception) { error = err.message ?: "Не удалось запустить" }
                }
                // Первая песня заиграла — один раз просим One UI не глушить приложение.
                LaunchedEffect(NowPlaying.playing) { if (NowPlaying.playing) askBatteryOnce() }
                if (ready) App()
                else Box(Modifier.fillMaxSize().background(Palette.Bg), contentAlignment = Alignment.Center) {
                    if (error.isEmpty()) Icon(AppIcons.Music, null, tint = Palette.Accent, modifier = Modifier.size(64.dp))
                    else Text(error, color = Palette.Text, modifier = Modifier.padding(32.dp))
                }
            }
        }
    }

    // Приложение уже открыто, и с ним снова поделились (launchMode singleTop).
    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        takeShared(intent)
    }

    /** «Поделиться → Music Player» из YouTube Music, SoundCloud, браузера… */
    private fun takeShared(intent: Intent?) {
        val text = when (intent?.action) {
            Intent.ACTION_SEND -> intent.getStringExtra(Intent.EXTRA_TEXT)
            Intent.ACTION_VIEW -> intent.dataString
            else -> null
        }
        if (!text.isNullOrBlank()) SharedLink.text = text
    }

    // Пока экран открыт — связь с сервисом; закрыли — связь рвём, музыка играет дальше.
    override fun onStart() {
        super.onStart()
        NowPlaying.connect(this)
    }

    override fun onStop() {
        NowPlaying.disconnect()
        super.onStop()
    }

    /**
     * Samsung One UI «усыпляет» приложения в фоне — музыка может оборваться
     * через полчаса с выключенным экраном. Системное окно спрашивает
     * пользователя, можно ли приложению работать без ограничений; решает он.
     * Спрашиваем один раз: отказал — больше не пристаём.
     */
    @SuppressLint("BatteryLife")
    private fun askBatteryOnce() {
        val prefs = getSharedPreferences("app", MODE_PRIVATE)
        if (prefs.getBoolean("battery_asked", false)) return
        prefs.edit().putBoolean("battery_asked", true).apply()
        val power = getSystemService(PowerManager::class.java)
        if (power.isIgnoringBatteryOptimizations(packageName)) return
        runCatching {
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, "package:$packageName".toUri()))
        }
    }
}
