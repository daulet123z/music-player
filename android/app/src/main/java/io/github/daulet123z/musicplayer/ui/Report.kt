package io.github.daulet123z.musicplayer.ui

import android.content.Context
import android.os.Build
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.DialogProperties
import coil3.compose.AsyncImage
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.LastError
import io.github.daulet123z.musicplayer.core.PlayerLog
import io.github.daulet123z.musicplayer.core.Report
import io.github.daulet123z.musicplayer.core.ReportPhotos
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.io.File

/** Виды и колонки — те же, что на доске в боте (server/feedback/worker.js). */
private val KINDS = listOf("broken" to "🛠 Что-то сломалось", "not_working" to "⚠️ Не работает", "idea" to "💡 Идея")
private val STAGES = mapOf("new" to "📥 Отправлено", "progress" to "🔧 В работе", "review" to "🧪 Исправлено, ждёт обновления", "done" to "✅ Решено")

/** Мои обращения и новости по ним: ответ автора плеера приходит сюда. */
object Reports {
    var items by mutableStateOf<List<Report>>(emptyList())
        private set
    var showNews by mutableStateOf(false)
        private set

    /** Тихо, при открытии приложения: нет обращений или сети — ничего не происходит. */
    fun check() {
        LibraryStore.scope.launch {
            runCatching { items = Core.reports() }
            runCatching { items = Core.reports(ask = true) }
            if (items.any { it.news.isNotEmpty() }) showNews = true
        }
    }

    suspend fun reload(force: Boolean) { items = Core.reports(ask = force, force = force) }

    fun seen() {
        showNews = false
        LibraryStore.scope.launch { runCatching { Core.reportsSeen(); items = Core.reports() } }
    }
}

/** Что уйдёт вместе с сообщением: версии, телефон, последняя ошибка. Ни входов, ни плейлистов. */
private suspend fun reportInfo(context: Context): String {
    val engine = runCatching { Core.engineVersion() }.getOrDefault("?")
    val error = LastError.read(context)
    return listOf(
        "Music Player ${Updates.version(context)}, yt-dlp $engine",
        "${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE}",
        if (error.isEmpty()) "Ошибок не записано" else "Последняя ошибка: $error",
    ).joinToString("\n")
}

/** Окно «Сообщить о проблеме»: обращение придёт автору плеера в Telegram. */
@Composable
fun ReportDialog(onClose: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var kind by rememberSaveable { mutableStateOf(KINDS[0].first) }
    var text by rememberSaveable { mutableStateOf("") }
    var contact by rememberSaveable { mutableStateOf("") }
    var photos by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var withLog by rememberSaveable { mutableStateOf(true) }
    var showLog by remember { mutableStateOf(false) }
    var info by remember { mutableStateOf("") }
    var log by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { info = reportInfo(context); log = PlayerLog.read() }
    val close = { ReportPhotos.clear(context); onClose() }
    // Системный выбор фото: разрешение на всю галерею плееру не нужно.
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(ReportPhotos.MAX)) { uris ->
        scope.launch {
            val room = ReportPhotos.MAX - photos.size
            val added = uris.take(room).map { ReportPhotos.add(context, it) }
            photos = ArrayList(photos + added.filterNotNull())
            error = when {
                added.any { it == null } -> "Не получилось открыть фото"
                uris.size > room -> "Не больше ${ReportPhotos.MAX} фото"
                else -> ""
            }
        }
    }
    AlertDialog(
        // Окно высокое: с клавиатурой его надо сжать, иначе «Отправить» окажется под ней.
        modifier = Modifier.imePadding(), properties = DialogProperties(decorFitsSystemWindows = false),
        onDismissRequest = { if (!busy && text.isBlank() && photos.isEmpty()) close() },  // случайно не потерять написанное
        title = { Text("Сообщить о проблеме") },
        text = {
            Column(Modifier.heightIn(max = 520.dp).verticalScroll(rememberScrollState())) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    KINDS.forEach { (id, title) ->
                        FilterChip(
                            selected = kind == id,
                            onClick = { kind = id; withLog = id != "idea" },  // к идее журнал ни к чему
                            label = { Text(title) }, shape = RoundedCornerShape(16.dp),
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = Palette.Text, selectedLabelColor = Palette.Bg, labelColor = Palette.Text,
                            ),
                        )
                    }
                }
                Spacer(Modifier.height(4.dp))
                OutlinedTextField(text, { text = it.take(2000); error = "" }, minLines = 3, maxLines = 8,
                                  placeholder = { Text(if (kind == "idea") "Что добавить или изменить?" else "Что случилось и что ты делал перед этим?") },
                                  modifier = Modifier.fillMaxWidth(), colors = fieldColors())
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(contact, { contact = it.take(200) }, singleLine = true,
                                  placeholder = { Text("Твой Telegram (не обязательно)", maxLines = 1) },
                                  modifier = Modifier.fillMaxWidth(), colors = fieldColors())
                Spacer(Modifier.height(10.dp))
                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    photos.forEach { path -> PhotoThumb(path) { File(path).delete(); photos = ArrayList(photos - path) } }
                    if (photos.size < ReportPhotos.MAX) PillButton("Фото", AppIcons.Add, primary = false, back = Palette.Border) {
                        if (!busy) pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
                    }
                }
                if (log.isNotEmpty()) Row(Modifier.fillMaxWidth().clickable { withLog = !withLog }, verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(withLog, { withLog = it }, colors = CheckboxDefaults.colors(
                        checkedColor = Palette.Text, checkmarkColor = Palette.Bg, uncheckedColor = Palette.Text2))
                    Text("Приложить журнал плеера", color = Palette.Text, fontSize = 14.sp)
                }
                Text("Вместе с сообщением уйдёт:", color = Palette.Text2, fontSize = 13.sp)
                Text(info, color = Palette.Text3, fontSize = 12.sp)
                if (withLog && log.isNotEmpty()) {
                    Text(if (showLog) "Скрыть журнал" else "Посмотреть журнал", color = Palette.Text2, fontSize = 13.sp,
                         modifier = Modifier.clickable { showLog = !showLog }.padding(vertical = 8.dp))
                    if (showLog) Text(log, color = Palette.Text3, fontSize = 10.sp, fontFamily = FontFamily.Monospace)
                }
                Text("Ответ увидишь здесь, в плеере.", color = Palette.Text2, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp))
                if (error.isNotEmpty()) Text(error, color = Palette.Like, fontSize = 13.sp, modifier = Modifier.padding(top = 8.dp))
            }
        },
        confirmButton = {
            TextButton(enabled = text.isNotBlank() && info.isNotEmpty() && !busy, onClick = {
                busy = true
                error = ""
                scope.launch {
                    try {
                        Core.sendReport(kind, text.trim(), contact.trim(), info, if (withLog) log else "", photos)
                        Toast.makeText(context, "Отправлено, спасибо!", Toast.LENGTH_LONG).show()
                        runCatching { Reports.reload(force = false) }
                        close()
                    } catch (err: CancellationException) {
                        throw err
                    } catch (err: Exception) {
                        error = err.message ?: "Не получилось отправить"
                    }
                    busy = false
                }
            }) { Text(if (busy) "Отправляю…" else "Отправить", color = if (text.isBlank() || busy) Palette.Text3 else Palette.Text) }
        },
        dismissButton = { TextButton(enabled = !busy, onClick = close) { Text("Отмена", color = Palette.Text2) } },
        containerColor = Palette.Surface,
    )
}

@Composable
private fun PhotoThumb(path: String, onRemove: () -> Unit) {
    Box(Modifier.size(64.dp).clip(RoundedCornerShape(8.dp)).clickable(onClick = onRemove)) {
        AsyncImage(File(path), "Убрать фото", contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        Icon(AppIcons.Clear, null, tint = Palette.Text,
             modifier = Modifier.align(Alignment.TopEnd).padding(3.dp).size(18.dp).clip(CircleShape).background(Palette.Bg).padding(2.dp))
    }
}

/** «Мои обращения»: что с каждым и что ответил автор плеера. */
@Composable
fun MyReportsDialog(onClose: () -> Unit) {
    var error by remember { mutableStateOf("") }
    LaunchedEffect(Unit) {
        try { Reports.reload(force = true) } catch (err: CancellationException) { throw err } catch (err: Exception) {
            error = "Не получилось обновить — показываю, что было"
        }
    }
    AlertDialog(
        onDismissRequest = { Reports.seen(); onClose() },
        title = { Text("Мои обращения") },
        text = {
            Column(Modifier.heightIn(max = 480.dp).verticalScroll(rememberScrollState())) {
                if (error.isNotEmpty()) Text(error, color = Palette.Text2, fontSize = 13.sp)
                Reports.items.forEach { ReportItem(it, it.answers.map { a -> "💬 $a" }, STAGES[it.status].orEmpty()) }
            }
        },
        confirmButton = { TextButton(onClick = { Reports.seen(); onClose() }) { Text("Закрыть", color = Palette.Text) } },
        containerColor = Palette.Surface,
    )
}

/** Само появляется при открытии плеера, если по обращению есть новости. */
@Composable
fun ReportNewsDialog() {
    val news = Reports.items.filter { it.news.isNotEmpty() }
    if (!Reports.showNews || news.isEmpty()) return
    AlertDialog(
        onDismissRequest = { Reports.seen() },
        title = { Text("Ответ по обращению") },
        text = {
            Column(Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState())) { news.forEach { ReportItem(it, it.news, "") } }
        },
        confirmButton = { TextButton(onClick = { Reports.seen() }) { Text("Понятно", color = Palette.Text) } },
        containerColor = Palette.Surface,
    )
}

@Composable
private fun ReportItem(report: Report, lines: List<String>, stage: String) {
    Column(Modifier.fillMaxWidth().padding(vertical = 8.dp)) {
        Text("№${report.id} · ${report.text}", color = Palette.Text2, fontSize = 13.sp, maxLines = 3,
             overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        if (stage.isNotEmpty()) Text(stage, color = Palette.Text, fontSize = 14.sp, modifier = Modifier.padding(top = 4.dp))
        lines.forEach { Text(it, color = Palette.Text, fontSize = 15.sp, modifier = Modifier.padding(top = 4.dp)) }
    }
}
