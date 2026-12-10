package io.github.daulet123z.musicplayer.ui

import android.annotation.SuppressLint
import android.webkit.CookieManager
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import io.github.daulet123z.musicplayer.core.Account
import io.github.daulet123z.musicplayer.core.Core
import kotlinx.coroutines.delay

/**
 * Вход в SoundCloud: страница входа SoundCloud прямо в приложении.
 *
 * Пароль вводится на сайте SoundCloud — приложение его не видит. Как только
 * вход выполнен, сайт кладёт в cookie oauth_token и oauth_refresh_token —
 * их и забираем (то же, что на ПК копируют руками), передаём ядру и сразу
 * стираем cookie окна: дальше вход живёт только в зашифрованном хранилище.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun SoundCloudLogin(onDone: (List<Account>) -> Unit, onCancel: () -> Unit) {
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    BackHandler(onBack = onCancel)
    DisposableEffect(Unit) {
        clearWebSession()  // начать с чистого листа: своя, отдельная сессия
        onDispose { clearWebSession() }
    }
    // Сайт — одностраничное приложение: после входа страница не перезагружается,
    // поэтому cookie проверяем раз в секунду.
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000)
            if (busy) continue
            val tokens = soundCloudTokens() ?: continue
            busy = true
            status = "Вход выполнен, проверяю…"
            try {
                onDone(Core.login("soundcloud", tokens))
                return@LaunchedEffect
            } catch (err: Exception) {
                status = err.message ?: "Не получилось войти"
                clearWebSession()
                busy = false
            }
        }
    }
    Column(Modifier.fillMaxSize().background(Palette.Bg).windowInsetsPadding(WindowInsets.safeDrawing)) {
        Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onCancel) { Icon(AppIcons.Clear, "Отмена", tint = Palette.Text) }
            Column(Modifier.weight(1f)) {
                Text("Вход в SoundCloud", color = Palette.Text, fontSize = 17.sp)
                Text(status.ifEmpty { "Пароль вводится на сайте SoundCloud — приложение его не видит" },
                     color = if (status.isEmpty()) Palette.Text2 else Palette.Text, fontSize = 12.sp)
            }
            if (busy) CircularProgressIndicator(color = Palette.Text2, strokeWidth = 2.dp, modifier = Modifier.padding(12.dp))
        }
        Box(Modifier.fillMaxSize()) {
            AndroidView(factory = { context ->
                WebView(context).apply {
                    settings.javaScriptEnabled = true  // сайт без JS не работает
                    settings.domStorageEnabled = true
                    webViewClient = WebViewClient()   // ссылки открывать здесь же, а не в браузере
                    CookieManager.getInstance().setAcceptCookie(true)
                    loadUrl("https://soundcloud.com/signin")
                }
            }, modifier = Modifier.fillMaxSize())
        }
    }
}

/** Адреса, cookie которых смотрим: мобильный сайт живёт на m.soundcloud.com, вход — на secure. */
private val COOKIE_URLS = listOf(
    "https://soundcloud.com", "https://m.soundcloud.com", "https://secure.soundcloud.com",
    "https://api-auth.soundcloud.com", "https://api-v2.soundcloud.com",
)

private fun cookiesAt(url: String): Map<String, String> =
    (CookieManager.getInstance().getCookie(url) ?: "").split(";").map { it.trim() }.mapNotNull {
        val parts = it.split("=", limit = 2)
        if (parts.size == 2) parts[0] to parts[1] else null
    }.toMap()

/** «oauth_token=…; oauth_refresh_token=…» — когда оба уже есть; иначе null. */
private fun soundCloudTokens(): String? {
    // На телефоне сайт мобильный: токены он кладёт в cookie именно m.soundcloud.com.
    val merged = COOKIE_URLS.map(::cookiesAt).fold(emptyMap<String, String>()) { acc, c -> acc + c }
    val access = merged["oauth_token"]?.takeIf { it.isNotBlank() } ?: return null
    val refresh = merged["oauth_refresh_token"]?.takeIf { it.isNotBlank() } ?: return null
    return "oauth_token=$access; oauth_refresh_token=$refresh"
}

private fun clearWebSession() {
    CookieManager.getInstance().removeAllCookies(null)
    CookieManager.getInstance().flush()
    WebStorage.getInstance().deleteAllData()
}
