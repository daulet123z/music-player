package io.github.daulet123z.musicplayer.ui

import android.content.Context
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import io.github.daulet123z.musicplayer.downloads.Downloads
import kotlinx.coroutines.launch
import java.util.Locale

/** Вкладка «Скачанное»: что лежит на телефоне, очередь, «только по Wi-Fi». */
@Composable
fun DownloadsScreen() {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var tracks by remember { mutableStateOf<List<Track>>(emptyList()) }
    var size by remember { mutableLongStateOf(0L) }
    var confirmDelete by remember { mutableStateOf(false) }
    // Скачалось или удалилось — перечитать список.
    LaunchedEffect(Downloads.done) {
        val (list, bytes) = Core.downloads()
        tracks = list
        size = bytes
    }
    val queue = Downloads.queued.values.toList()

    LazyColumn(Modifier.fillMaxSize()) {
        item { ScreenTitle("Скачанное") }
        item {
            Text("${tracks.size} треков • ${formatSize(size)} • играют без интернета",
                 color = Palette.Text2, fontSize = 14.sp, modifier = Modifier.padding(horizontal = 16.dp))
            Row(Modifier.fillMaxWidth().clickable { scope.launch { Downloads.setWifiOnly(!Downloads.wifiOnly) } }
                    .padding(horizontal = 16.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Только по Wi-Fi", color = Palette.Text, fontSize = 15.sp)
                    Text("Не тратить мобильный интернет на скачивание", color = Palette.Text3, fontSize = 12.sp)
                }
                Switch(Downloads.wifiOnly, { scope.launch { Downloads.setWifiOnly(it) } },
                       colors = SwitchDefaults.colors(checkedTrackColor = Palette.Accent))
            }
            if (Downloads.lastError.isNotEmpty()) {
                Text(Downloads.lastError, color = Palette.Like, fontSize = 13.sp, modifier = Modifier.padding(16.dp, 4.dp))
            }
        }
        if (queue.isNotEmpty()) {
            item {
                Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("В очереди: ${queue.size}", color = Palette.Text, fontSize = 17.sp)
                        if (Downloads.waitingForWifi(context)) {
                            Text("Ждёт Wi-Fi — или выключи «Только по Wi-Fi» для новых", color = Palette.Text3, fontSize = 12.sp)
                        }
                    }
                    TextButton(onClick = { Downloads.cancelAll(context) }) { Text("Отменить", color = Palette.Text) }
                }
            }
            items(queue.take(30), key = { "q:" + Downloads.key(it.first) }) { (t, fraction) ->
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                    Cover(t.thumbnail, 40.dp)
                    Spacer(Modifier.width(12.dp))
                    Text(t.title, color = Palette.Text2, fontSize = 14.sp, maxLines = 1, modifier = Modifier.weight(1f))
                    if (fraction > 0f) Text("${(fraction * 100).toInt()}%", color = Palette.Text2, fontSize = 13.sp)
                }
            }
        }
        item {
            Spacer(Modifier.height(12.dp))
            FlowRow(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)) {
                PillButton("Слушать", AppIcons.Play) { if (tracks.isNotEmpty()) NowPlaying.play(tracks, 0) }
                PillButton("Вперемешку", AppIcons.Shuffle, primary = false) {
                    if (tracks.isNotEmpty()) NowPlaying.play(tracks.shuffled(), 0)
                }
                if (tracks.isNotEmpty()) PillButton("Удалить всё", AppIcons.Clear, primary = false) { confirmDelete = true }
            }
            Spacer(Modifier.height(8.dp))
        }
        if (tracks.isEmpty() && queue.isEmpty()) item {
            EmptyState(AppIcons.Download, "Скачанного пока нет",
                       "Долгое нажатие на песню → «Скачать», или «Скачать» на странице плейлиста",
                       Modifier.height(320.dp))
        }
        itemsIndexed(tracks, key = { i, t -> "d:$i:${Downloads.key(t)}" }) { i, t ->
            TrackRow(t, NowPlaying.track == t) { NowPlaying.play(tracks, i) }
        }
        item { Spacer(Modifier.height(16.dp)) }
    }

    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Удалить всё скачанное?") },
        text = { Text("${tracks.size} треков (${formatSize(size)}) удалятся с телефона. В плейлистах они останутся и будут играть из интернета.") },
        confirmButton = {
            TextButton(onClick = {
                confirmDelete = false
                scope.launch { val n = Downloads.deleteAll(); Toast.makeText(context, "Удалено: $n", Toast.LENGTH_SHORT).show() }
            }) { Text("Удалить", color = Palette.Like) }
        },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Отмена", color = Palette.Text) } },
        containerColor = Palette.Surface,
    )
}

/** Значок у песни: скачана — стрелка, качается — кружок прогресса. */
@Composable
fun DownloadMark(track: Track) {
    val key = Downloads.key(track)
    val queued = Downloads.queued[key]
    when {
        key in Downloads.done -> {
            Spacer(Modifier.width(8.dp))
            Icon(AppIcons.Download, "Скачано", tint = Palette.Accent, modifier = Modifier.size(16.dp))
        }
        queued != null -> {
            Spacer(Modifier.width(8.dp))
            if (queued.second > 0f) CircularProgressIndicator({ queued.second }, Modifier.size(16.dp), color = Palette.Text2, strokeWidth = 2.dp)
            else CircularProgressIndicator(Modifier.size(16.dp), color = Palette.Text3, strokeWidth = 2.dp)
        }
    }
}

/** «Скачать» для списка песен (плейлист, альбом). */
@Composable
fun DownloadAllButton(tracks: List<Track>) {
    val context = LocalContext.current
    val missing = tracks.count { Downloads.key(it) !in Downloads.done }
    if (tracks.isEmpty()) return
    if (missing == 0) {
        PillButton("Скачано", AppIcons.Download, primary = false) {}
        return
    }
    PillButton("Скачать", AppIcons.Download, primary = false) {
        val n = Downloads.enqueue(context, tracks)
        Toast.makeText(context, if (n == 0) "Уже в очереди" else "В очередь: $n. " + downloadToast(context), Toast.LENGTH_LONG).show()
    }
}

fun downloadToast(context: Context) =
    if (Downloads.waitingForWifi(context)) "Скачается, когда будет Wi-Fi" else "Прогресс — в уведомлении и во вкладке «Скачанное»"

fun formatSize(bytes: Long): String = when {
    bytes >= 1L shl 30 -> String.format(Locale("ru"), "%.1f ГБ", bytes / (1L shl 30).toDouble())
    bytes >= 1L shl 20 -> "${bytes shr 20} МБ"
    bytes > 0 -> "${bytes shr 10} КБ"
    else -> "0 МБ"
}
