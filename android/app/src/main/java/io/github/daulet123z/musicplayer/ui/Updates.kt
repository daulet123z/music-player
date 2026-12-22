package io.github.daulet123z.musicplayer.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.AppUpdate
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/**
 * Новая версия приложения. Проверяем, когда приложение открывают (на самом деле
 * ядро ходит на GitHub раз в день). APK скачивает браузер, установку
 * подтверждает человек — лишних разрешений приложению не нужно.
 */
object Updates {
    var found by mutableStateOf<AppUpdate?>(null)
        private set
    /** Показать окно «Вышла новая версия». */
    var asking by mutableStateOf(false)
        private set

    fun version(context: Context): String =
        context.packageManager.getPackageInfo(context.packageName, 0).versionName.orEmpty()

    /** Тихая проверка: нет сети — просто промолчать. */
    fun check(context: Context) {
        LibraryStore.scope.launch {
            runCatching { Core.appUpdate(version(context), force = false) }.onSuccess {
                found = it
                if (it?.remind == true) asking = true
            }
        }
    }

    /** По кнопке: спросить GitHub сейчас. Ошибка — исключение с понятным текстом. */
    suspend fun checkNow(context: Context): AppUpdate? =
        Core.appUpdate(version(context), force = true).also { found = it; asking = it != null }

    fun download(context: Context, update: AppUpdate) {
        later(update)  // пока ставит — не спрашивать снова
        runCatching {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(update.url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }.onFailure {
            android.widget.Toast.makeText(context, "Не нашёл браузер, чтобы скачать", android.widget.Toast.LENGTH_LONG).show()
        }
    }

    fun later(update: AppUpdate) {
        asking = false
        LibraryStore.scope.launch { runCatching { Core.appUpdateLater(update.version) } }
    }
}

/** Окно «Вышла новая версия» — поверх любого экрана. */
@Composable
fun UpdateDialog() {
    val update = Updates.found?.takeIf { Updates.asking } ?: return
    val context = LocalContext.current
    AlertDialog(
        onDismissRequest = { Updates.later(update) },
        title = { Text("Вышла новая версия ${update.version}") },
        text = {
            Column(Modifier.heightIn(max = 320.dp).verticalScroll(rememberScrollState())) {
                if (update.notes.isNotEmpty()) {
                    Text(update.notes, color = Palette.Text, fontSize = 14.sp)
                    Spacer(Modifier.height(12.dp))
                }
                Text("Файл скачает браузер. Открой его и подтверди установку: плейлисты, входы и скачанное останутся.",
                     color = Palette.Text2, fontSize = 13.sp)
            }
        },
        confirmButton = { TextButton(onClick = { Updates.download(context, update) }) { Text("Скачать", color = Palette.Text) } },
        dismissButton = { TextButton(onClick = { Updates.later(update) }) { Text("Позже", color = Palette.Text2) } },
        containerColor = Palette.Surface,
    )
}

/** Карточка в «Подключениях»: какая версия стоит и есть ли новее. */
@Composable
fun AppCard() {
    val context = LocalContext.current
    val current = remember { Updates.version(context) }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var reporting by remember { mutableStateOf(false) }
    var myReports by remember { mutableStateOf(false) }
    val update = Updates.found
    Card {
        Text("Music Player", color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(4.dp))
        Text("Версия $current", color = Palette.Text2, fontSize = 14.sp)
        if (update != null) Text("Вышла новая: ${update.version}", color = Palette.Ok, fontSize = 14.sp)
        else if (status.isNotEmpty()) Text(status, color = Palette.Text, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp))
        Spacer(Modifier.height(12.dp))
        if (update != null) PillButton("Скачать ${update.version}", AppIcons.Download) { Updates.download(context, update) }
        else PillButton(if (busy) "Проверяю…" else "Проверить обновление", AppIcons.Refresh) {
            if (busy) return@PillButton
            busy = true
            status = ""
            LibraryStore.scope.launch {
                status = try {
                    if (Updates.checkNow(context) == null) "Стоит самая свежая версия" else ""
                } catch (err: CancellationException) {
                    throw err
                } catch (err: Exception) {
                    err.message ?: "Не получилось проверить"
                }
                busy = false
            }
        }
        Spacer(Modifier.height(8.dp))
        PillButton("Сообщить о проблеме", AppIcons.Edit, primary = false) { reporting = true }
        if (Reports.items.isNotEmpty()) {
            Spacer(Modifier.height(8.dp))
            PillButton("Мои обращения", AppIcons.Lyrics, primary = false) { myReports = true }
        }
    }
    if (reporting) ReportDialog(onClose = { reporting = false })
    if (myReports) MyReportsDialog(onClose = { myReports = false })
}
