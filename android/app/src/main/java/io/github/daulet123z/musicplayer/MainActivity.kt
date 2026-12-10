package io.github.daulet123z.musicplayer

import android.os.Bundle
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlin.concurrent.thread

/**
 * Этап A1: разведка. Кнопка по очереди вызывает проверки из python/probe.py
 * (там — тот же код площадок, что на ПК) и выводит результаты на экран.
 */
class MainActivity : ComponentActivity() {
    private val log = mutableStateListOf<String>()
    private var running by mutableStateOf(false)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Accent, background = Background)) {
                ProbeScreen(log, running, onRun = ::runProbe)
            }
        }
    }

    private fun runProbe() {
        if (running) return
        running = true
        log.clear()
        thread {
            fun step(text: String) = runOnUiThread { log.add(text) }
            val t0 = SystemClock.elapsedRealtime()
            if (!Python.isStarted()) Python.start(AndroidPlatform(applicationContext))
            val probe = Python.getInstance().getModule("probe")
            val started = probe.callAttr("setup", cacheDir.absolutePath).toString()
            step("✓ $started — ${(SystemClock.elapsedRealtime() - t0) / 100 / 10.0} с")
            step(probe.callAttr("import_sources").toString())
            step(probe.callAttr("search_ytm", "MACAN Май").toString())
            step(probe.callAttr("search_sc", "MACAN").toString())
            step(probe.callAttr("resolve_sc").toString())
            step(probe.callAttr("resolve_ytm").toString())
            step(probe.callAttr("stream_check_ytm").toString())
            step(probe.callAttr("stream_check_sc").toString())
            step("Готово за ${(SystemClock.elapsedRealtime() - t0) / 1000} с")
            runOnUiThread { running = false }
        }
    }
}

private val Background = Color(0xFF030303)
private val Accent = Color(0xFFFF0000)

@Composable
private fun ProbeScreen(log: List<String>, running: Boolean, onRun: () -> Unit) {
    Column(Modifier.fillMaxSize().background(Background).safeDrawingPadding().padding(16.dp)) {
        Text("Music Player — проверка Python", color = Color.White, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(12.dp))
        Button(onClick = onRun, enabled = !running,
               colors = ButtonDefaults.buttonColors(containerColor = Accent, contentColor = Color.White)) {
            Text(if (running) "Проверяю…" else "Проверить")
        }
        Spacer(Modifier.height(12.dp))
        LazyColumn {
            items(log) { line ->
                Text(line, color = if (line.startsWith("✗")) Color(0xFFFF6B6B) else Color(0xFFDDDDDD),
                     fontFamily = FontFamily.Monospace, fontSize = 12.sp,
                     modifier = Modifier.padding(vertical = 6.dp))
            }
        }
    }
}
