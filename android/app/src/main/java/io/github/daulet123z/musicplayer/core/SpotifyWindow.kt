package io.github.daulet123z.musicplayer.core

import java.util.concurrent.TimeoutException
import android.webkit.RenderProcessGoneDetail
import android.annotation.SuppressLint
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.ProfileStore
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.util.UUID
import java.util.concurrent.CompletableFuture
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit

/**
 * Невидимое окно с сайтом Spotify — им читаем плейлисты (player/spotify_page.py,
 * класс PhonePage; там же — что именно делает скрипт на странице).
 *
 * Функции зовёт Python из фонового потока и ждёт ответа; само окно, как любой
 * WebView, живёт в главном. Cookie входа лежат в отдельном профиле окна и
 * стираются, как только работа закончена: дальше вход — только в шифрованном хранилище.
 */
class SpotifyWindow(context: Context) {
    private val context = context.applicationContext
    private val main = Handler(Looper.getMainLooper())
    private var web: WebView? = null
    private var cookieJar: CookieManager? = null
    private val answers = ConcurrentHashMap<String, CompletableFuture<String>>()

    /** cookies — JSON {имя: значение}; script — выполнить раньше скриптов сайта; blocked — адреса, которые не грузить. */
    @SuppressLint("SetJavaScriptEnabled")
    fun start(cookies: String, script: String, blocked: String) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT))
            throw IllegalStateException("Обнови «Android System WebView» в Google Play — без этого Spotify не подключить")
        val block = Regex(blocked)
        val ready = CompletableFuture<Unit>()
        onMain(ready) {
            val view = WebView(context)
            web = view
            // Свой профиль: окно входа на другую площадку стирает общие cookie, и наоборот.
            val jar = if (WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) {
                val profile = ProfileStore.getInstance().getOrCreateProfile(PROFILE)
                WebViewCompat.setProfile(view, PROFILE)
                profile.cookieManager
            } else CookieManager.getInstance()
            cookieJar = jar
            view.settings.run {
                javaScriptEnabled = true
                domStorageEnabled = true
                blockNetworkImage = true
                mediaPlaybackRequiresUserGesture = true  // музыку это окно не играет никогда
                cacheMode = WebSettings.LOAD_DEFAULT
                // «Версия для ПК», как в меню Chrome: на телефоне сайт показывает урезанный плеер.
                useWideViewPort = true
                userAgentString = desktop(userAgentString)
            }
            // Окно никуда не добавлено, размер задаём сами: по нему сайт решает, показывать ли медиатеку.
            val density = context.resources.displayMetrics.density
            val width = (1280 * density).toInt()
            val height = (900 * density).toInt()
            view.layoutParams = ViewGroup.LayoutParams(width, height)
            view.measure(View.MeasureSpec.makeMeasureSpec(width, View.MeasureSpec.EXACTLY),
                         View.MeasureSpec.makeMeasureSpec(height, View.MeasureSpec.EXACTLY))
            view.layout(0, 0, width, height)
            view.addJavascriptInterface(Bridge(), "MusicPlayerBridge")
            WebViewCompat.addDocumentStartJavaScript(view, script, setOf(SITE))
            view.webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = request.url.scheme != "https"

                /** Страница упала или её закрыла система. Не ответить true — закрылось бы всё приложение. */
                override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                    if (web === view) web = null
                    view.destroy()
                    answers.values.forEach { it.complete("") }
                    return true
                }

                override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                    if (!request.isForMainFrame && block.containsMatchIn(request.url.toString()))
                        WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), ByteArrayInputStream(ByteArray(0)))
                    else null
            }
            jar.setAcceptCookie(true)
            jar.removeAllCookies {
                val all = JSONObject(cookies)
                all.keys().forEach { name ->
                    jar.setCookie(SITE, "$name=${all.getString(name)}; Domain=.spotify.com; Path=/; Secure")
                }
                ready.complete(Unit)
            }
        }
        try {
            ready.get(20, TimeUnit.SECONDS)
        } catch (_: TimeoutException) {
            throw IllegalStateException("Окно Spotify не открылось. Попробуй ещё раз")
        }
    }

    fun open(url: String) {
        val done = CompletableFuture<Unit>()
        onMain(done) { web?.loadUrl(url); done.complete(Unit) }
        done.get(10, TimeUnit.SECONDS)
    }

    /** Выполнить code на странице (обещание — дождаться) и вернуть JSON; "" — не вышло или долго. */
    fun run(code: String, timeoutMs: Int): String {
        val id = UUID.randomUUID().toString()
        val answer = CompletableFuture<String>()
        answers[id] = answer
        main.post {
            val view = web
            if (view == null) answer.completeExceptionally(IllegalStateException("Окно Spotify закрылось"))
            else view.evaluateJavascript(
                "Promise.resolve().then(() => ($code)).then(v => MusicPlayerBridge.done('$id', JSON.stringify(v) || ''), " +
                    "() => MusicPlayerBridge.done('$id', ''));0", null)
        }
        return try {
            answer.get(timeoutMs.toLong(), TimeUnit.MILLISECONDS)
        } catch (_: TimeoutException) {
            ""
        } finally {
            answers.remove(id)
        }
    }

    /** Нынешние cookie сайта — JSON {имя: значение}. */
    fun cookies(): String {
        val text = CompletableFuture<String>()
        onMain(text) { text.complete(cookieJar?.getCookie(SITE).orEmpty()) }
        val all = JSONObject()
        text.get(10, TimeUnit.SECONDS).split(";").map { it.trim().split("=", limit = 2) }
            .filter { it.size == 2 }.forEach { all.put(it[0], it[1]) }
        return all.toString()
    }

    /** Закрыть окно и забыть вход. Можно звать сколько угодно раз. */
    fun close() {
        answers.values.forEach { it.complete("") }
        val done = CompletableFuture<Unit>()
        onMain(done) {
            val view = web
            web = null
            view?.run { stopLoading(); destroy() }
            val jar = cookieJar
            cookieJar = null
            if (jar == null) done.complete(Unit) else jar.removeAllCookies { jar.flush(); done.complete(Unit) }
        }
        runCatching { done.get(10, TimeUnit.SECONDS) }
    }

    private fun <T> onMain(result: CompletableFuture<T>, block: () -> Unit) {
        main.post { try { block() } catch (err: Throwable) { result.completeExceptionally(err) } }
    }

    private inner class Bridge {
        @JavascriptInterface
        fun done(id: String, text: String) { answers[id]?.complete(text) }
    }

    private companion object {
        const val SITE = "https://open.spotify.com"
        const val PROFILE = "spotify"

        /** То же, что присылает Chrome на Android с включённой «Версией для ПК». */
        fun desktop(agent: String): String {
            val version = Regex("""Chrome/(\d+)""").find(agent)?.groupValues?.get(1) ?: "140"
            return "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/$version.0.0.0 Safari/537.36"
        }
    }
}
