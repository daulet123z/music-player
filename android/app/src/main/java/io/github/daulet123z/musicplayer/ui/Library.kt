package io.github.daulet123z.musicplayer.ui

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Playlist
import io.github.daulet123z.musicplayer.core.Track
import io.github.daulet123z.musicplayer.downloads.Downloads
import kotlinx.coroutines.launch

/**
 * Библиотека: «Понравившиеся», свои плейлисты, импортированные по ссылке и
 * плейлисты аккаунтов (их ведёт площадка — обновляются сами).
 *
 * Любое изменение (добавили песню, синхронизация в фоне…) — LibraryStore.changed():
 * открытые списки перечитываются из базы.
 */
object LibraryStore {
    var version by mutableIntStateOf(0)
        private set

    /** Для действий, которые должны дойти до конца, даже если меню уже закрыли. */
    val scope = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.SupervisorJob() + kotlinx.coroutines.Dispatchers.Main)

    fun changed() { version++ }

    /** Поменять что-то в библиотеке: сделать, сказать об этом (об ошибке — всегда) и перечитать списки. */
    fun change(context: android.content.Context, done: String = "", work: suspend () -> Unit) = scope.launch {
        try {
            work()
            if (done.isNotEmpty()) Toast.makeText(context, done, Toast.LENGTH_SHORT).show()
        } catch (err: kotlinx.coroutines.CancellationException) {
            throw err
        } catch (err: Exception) {
            Toast.makeText(context, err.message ?: "Не получилось", Toast.LENGTH_LONG).show()
        }
        changed()
    }

    /** Идёт «Обновить» — кнопка помнит это и после ухода на другую вкладку. */
    var syncing by mutableStateOf(false)
        private set

    fun sync(context: android.content.Context) {
        if (syncing) return
        syncing = true
        change(context) {
            try {
                val report = Core.syncAll()
                if (report.isEmpty()) throw IllegalStateException("Подключи аккаунты на вкладке «Подключения»")
                val failed = report.filterValues { it.isNotEmpty() }
                if (failed.isNotEmpty()) throw IllegalStateException(
                    failed.entries.joinToString("\n") { (source, error) -> "${SOURCE_TITLES[source] ?: source}: $error" })
            } finally { syncing = false }
        }
    }
}

/** Живёт выше экрана: ушёл на другую вкладку и вернулся — тот же плейлист и то же место в списке. */
class LibraryState {
    internal var opened by mutableStateOf<Opened?>(null)
    val list = androidx.compose.foundation.lazy.LazyListState()
    internal val songs = androidx.compose.foundation.lazy.LazyListState()   // внутри открытого плейлиста
    // Здесь же и сам список: пустой после возвращения сбил бы место.
    internal var likedCount by mutableStateOf<Int?>(null)
    internal var playlists by mutableStateOf<List<Playlist>>(emptyList())

    internal fun open(what: Opened) {
        songs.requestScrollToItem(0)
        opened = what
    }
}

private val SOURCE_TITLES = mapOf("ytmusic" to "YouTube Music", "soundcloud" to "SoundCloud", "spotify" to "Spotify")
private val SOURCE_COLORS = mapOf("ytmusic" to Color(0xFFFF0033), "soundcloud" to Color(0xFFFF5500), "spotify" to Color(0xFF1ED760))

/** 1 трек, 2 трека, 5 треков. */
fun tracksWord(n: Int) = when {
    n % 10 == 1 && n % 100 != 11 -> "трек"
    n % 10 in 2..4 && n % 100 !in 12..14 -> "трека"
    else -> "треков"
}

internal sealed interface Opened {
    data object Liked : Opened
    data class List(val playlist: Playlist) : Opened
}

@Composable
fun LibraryScreen(state: LibraryState) {
    val context = LocalContext.current
    val playlists = state.playlists
    var creating by remember { mutableStateOf(false) }
    var importing by remember { mutableStateOf(false) }
    LaunchedEffect(LibraryStore.version) {
        state.likedCount = Core.liked().size
        state.playlists = Core.playlists()
        // Открытый плейлист могли переименовать/удалить — взять свежую запись.
        (state.opened as? Opened.List)?.let { o -> state.opened = state.playlists.find { it.id == o.playlist.id }?.let { Opened.List(it) } }
    }
    BackHandler(enabled = state.opened != null) { state.opened = null }

    state.opened?.let {
        PlaylistScreen(it, state.songs, onBack = { state.opened = null })
        return
    }

    LazyColumn(Modifier.fillMaxSize(), state = state.list) {
        item { ScreenTitle("Библиотека") }
        item {
            FlowRow(Modifier.padding(horizontal = 16.dp, vertical = 4.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                PillButton("Новый", AppIcons.Add, primary = false) { creating = true }
                PillButton("По ссылке", AppIcons.Link, primary = false) { importing = true }
                PillButton(if (LibraryStore.syncing) "Обновляю…" else "Обновить", AppIcons.Refresh, primary = false) { LibraryStore.sync(context) }
            }
            Spacer(Modifier.height(8.dp))
        }
        item {
            state.likedCount?.let { LibraryRow(AppIcons.HeartFilled, "Понравившиеся", "$it ${tracksWord(it)}") { state.open(Opened.Liked) } }
        }
        // Закреплённые и свои — сразу, дальше по площадкам: у каждой заголовок с её цветом.
        // Добавленный самим — тоже у своей площадки: такие первыми, последний — выше всех (как на ПК).
        val groups = playlists.groupBy { p -> p.source.takeIf { it.isNotEmpty() && !p.pinned } }
            .mapValues { (source, all) -> if (source == null) all else all.filter { it.own }.reversed() + all.filterNot { it.own } }
        (listOf(null) + groups.keys.filterNotNull()).forEach { source ->
            val group = groups[source] ?: return@forEach
            if (source != null) item(key = "title:$source") { PlatformTitle(source, group.size) }
            items(group, key = { it.id }) { p ->
                LibraryRow(AppIcons.Playlist, p.name, "${p.count} ${tracksWord(p.count)} • ${kindTitle(p)}", p.pinned, p.cover,
                           onPin = { setPinned(context, p) }) { state.open(Opened.List(p)) }
            }
        }
        if (playlists.isEmpty()) item {
            Text("Создай свой плейлист или подключи аккаунты — их плейлисты появятся здесь сами.",
                 color = Palette.Text3, fontSize = 13.sp, modifier = Modifier.padding(16.dp))
        }
        item { Spacer(Modifier.height(16.dp)) }
    }

    if (creating) NameDialog("Новый плейлист", "", "Создать", onDismiss = { creating = false }) { name ->
        creating = false
        LibraryStore.change(context) { Core.createPlaylist(name) }
    }
    if (importing) ImportDialog(onDismiss = { importing = false }) { result ->
        importing = false
        LibraryStore.changed()
        val verb = if (result.created) "Добавлен" else "Обновлён"
        val skipped = if (result.skipped > 0) " (недоступных пропущено: ${result.skipped})" else ""
        Toast.makeText(context, "$verb «${result.title}»: ${result.count} ${tracksWord(result.count)}$skipped", Toast.LENGTH_LONG).show()
    }
}

private fun kindTitle(p: Playlist) = when {
    p.synced != null -> SOURCE_TITLES[p.synced] ?: p.synced
    p.remote -> "${SOURCE_TITLES[p.source] ?: p.source} • добавлен тобой"
    else -> "свой"
}

/** Закрепить или открепить: закреплённые идут в списке первыми. */
private fun setPinned(context: android.content.Context, p: Playlist) =
    LibraryStore.change(context) { Core.setPlaylistPinned(p.id, !p.pinned) }

/** Заголовок площадки в библиотеке: цветная метка, название и сколько плейлистов — как в меню на ПК. */
@Composable
private fun PlatformTitle(source: String, count: Int) {
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 16.dp, top = 20.dp, bottom = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(4.dp, 20.dp).clip(RoundedCornerShape(2.dp)).background(SOURCE_COLORS[source] ?: Palette.Text2))
        Spacer(Modifier.width(10.dp))
        Text(SOURCE_TITLES[source] ?: source, color = Palette.Text, fontSize = 20.sp, fontWeight = FontWeight.Bold,
             modifier = Modifier.weight(1f))
        Text("$count", color = Palette.Text2, fontSize = 14.sp)
    }
}

/** onPin — плейлист можно закрепить: долгое нажатие открывает меню. */
@Composable
private fun LibraryRow(icon: ImageVector, title: String, subtitle: String, pinned: Boolean = false, cover: String = "",
                       onPin: (() -> Unit)? = null, onClick: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth()
            .combinedClickable(onLongClick = if (onPin != null) ({ menu = true }) else null, onClick = onClick)
            .padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        if (cover.isNotEmpty()) Cover(cover, 56.dp)
        else Box(Modifier.size(56.dp).clip(RoundedCornerShape(4.dp)).background(Palette.Surface), contentAlignment = Alignment.Center) {
            Icon(icon, null, tint = Palette.Text, modifier = Modifier.size(26.dp))
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.Text, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(subtitle, color = Palette.Text2, fontSize = 13.sp)
        }
        Box {
            if (pinned) Icon(AppIcons.Pin, "Закреплён", tint = Palette.Text2, modifier = Modifier.size(18.dp))
            DropdownMenu(menu, onDismissRequest = { menu = false }, containerColor = Palette.Surface) {
                DropdownMenuItem(
                    text = { Text(if (pinned) "Открепить" else "Закрепить", color = Palette.Text) },
                    leadingIcon = { Icon(AppIcons.Pin, null, tint = Palette.Text, modifier = Modifier.size(20.dp)) },
                    onClick = { menu = false; onPin?.invoke() },
                )
            }
        }
    }
}

// --- Плейлист ----------------------------------------------------------------

@Composable
private fun PlaylistScreen(opened: Opened, state: androidx.compose.foundation.lazy.LazyListState, onBack: () -> Unit) {
    val context = LocalContext.current
    val playlist = (opened as? Opened.List)?.playlist
    var tracks by remember(playlist?.id) { mutableStateOf<List<Track>?>(null) }
    var renaming by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }
    LaunchedEffect(opened, LibraryStore.version) {
        tracks = if (playlist == null) Core.liked() else Core.playlistTracks(playlist.id)
    }
    val list = tracks

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().clickable(onClick = onBack).padding(horizontal = 8.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Icon(AppIcons.Back, "Назад", tint = Palette.Text)
            Spacer(Modifier.width(8.dp))
            Text("Библиотека", color = Palette.Text2, fontSize = 15.sp)
        }
        if (list == null) {
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Palette.Text2) }
            return@Column
        }
        LazyColumn(Modifier.fillMaxSize(), state = state) {
            item {
                Column(Modifier.fillMaxWidth().padding(16.dp)) {
                    Text(playlist?.name ?: "Понравившиеся", color = Palette.Text, fontSize = 24.sp, fontWeight = FontWeight.Bold)
                    Text(listOfNotNull("${list.size} ${tracksWord(list.size)}", playlist?.let { kindTitle(it) }).joinToString(" • "),
                         color = Palette.Text2, fontSize = 14.sp)
                    if (playlist?.synced != null) {
                        Text(if (playlist.editable && playlist.synced == "soundcloud") "Плейлист аккаунта: меняется в SoundCloud, сюда приходит сам."
                             else if (playlist.synced == "spotify") "Меняется в Spotify, сюда приходит сам. Песни играют из YouTube Music и SoundCloud."
                             else if (playlist.editable) "Плейлист аккаунта: добавленное здесь появится и в ${SOURCE_TITLES[playlist.synced]}."
                             else "Чужой плейлист из ${SOURCE_TITLES[playlist.synced]}: менять его может только автор.",
                             color = Palette.Text3, fontSize = 12.sp)
                    }
                    Spacer(Modifier.height(12.dp))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        PillButton("Слушать", AppIcons.Play) { if (list.isNotEmpty()) NowPlaying.play(list, 0) }
                        PillButton("Вперемешку", AppIcons.Shuffle, primary = false) {
                            if (list.isNotEmpty()) NowPlaying.play(list.shuffled(), 0)
                        }
                        DownloadAllButton(list)
                        if (playlist != null && playlist.remote && playlist.own) {
                            PillButton(if (refreshing) "Обновляю…" else "Обновить", AppIcons.Refresh, primary = false) {
                                if (refreshing) return@PillButton
                                refreshing = true
                                LibraryStore.change(context) {
                                    try { Core.refreshPlaylist(playlist.id) } finally { refreshing = false }
                                }
                            }
                        }
                        if (playlist != null) PillButton(if (playlist.pinned) "Открепить" else "Закрепить", AppIcons.Pin,
                                                         primary = false) { setPinned(context, playlist) }
                        if (playlist != null && playlist.own) {
                            PillButton("Переименовать", AppIcons.Edit, primary = false) { renaming = true }
                            PillButton("Удалить", AppIcons.Clear, primary = false) { deleting = true }
                        }
                    }
                }
            }
            if (list.isEmpty()) item {
                Text(if (playlist == null) "Нажми ♡ в плеере — песня появится здесь."
                     else "Пусто. Долгое нажатие на любую песню → «Добавить в плейлист».",
                     color = Palette.Text3, fontSize = 13.sp, modifier = Modifier.padding(16.dp))
            }
            itemsIndexed(list, key = { i, t -> "$i:${t.source}:${t.id}" }) { i, t ->
                // Меню умеет убрать песню из плейлиста (в плейлисте аккаунта — и на
                // площадке), в «Понравившихся» — снять лайк.
                val remove: (() -> Unit)? = if (playlist != null && !playlist.editable) null
                else if (playlist == null) {
                    { LibraryStore.change(context) { Core.setLiked(t, false) } }
                } else {
                    { LibraryStore.change(context, "Убрано из «${playlist.name}»") { Core.removeFromPlaylist(playlist.id, i, t) } }
                }
                TrackRow(t, NowPlaying.track == t, onLongClick = { TrackMenu.open(t, remove) }) { NowPlaying.play(list, i) }
            }
            item { Spacer(Modifier.height(16.dp)) }
        }
    }

    if (renaming && playlist != null) NameDialog("Переименовать", playlist.name, "Сохранить", onDismiss = { renaming = false }) { name ->
        renaming = false
        LibraryStore.change(context) { Core.renamePlaylist(playlist.id, name) }
    }
    if (deleting && playlist != null) AlertDialog(
        onDismissRequest = { deleting = false },
        title = { Text("Удалить «${playlist.name}»?") },
        text = { Text("Плейлист удалится с телефона. Сами песни никуда не денутся.") },
        confirmButton = {
            TextButton(onClick = {
                deleting = false
                LibraryStore.change(context) { Core.deletePlaylist(playlist.id); onBack() }
            }) { Text("Удалить", color = Palette.Like) }
        },
        dismissButton = { TextButton(onClick = { deleting = false }) { Text("Отмена", color = Palette.Text) } },
        containerColor = Palette.Surface,
    )
}

// --- Диалоги -----------------------------------------------------------------

@Composable
fun NameDialog(title: String, initial: String, action: String, onDismiss: () -> Unit, onDone: (String) -> Unit) {
    var name by remember { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) },
        text = {
            OutlinedTextField(name, { name = it }, singleLine = true, placeholder = { Text("Название") },
                              colors = fieldColors())
        },
        confirmButton = {
            TextButton(onClick = { if (name.isNotBlank()) onDone(name.trim()) }, enabled = name.isNotBlank()) {
                Text(action, color = Palette.Text)
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Отмена", color = Palette.Text2) } },
        containerColor = Palette.Surface,
    )
}

@Composable
private fun ImportDialog(onDismiss: () -> Unit, onDone: (io.github.daulet123z.musicplayer.core.ImportResult) -> Unit) {
    val scope = rememberCoroutineScope()
    var text by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text("Плейлист по ссылке") },
        text = {
            Column {
                Text("Ссылка на плейлист или альбом YouTube Music, SoundCloud или плейлист Spotify.", color = Palette.Text2, fontSize = 13.sp)
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(text, { text = it; error = "" }, placeholder = { Text("https://…") },
                                  modifier = Modifier.heightIn(max = 140.dp), colors = fieldColors())
                if (error.isNotEmpty()) Text(error, color = Palette.Like, fontSize = 13.sp, modifier = Modifier.padding(top = 6.dp))
            }
        },
        confirmButton = {
            TextButton(enabled = text.isNotBlank() && !busy, onClick = {
                busy = true
                scope.launch {
                    try { onDone(Core.importPlaylist(text.trim())) }
                    catch (err: Exception) { error = err.message ?: "Не получилось" }
                    busy = false
                }
            }) { Text(if (busy) "Загружаю…" else "Добавить", color = Palette.Text) }
        },
        dismissButton = { TextButton(onClick = onDismiss, enabled = !busy) { Text("Отмена", color = Palette.Text2) } },
        containerColor = Palette.Surface,
    )
}

@Composable
fun fieldColors() = OutlinedTextFieldDefaults.colors(
    focusedTextColor = Palette.Text, unfocusedTextColor = Palette.Text,
    focusedBorderColor = Palette.Text2, unfocusedBorderColor = Palette.Border, cursorColor = Palette.Text,
)

// --- Меню трека (долгое нажатие) ---------------------------------------------

/** Открытое меню трека; remove — «Убрать отсюда» (в своём плейлисте / в понравившихся). */
object TrackMenu {
    var track by mutableStateOf<Track?>(null)
        private set
    var remove by mutableStateOf<(() -> Unit)?>(null)
        private set

    fun open(t: Track, removeHere: (() -> Unit)? = null) { track = t; remove = removeHere }

    fun close() { track = null; remove = null }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TrackMenuSheet() {
    val track = TrackMenu.track ?: return
    val scope = LibraryStore.scope  // меню закрывается сразу — действие должно доработать
    val context = LocalContext.current
    var choosing by remember(track) { mutableStateOf(false) }
    var creating by remember(track) { mutableStateOf(false) }
    var liked by remember(track) { mutableStateOf<Boolean?>(null) }
    var playlists by remember(track) { mutableStateOf<List<Playlist>>(emptyList()) }
    LaunchedEffect(track) {
        liked = Core.isLiked(track)
        // Свои — все; плейлисты аккаунта — только той же площадки, что и песня
        // (песню с YouTube Music в плейлист SoundCloud не положить) и не чужие.
        // Плейлисты SoundCloud не предлагаем: менять их он даёт только у себя.
        playlists = Core.playlists().filter {
            it.own || (it.synced == track.source && it.editable && track.source != "soundcloud")
        }
    }
    fun toast(text: String) = Toast.makeText(context, text, Toast.LENGTH_SHORT).show()
    fun addTo(id: Int, name: String) = scope.launch {
        try {
            Core.addToPlaylist(id, listOf(track))
            LibraryStore.changed()
            toast("Добавлено в «$name»")
        } catch (err: kotlinx.coroutines.CancellationException) {
            throw err
        } catch (err: Exception) {
            Toast.makeText(context, err.message ?: "Не получилось добавить", Toast.LENGTH_LONG).show()
        }
    }

    // Плейлисты SoundCloud плееру менять не даёт сам SoundCloud (капча) — открываем
    // песню в его приложении (нет приложения — в браузере), там её и добавляют.
    fun openInSoundCloud() {
        TrackMenu.close()
        scope.launch {
            try {
                val url = Core.trackUrl(track)
                if (url.isEmpty()) return@launch
                val view = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                try {  // сразу в приложение, без вопроса «чем открыть»
                    context.startActivity(Intent(view).setPackage("com.soundcloud.android"))
                } catch (_: ActivityNotFoundException) {
                    context.startActivity(view)
                }
            } catch (err: kotlinx.coroutines.CancellationException) {
                throw err
            } catch (err: ActivityNotFoundException) {
                toast("Нечем открыть ссылку SoundCloud")
            } catch (err: Exception) {
                toast("Не получилось открыть: ${err.message ?: "нет сети?"}")
            }
        }
    }

    ModalBottomSheet(onDismissRequest = TrackMenu::close, containerColor = Palette.Surface) {
        Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(track.thumbnail, 48.dp)
            Spacer(Modifier.width(12.dp))
            Column {
                Text(track.title, color = Palette.Text, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(track.artist, color = Palette.Text2, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        Spacer(Modifier.height(8.dp))
        if (!choosing) {
            MenuItem(AppIcons.Next, "Играть следующей") { NowPlaying.playNext(track); toast("Будет следующей"); TrackMenu.close() }
            MenuItem(AppIcons.Queue, "Добавить в очередь") { NowPlaying.addToQueue(track); toast("Добавлено в очередь"); TrackMenu.close() }
            MenuItem(AppIcons.Playlist, "Добавить в плейлист") { choosing = true }
            track.artistLinks.take(4).forEach { link ->
                MenuItem(AppIcons.Person, "Исполнитель: ${link.first}") { ArtistLink.open(track.source, link); TrackMenu.close() }
            }
            if (track.source == "soundcloud") MenuItem(AppIcons.Link, "Открыть в SoundCloud") { openInSoundCloud() }
            if (track.source == "spotify") MenuItem(AppIcons.Refresh, "Выбрать другую запись", "Если играет не та песня") {
                RecordingPicker.track = track; TrackMenu.close()
            }
            val key = Downloads.key(track)
            when {
                key in Downloads.done -> MenuItem(AppIcons.Clear, "Удалить скачанное") {
                    LibraryStore.change(context, "Удалено с телефона") { Downloads.delete(track) }; TrackMenu.close()
                }
                key in Downloads.queued -> {}
                else -> MenuItem(AppIcons.Download, "Скачать") {
                    Downloads.enqueue(context, listOf(track)); toast(downloadToast(context)); TrackMenu.close()
                }
            }
            liked?.let { isLiked ->
                MenuItem(if (isLiked) AppIcons.HeartFilled else AppIcons.Heart,
                         if (isLiked) "Убрать из понравившихся" else "Нравится") {
                    LibraryStore.change(context) { Core.setLiked(track, !isLiked) }
                    TrackMenu.close()
                }
            }
            TrackMenu.remove?.let { remove ->
                MenuItem(AppIcons.Clear, "Убрать из этого плейлиста") { remove(); TrackMenu.close() }
            }
        } else {
            MenuItem(AppIcons.Add, "Новый плейлист…") { creating = true }
            if (track.source == "soundcloud") MenuItem(
                AppIcons.Link, "Открыть в SoundCloud", "Добавить в плейлист SoundCloud можно только там",
            ) { openInSoundCloud() }
            LazyColumn(Modifier.heightIn(max = 360.dp)) {
                items(playlists, key = { it.id }) { p ->
                    MenuItem(AppIcons.Playlist, p.name, "${p.count} ${tracksWord(p.count)} • ${kindTitle(p)}") { addTo(p.id, p.name); TrackMenu.close() }
                }
            }
        }
        Spacer(Modifier.height(24.dp))
    }

    if (creating) NameDialog("Новый плейлист", "", "Создать", onDismiss = { creating = false }) { name ->
        creating = false
        TrackMenu.close()
        LibraryStore.change(context, "Добавлено в «$name»") { Core.addToPlaylist(Core.createPlaylist(name), listOf(track)) }
    }
}

@Composable
private fun MenuItem(icon: ImageVector, title: String, subtitle: String = "", onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = Palette.Text, modifier = Modifier.size(24.dp))
        Spacer(Modifier.width(16.dp))
        Column {
            Text(title, color = Palette.Text, fontSize = 16.sp)
            if (subtitle.isNotEmpty()) Text(subtitle, color = Palette.Text2, fontSize = 12.sp)
        }
    }
}
