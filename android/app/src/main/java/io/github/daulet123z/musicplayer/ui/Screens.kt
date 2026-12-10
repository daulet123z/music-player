package io.github.daulet123z.musicplayer.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextField
import androidx.compose.material3.TextFieldDefaults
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
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Account
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Playlist
import io.github.daulet123z.musicplayer.core.Track
import kotlinx.coroutines.launch

// --- Поиск ------------------------------------------------------------------

/** Состояние поиска живёт выше экрана: переключился на другую вкладку и обратно — результаты на месте. */
class SearchState {
    var query by mutableStateOf("")
    var source by mutableStateOf("ytmusic")
    var results by mutableStateOf<List<Track>>(emptyList())
    var loading by mutableStateOf(false)
    var error by mutableStateOf("")
    var searched by mutableStateOf(false)
    var cards by mutableStateOf<List<io.github.daulet123z.musicplayer.core.BrowseItem>>(emptyList())
    /** Открытые поверх поиска страницы (альбом, исполнитель…); последняя — сверху. */
    var pages by mutableStateOf<List<Page>>(emptyList())
}

private val SOURCES = listOf("ytmusic" to "YouTube Music", "soundcloud" to "SoundCloud")

@Composable
fun SearchScreen(state: SearchState) {
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    // Клавиатура иначе закрывает результаты и мини-плеер.
    fun hideKeyboard() { focus.clearFocus(); keyboard?.hide() }
    fun run() {
        val query = state.query.trim()
        if (query.isEmpty()) return
        hideKeyboard()
        state.loading = true
        state.error = ""
        val source = state.source
        scope.launch {
            // Карточки (исполнители, альбомы) — отдельно: не ждём их ради треков.
            state.cards = emptyList()
            launch {
                val cards = runCatching { Core.searchCollections(source, query) }.getOrDefault(emptyList())
                if (source == state.source && query == state.query.trim()) state.cards = cards
            }
            try {
                val found = Core.search(source, query)
                if (source == state.source) state.results = found
            } catch (err: Exception) {
                state.error = err.message ?: "Ошибка поиска"
                state.results = emptyList()
            }
            state.searched = true
            state.loading = false
        }
    }

    state.pages.lastOrNull()?.let { page ->
        val back = { state.pages = state.pages.dropLast(1) }
        androidx.activity.compose.BackHandler(onBack = back)
        PageScreen(page, onBack = back, onOpen = { state.pages = state.pages + it })
        return
    }
    Column(Modifier.fillMaxSize()) {
        ScreenTitle("Поиск")
        TextField(
            value = state.query,
            onValueChange = { state.query = it },
            placeholder = { Text("Песня, исполнитель, альбом") },
            leadingIcon = { Icon(AppIcons.Search, null, tint = Palette.Text2) },
            trailingIcon = {
                if (state.query.isNotEmpty()) IconButton(onClick = { state.query = "" }) {
                    Icon(AppIcons.Clear, "Очистить", tint = Palette.Text2)
                }
            },
            singleLine = true,
            shape = RoundedCornerShape(24.dp),
            colors = TextFieldDefaults.colors(
                focusedContainerColor = Palette.Surface, unfocusedContainerColor = Palette.Surface,
                focusedIndicatorColor = Palette.Surface, unfocusedIndicatorColor = Palette.Surface,
                cursorColor = Palette.Text,
            ),
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { run() }),
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp),
        )
        Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            SOURCES.forEach { (name, title) ->
                FilterChip(
                    selected = state.source == name,
                    onClick = { if (state.source != name) { state.source = name; if (state.searched) run() } },
                    label = { Text(title) },
                    shape = RoundedCornerShape(16.dp),
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = Palette.Text, selectedLabelColor = Palette.Bg,
                        labelColor = Palette.Text,
                    ),
                )
            }
        }
        when {
            state.loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = Palette.Text2)
            }
            state.error.isNotEmpty() -> EmptyState(AppIcons.Search, "Не получилось", state.error)
            state.searched && state.results.isEmpty() -> EmptyState(AppIcons.Search, "Ничего не нашлось", "Попробуй написать иначе")
            !state.searched -> EmptyState(AppIcons.Search, "Что послушаем?", "Ищи на YouTube Music и SoundCloud")
            else -> LazyColumn(Modifier.fillMaxSize()) {
                if (state.cards.isNotEmpty()) item(key = "cards") {
                    Column(Modifier.padding(top = 4.dp, bottom = 12.dp)) {
                        CardRow(state.cards) { state.pages = state.pages + pageFor(state.source, it) }
                    }
                }
                itemsIndexed(state.results, key = { i, t -> "$i:${t.id}" }) { i, track ->
                    TrackRow(track, current = NowPlaying.track == track) { hideKeyboard(); NowPlaying.play(state.results, i) }
                }
            }
        }
    }
}

// --- Библиотека ---------------------------------------------------------------

@Composable
fun LibraryScreen() {
    var liked by remember { mutableStateOf<List<Track>?>(null) }
    var playlists by remember { mutableStateOf<List<Playlist>>(emptyList()) }
    var opened by remember { mutableStateOf(false) }  // открыт список «Понравившиеся»
    LaunchedEffect(Unit) {
        liked = Core.liked()
        playlists = Core.playlists()
    }
    Column(Modifier.fillMaxSize()) {
        ScreenTitle("Библиотека")
        val likes = liked ?: return@Column
        if (opened) {
            Row(Modifier.fillMaxWidth().clickable { opened = false }.padding(horizontal = 16.dp, vertical = 8.dp)) {
                Text("‹ Понравившиеся", color = Palette.Text2, fontSize = 15.sp)
            }
            if (likes.isEmpty()) EmptyState(AppIcons.Heart, "Пока пусто", "Нажми ♡ в плеере — песня появится здесь")
            else LazyColumn {
                itemsIndexed(likes, key = { i, t -> "$i:${t.id}" }) { i, track ->
                    TrackRow(track, NowPlaying.track == track) { NowPlaying.play(likes, i) }
                }
            }
            return@Column
        }
        LibraryRow(AppIcons.HeartFilled, "Понравившиеся", "${likes.size} треков") { opened = true }
        playlists.forEach { p ->
            LibraryRow(AppIcons.Playlist, p.name, "${p.count} треков" + (p.synced?.let { " • $it" } ?: "")) {}
        }
        if (playlists.isEmpty()) {
            Text("Плейлисты с YouTube Music и SoundCloud появятся здесь сами, когда подключишь аккаунты.",
                 color = Palette.Text3, fontSize = 13.sp, modifier = Modifier.padding(16.dp))
        }
    }
}

@Composable
private fun LibraryRow(icon: androidx.compose.ui.graphics.vector.ImageVector, title: String, subtitle: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(56.dp).clip(RoundedCornerShape(4.dp)).background(Palette.Surface), contentAlignment = Alignment.Center) {
            Icon(icon, null, tint = Palette.Text, modifier = Modifier.size(26.dp))
        }
        Spacer(Modifier.width(12.dp))
        Column {
            Text(title, color = Palette.Text, fontSize = 16.sp)
            Text(subtitle, color = Palette.Text2, fontSize = 13.sp)
        }
    }
}

// --- Скачанное ---------------------------------------------------------------

@Composable
fun DownloadsScreen() {
    Column(Modifier.fillMaxSize()) {
        ScreenTitle("Скачанное")
        EmptyState(AppIcons.Download, "Скачанного пока нет",
                   "Скоро: скачивай песни и слушай без интернета")
    }
}

// --- Подключения -------------------------------------------------------------

@Composable
fun ConnectionsScreen() {
    var accounts by remember { mutableStateOf<List<Account>>(emptyList()) }
    LaunchedEffect(Unit) { accounts = Core.accounts() }
    Column(Modifier.fillMaxSize()) {
        ScreenTitle("Подключения")
        Text("Подключи аккаунты — плейлисты и лайки появятся в библиотеке сами.",
             color = Palette.Text2, fontSize = 14.sp, modifier = Modifier.padding(horizontal = 16.dp))
        Spacer(Modifier.height(12.dp))
        accounts.forEach { ConnectionCard(it) }
    }
}

@Composable
private fun ConnectionCard(account: Account) {
    Column(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)
            .clip(RoundedCornerShape(12.dp)).background(Palette.Card)
            .border(1.dp, Palette.Border, RoundedCornerShape(12.dp)).padding(16.dp),
    ) {
        Text(account.title, color = Palette.Text, fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
        Spacer(Modifier.height(4.dp))
        if (account.connected) {
            Text("Подключено: ${account.account}", color = Palette.Ok, fontSize = 14.sp)
        } else {
            Text("Не подключено", color = Palette.Text2, fontSize = 14.sp)
            Text("Вход с телефона появится в одном из следующих обновлений.", color = Palette.Text3, fontSize = 12.sp)
        }
    }
}
