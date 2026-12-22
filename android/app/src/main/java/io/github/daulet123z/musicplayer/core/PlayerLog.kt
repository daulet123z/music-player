package io.github.daulet123z.musicplayer.core

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import kotlin.math.max

/**
 * Журнал для «Сообщить о проблеме»: последние строки, которые написал сам плеер.
 * Чужие приложения Android прочитать не даст, да нам и не нужно.
 */
object PlayerLog {
    private const val LINES = 200
    // Ошибки и предупреждения — любые, обычные сообщения — только свои (print из Python):
    // иначе всё забивает система строками про клавиатуру и окна.
    private val WHAT = arrayOf("python.stdout:I", "python.stderr:I", "*:W")

    // Ключей в журнале быть не должно, но на всякий случай вырезаем всё, что на них похоже,
    // а ещё ссылки (в адресах YouTube бывает IP-адрес человека), почту и сами IP.
    private val SECRETS = listOf(
        Regex("""\w+://\S+""") to "<ссылка>",
        Regex("""[\w.+-]+@[\w-]+\.[\w.]+""") to "<почта>",
        Regex("""(?i)(bearer|oauth|sapisidhash|cookie:?)\s+\S.*""") to "$1 <скрыто>",
        Regex("""\b\d{1,3}(\.\d{1,3}){3}\b""") to "<ip>",
        Regex("""[A-Za-z0-9_\-+/=%]{28,}""") to "<скрыто>",
    )

    fun redact(text: String): String = SECRETS.fold(text) { t, (what, with) -> t.replace(what, with) }

    suspend fun read(): String = withContext(Dispatchers.IO) {
        runCatching {
            val process = ProcessBuilder("logcat", "-d", "-v", "time", "-t", "$LINES", *WHAT).redirectErrorStream(true).start()
            redact(process.inputStream.bufferedReader().use { it.readText() }).takeLast(40_000).trim()
        }.getOrDefault("")
    }
}

/** Фото для обращения: сжатая копия в кэше. Заново записанный JPEG не несёт с собой место съёмки. */
object ReportPhotos {
    const val MAX = 5
    private const val SIDE = 1920

    private fun dir(context: Context) = File(context.cacheDir, "report").apply { mkdirs() }

    /** Путь к сжатой копии; null — это не картинка или она не открылась. */
    suspend fun add(context: Context, uri: Uri): String? = withContext(Dispatchers.IO) {
        runCatching {
            val bitmap = decode(context, uri)
            val file = File.createTempFile("photo", ".jpg", dir(context))
            file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.JPEG, 82, it) }
            bitmap.recycle()
            file.path
        }.getOrNull()
    }

    fun clear(context: Context) { dir(context).listFiles()?.forEach { it.delete() } }

    private fun decode(context: Context, uri: Uri): Bitmap {
        if (Build.VERSION.SDK_INT >= 28) {
            return ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
                val big = max(info.size.width, info.size.height)
                if (big > SIDE) decoder.setTargetSize(max(1, info.size.width * SIDE / big), max(1, info.size.height * SIDE / big))
                decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            }
        }
        val size = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        context.contentResolver.openInputStream(uri)!!.use { BitmapFactory.decodeStream(it, null, size) }
        val options = BitmapFactory.Options().apply { inSampleSize = max(1, (max(size.outWidth, size.outHeight) + SIDE - 1) / SIDE) }
        return context.contentResolver.openInputStream(uri)!!.use { BitmapFactory.decodeStream(it, null, options)!! }
    }
}
