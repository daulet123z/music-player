package io.github.daulet123z.musicplayer.ui

import android.content.Context
import android.os.Build
import android.widget.Toast
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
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
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.LastError
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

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

/** Окно «Сообщить о проблеме»: сообщение придёт автору в Telegram. */
@Composable
fun ReportDialog(onClose: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var text by rememberSaveable { mutableStateOf("") }
    var contact by rememberSaveable { mutableStateOf("") }
    var info by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { info = reportInfo(context) }
    AlertDialog(
        onDismissRequest = { if (!busy && text.isBlank()) onClose() },  // случайно не потерять написанное
        title = { Text("Сообщить о проблеме") },
        text = {
            Column(Modifier.heightIn(max = 460.dp).verticalScroll(rememberScrollState())) {
                OutlinedTextField(text, { text = it.take(2000); error = "" }, minLines = 3, maxLines = 8,
                                  placeholder = { Text("Что случилось и что ты делал перед этим?") },
                                  modifier = Modifier.fillMaxWidth(), colors = fieldColors())
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(contact, { contact = it.take(200) }, singleLine = true,
                                  placeholder = { Text("Telegram для ответа (не обязательно)") },
                                  modifier = Modifier.fillMaxWidth(), colors = fieldColors())
                Spacer(Modifier.height(12.dp))
                Text("Вместе с сообщением уйдёт:", color = Palette.Text2, fontSize = 13.sp)
                Text(info, color = Palette.Text3, fontSize = 12.sp)
                if (error.isNotEmpty()) {
                    Spacer(Modifier.height(8.dp))
                    Text(error, color = Palette.Like, fontSize = 13.sp)
                }
            }
        },
        confirmButton = {
            TextButton(enabled = text.isNotBlank() && info.isNotEmpty() && !busy, onClick = {
                busy = true
                error = ""
                scope.launch {
                    try {
                        Core.sendReport(text.trim(), contact.trim(), info)
                        Toast.makeText(context, "Отправлено, спасибо!", Toast.LENGTH_LONG).show()
                        onClose()
                    } catch (err: CancellationException) {
                        throw err
                    } catch (err: Exception) {
                        error = err.message ?: "Не получилось отправить"
                    }
                    busy = false
                }
            }) { Text(if (busy) "Отправляю…" else "Отправить", color = if (text.isBlank() || busy) Palette.Text3 else Palette.Text) }
        },
        dismissButton = { TextButton(enabled = !busy, onClick = onClose) { Text("Отмена", color = Palette.Text2) } },
        containerColor = Palette.Surface,
    )
}
