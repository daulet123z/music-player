package io.github.daulet123z.musicplayer.ui

import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.offset
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.unit.IntOffset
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.media3.common.Player
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import kotlinx.coroutines.launch

/** Кнопка «играть/пауза»; пока грузится — крутилка вместо значка. */
@Composable
private fun PlayIcon(size: androidx.compose.ui.unit.Dp, tint: androidx.compose.ui.graphics.Color) {
    if (NowPlaying.buffering) CircularProgressIndicator(color = tint, strokeWidth = 2.dp, modifier = Modifier.size(size * 0.8f))
    else Icon(if (NowPlaying.playing) AppIcons.Pause else AppIcons.Play, if (NowPlaying.playing) "Пауза" else "Играть",
              tint = tint, modifier = Modifier.size(size))
}

/** Мини-плеер над навигацией. Нажатие или свайп вверх — полноэкранный плеер. */
@Composable
fun MiniPlayer(track: Track, onOpen: () -> Unit) {
    val duration = NowPlaying.duration
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(10.dp)).background(Palette.Surface)
            .clickable(onClick = onOpen)
            .pointerInput(Unit) { detectVerticalDragGestures { _, drag -> if (drag < -20) onOpen() } },
    ) {
        Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(track.thumbnail, 44.dp)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Text(track.title, color = Palette.Text, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                val error = NowPlaying.error
                Text(error.ifEmpty { track.artist }, color = if (error.isEmpty()) Palette.Text2 else Palette.Like,
                     fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            IconButton(onClick = NowPlaying::toggle) { PlayIcon(24.dp, Palette.Text) }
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
@Composable
fun FullPlayer(onClose: () -> Unit) {
    val track = NowPlaying.track ?: return onClose()
    val context = LocalContext.current
    var liked by remember(track) { mutableStateOf(false) }
    LaunchedEffect(track, LibraryStore.version) { liked = Core.isLiked(track) }
    var dragged by remember { mutableFloatStateOf(0f) }
    // Пока палец на ползунке — показываем его положение, а перематываем, когда отпустил.
    var seeking by remember { mutableStateOf<Float?>(null) }
    var showQueue by remember { mutableStateOf(false) }
    var showLyrics by rememberSaveable { mutableStateOf(false) }
    var showSound by remember { mutableStateOf(false) }
    if (showSound) SoundSheet { showSound = false }
    val duration = NowPlaying.duration
    val shown = seeking?.toDouble() ?: NowPlaying.position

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
            Text("${NowPlaying.index + 1} из ${NowPlaying.queue.size}", color = Palette.Text3, fontSize = 13.sp, maxLines = 1)
            Spacer(Modifier.weight(1f))
            VideoSwitch(track) { showQueue = false; showLyrics = false }
            Spacer(Modifier.weight(1f))
            IconButton(onClick = { showSound = true }) {
                Icon(AppIcons.Equalizer, "Звук", tint = Palette.Text2)
            }
            IconButton(onClick = { showLyrics = !showLyrics; showQueue = false }) {
                Icon(AppIcons.Lyrics, "Текст песни", tint = if (showLyrics) Palette.Text else Palette.Text2)
            }
            IconButton(onClick = { showQueue = !showQueue; showLyrics = false }) {
                Icon(AppIcons.Queue, "Очередь", tint = if (showQueue) Palette.Text else Palette.Text2)
            }
        }
        if (showQueue) {
            QueuePanel(Modifier.weight(3f))
        } else if (showLyrics) {
            LyricsPanel(track, Modifier.weight(3f))
        } else {
            // Квадрат — по меньшей стороне: на лежащем телефоне по ширине он вытеснил бы кнопки с экрана.
            Box(Modifier.fillMaxWidth().weight(3f), contentAlignment = Alignment.Center) {
                val square = Modifier.aspectRatio(1f).clip(RoundedCornerShape(8.dp))
                if (VideoMode.on && track.hasVideo) ClipView(track, square) else BigCover(track.thumbnail, square)
            }
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(track.title, color = Palette.Text, fontSize = 22.sp, fontWeight = FontWeight.Bold,
                     maxLines = 1, overflow = TextOverflow.Ellipsis)
                ArtistName(track)
            }
            // Меню трека: в плейлист, следующей, в очередь…
            IconButton(onClick = { TrackMenu.open(track) }) {
                Icon(AppIcons.Add, "Добавить в плейлист", tint = Palette.Text, modifier = Modifier.size(28.dp))
            }
            IconButton(onClick = {
                val value = !liked
                liked = value
                LibraryStore.change(context) { Core.setLiked(track, value) }  // лайк настоящий — в базе, как на ПК
            }) {
                Icon(if (liked) AppIcons.HeartFilled else AppIcons.Heart, "Нравится",
                     tint = if (liked) Palette.Like else Palette.Text, modifier = Modifier.size(28.dp))
            }
        }
        Spacer(Modifier.height(12.dp))
        SeekBar(
            fraction = if (duration > 0) (shown / duration).toFloat() else 0f,
            enabled = duration > 0,
            // Длину берём в миг касания: обработчики жестов живут дольше одной песни.
            onSeeking = { part -> seeking = part?.let { (it * NowPlaying.duration).toFloat() } },
            onSeekDone = { NowPlaying.seek(it * NowPlaying.duration); seeking = null },
        )
        Row {
            Text(formatTime(shown), color = Palette.Text2, fontSize = 12.sp, modifier = Modifier.weight(1f))
            Text(if (duration > 0) formatTime(duration) else "", color = Palette.Text2, fontSize = 12.sp)
        }
        Spacer(Modifier.height(16.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            IconButton(onClick = NowPlaying::toggleShuffle) {
                Icon(AppIcons.Shuffle, "Перемешать", tint = if (NowPlaying.shuffle) Palette.Text else Palette.Text3)
            }
            IconButton(onClick = NowPlaying::previous, modifier = Modifier.size(56.dp)) {
                Icon(AppIcons.Previous, "Предыдущий", tint = Palette.Text, modifier = Modifier.size(36.dp))
            }
            Box(Modifier.size(72.dp).clip(CircleShape).background(Palette.Text).clickable(onClick = NowPlaying::toggle),
                contentAlignment = Alignment.Center) {
                PlayIcon(40.dp, Palette.Bg)
            }
            IconButton(onClick = NowPlaying::next, modifier = Modifier.size(56.dp)) {
                Icon(AppIcons.Next, "Следующий", tint = Palette.Text, modifier = Modifier.size(36.dp))
            }
            IconButton(onClick = NowPlaying::cycleRepeat) {
                Icon(if (NowPlaying.repeat == Player.REPEAT_MODE_ONE) AppIcons.RepeatOne else AppIcons.Repeat, "Повтор",
                     tint = if (NowPlaying.repeat == Player.REPEAT_MODE_OFF) Palette.Text3 else Palette.Text)
            }
        }
        Spacer(Modifier.height(12.dp))
        if (NowPlaying.error.isNotEmpty()) {
            Text(NowPlaying.error, color = Palette.Like, fontSize = 13.sp, textAlign = TextAlign.Center,
                 modifier = Modifier.fillMaxWidth())
        }
        Spacer(Modifier.weight(0.5f))
    }
}

/** Имя исполнителя: нажатие открывает его страницу; если их несколько — спрашивает, кого. */
@Composable
private fun ArtistName(track: Track) {
    val links = track.artistLinks
    var choosing by remember(track) { mutableStateOf(false) }
    Box {
        Text(track.artist, color = Palette.Text2, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
             modifier = Modifier.clip(RoundedCornerShape(4.dp)).clickable(enabled = links.isNotEmpty()) {
                 if (links.size == 1) ArtistLink.open(track.source, links[0]) else choosing = true
             }.padding(vertical = 4.dp))
        DropdownMenu(choosing, onDismissRequest = { choosing = false }, containerColor = Palette.Surface) {
            links.forEach { link ->
                DropdownMenuItem(text = { Text(link.first, color = Palette.Text) },
                                 onClick = { choosing = false; ArtistLink.open(track.source, link) })
            }
        }
    }
}

/** Переключатель «обложка / видео», как в YouTube Music. Нет клипа — видео серое. */
@Composable
private fun VideoSwitch(track: Track, onChoose: () -> Unit) {
    val context = LocalContext.current
    val video = VideoMode.on && track.hasVideo
    Row(Modifier.clip(RoundedCornerShape(18.dp)).background(Palette.Surface).padding(3.dp)) {
        @Composable
        fun part(icon: ImageVector, title: String, selected: Boolean, enabled: Boolean, onClick: () -> Unit) {
            Box(Modifier.size(width = 44.dp, height = 30.dp).clip(RoundedCornerShape(15.dp))
                    .background(if (selected) Palette.Border else Palette.Surface).clickable(onClick = onClick),
                contentAlignment = Alignment.Center) {
                Icon(icon, title, modifier = Modifier.size(19.dp),
                     tint = if (selected) Palette.Text else if (enabled) Palette.Text2 else Palette.Text3.copy(alpha = 0.5f))
            }
        }
        part(AppIcons.Headphones, "Обложка", !video, true) { VideoMode.on = false; onChoose() }
        part(AppIcons.Video, "Видео", video, track.hasVideo) {
            if (track.hasVideo) { VideoMode.on = true; onChoose() }
            else Toast.makeText(context, "У этой песни нет видео — только обложка", Toast.LENGTH_SHORT).show()
        }
    }
}

/**
 * Полоса перемотки — тонкая, как на ПК: красная пройденная часть и белая
 * точка. Тянуть пальцем или нажать в нужное место; перемотка — когда отпустил.
 */
@Composable
private fun SeekBar(fraction: Float, enabled: Boolean, onSeeking: (Float?) -> Unit, onSeekDone: (Float) -> Unit) {
    var width by remember { mutableFloatStateOf(1f) }
    var drag by remember { mutableStateOf<Float?>(null) }
    val f = (drag ?: fraction).coerceIn(0f, 1f)
    fun at(x: Float) = (x / width).coerceIn(0f, 1f)
    Box(
        Modifier.fillMaxWidth().height(32.dp)
            .onSizeChanged { width = it.width.toFloat().coerceAtLeast(1f) }
            .then(if (!enabled) Modifier else Modifier
                .pointerInput(Unit) { detectTapGestures { onSeekDone(at(it.x)) } }
                .pointerInput(Unit) {
                    detectHorizontalDragGestures(
                        onDragStart = { drag = at(it.x); onSeeking(drag!!) },
                        onHorizontalDrag = { change, _ -> drag = at(change.position.x); onSeeking(drag!!) },
                        onDragEnd = { drag?.let(onSeekDone); drag = null },
                        onDragCancel = { drag = null; onSeeking(null) },
                    )
                }),
        contentAlignment = Alignment.CenterStart,
    ) {
        Box(Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)).background(Palette.Track))
        Box(Modifier.fillMaxWidth(f).height(4.dp).clip(RoundedCornerShape(2.dp)).background(Palette.Accent))
        val thumb = if (drag != null) 18.dp else 12.dp
        Box(Modifier.offset { IntOffset(((width * f) - (thumb.toPx() / 2)).toInt(), 0) }
                .size(thumb).clip(CircleShape).background(Palette.Text))
    }
}

/** Очередь: что играет и что дальше; нажатие — перейти. Сверху — автоплей. */
@Composable
private fun QueuePanel(modifier: Modifier) {
    val scope = rememberCoroutineScope()
    val list = androidx.compose.foundation.lazy.rememberLazyListState(initialFirstVisibleItemIndex = maxOf(NowPlaying.index, 0))
    Column(modifier.fillMaxWidth().padding(vertical = 8.dp)) {
        Row(Modifier.fillMaxWidth().clickable { scope.launch { NowPlaying.setAutoplay(!NowPlaying.autoplay) } }
                .padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Автоплей", color = Palette.Text, fontSize = 15.sp)
                Text("Похожие треки, когда очередь кончится", color = Palette.Text2, fontSize = 12.sp)
            }
            androidx.compose.material3.Switch(
                checked = NowPlaying.autoplay,
                onCheckedChange = { on -> scope.launch { NowPlaying.setAutoplay(on) } },
                colors = androidx.compose.material3.SwitchDefaults.colors(
                    checkedThumbColor = Palette.Bg, checkedTrackColor = Palette.Text,
                    uncheckedThumbColor = Palette.Text2, uncheckedTrackColor = Palette.Surface,
                ),
            )
        }
        Spacer(Modifier.height(8.dp))
        androidx.compose.foundation.lazy.LazyColumn(state = list, modifier = Modifier.fillMaxWidth()) {
            items(NowPlaying.queue.size) { i ->
                val t = NowPlaying.queue[i]
                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(6.dp))
                        .background(if (i == NowPlaying.index) Palette.Selected else Palette.Bg)
                        .clickable { NowPlaying.skipTo(i) }.padding(6.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Cover(t.thumbnail, 40.dp)
                    Spacer(Modifier.width(10.dp))
                    Column(Modifier.weight(1f)) {
                        Text(t.title, color = if (i < NowPlaying.index) Palette.Text3 else Palette.Text, fontSize = 14.sp,
                             maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(t.artist, color = Palette.Text2, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
}
