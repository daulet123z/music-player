package io.github.daulet123z.musicplayer.core

import android.content.Context
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Последняя ошибка — для «Сообщить о проблеме». Лежит только на телефоне;
 * уходит, лишь если человек сам отправит сообщение, и он её при этом видит.
 */
object LastError {
    private const val KEEP_MS = 7 * 24 * 3600_000L  // старше недели — уже не про эту проблему
    private val LINK = Regex("""\w+://\S+""")
    private var installed = false

    private fun prefs(context: Context) = context.getSharedPreferences("last_error", Context.MODE_PRIVATE)

    /** Запоминать падения приложения. Само падение обрабатывает система, как обычно. */
    fun install(context: Context) {
        if (installed) return
        installed = true
        val app = context.applicationContext
        val system = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, err ->
            runCatching { save(app, "Вылет", err) }
            system?.uncaughtException(thread, err)
        }
    }

    fun save(context: Context, what: String, err: Throwable) {
        val causes = generateSequence(err) { it.cause }.take(4)
            .joinToString(" ← ") { "${it.javaClass.simpleName}: ${it.message.orEmpty().take(200)}" }
        val where = err.stackTrace.firstOrNull { it.className.startsWith("io.github.daulet123z") }
            ?.let { " (${it.fileName}:${it.lineNumber})" }.orEmpty()
        // Ссылки вырезаем: в адресах YouTube бывает IP-адрес человека.
        val text = "$what: $causes$where".replace(LINK, "<ссылка>").take(700)
        // commit, а не apply: при вылете процесс закроется раньше, чем запишется в фоне.
        prefs(context).edit().putString("text", text).putLong("time", System.currentTimeMillis()).commit()
    }

    /** «23.12 01:10 Вылет: …»; пусто — за неделю ошибок не было. */
    fun read(context: Context): String {
        val saved = prefs(context)
        val time = saved.getLong("time", 0)
        val text = saved.getString("text", null) ?: return ""
        if (System.currentTimeMillis() - time > KEEP_MS) return ""
        return SimpleDateFormat("dd.MM HH:mm", Locale.getDefault()).format(Date(time)) + " " + text
    }
}
