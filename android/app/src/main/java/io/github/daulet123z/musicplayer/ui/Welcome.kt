package io.github.daulet123z.musicplayer.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.launch

private const val WELCOMED = "welcomed"  // экран первого запуска уже видели

/** Показывать ли экран первого запуска: только новому человеку — без входов и своей музыки. */
suspend fun needsWelcome(): Boolean {
    if (SharedLink.text != null) return false  // пришли по ссылке — сначала откроем её
    if (Core.setting(WELCOMED) == "true") return false
    val newcomer = Core.accounts().none { it.connected } && Core.playlists().isEmpty() && Core.liked().isEmpty()
    if (!newcomer) Core.setSetting(WELCOMED, "true")  // обновился с прошлой версии
    return newcomer
}

/** Первый запуск: подключить YouTube Music, SoundCloud, Spotify или пропустить. onDone(true) — что-то подключили. */
@Composable
fun WelcomeScreen(onDone: (connected: Boolean) -> Unit) {
    val state = remember { AccountsState() }
    val context = LocalContext.current
    var login by remember { mutableStateOf<LoginSite?>(null) }
    LaunchedEffect(Unit) { state.load() }

    login?.let { site ->
        WebLogin(site, onDone = { login = null; state.connected(it) }, onCancel = { login = null })
        return
    }

    val anyConnected = state.accounts.any { it.connected }
    fun finish() {
        LibraryStore.scope.launch { runCatching { Core.setSetting(WELCOMED, "true") } }
        onDone(anyConnected)
    }
    BackHandler { finish() }  // «Назад» — то же, что «Пропустить»

    Column(
        Modifier.fillMaxSize().background(Palette.Bg).windowInsetsPadding(WindowInsets.safeDrawing)
            .verticalScroll(rememberScrollState()).padding(vertical = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center,
    ) {
        Icon(AppIcons.Music, null, tint = Palette.Accent, modifier = Modifier.size(56.dp))
        Spacer(Modifier.height(16.dp))
        Text("Подключи свою музыку", color = Palette.Text, fontSize = 26.sp, fontWeight = FontWeight.Bold)
        Spacer(Modifier.height(8.dp))
        Text("Твои плейлисты появятся здесь сами. Можно подключить один аккаунт или несколько.",
             color = Palette.Text2, fontSize = 15.sp, textAlign = TextAlign.Center,
             modifier = Modifier.padding(horizontal = 32.dp))
        Spacer(Modifier.height(20.dp))
        state.accounts.forEach { account ->
            Card {
                Text(account.title, color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                Spacer(Modifier.height(4.dp))
                if (account.connected) {
                    Text("Подключено: ${account.account}", color = Palette.Ok, fontSize = 14.sp)
                } else {
                    Text(WELCOME_HINTS[account.source] ?: "", color = Palette.Text2, fontSize = 13.sp)
                    Spacer(Modifier.height(12.dp))
                    LOGIN_SITES[account.source]?.let { site ->
                        PillButton("Войти", AppIcons.Link) { state.message = ""; login = site }
                    }
                }
            }
        }
        if (state.message.isNotEmpty()) {
            Text(state.message, color = Palette.Text, fontSize = 14.sp, textAlign = TextAlign.Center,
                 modifier = Modifier.padding(horizontal = 24.dp, vertical = 12.dp))
        }
        Spacer(Modifier.height(8.dp))
        if (anyConnected) {
            PillButton("Готово", AppIcons.Library) { finish() }
        } else {
            TextButton(onClick = { finish() }) { Text("Пропустить", color = Palette.Text, fontSize = 15.sp) }
            Text("Искать и слушать можно и без входа. Подключить аккаунт — в любой момент на вкладке «Подключения».",
                 color = Palette.Text3, fontSize = 12.sp, textAlign = TextAlign.Center,
                 modifier = Modifier.padding(horizontal = 32.dp))
        }
        TextButton(onClick = { state.scanQr(context) }) {
            Text("Есть Music Player на ПК? Подключить по QR", color = Palette.Text2, fontSize = 13.sp)
        }
    }
}

private val WELCOME_HINTS = mapOf(
    "ytmusic" to "Вход на странице Google. Пароль приложение не видит.",
    "soundcloud" to "Вход на сайте SoundCloud. Надёжнее по почте и паролю: через Google может не пустить.",
    "spotify" to "Вход на сайте Spotify. Premium не нужен: песни играют из YouTube Music и SoundCloud.",
)
