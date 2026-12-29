package io.github.daulet123z.musicplayer.ui

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Lyrics
import io.github.daulet123z.musicplayer.core.Track
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale

/** Шаг сдвига текста — как на ПК. */
private const val SHIFT_STEP = 0.5
/** Сколько не мешать, если листаешь текст сам. */
private const val USER_SCROLL_PAUSE_MS = 4000L

/**
 * Текст песни в полноэкранном плеере — как на ПК: синхронный текст подсвечивает
 * звучащую строку и сам прокручивается к ней; тап по строке — перемотка туда.
 * Сдвиг ±0,5 с, если текст спешит или отстаёт (запоминается для песни, общий
 * с ПК код). Текст без таймингов — просто листается.
 */
@Composable
fun LyricsPanel(track: Track, modifier: Modifier) {
    val scope = rememberCoroutineScope()
    var lyrics by remember(track) { mutableStateOf<Lyrics?>(null) }
    var state by remember(track) { mutableStateOf("loading") }  // loading / ok / none / error
    var shift by remember(track) { mutableDoubleStateOf(0.0) }
    LaunchedEffect(track) {
        try {
            val found = Core.lyrics(track)
            lyrics = found
            shift = found?.shift ?: 0.0
            state = if (found == null || found.lines.isEmpty()) "none" else "ok"
        } catch (err: Exception) {
            state = "error"
        }
    }
    // Чтобы строки загорались вовремя, позицию спрашиваем чаще обычного, пока текст открыт.
    LaunchedEffect(Unit) {
        while (true) {
            if (NowPlaying.playing) NowPlaying.tick()
            delay(150)
        }
    }

    Column(modifier.fillMaxWidth()) {
        val text = lyrics
        when {
            state == "loading" -> Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = Palette.Text2)
            }
            state != "ok" || text == null -> Box(Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                Text(if (state == "error") "Текст не загрузился — нет сети?" else "Текст этой песни не нашёлся",
                     color = Palette.Text2, fontSize = 15.sp)
            }
            else -> {
                LyricsLines(text, shift, Modifier.weight(1f))
                Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(text.source.ifEmpty { " " }, color = Palette.Text3, fontSize = 11.sp)
                    if (text.synced) Row(verticalAlignment = Alignment.CenterVertically) {
                        fun move(step: Double?) {
                            shift = if (step == null) 0.0 else Math.round((shift + step) * 10) / 10.0
                            val value = shift
                            scope.launch { runCatching { Core.setLyricsShift(track, value) } }
                        }
                        TextButton(onClick = { move(-SHIFT_STEP) }) { Text("−0,5 с", color = Palette.Text2, fontSize = 13.sp) }
                        // Нажать на сдвиг — сбросить.
                        Text(if (shift == 0.0) "сдвиг 0" else "сдвиг " + String.format(Locale("ru"), "%+.1f", shift),
                             color = if (shift == 0.0) Palette.Text3 else Palette.Text, fontSize = 13.sp,
                             modifier = Modifier.clickable { move(null) }.padding(4.dp))
                        TextButton(onClick = { move(+SHIFT_STEP) }) { Text("+0,5 с", color = Palette.Text2, fontSize = 13.sp) }
                    }
                }
            }
        }
    }
}

@Composable
private fun LyricsLines(lyrics: Lyrics, shift: Double, modifier: Modifier) {
    val list = rememberLazyListState()
    var touchedAt by remember { mutableLongStateOf(0L) }
    // Звучащая строка: последняя, чьё время уже наступило (с учётом сдвига: + — позже).
    val current = if (!lyrics.synced) -1 else {
        val at = NowPlaying.position - shift
        lyrics.lines.indexOfLast { (it.time ?: Double.MAX_VALUE) <= at }
    }
    LaunchedEffect(current) {
        if (current < 0 || System.currentTimeMillis() - touchedAt < USER_SCROLL_PAUSE_MS) return@LaunchedEffect
        // Строку — в середину панели.
        val height = list.layoutInfo.viewportSize.height
        list.animateScrollToItem(current, scrollOffset = -height / 3)
    }
    LazyColumn(
        state = list,
        contentPadding = PaddingValues(vertical = 24.dp),
        modifier = modifier.fillMaxWidth().pointerInput(Unit) {
            // Листают сами — на время не прокручиваем за песней.
            awaitEachGesture { awaitFirstDown(requireUnconsumed = false); touchedAt = System.currentTimeMillis() }
        },
    ) {
        itemsIndexed(lyrics.lines) { i, line ->
            val color by animateColorAsState(
                when {
                    !lyrics.synced -> Palette.Text
                    i == current -> Palette.Text
                    i < current -> Palette.Text2
                    else -> Palette.Text3
                },
                tween(300), label = "line",
            )
            val time = line.time
            Text(
                line.text.ifBlank { "♪" },
                color = color,
                fontSize = if (lyrics.synced) 22.sp else 18.sp,
                fontWeight = if (lyrics.synced) FontWeight.Bold else FontWeight.Normal,
                lineHeight = if (lyrics.synced) 30.sp else 26.sp,
                modifier = Modifier.fillMaxWidth()
                    .then(if (lyrics.synced && time != null) Modifier.clickable {
                        touchedAt = 0L  // после тапа снова следим за текстом
                        NowPlaying.seek(maxOf(0.0, time + shift))
                    } else Modifier)
                    .padding(vertical = if (lyrics.synced) 8.dp else 3.dp),
            )
        }
    }
}
