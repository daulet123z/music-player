package io.github.daulet123z.musicplayer.ui

import kotlinx.coroutines.withContext
import kotlinx.coroutines.NonCancellable
import android.content.Context
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.google.mlkit.common.MlKitException
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import io.github.daulet123z.musicplayer.core.Account
import io.github.daulet123z.musicplayer.core.AccountChoice
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.launch
import kotlinx.coroutines.CancellationException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Подключённые аккаунты и действия с ними — общее для «Подключений» и экрана
 * первого запуска. Работает в LibraryStore.scope: плейлисты догрузятся, даже
 * если экран уже закрыли.
 */
class AccountsState {
    private val scope = LibraryStore.scope
    var accounts by mutableStateOf<List<Account>>(emptyList())
    var message by mutableStateOf("")
    var syncing by mutableStateOf(setOf<String>())
        private set

    suspend fun load() { accounts = Core.accounts() }

    fun sync(account: Account) {
        if (account.source in syncing) return
        syncing = syncing + account.source
        scope.launch {
            message = try {
                val r = Core.sync(account.source)
                if (r == null) "" else buildString {
                    append("${account.title}: плейлистов — ${r.playlists}")
                    if (r.created > 0) append(", новых ${r.created}")
                    if (r.failed > 0) append(", не загрузилось ${r.failed}")
                }
            } catch (err: Exception) {
                "${account.title}: ${err.message}"
            }
            syncing = syncing - account.source
            accounts = Core.accounts()
            LibraryStore.changed()
        }
    }

    /** После входа: что стало подключено и ещё ни разу не синхронизировалось — синхронизировать. */
    fun connected(now: List<Account>) {
        accounts = now
        now.filter { it.connected && it.lastSync == null }.forEach {
            message = "${it.title}: подключено (${it.account}), загружаю плейлисты…"
            sync(it)
        }
    }

    fun scanQr(context: Context) {
        val scanner = GmsBarcodeScanning.getClient(
            context,
            GmsBarcodeScannerOptions.Builder()
                .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                .enableAutoZoom()  // код плотный: сканер сам приблизит, если он мелкий в кадре
                .build(),
        )
        // Закрыли сканер (Назад) — задача «отменена»; это не ошибка, просто молчим.
        scanner.startScan()
            .addOnSuccessListener { code ->
                message = "Проверяю вход…"
                scope.launch {
                    message = try {
                        connected(Core.importLogin(code.rawValue ?: error("QR не прочитался")))
                        message
                    } catch (err: Exception) {
                        err.message ?: "Не получилось войти"
                    }
                }
            }
            .addOnCanceledListener { message = "" }
            .addOnFailureListener { err ->
                // Закрыли сканер — Google сообщает это ошибкой CODE_SCANNER_CANCELLED («Failed to scan code»).
                val cancelled = err is MlKitException &&
                    err.errorCode in setOf(MlKitException.CANCELLED, MlKitException.CODE_SCANNER_CANCELLED)
                message = if (cancelled) ""
                          else "Сканер не запустился: ${err.message}"
            }
    }
}

/**
 * Подключения площадок.
 *  - «Войти» — вход на сайте площадки прямо в приложении (WebLogin), ПК не нужен.
 *    У телефона так свой вход: у SoundCloud токен обновления одноразовый,
 *    делить его с ПК нельзя.
 *  - «QR с ПК» — запасной путь: ПК → Подключения → «QR для телефона».
 * После входа плейлисты аккаунта загружаются сразу.
 */
@Composable
fun ConnectionsScreen() {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val state = remember { AccountsState() }
    var webLogin by remember { mutableStateOf<LoginSite?>(null) }
    var confirmLogout by remember { mutableStateOf<Account?>(null) }
    var choosing by remember { mutableStateOf<Pair<Account, List<AccountChoice>>?>(null) }
    var switching by remember { mutableStateOf(false) }  // ждём ответ площадки
    LaunchedEffect(Unit) { state.load() }

    fun loadChoices(account: Account) {
        if (switching || account.source in state.syncing) return
        switching = true
        state.message = "Смотрю, какие аккаунты есть в этом входе…"
        scope.launch {
            state.message = try {
                val choices = Core.accountChoices(account.source)
                if (choices.size > 1) { choosing = account to choices; "" } else "В этом входе только один аккаунт"
            } catch (err: CancellationException) {
                throw err
            } catch (err: Exception) {
                "${account.title}: ${err.message}"
            }
            switching = false
        }
    }

    fun switchTo(account: Account, choice: AccountChoice) {
        choosing = null
        if (choice.current || switching) return
        switching = true
        scope.launch {
            try {
                // Ушли на другую вкладку — ядро всё равно доведёт до конца, и плейлисты надо загрузить.
                state.connected(withContext(NonCancellable) { Core.chooseAccount(account.source, choice.id) })
                LibraryStore.changed()
            } catch (err: CancellationException) {
                throw err
            } catch (err: Exception) {
                state.message = "${account.title}: ${err.message}"
            }
            switching = false
        }
    }

    webLogin?.let { site ->
        WebLogin(
            site,
            onDone = { webLogin = null; state.connected(it) },
            onCancel = { webLogin = null },
        )
        return
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        ScreenTitle("Подключения")
        Text("Подключи аккаунты — их плейлисты появятся в библиотеке сами.",
             color = Palette.Text2, fontSize = 14.sp, modifier = Modifier.padding(horizontal = 16.dp))
        if (state.message.isNotEmpty()) {
            Text(state.message, color = Palette.Text, fontSize = 14.sp, modifier = Modifier.padding(16.dp, 10.dp, 16.dp, 0.dp))
        }
        Spacer(Modifier.height(8.dp))
        state.accounts.forEach { account ->
            Card {
                Text(account.title, color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                if (account.connected) {
                    if (account.dead) Text("Нужно войти заново: ${account.account}", color = Palette.Like, fontSize = 14.sp)
                    else Text("Подключено: ${account.account}", color = Palette.Ok, fontSize = 14.sp)
                    account.lastSync?.let { Text("Обновлено: ${formatDate(it)}", color = Palette.Text2, fontSize = 12.sp) }
                    if (account.warning.isNotEmpty()) Text(account.warning, color = Palette.Like, fontSize = 12.sp)
                } else {
                    Text("Не подключено", color = Palette.Text2, fontSize = 14.sp)
                    Text(HINTS[account.source] ?: "", color = Palette.Text3, fontSize = 12.sp)
                }
                Spacer(Modifier.height(12.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (account.connected) {
                        val busy = account.source in state.syncing
                        val site = LOGIN_SITES[account.source]
                        if (account.dead && site != null) PillButton("Войти заново", AppIcons.Link) { state.message = ""; webLogin = site }
                        else PillButton(if (busy) "Синхронизирую…" else "Синхронизировать", AppIcons.Playlist) { state.sync(account) }
                        if (account.canSwitch && !account.dead) {
                            PillButton(if (switching) "Подожди…" else "Сменить аккаунт", AppIcons.Edit, primary = false) { loadChoices(account) }
                        }
                        if (account.dead) PillButton("QR с ПК", AppIcons.Search, primary = false) { state.scanQr(context) }
                        PillButton("Отключить", AppIcons.Clear, primary = false) { confirmLogout = account }
                    } else {
                        LOGIN_SITES[account.source]?.let { site -> PillButton("Войти", AppIcons.Link) { state.message = ""; webLogin = site } }
                        PillButton("QR с ПК", AppIcons.Search, primary = false) { state.scanQr(context) }
                    }
                }
            }
        }
        EngineCard()
        AppCard()
        Spacer(Modifier.height(16.dp))
    }

    choosing?.let { (account, choices) ->
        AlertDialog(
            onDismissRequest = { choosing = null },
            title = { Text("Чьи плейлисты показывать?") },
            text = {
                Column {
                    choices.forEach { c ->
                        Text(if (c.current) "✓ ${c.label}" else c.label, color = if (c.current) Palette.Ok else Palette.Text,
                             fontSize = 15.sp, modifier = Modifier.fillMaxWidth().clickable { switchTo(account, c) }.padding(vertical = 12.dp))
                    }
                }
            },
            confirmButton = {},
            dismissButton = { TextButton(onClick = { choosing = null }) { Text("Отмена", color = Palette.Text) } },
            containerColor = Palette.Surface,
        )
    }

    confirmLogout?.let { account ->
        AlertDialog(
            onDismissRequest = { confirmLogout = null },
            title = { Text("Отключить ${account.title}?") },
            text = { Text("Вход (${account.account}) удалится с телефона, плейлисты аккаунта уберутся из библиотеки. " +
                          "На ПК и на сайте ничего не изменится.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmLogout = null
                    scope.launch {
                        state.message = try {
                            state.accounts = Core.logout(account.source)
                            "${account.title}: отключено"
                        } catch (err: io.github.daulet123z.musicplayer.core.CoreError) {
                            err.message ?: "Не получилось отключить"
                        }
                    }
                }) { Text("Отключить", color = Palette.Like) }
            },
            dismissButton = { TextButton(onClick = { confirmLogout = null }) { Text("Отмена", color = Palette.Text) } },
            containerColor = Palette.Surface,
        )
    }
}

private val HINTS = mapOf(
    "ytmusic" to "«Войти» — вход на странице Google. Если Google не пускает — «QR с ПК»: Music Player на ПК → Подключения → «QR для телефона».",
    "soundcloud" to "«Войти» — вход на сайте SoundCloud. Если входишь через Google и он не пускает — «QR с ПК».",
    "spotify" to "Плейлисты и любимые треки. Premium не нужен: песни играют из YouTube Music и SoundCloud. " +
        "Входишь в Spotify через Google — надёжнее «QR с ПК».",
)

/**
 * Движок, которым достаём звук с YouTube и SoundCloud (yt-dlp). YouTube часто
 * меняет сайт — тогда песни перестают играть, и помогает свежая версия.
 */
@Composable
private fun EngineCard() {
    var version by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { version = runCatching { Core.engineVersion() }.getOrDefault("") }
    Card {
        Text("Движок звука", color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(4.dp))
        Text("yt-dlp ${version.ifEmpty { "…" }}", color = Palette.Text2, fontSize = 14.sp)
        Text("Если песни с YouTube перестали играть — обнови: YouTube часто меняет сайт.",
             color = Palette.Text3, fontSize = 12.sp)
        if (status.isNotEmpty()) Text(status, color = Palette.Text, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp))
        Spacer(Modifier.height(12.dp))
        PillButton(if (busy) "Проверяю…" else "Обновить движок", AppIcons.Refresh) {
            if (busy) return@PillButton
            busy = true
            status = ""
            LibraryStore.scope.launch {
                status = try {
                    val (v, updated) = Core.updateEngine()
                    version = v
                    if (updated) "Обновлено до $v" else "Уже самая свежая версия"
                } catch (err: CancellationException) {
                    throw err
                } catch (err: Exception) {
                    "Не получилось: ${err.message?.substringAfterLast(": ")?.ifBlank { null } ?: "нет сети?"}"
                }
                busy = false
            }
        }
    }
}

@Composable
fun Card(content: @Composable () -> Unit) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)
            .clip(RoundedCornerShape(12.dp)).background(Palette.Card)
            .border(1.dp, Palette.Border, RoundedCornerShape(12.dp)).padding(16.dp),
    ) { content() }
}

private fun formatDate(seconds: Double): String =
    SimpleDateFormat("dd.MM HH:mm", Locale.getDefault()).format(Date((seconds * 1000).toLong()))
