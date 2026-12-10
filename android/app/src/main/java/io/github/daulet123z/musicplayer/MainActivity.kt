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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.launch

/**
 * Этап A2: проверка ядра. Кнопка проходит по функциям Core (Kotlin-обёртка
 * над общим с ПК Python-кодом) — так же, как ими будут пользоваться экраны.
 */
class MainActivity : ComponentActivity() {
    private val log = mutableStateListOf<String>()
    private var running by mutableStateOf(false)
    private var summary by mutableStateOf("")

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val scope = rememberCoroutineScope()
            MaterialTheme(colorScheme = darkColorScheme(primary = Accent, background = Background)) {
                CheckScreen(log, running, summary) { scope.launch { runChecks() } }
            }
        }
    }

    private suspend fun step(title: String, block: suspend () -> String) {
        val t0 = SystemClock.elapsedRealtime()
        val line = try {
            val result = block()  // сначала сделать, потом засечь время
            "✓ $title — ${seconds(t0)} с\n$result"
        } catch (err: Exception) {
            "✗ $title — ${seconds(t0)} с\n${err.message}"
        }
        log.add(line)
    }

    private fun seconds(t0: Long) = (SystemClock.elapsedRealtime() - t0) / 100 / 10.0

    private suspend fun runChecks() {
        if (running) return
        running = true
        log.clear()
        summary = ""
        val t0 = SystemClock.elapsedRealtime()
        step("Запуск ядра (Python, база, вход)") {
            Core.start(this).joinToString("\n") { "  ${it.title}: ${if (it.connected) it.account else "не подключено"}" }
        }
        step("Шифр Android Keystore") { if (Core.vaultSelfTest()) "  запись → чтение → удаление: совпало" else error("не совпало") }
        val songs = Core.search("ytmusic", "MACAN Май")
        step("Поиск YouTube Music") { "  ${songs.size} треков, первый: ${songs.first().title} — ${songs.first().artist}" }
        step("Поиск SoundCloud") { Core.search("soundcloud", "MACAN").let { "  ${it.size} треков, первый: ${it.first().title}" } }
        step("Альбомы и исполнители") { Core.searchCollections("ytmusic", "MACAN").take(3).joinToString("\n") { "  ${it.kind}: ${it.title}" } }
        val song = songs.first { it.kind == "song" }
        step("Поток «${song.title}»") { Core.resolve(song).let { "  ${it.uri.substringAfter("://").substringBefore("/")}" } }
        step("Текст песни") {
            Core.lyrics(song)?.let { "  ${it.lines.size} строк, ${if (it.synced) "синхронный" else "обычный"} (${it.source})\n  «${it.lines.firstOrNull { l -> l.text.isNotBlank() }?.text}»" }
                ?: "  текста нет"
        }
        step("Лайк в базе") {
            val before = Core.isLiked(song)
            Core.setLiked(song, !before)
            val changed = Core.isLiked(song) != before
            Core.setLiked(song, before)  // вернуть как было
            if (changed) "  поставился и снялся" else error("не сохранился")
        }
        song.artists.firstOrNull()?.let { (name, id) ->
            step("Страница исполнителя") { Core.artist("ytmusic", id, name).let { "  ${it.name}: ${it.sections.joinToString { s -> s.title }}" } }
        }
        step("Радио по треку") { Core.radio(song).let { "  ${it.size} треков: ${it.drop(1).take(3).joinToString { t -> t.title }}" } }
        step("Плейлисты в базе") { Core.playlists().let { "  ${it.size} шт." } }
        summary = "Готово за ${seconds(t0)} с, ошибок: ${log.count { it.startsWith("✗") }}"
        running = false
    }
}

private val Background = Color(0xFF030303)
private val Accent = Color(0xFFFF0000)

@Composable
private fun CheckScreen(log: List<String>, running: Boolean, summary: String, onRun: () -> Unit) {
    Column(Modifier.fillMaxSize().background(Background).safeDrawingPadding().padding(16.dp)) {
        Text("Music Player — проверка ядра", color = Color.White, fontSize = 22.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(12.dp))
        Button(onClick = onRun, enabled = !running,
               colors = ButtonDefaults.buttonColors(containerColor = Accent, contentColor = Color.White)) {
            Text(if (running) "Проверяю…" else "Проверить")
        }
        if (summary.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            Text(summary, color = Color.White, fontSize = 14.sp)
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
