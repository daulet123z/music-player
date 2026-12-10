package io.github.daulet123z.musicplayer.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import kotlinx.coroutines.launch

/** Мини-плеер над навигацией. Нажатие или свайп вверх — полноэкранный плеер. */
@Composable
fun MiniPlayer(track: Track, onOpen: () -> Unit) {
    val duration = track.duration ?: 0.0
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)
            .clip(androidx.compose.foundation.shape.RoundedCornerShape(10.dp)).background(Palette.Surface)
            .clickable(onClick = onOpen)
            .pointerInput(Unit) { detectVerticalDragGestures { _, drag -> if (drag < -20) onOpen() } },
    ) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(track.thumbnail, 44.dp)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(track.title, color = Palette.Text, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(track.artist, color = Palette.Text2, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            IconButton(onClick = { NowPlaying.playing = !NowPlaying.playing }) {
                Icon(if (NowPlaying.playing) AppIcons.Pause else AppIcons.Play, "Пауза", tint = Palette.Text)
            }
            IconButton(onClick = NowPlaying::next) { Icon(AppIcons.Next, "Следующий", tint = Palette.Text) }
        }
        // тонкая полоска прогресса по нижнему краю
        val fraction = if (duration > 0) (NowPlaying.position / duration).toFloat().coerceIn(0f, 1f) else 0f
        Box(Modifier.fillMaxWidth().height(2.dp).background(Palette.Track)) {
            Box(Modifier.fillMaxWidth(fraction).height(2.dp).background(Palette.Text))
        }
    }
}

/** Полноэкранный плеер. Закрыть: стрелка вниз, свайп вниз или «Назад». */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FullPlayer(onClose: () -> Unit) {
    val track = NowPlaying.track ?: return onClose()
    val scope = rememberCoroutineScope()
    var liked by remember(track) { mutableStateOf(false) }
    LaunchedEffect(track) { liked = Core.isLiked(track) }
    var dragged by remember { mutableFloatStateOf(0f) }
    val duration = track.duration ?: 0.0

    Column(
        Modifier.fillMaxSize().background(Palette.Bg)
            .pointerInput(Unit) {
                detectVerticalDragGestures(
                    onDragStart = { dragged = 0f },
                    onVerticalDrag = { _, drag -> dragged += drag; if (dragged > 200) { dragged = 0f; onClose() } },
                )
            }
            .windowInsetsPadding(WindowInsets.safeDrawing)
            .padding(horizontal = 24.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = onClose) { Icon(AppIcons.Collapse, "Свернуть", tint = Palette.Text, modifier = Modifier.size(32.dp)) }
            Text("Сейчас играет", color = Palette.Text2, fontSize = 14.sp, modifier = Modifier.weight(1f).padding(start = 8.dp))
        }
        Spacer(Modifier.weight(1f))
        Cover(track.thumbnail, 0.dp, corner = 8.dp, modifier = Modifier.fillMaxWidth().aspectRatio(1f))
        Spacer(Modifier.weight(1f))
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(track.title, color = Palette.Text, fontSize = 22.sp, fontWeight = FontWeight.Bold,
                     maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(track.artist, color = Palette.Text2, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            IconButton(onClick = {
                val value = !liked
                liked = value
                scope.launch { Core.setLiked(track, value) }  // лайк настоящий — в базе, как на ПК
            }) {
                Icon(if (liked) AppIcons.HeartFilled else AppIcons.Heart, "Нравится",
                     tint = if (liked) Palette.Like else Palette.Text, modifier = Modifier.size(28.dp))
            }
        }
        Spacer(Modifier.height(12.dp))
        Slider(
            value = NowPlaying.position.toFloat(),
            onValueChange = { NowPlaying.position = it.toDouble() },
            valueRange = 0f..duration.toFloat().coerceAtLeast(1f),
            colors = SliderDefaults.colors(thumbColor = Palette.Text, activeTrackColor = Palette.Accent,
                                           inactiveTrackColor = Palette.Track),
        )
        Row {
            Text(formatTime(NowPlaying.position), color = Palette.Text2, fontSize = 12.sp, modifier = Modifier.weight(1f))
            Text(if (duration > 0) formatTime(duration) else "", color = Palette.Text2, fontSize = 12.sp)
        }
        Spacer(Modifier.height(16.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly, verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = NowPlaying::previous, modifier = Modifier.size(56.dp)) {
                Icon(AppIcons.Previous, "Предыдущий", tint = Palette.Text, modifier = Modifier.size(36.dp))
            }
            Box(Modifier.size(72.dp).clip(CircleShape).background(Palette.Text)
                    .clickable { NowPlaying.playing = !NowPlaying.playing },
                contentAlignment = Alignment.Center) {
                Icon(if (NowPlaying.playing) AppIcons.Pause else AppIcons.Play, "Играть", tint = Palette.Bg, modifier = Modifier.size(40.dp))
            }
            IconButton(onClick = NowPlaying::next, modifier = Modifier.size(56.dp)) {
                Icon(AppIcons.Next, "Следующий", tint = Palette.Text, modifier = Modifier.size(36.dp))
            }
        }
        Spacer(Modifier.height(12.dp))
        Text("Звук появится на следующем этапе", color = Palette.Text3, fontSize = 12.sp,
             modifier = Modifier.align(Alignment.CenterHorizontally))
        Spacer(Modifier.weight(0.5f))
    }
}
