package io.github.daulet123z.musicplayer.core

import java.io.File
import android.content.Context
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

/**
 * Ядро приложения: всё, что умеет общий с ПК код на Python (python/core.py).
 *
 * Все функции — suspend и выполняются в фоновом потоке: сеть и база не
 * тормозят экран. Ошибка площадки приходит исключением CoreError с текстом,
 * который можно показать пользователю как есть.
 */
object Core {
    private lateinit var py: PyObject

    private val startLock = Mutex()

    /**
     * Запустить Python, открыть базу и хранилище, восстановить входы.
     * Зовут и экран, и сервис воспроизведения (его система может поднять
     * сама, без экрана) — второй вызов просто ждёт первый.
     */
    suspend fun start(context: Context): List<Account> = startLock.withLock {
        call {
            if (!Python.isStarted()) {
                // Приложение могли закрыть, пока было открыто окно площадки, — cookie входа остались бы на диске.
                // Здесь ещё ни одного окна нет, а нужны они только на время работы.
                File(context.applicationInfo.dataDir, "app_webview").deleteRecursively()
                Python.start(AndroidPlatform(context.applicationContext))
            }
            py = Python.getInstance().getModule("core")
            accounts(py.callAttr("start", context.filesDir.absolutePath, KeystoreCipher(), null, SpotifyWindow(context)).toString())
        }
    }

    // --- Поиск и просмотр ----------------------------------------------------

    suspend fun search(source: String, query: String): List<Track> =
        call { Track.list(py.callAttr("search", source, query).toString()) }

    suspend fun searchCollections(source: String, query: String): List<BrowseItem> =
        call { JSONArray(py.callAttr("search_collections", source, query).toString()).objects { BrowseItem.from(it as JSONObject) } }

    /** Фильтры поиска площадки: (вид, название кнопки). */
    suspend fun searchKinds(source: String): List<Pair<String, String>> = call {
        JSONArray(py.callAttr("search_kinds", source).toString()).objects { k -> (k as JSONArray).let { it.getString(0) to it.getString(1) } }
    }

    /** Поиск с фильтром: песни или карточки — смотря по виду. */
    suspend fun searchKind(source: String, query: String, kind: String): Pair<List<Track>, List<BrowseItem>> = call {
        val o = JSONObject(py.callAttr("search_kind", source, query, kind).toString())
        Track.list(o.getJSONArray("tracks").toString()) to o.getJSONArray("items").objects { BrowseItem.from(it as JSONObject) }
    }

    /** Прошлая главная — сразу, без сети; null — ещё не загружали. */
    suspend fun homeSaved(source: String): HomePage? = call {
        py.callAttr("home_saved", source).toString().takeIf { it != "null" }?.let { HomePage.from(JSONObject(it)) }
    }

    /** Главная из сети. chip — параметр кнопки настроения. */
    suspend fun home(source: String, chip: String = ""): HomePage =
        call { HomePage.from(JSONObject(py.callAttr("home", source, chip).toString())) }

    suspend fun playlist(source: String, ref: String): RemotePlaylist = call {
        val o = JSONObject(py.callAttr("get_playlist", source, ref).toString())
        RemotePlaylist(o.getString("source"), o.getString("id"), o.getString("title"),
                       Track.list(o.getJSONArray("tracks").toString()), o.optInt("skipped"), o.optBoolean("saved"))
    }

    /** Чужой плейлист или альбом — в свою библиотеку. */
    suspend fun addToLibrary(playlist: RemotePlaylist): ImportResult =
        call { importResult(py.callAttr("add_to_library", playlist.source, playlist.id).toString()) }

    suspend fun artist(source: String, id: String, name: String = ""): ArtistPage = call {
        val o = JSONObject(py.callAttr("get_artist", source, id, name).toString())
        ArtistPage(
            o.getString("source"), o.getString("id"), o.getString("name"), o.optString("thumbnail"),
            o.optString("about"), o.optString("kind"), o.optString("radio_id"),
            o.getJSONArray("sections").objects { s ->
                s as JSONObject
                ArtistSection(s.getString("title"), Track.list(s.getJSONArray("tracks").toString()),
                              s.getJSONArray("items").objects { BrowseItem.from(it as JSONObject) })
            },
        )
    }

    suspend fun radio(track: Track): List<Track> =
        call { Track.list(py.callAttr("radio", track.toJson().toString()).toString()) }

    suspend fun artistRadio(source: String, id: String, name: String = ""): List<Track> =
        call { Track.list(py.callAttr("artist_radio", source, id, name).toString()) }

    /** Похожие на трек — для автоплея. */
    suspend fun related(track: Track): List<Track> =
        call { Track.list(py.callAttr("related", track.toJson().toString()).toString()) }

    // --- Воспроизведение -----------------------------------------------------

    suspend fun resolve(track: Track): Stream = call {
        val o = JSONObject(py.callAttr("resolve", track.toJson().toString()).toString())
        val h = o.getJSONObject("headers")
        Stream(o.getString("uri"), h.keys().asSequence().associateWith { h.getString(it) }, o.getBoolean("offline"))
    }

    /** Картинка клипа (без звука). Есть только у треков с hasVideo. */
    suspend fun resolveVideo(track: Track): Stream = call {
        val o = JSONObject(py.callAttr("resolve_video", track.toJson().toString()).toString())
        val h = o.getJSONObject("headers")
        Stream(o.getString("uri"), h.keys().asSequence().associateWith { h.getString(it) }, false)
    }

    /** Страница трека на площадке ("" — нет) — открыть в её приложении. */
    suspend fun trackUrl(track: Track): String = call { py.callAttr("track_url", track.toJson().toString()).toString() }

    /** Из чего выбрать запись для песни Spotify; второе — «площадка:id» той, что играет сейчас ("" — нет). */
    suspend fun recordings(track: Track, query: String): Pair<List<Track>, String> = call {
        val o = JSONObject(py.callAttr("recordings", track.toJson().toString(), query).toString())
        Track.list(o.getJSONArray("tracks").toString()) to o.getString("current")
    }

    suspend fun chooseRecording(track: Track, chosen: Track) =
        call { py.callAttr("choose_recording", track.toJson().toString(), chosen.toJson().toString()); Unit }

    /** Ссылка протухла — следующий resolve возьмёт свежую. */
    suspend fun forget(track: Track) = call { py.callAttr("forget", track.toJson().toString()); Unit }

    // --- Тексты --------------------------------------------------------------

    /** null — у песни текста нет. */
    suspend fun lyrics(track: Track): Lyrics? = call {
        val text = py.callAttr("lyrics", track.toJson().toString()).toString()
        if (text == "null") null else JSONObject(text).let { o ->
            Lyrics(
                o.getJSONArray("lines").objects { (it as JSONArray).let { l -> LyricLine(if (l.isNull(0)) null else l.getDouble(0), l.optString(1)) } },
                o.getBoolean("synced"), o.optString("source"), o.optDouble("shift", 0.0),
            )
        }
    }

    suspend fun setLyricsShift(track: Track, shift: Double) =
        call { py.callAttr("set_lyrics_shift", track.toJson().toString(), shift); Unit }

    // --- Библиотека ----------------------------------------------------------

    suspend fun liked(): List<Track> = call { Track.list(py.callAttr("liked").toString()) }

    suspend fun isLiked(track: Track): Boolean = call { py.callAttr("is_liked", track.toJson().toString()).toBoolean() }

    suspend fun setLiked(track: Track, liked: Boolean) =
        call { py.callAttr("set_liked", track.toJson().toString(), liked); Unit }

    /** Песню послушали, а не пролистнули — в историю. */
    suspend fun addPlay(track: Track) = call { py.callAttr("add_play", track.toJson().toString()); Unit }

    suspend fun playlists(): List<Playlist> = call {
        JSONArray(py.callAttr("playlists").toString()).objects { p ->
            p as JSONObject
            Playlist(p.getInt("id"), p.getString("name"), p.getInt("count"),
                     if (p.isNull("synced")) null else p.getString("synced"), p.optBoolean("remote"),
                     p.optBoolean("editable", true), p.optBoolean("pinned"), p.optString("cover"), p.optString("source"))
        }
    }

    suspend fun playlistTracks(id: Int): List<Track> = call { Track.list(py.callAttr("playlist_tracks", id).toString()) }

    suspend fun createPlaylist(name: String): Int = call { py.callAttr("create_playlist", name).toInt() }

    suspend fun addToPlaylist(id: Int, tracks: List<Track>) =
        call { py.callAttr("add_to_playlist", id, Track.listJson(tracks)); Unit }

    suspend fun renamePlaylist(id: Int, name: String) = call { py.callAttr("rename_playlist", id, name); Unit }

    /** Закреплённые идут в списке первыми. */
    suspend fun setPlaylistPinned(id: Int, pinned: Boolean) = call { py.callAttr("set_playlist_pinned", id, pinned); Unit }

    suspend fun deletePlaylist(id: Int) = call { py.callAttr("delete_playlist", id); Unit }

    /** row — номер строки: одна песня может стоять в плейлисте дважды. */
    suspend fun removeFromPlaylist(id: Int, row: Int, track: Track) = call {
        val key = JSONArray(listOf("${track.source}:${track.id}")).toString()  // плейлист мог обновиться — ядро сверит, та ли это песня
        py.callAttr("remove_from_playlist", id, "[$row]", key); Unit
    }

    /** Импорт плейлиста/альбома по ссылке (уже был — обновится, а не задвоится). */
    suspend fun importPlaylist(text: String): ImportResult = call { importResult(py.callAttr("import_playlist", text).toString()) }

    /** Импортированный плейлист — заново с площадки. */
    suspend fun refreshPlaylist(id: Int): ImportResult = call { importResult(py.callAttr("refresh_playlist", id).toString()) }

    /** Что открыть по тексту «Поделиться». */
    suspend fun openLink(text: String): Link = call {
        val o = JSONObject(py.callAttr("open_link", text).toString())
        Link(o.getString("kind"), o.getString("source"), o.getString("id"), o.optString("title"),
             if (o.isNull("track")) null else Track.from(o.getJSONObject("track")))
    }

    private fun importResult(text: String) = JSONObject(text).let {
        ImportResult(it.getInt("id"), it.getString("title"), it.getInt("count"), it.optInt("skipped"), it.optBoolean("created"))
    }

    // --- Скачанное ------------------------------------------------------------

    /** Скачать трек; onProgress (0..1) зовётся из фонового потока. Долго. */
    suspend fun download(track: Track, onProgress: (Double) -> Unit): Long = call {
        val listener = object : ProgressListener { override fun onProgress(fraction: Double) = onProgress(fraction) }
        JSONObject(py.callAttr("download", track.toJson().toString(), listener).toString()).getLong("size")
    }

    /** Скачанные треки (новые сверху) и сколько байт они занимают. */
    /** Открываются ли площадки на самом деле. Без связи ответ — через несколько секунд. */
    suspend fun online(): Boolean = call { py.callAttr("online").toBoolean() }

    suspend fun downloads(): Pair<List<Track>, Long> = call {
        val o = JSONObject(py.callAttr("downloads").toString())
        Track.list(o.getJSONArray("tracks").toString()) to o.getLong("size")
    }

    suspend fun downloadedKeys(): Set<String> = call {
        JSONArray(py.callAttr("downloaded_keys").toString()).objects { it as String }.toSet()
    }

    suspend fun deleteDownload(track: Track) = call { py.callAttr("delete_download", track.toJson().toString()); Unit }

    suspend fun deleteAllDownloads(): Int = call { py.callAttr("delete_all_downloads").toInt() }

    suspend fun saveQueue(tracks: List<Track>) = call { py.callAttr("save_queue", Track.listJson(tracks)); Unit }

    suspend fun loadQueue(): List<Track> = call { Track.list(py.callAttr("load_queue").toString()) }

    /** Значение настройки как JSON-текст ("null" — не задана). */
    suspend fun setting(key: String): String = call { py.callAttr("get_setting", key).toString() }

    suspend fun setSetting(key: String, valueJson: String) = call { py.callAttr("set_setting", key, valueJson); Unit }

    // --- Движок (yt-dlp) -----------------------------------------------------

    /** Версия yt-dlp, которой сейчас достаём звук. */
    suspend fun engineVersion(): String = call { JSONObject(py.callAttr("engine_info").toString()).getString("version") }

    /** Скачать свежий yt-dlp; ответ — (версия, обновился ли). */
    suspend fun updateEngine(): Pair<String, Boolean> = call {
        val o = JSONObject(py.callAttr("update_engine").toString())
        o.getString("version") to o.getBoolean("updated")
    }

    /** Новая версия приложения на GitHub; null — стоит самая свежая. force — проверить сейчас, а не раз в день. */
    suspend fun appUpdate(current: String, force: Boolean): AppUpdate? = call {
        val text = py.callAttr("app_update", current, force).toString()
        if (text == "null") null else JSONObject(text).let {
            AppUpdate(it.getString("version"), it.getString("url"), it.getString("notes"), it.getBoolean("remind"))
        }
    }

    /** Обращение автору плеера; photos — пути к сжатым JPEG. Не ушло — исключение с понятным текстом. */
    suspend fun sendReport(kind: String, text: String, contact: String, info: String, log: String, photos: List<String>) =
        call { py.callAttr("send_report", kind, text, contact, info, log, JSONArray(photos).toString()); Unit }

    /** Мои обращения; ask — сначала спросить сервер, что с ними стало (force — не ждать десяти минут). */
    suspend fun reports(ask: Boolean = false, force: Boolean = false): List<Report> = call {
        Report.list((if (ask) py.callAttr("check_reports", force) else py.callAttr("reports")).toString())
    }

    suspend fun reportsSeen() = call { py.callAttr("reports_seen"); Unit }

    suspend fun appUpdateLater(version: String) = call { py.callAttr("app_update_later", version); Unit }

    // --- Звук ----------------------------------------------------------------

    suspend fun soundSettings(): SoundConfig = call {
        val o = JSONObject(py.callAttr("sound_settings").toString())
        val presets = o.getJSONObject("presets")
        SoundConfig(
            o.getJSONArray("bands").objects { (it as Number).toInt() },
            o.getDouble("max_gain"),
            presets.keys().asSequence().associateWith { k -> presets.getJSONArray(k).objects { (it as Number).toDouble() } },
            eqState(o.getJSONObject("equalizer")),
            o.getBoolean("normalize"), o.getInt("crossfade"),
        )
    }

    /** Пресет (preset) или свои полосы (gains). */
    suspend fun setEqualizer(enabled: Boolean, preset: String = "", gains: List<Double>? = null): EqState = call {
        eqState(JSONObject(py.callAttr("set_equalizer", enabled, preset, gains?.let { JSONArray(it).toString() } ?: "").toString()))
    }

    private fun eqState(o: JSONObject) =
        EqState(o.getBoolean("enabled"), o.getJSONArray("gains").objects { (it as Number).toDouble() }, o.optString("preset"))

    // --- Аккаунты ------------------------------------------------------------

    suspend fun accounts(): List<Account> = call { accounts(py.callAttr("accounts").toString()) }

    suspend fun login(source: String, text: String): List<Account> = call { accounts(py.callAttr("login", source, text).toString()) }

    /** Вход из QR-кода, который показал плеер на ПК. */
    suspend fun importLogin(payload: String): List<Account> = call { accounts(py.callAttr("import_login", payload).toString()) }

    /** Аккаунты, доступные с этим входом (в браузере на ПК их бывает несколько). */
    suspend fun accountChoices(source: String): List<AccountChoice> = call {
        JSONArray(py.callAttr("account_choices", source).toString()).objects { c ->
            c as JSONObject
            AccountChoice(c.getString("id"), c.getString("label"), c.optBoolean("current"))
        }
    }

    suspend fun chooseAccount(source: String, id: String): List<Account> =
        call { accounts(py.callAttr("choose_account", source, id).toString()) }

    suspend fun logout(source: String): List<Account> = call { accounts(py.callAttr("logout", source).toString()) }

    suspend fun sync(source: String): SyncResult? = call {
        val o = JSONObject(py.callAttr("sync", source).toString())
        if (o.optBoolean("busy")) null
        else SyncResult(o.getInt("playlists"), o.getInt("failed"), o.getInt("created"), o.getInt("updated"), o.getInt("deleted"))
    }

    /**
     * Синхронизировать все подключённые аккаунты, синхронизированные раньше,
     * чем maxAge секунд назад (0 — все). Ответ — площадка и текст ошибки (пустой — обновилась).
     */
    suspend fun syncAll(maxAge: Double = 0.0): Map<String, String> = call {
        val report = JSONObject(py.callAttr("sync_all", maxAge).toString())
        report.keys().asSequence().associateWith {
            val one = report.getJSONObject(it)
            val failed = one.optInt("failed")
            one.optString("error").ifEmpty { if (failed > 0) "не загрузилось плейлистов: $failed" else "" }
        }
    }

    /** Проверка шифра телефона (записать, прочитать, удалить пробную запись). */
    suspend fun vaultSelfTest(): Boolean = call { JSONObject(py.callAttr("vault_selftest").toString()).getBoolean("ok") }

    private fun accounts(text: String): List<Account> = JSONArray(text).objects { a ->
        a as JSONObject
        Account(a.getString("source"), a.getString("title"), a.getString("account"), a.optString("warning"),
                a.optBoolean("syncing"), if (a.isNull("last_sync")) null else a.getDouble("last_sync"),
                a.optBoolean("can_switch"), a.optBoolean("dead"))
    }

    private suspend fun <T> call(block: () -> T): T = withContext(Dispatchers.IO) {
        try {
            block()
        } catch (err: com.chaquo.python.PyException) {
            throw CoreError(err.message?.substringAfter(": ")?.lines()?.first() ?: "Ошибка", err)
        }
    }
}

/** Прогресс скачивания из Python (core.download зовёт listener.onProgress). */
interface ProgressListener {
    fun onProgress(fraction: Double)
}

class CoreError(message: String, cause: Throwable) : Exception(message, cause)
