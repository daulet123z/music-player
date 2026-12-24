package io.github.daulet123z.musicplayer.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import coil3.compose.AsyncImage
import io.github.daulet123z.musicplayer.core.Track

/** Обложка; пока грузится или её нет — серый квадрат с нотой. */
@Composable
fun Cover(address: String, size: Dp, corner: Dp = 4.dp, modifier: Modifier = Modifier) {
    val url = if (size <= 132.dp) smallCover(address) else address
    Box(
        modifier.size(size).clip(RoundedCornerShape(corner)).background(Palette.Surface),
        contentAlignment = Alignment.Center,
    ) {
        Icon(AppIcons.Music, null, tint = Palette.Text3, modifier = Modifier.size(size / 2.5f))
        if (url.isNotEmpty()) {
            AsyncImage(url, null, contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize())
        }
    }
}

/** Обложка Spotify приходит 640×640 — для строк списка берём 300×300: их бывает под тысячу. */
private fun smallCover(url: String) = url.replace("/ab67616d0000b273", "/ab67616d00001e02")

private val YOUTUBE_FRAME = Regex("""^https?://i\.ytimg\.com/vi(?:_webp)?/([\w-]+)/""")
private val GOOGLE_SIZE = Regex("""=w\d+-h\d+""")

/** Адреса крупной обложки, от лучшей к запасной: 1280×720 есть не у каждого видео. */
fun bigCovers(url: String): List<String> {
    val frame = YOUTUBE_FRAME.find(url)
    return when {
        url.isEmpty() -> emptyList()
        frame != null -> frame.groupValues[1].let { id ->
            listOf("https://i.ytimg.com/vi/$id/hq720.jpg", "https://i.ytimg.com/vi/$id/sddefault.jpg", url)
        }
        GOOGLE_SIZE.containsMatchIn(url) -> listOf(url.replaceFirst(GOOGLE_SIZE, "=w1200-h1200"), url)
        else -> listOf(url)
    }
}

/**
 * Большая обложка, как в YouTube Music: картинка целиком, у широкой сверху и
 * снизу чёрное. Пока грузится крупная — видна маленькая из списка.
 */
@Composable
fun BigCover(url: String, modifier: Modifier = Modifier) {
    val urls = remember(url) { bigCovers(url) }
    var step by remember(url) { mutableIntStateOf(0) }
    Box(modifier.background(Color.Black), contentAlignment = Alignment.Center) {
        if (urls.isEmpty()) Icon(AppIcons.Music, null, tint = Palette.Text3, modifier = Modifier.size(96.dp))
        else {
            AsyncImage(url, null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
            AsyncImage(urls[step], null, contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize(),
                       onError = { if (step < urls.lastIndex) step++ })
        }
    }
}

/** Строка трека в списке: обложка, название, исполнитель, длительность. */
@Composable
fun TrackRow(track: Track, current: Boolean, onLongClick: () -> Unit = { TrackMenu.open(track) }, onClick: () -> Unit) {
    // Долгое нажатие — меню трека: в плейлист, следующей, нравится…
    Row(
        Modifier.fillMaxWidth().combinedClickable(onLongClick = onLongClick, onClick = onClick)
            .background(if (current) Palette.Selected else Palette.Bg)
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cover(track.thumbnail, 48.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(track.title, color = Palette.Text, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(track.artist, color = Palette.Text2, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        DownloadMark(track)
        track.duration?.let {
            Spacer(Modifier.width(8.dp))
            Text(formatTime(it), color = Palette.Text2, fontSize = 13.sp)
        }
    }
}

/** Заголовок экрана — крупно, как на ПК. */
@Composable
fun ScreenTitle(text: String) {
    Text(text, color = Palette.Text, fontSize = 26.sp, fontWeight = FontWeight.Bold,
         modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 8.dp))
}

/** Пустой экран: значок и пара строк пояснения. */
@Composable
fun EmptyState(icon: ImageVector, title: String, text: String, modifier: Modifier = Modifier) {
    Column(modifier.fillMaxSize().padding(32.dp), verticalArrangement = Arrangement.Center,
           horizontalAlignment = Alignment.CenterHorizontally) {
        Icon(icon, null, tint = Palette.Text3, modifier = Modifier.size(56.dp))
        Spacer(Modifier.height(16.dp))
        Text(title, color = Palette.Text, fontSize = 18.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center)
        Spacer(Modifier.height(6.dp))
        Text(text, color = Palette.Text2, fontSize = 14.sp, textAlign = TextAlign.Center)
    }
}

fun formatTime(seconds: Double): String {
    val s = seconds.toInt()
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s / 60 % 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}
