package io.github.daulet123z.musicplayer.ui

import android.widget.Toast
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.ArtistPage
import io.github.daulet123z.musicplayer.core.BrowseItem
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.RemotePlaylist
import io.github.daulet123z.musicplayer.core.Track
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** Страница поверх поиска: альбом/плейлист или исполнитель. «Назад» — к предыдущей. */
sealed interface Page {
    val source: String
    data class Collection(override val source: String, val item: BrowseItem) : Page
    data class Artist(override val source: String, val id: String, val name: String) : Page
}

fun pageFor(source: String, item: BrowseItem): Page =
    if (item.kind == "artist") Page.Artist(source, item.id, item.title) else Page.Collection(source, item)

/** Карточка альбома/плейлиста/исполнителя (у исполнителя — круглая обложка) или песни — со значком «играть». */
@Composable
fun BrowseCard(item: BrowseItem, onClick: () -> Unit) {
    // Долгое нажатие на песню — её меню, как в списках.
    Column(Modifier.width(132.dp).combinedClickable(onLongClick = item.track?.let { { TrackMenu.open(it) } }, onClick = onClick)) {
        Box {
            Cover(item.thumbnail, 132.dp, corner = if (item.kind == "artist") 66.dp else 6.dp)
            if (item.track != null) Box(
                Modifier.align(Alignment.BottomEnd).padding(6.dp).size(28.dp).clip(RoundedCornerShape(14.dp))
                    .background(Color.Black.copy(alpha = 0.65f)), contentAlignment = Alignment.Center,
            ) { Icon(AppIcons.Play, null, tint = Color.White, modifier = Modifier.size(18.dp)) }
        }
        Spacer(Modifier.height(6.dp))
        Text(item.title, color = Palette.Text, fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(item.subtitle.ifEmpty { KIND_TITLES[item.kind] ?: "" }, color = Palette.Text2, fontSize = 12.sp,
             maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

private val KIND_TITLES = mapOf("artist" to "Исполнитель", "album" to "Альбом", "playlist" to "Плейлист")

@Composable
fun CardRow(items: List<BrowseItem>, onOpen: (BrowseItem) -> Unit) {
    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        // Номер в ключе: одна и та же карточка бывает в ряду дважды, а одинаковые ключи роняют список.
        itemsIndexed(items, key = { i, it -> "$i:${it.kind}${it.id}" }) { _, it -> BrowseCard(it) { onOpen(it) } }
    }
}

@Composable
private fun BackRow(onBack: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onBack).padding(horizontal = 8.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(AppIcons.Back, "Назад", tint = Palette.Text)
        Spacer(Modifier.width(8.dp))
        Text("Назад", color = Palette.Text2, fontSize = 15.sp)
    }
}

/** Белая «таблетка», как кнопки на ПК: «Слушать», «Радио». */
@Composable
fun PillButton(text: String, icon: ImageVector, primary: Boolean = true, back: Color = Palette.Surface, onClick: () -> Unit) {
    Row(Modifier.clip(RoundedCornerShape(20.dp)).background(if (primary) Palette.Text else back)
            .clickable(onClick = onClick).padding(horizontal = 18.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = if (primary) Palette.Bg else Palette.Text, modifier = Modifier.size(20.dp))
        Spacer(Modifier.width(6.dp))
        Text(text, color = if (primary) Palette.Bg else Palette.Text, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
    }
}

/** Загрузка страницы: крутилка, ошибка или содержимое. */
@Composable
private fun <T> Loaded(key: Any, load: suspend () -> T, content: @Composable (T) -> Unit) {
    var data by remember(key) { mutableStateOf<T?>(null) }
    var error by remember(key) { mutableStateOf("") }
    LaunchedEffect(key) {
        try { data = load() } catch (err: Exception) { error = err.message ?: "Не удалось загрузить" }
    }
    val value = data
    when {
        value != null -> content(value)
        error.isNotEmpty() -> EmptyState(AppIcons.Music, "Не получилось", error)
        else -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Palette.Text2) }
    }
}

@Composable
fun PageScreen(page: Page, onBack: () -> Unit, onOpen: (Page) -> Unit) {
    Column(Modifier.fillMaxSize()) {
        BackRow(onBack)
        when (page) {
            is Page.Collection -> Loaded(page, { Core.playlist(page.source, page.item.id) }) { CollectionContent(page.item, it) }
            is Page.Artist -> Loaded(page, { Core.artist(page.source, page.id, page.name) }) { ArtistContent(it, onOpen) }
        }
    }
}

/** «В библиотеку» у чужого плейлиста и альбома; уже там — галочка. */
@Composable
private fun AddToLibraryButton(playlist: RemotePlaylist) {
    val context = LocalContext.current
    var saved by remember(playlist) { mutableStateOf(playlist.saved) }
    var busy by remember(playlist) { mutableStateOf(false) }
    PillButton(if (saved) "В библиотеке" else "В библиотеку", if (saved) AppIcons.Check else AppIcons.Add, primary = false) {
        if (busy) return@PillButton
        if (saved) {
            Toast.makeText(context, "Уже в библиотеке. Убрать можно там же", Toast.LENGTH_SHORT).show()
            return@PillButton
        }
        busy = true
        LibraryStore.scope.launch {  // уйдут со страницы — всё равно добавится
            try {
                Core.addToLibrary(playlist)
                saved = true
                LibraryStore.changed()
                Toast.makeText(context, "Добавлено в библиотеку: «${playlist.title}»", Toast.LENGTH_SHORT).show()
            } catch (err: CancellationException) {
                throw err
            } catch (err: Exception) {
                Toast.makeText(context, err.message ?: "Не получилось добавить", Toast.LENGTH_LONG).show()
            }
            busy = false
        }
    }
}

/** Карточка строкой — в поиске с фильтром «Плейлисты», «Альбомы», «Исполнители». */
@Composable
fun BrowseRow(item: BrowseItem, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Cover(item.thumbnail, 60.dp, corner = if (item.kind == "artist") 30.dp else 4.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(item.title, color = Palette.Text, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(item.subtitle.ifEmpty { KIND_TITLES[item.kind] ?: "" }, color = Palette.Text2, fontSize = 13.sp,
                 maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun CollectionContent(item: BrowseItem, playlist: RemotePlaylist) {
    val tracks = playlist.tracks
    LazyColumn(Modifier.fillMaxSize()) {
        item {
            Column(Modifier.fillMaxWidth().padding(16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                // Открыли по ссылке — обложки у карточки нет, берём у первой песни.
                Cover(item.thumbnail.ifEmpty { tracks.firstOrNull { it.thumbnail.isNotEmpty() }?.thumbnail.orEmpty() }, 200.dp, corner = 8.dp)
                Spacer(Modifier.height(12.dp))
                Text(playlist.title.ifEmpty { item.title }, color = Palette.Text, fontSize = 22.sp, fontWeight = FontWeight.Bold)
                // Подпись карточки часто уже со счётом («1 320 треков») — второй раз не пишем.
                Text(listOf(item.subtitle, if ("трек" in item.subtitle) "" else "${tracks.size} ${tracksWord(tracks.size)}")
                         .filter { it.isNotEmpty() }.joinToString(" • "),
                     color = Palette.Text2, fontSize = 14.sp)
                Spacer(Modifier.height(12.dp))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterHorizontally),
                        verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    PillButton("Слушать", AppIcons.Play) { if (tracks.isNotEmpty()) NowPlaying.play(tracks, 0) }
                    PillButton("Вперемешку", AppIcons.Shuffle, primary = false) {
                        if (tracks.isNotEmpty()) NowPlaying.play(tracks.shuffled(), 0)
                    }
                    AddToLibraryButton(playlist)
                    DownloadAllButton(tracks)
                }
            }
        }
        itemsIndexed(tracks, key = { i, t -> "$i:${t.id}" }) { i, t ->
            TrackRow(t, NowPlaying.track == t) { NowPlaying.play(tracks, i) }
        }
    }
}

@Composable
private fun ArtistContent(page: ArtistPage, onOpen: (Page) -> Unit) {
    val scope = rememberCoroutineScope()
    var radioLoading by remember { mutableStateOf(false) }
    var radioError by remember { mutableStateOf("") }
    LazyColumn(Modifier.fillMaxSize()) {
        item {
            Column(Modifier.fillMaxWidth().padding(16.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Cover(page.thumbnail, 160.dp, corner = 80.dp)
                Spacer(Modifier.height(12.dp))
                Text(page.name, color = Palette.Text, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                if (page.about.isNotEmpty()) Text(page.about, color = Palette.Text2, fontSize = 14.sp)
                Spacer(Modifier.height(12.dp))
                PillButton(if (radioLoading) "Подбираю…" else "Радио", AppIcons.Radio) {
                    if (radioLoading) return@PillButton
                    radioLoading = true
                    radioError = ""
                    scope.launch {
                        try {
                            val tracks = Core.artistRadio(page.source, page.id, page.name)
                            if (tracks.isNotEmpty()) NowPlaying.play(tracks, 0) else radioError = "Радио не нашлось"
                        } catch (err: Exception) { radioError = err.message ?: "Не получилось" }
                        radioLoading = false
                    }
                }
                if (radioError.isNotEmpty()) Text(radioError, color = Palette.Like, fontSize = 13.sp)
            }
        }
        page.sections.forEach { section ->
            item(key = "title:${section.title}") {
                Text(section.title, color = Palette.Text, fontSize = 18.sp, fontWeight = FontWeight.Bold,
                     modifier = Modifier.padding(start = 16.dp, top = 16.dp, bottom = 8.dp))
            }
            if (section.tracks.isNotEmpty()) {
                itemsIndexed(section.tracks, key = { i, t -> "${section.title}:$i:${t.id}" }) { i, t ->
                    TrackRow(t, NowPlaying.track == t) { NowPlaying.play(section.tracks, i) }
                }
            }
            if (section.items.isNotEmpty()) {
                item(key = "cards:${section.title}") {
                    CardRow(section.items) { onOpen(pageFor(page.source, it)) }
                }
            }
        }
        item { Spacer(Modifier.height(16.dp)) }
    }
}
