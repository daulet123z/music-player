package io.github.daulet123z.musicplayer.core

import org.json.JSONArray
import org.json.JSONObject

/*
 * Модели — те же, что в player/sources/base.py на ПК. Ядро (python/core.py)
 * отдаёт их строкой JSON, здесь — разбор в обычные классы Kotlin.
 */

/** Трек. Ссылки на поток здесь нет: она протухает, её берут перед игрой (Core.resolve). */
data class Track(
    val source: String,
    val id: String,
    val title: String,
    val artist: String = "",
    val album: String = "",
    val duration: Double? = null,
    val kind: String = "song",
    val thumbnail: String = "",
    /** Исполнители со ссылкой на страницу: (имя, id на площадке). */
    val artists: List<Pair<String, String>> = emptyList(),
) {
    /** Есть ли клип: у «песен» с альбомов на YouTube вместо него неподвижная обложка. */
    val hasVideo get() = source == "ytmusic" && kind == "video"

    /** Исполнители для перехода на страницу; id "" — искать по имени (старые записи). */
    val artistLinks: List<Pair<String, String>>
        get() = artists.ifEmpty { artist.split(ARTIST_SEPARATORS).map { it.trim() }.filter { it.isNotEmpty() }.map { it to "" } }

    fun toJson(): JSONObject = JSONObject()
        .put("source", source).put("id", id).put("title", title).put("artist", artist)
        .put("album", album).put("duration", duration ?: JSONObject.NULL).put("kind", kind)
        .put("thumbnail", thumbnail)
        .put("artists", JSONArray(artists.map { JSONArray(listOf(it.first, it.second)) }))

    companion object {
        private val ARTIST_SEPARATORS = Regex(""",\s*|\s+&\s+|\s+(?:feat\.?|ft\.?|x)\s+""", RegexOption.IGNORE_CASE)

        fun from(o: JSONObject) = Track(
            source = o.getString("source"),
            id = o.getString("id"),
            title = o.getString("title"),
            artist = o.optString("artist"),
            album = o.optString("album"),
            duration = if (o.isNull("duration")) null else o.getDouble("duration"),
            kind = o.optString("kind", "song"),
            thumbnail = o.optString("thumbnail"),
            artists = o.optJSONArray("artists").objects { a -> (a as JSONArray).let { it.getString(0) to it.getString(1) } },
        )

        fun list(text: String): List<Track> = JSONArray(text).objects { from(it as JSONObject) }

        fun listJson(tracks: List<Track>): String = JSONArray(tracks.map { it.toJson() }).toString()
    }
}

/** Прямая ссылка на звук и заголовки, с которыми её можно качать. */
data class Stream(val uri: String, val headers: Map<String, String>, val offline: Boolean)

/** Карточка: альбом, плейлист или исполнитель. */
data class BrowseItem(val kind: String, val id: String, val title: String, val subtitle: String, val thumbnail: String,
                      /** Только у kind == "track" (на главной): сама песня. */
                      val track: Track? = null) {
    companion object {
        fun from(o: JSONObject) = BrowseItem(o.getString("kind"), o.getString("id"), o.getString("title"),
                                             o.optString("subtitle"), o.optString("thumbnail"),
                                             o.optJSONObject("track")?.let { Track.from(it) })
    }
}

/** Ряд главной страницы: «Послушать ещё раз» и карточки. */
data class HomeRow(val title: String, val items: List<BrowseItem>)

/**
 * Главная площадки. chips — кнопки настроений: (название, параметр для загрузки).
 * personal — для вошедшего; connected — вход сохранён (не personal — значит, больше не действует).
 * fresh — сохранённая, но ещё свежая: перезагружать рано.
 */
data class HomePage(val source: String, val rows: List<HomeRow>, val chips: List<Pair<String, String>>,
                    val personal: Boolean, val connected: Boolean, val fresh: Boolean) {
    companion object {
        fun from(o: JSONObject) = HomePage(
            o.getString("source"),
            o.getJSONArray("rows").objects { r ->
                r as JSONObject
                HomeRow(r.getString("title"), r.getJSONArray("items").objects { BrowseItem.from(it as JSONObject) })
            },
            o.optJSONArray("chips").objects { c -> (c as JSONArray).let { it.getString(0) to it.getString(1) } },
            o.optBoolean("personal"), o.optBoolean("connected"), o.optBoolean("fresh"),
        )
    }
}

/** saved — уже в библиотеке. */
data class RemotePlaylist(val source: String, val id: String, val title: String, val tracks: List<Track>, val skipped: Int,
                          val saved: Boolean = false)

data class ArtistSection(val title: String, val tracks: List<Track>, val items: List<BrowseItem>)

data class ArtistPage(
    val source: String, val id: String, val name: String, val thumbnail: String,
    val about: String, val kind: String, val radioId: String, val sections: List<ArtistSection>,
)

/** Строка текста песни; time — секунда начала (у несинхронного текста — 0). */
/** time — секунды от начала; null — текст без таймингов. */
data class LyricLine(val time: Double?, val text: String)

/** shift — сдвиг текста относительно звука, секунды (пользователь подгоняет сам). */
data class Lyrics(val lines: List<LyricLine>, val synced: Boolean, val source: String, val shift: Double)

/**
 * Плейлист в базе. synced — площадка, чей это плейлист аккаунта (его ведёт
 * площадка, при синхронизации он перезаписывается); remote — импортирован
 * по ссылке (можно обновить с площадки). Ни то ни другое — свой.
 * editable — можно добавлять и убирать песни: чужой плейлист, сохранённый
 * в аккаунт, площадка менять не даёт.
 */
data class Playlist(
    val id: Int, val name: String, val count: Int, val synced: String?,
    val remote: Boolean = false, val editable: Boolean = true,
    val pinned: Boolean = false, val cover: String = "",
    /** С какой площадки: и из аккаунта, и добавленный самим; "" — свой. */
    val source: String = "",
) {
    /** Свой — его можно переименовать, менять песни, удалить. */
    val own get() = synced == null
}

/** Что открыть по ссылке «Поделиться»: kind — track / playlist / artist. */
data class Link(val kind: String, val source: String, val id: String, val title: String, val track: Track?)

data class ImportResult(val id: Int, val title: String, val count: Int, val skipped: Int, val created: Boolean)

data class Account(
    val source: String, val title: String, val account: String,
    val warning: String, val syncing: Boolean, val lastSync: Double?,
    /** С этим входом может быть доступно несколько аккаунтов. */
    val canSwitch: Boolean = false,
    /** Вход сохранён, но площадка его больше не принимает. */
    val dead: Boolean = false,
) {
    val connected get() = account.isNotEmpty()
}

/** Один из аккаунтов, доступных с тем же входом. */
data class AccountChoice(val id: String, val label: String, val current: Boolean)

/** Эквалайзер: 10 полос (дБ), как на ПК; preset — имя пресета или «Свой». */
data class EqState(val enabled: Boolean, val gains: List<Double>, val preset: String)

/** Всё о звуке: полосы (Гц), пресеты, эквалайзер, выравнивание громкости, плавный переход (с). */
data class SoundConfig(
    val bands: List<Int>, val maxGain: Double, val presets: Map<String, List<Double>>,
    val eq: EqState, val normalize: Boolean, val crossfade: Int,
)

data class SyncResult(val playlists: Int, val failed: Int, val created: Int, val updated: Int, val deleted: Int)

internal fun <T> JSONArray?.objects(convert: (Any) -> T): List<T> =
    if (this == null) emptyList() else (0 until length()).map { convert(get(it)) }

/** Вышла новая версия приложения. remind — показать окно само (не нажимали «Позже» недавно). */
data class AppUpdate(val version: String, val url: String, val notes: String, val remind: Boolean)

/** Моё обращение к автору плеера. news — чего я ещё не видел: перешло дальше или пришёл ответ. */
data class Report(val id: Int, val kind: String, val text: String, val created: Double, val status: String,
                  val answers: List<String>, val news: List<String>) {
    companion object {
        fun list(text: String): List<Report> = JSONArray(text).objects {
            it as JSONObject
            Report(it.getInt("id"), it.getString("kind"), it.getString("text"), it.getDouble("created"), it.getString("status"),
                   it.optJSONArray("answers").objects { a -> a as String }, it.optJSONArray("news").objects { n -> n as String })
        }
    }
}
