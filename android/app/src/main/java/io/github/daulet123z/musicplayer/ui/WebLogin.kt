package io.github.daulet123z.musicplayer.ui

import kotlinx.coroutines.withContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.NonCancellable
import android.webkit.RenderProcessGoneDetail
import android.annotation.SuppressLint
import android.net.Uri
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.WebResourceRequest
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
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/**
 * Вход на сайте площадки прямо в приложении.
 *
 * Пароль вводится на странице самой площадки (для YouTube Music — на странице
 * Google) — приложение его не видит. Когда вход выполнен, сайт кладёт в cookie
 * данные входа — то же, что на ПК копируют руками. Забираем их, передаём ядру и
 * сразу стираем cookie окна: дальше вход живёт только в зашифрованном хранилище.
 */
class LoginSite(
    val source: String,
    val title: String,
    val startUrl: String,
    /** Данные входа, если он уже выполнен; page — страница, которая сейчас открыта. */
    val read: (page: Uri) -> String?,
    /** Свой текст ошибки, если у ядра он про копирование cookie на ПК. */
    val failure: String? = null,
    /** Сайты, где пользователю делать нечего: страница ещё сама переходит ко входу. */
    val passing: Set<String> = emptySet(),
)

val LOGIN_SITES = listOf(
    LoginSite(
        source = "ytmusic", title = "Вход в YouTube Music",
        // Тот же адрес, что у кнопки «Войти» на music.youtube.com: Google → YouTube → YouTube Music.
        startUrl = "https://accounts.google.com/ServiceLogin?ltmpl=music&service=youtube&continue=" + Uri.encode(
            "https://www.youtube.com/signin?action_handle_signin=true&next=" + Uri.encode("https://music.youtube.com/")),
        read = ::youTubeCookie,
        failure = "YouTube Music не подтвердил вход. Проверь интернет и войди ещё раз",
    ),
    LoginSite(
        source = "soundcloud", title = "Вход в SoundCloud",
        startUrl = "https://soundcloud.com/signin",
        read = { soundCloudTokens() },
        passing = setOf("soundcloud.com", "m.soundcloud.com"),  // несколько секунд — почти пустая страница
    ),
    LoginSite(
        source = "spotify", title = "Вход в Spotify",
        startUrl = "https://accounts.spotify.com/login?continue=" + Uri.encode("https://open.spotify.com/"),
        read = ::spotifyCookie,
    ),
).associateBy { it.source }

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebLogin(site: LoginSite, onDone: (List<Account>) -> Unit, onCancel: () -> Unit) {
    var status by remember { mutableStateOf("") }
    var host by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var web by remember { mutableStateOf<WebView?>(null) }
    // Начатую проверку входа не прервать. Ушли на другую вкладку — пусть закончится как обычно,
    // нажали «Отмена» — после неё сразу выходим из аккаунта.
    val cancelled = remember { booleanArrayOf(false) }
    val cancel = { cancelled[0] = true; onCancel() }
    BackHandler { web?.takeIf { it.canGoBack() && !busy }?.goBack() ?: cancel() }
    DisposableEffect(Unit) { onDispose { clearWebSession() } }
    // Сайты — одностраничные приложения: после входа страница может не перезагрузиться,
    // поэтому cookie проверяем раз в секунду.
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000)
            val view = web ?: continue
            val page = Uri.parse(view.url ?: continue)
            host = page.host.orEmpty()
            if (page.host == "accounts.google.com" && page.path.orEmpty().contains("/rejected")) {
                status = "Google не разрешил вход в этом окне. Вернись назад и подключи через QR с ПК"
                continue
            }
            val login = site.read(page) ?: continue
            busy = true
            status = "Вход выполнен, проверяю…"
            try {
                withContext(NonCancellable) {
                    val before = Core.accounts().any { it.source == site.source && it.connected }
                    val accounts = Core.login(site.source, login)
                    if (cancelled[0] && !before) Core.logout(site.source) else onDone(accounts)
                }
                return@LaunchedEffect
            } catch (err: CancellationException) {
                throw err
            } catch (err: Exception) {
                currentCoroutineContext().ensureActive()   // окна уже нет — трогать нечего
                status = site.failure ?: err.message ?: "Не получилось войти"
                clearWebSession { view.loadUrl(site.startUrl) }
                busy = false
            }
        }
    }
    Column(Modifier.fillMaxSize().background(Palette.Bg).windowInsetsPadding(WindowInsets.safeDrawing)) {
        Row(Modifier.fillMaxWidth().padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = cancel) { Icon(AppIcons.Clear, "Отмена", tint = Palette.Text) }
            Column(Modifier.weight(1f)) {
                // Адрес виден всегда: перед вводом пароля можно убедиться, чья это страница.
                Text(if (host.isEmpty()) site.title else "${site.title} · $host", color = Palette.Text, fontSize = 15.sp)
                Text(status.ifEmpty { if (host.isEmpty() || host in site.passing) "Открываю страницу, подожди немного…" else "Пароль вводится на сайте — приложение его не видит" },
                     color = if (status.isEmpty()) Palette.Text2 else Palette.Text, fontSize = 12.sp)
            }
            if (busy) CircularProgressIndicator(color = Palette.Text2, strokeWidth = 2.dp, modifier = Modifier.padding(12.dp))
        }
        Box(Modifier.fillMaxSize()) {
            AndroidView(factory = { context ->
                WebView(context).apply {
                    // Без явного размера окно сообщает сайту нулевую высоту: страница «во весь
                    // экран» (Spotify) схлопывается и остаётся пустой, хотя загружена.
                    layoutParams = ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                    settings.javaScriptEnabled = true  // сайты без JS не работают
                    settings.domStorageEnabled = true
                    webViewClient = object : WebViewClient() {
                        // Обычные ссылки — здесь же; «открыть в приложении» (intent://, market://) не нужны.
                        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                            onCancel()   // страница упала; не ответить true — закрылось бы всё приложение
                            return true
                        }

                        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) =
                            request.url.scheme != "https"
                    }
                    CookieManager.getInstance().setAcceptCookie(true)
                    // Начать с чистого листа. Стирание идёт в фоне — страницу открываем после него.
                    clearWebSession { loadUrl(site.startUrl) }
                    web = this
                }
            }, onRelease = { it.destroy() }, modifier = Modifier.fillMaxSize())
        }
    }
}

/** Вход Google закончен, когда нас вернуло на music.youtube.com и подпись входа уже в cookie. */
private fun youTubeCookie(page: Uri): String? {
    if (page.scheme != "https" || page.host != "music.youtube.com") return null
    val cookie = CookieManager.getInstance().getCookie("https://music.youtube.com") ?: return null
    val names = cookiesAt("https://music.youtube.com").filterValues { it.isNotBlank() }.keys
    return cookie.takeIf { "__Secure-3PAPISID" in names && "__Secure-3PSID" in names }
}

/** sp_dc сайт ставит только вошедшим; берём ровно то, по чему он узнаёт аккаунт. */
private fun spotifyCookie(page: Uri): String? {
    if (page.scheme != "https" || page.host?.endsWith("spotify.com") != true) return null
    val cookies = cookiesAt("https://open.spotify.com")
    val login = cookies["sp_dc"]?.takeIf { it.isNotBlank() } ?: return null
    return listOfNotNull("sp_dc=$login", cookies["sp_key"]?.takeIf { it.isNotBlank() }?.let { "sp_key=$it" }).joinToString("; ")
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

private fun clearWebSession(then: () -> Unit = {}) {
    WebStorage.getInstance().deleteAllData()
    CookieManager.getInstance().removeAllCookies {
        CookieManager.getInstance().flush()
        then()
    }
}
