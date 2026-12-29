package io.github.daulet123z.musicplayer.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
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
import androidx.compose.foundation.lazy.items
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
    /** Фильтры площадки и выбранный: "" — всё вместе. */
    var kinds by mutableStateOf<List<Pair<String, String>>>(emptyList())
    var kind by mutableStateOf("")
    /** Найденное с фильтром «Плейлисты», «Альбомы», «Исполнители». */
    var items by mutableStateOf<List<io.github.daulet123z.musicplayer.core.BrowseItem>>(emptyList())
    /** Чьё найденное на экране: кнопку площадки могли уже переключить. */
    var foundSource = "ytmusic"
    /** Последний запрос: поле могли очистить, а площадку или фильтр — сменить. */
    var asked = ""
    val list = androidx.compose.foundation.lazy.LazyListState()
    /** Номер поиска: ответ на прежний, пришедший позже, не нужен. */
    var request = 0
    var cards by mutableStateOf<List<io.github.daulet123z.musicplayer.core.BrowseItem>>(emptyList())
    /** Открытые поверх поиска страницы (альбом, исполнитель…); последняя — сверху. */
    var pages by mutableStateOf<List<Page>>(emptyList())
}

/** Где ищем. У Spotify поиска нет: его песни играют отсюда же. */
val SOURCES = listOf("ytmusic" to "YouTube Music", "soundcloud" to "SoundCloud")

/** Чьи главные показываем. */
val HOME_SOURCES = SOURCES + ("spotify" to "Spotify")

@Composable
fun SearchScreen(state: SearchState) {
    val scope = LibraryStore.scope  // уйдут на другую вкладку — поиск закончится, а не оборвётся
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    // Клавиатура иначе закрывает результаты и мини-плеер.
    fun hideKeyboard() { focus.clearFocus(); keyboard?.hide() }
    fun run() {
        val query = state.query.trim().ifEmpty { state.asked }
        if (query.isEmpty()) return
        state.asked = query
        hideKeyboard()
        state.loading = true
        state.error = ""
        val source = state.source
        val request = ++state.request
        scope.launch {
            state.cards = emptyList()
            val kinds = runCatching { Core.searchKinds(source) }.getOrDefault(emptyList())
            if (request != state.request) return@launch
            state.kinds = kinds
            if (state.kinds.none { it.first == state.kind }) state.kind = ""  // видео в SoundCloud, например, нет
            val kind = state.kind
            // Карточки (исполнители, альбомы) — отдельно: не ждём их ради треков.
            if (kind.isEmpty()) launch {
                val cards = runCatching { Core.searchCollections(source, query) }.getOrDefault(emptyList())
                if (request == state.request) {
                    // Список держится за первую песню, и карточки, пришедшие после песен, спрятались бы над ней.
                    val top = state.list.firstVisibleItemIndex == 0 && state.list.firstVisibleItemScrollOffset == 0
                    state.foundSource = source
                    state.cards = cards
                    if (top) state.list.requestScrollToItem(0)
                }
            }
            var found: Pair<List<Track>, List<io.github.daulet123z.musicplayer.core.BrowseItem>> = emptyList<Track>() to emptyList()
            var error = ""
            try {
                found = if (kind.isEmpty()) Core.search(source, query) to emptyList() else Core.searchKind(source, query, kind)
            } catch (err: kotlinx.coroutines.CancellationException) {
                throw err
            } catch (err: Exception) {
                error = err.message ?: "Ошибка поиска"
            }
            if (request != state.request) return@launch
            state.foundSource = source
            state.list.requestScrollToItem(0)
            state.results = found.first
            state.items = found.second
            state.error = error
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
                    onClick = { if (state.source != name) { state.source = name; if (state.searched || state.loading) run() } },
                    label = { Text(title) },
                    shape = RoundedCornerShape(16.dp),
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = Palette.Text, selectedLabelColor = Palette.Bg,
                        labelColor = Palette.Text,
                    ),
                )
            }
        }
        if (state.searched && state.kinds.isNotEmpty()) {
            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(listOf("" to "Все") + state.kinds) { (kind, title) ->
                    FilterChip(
                        selected = state.kind == kind,
                        onClick = { if (state.kind != kind) { state.kind = kind; run() } },
                        label = { Text(title) },
                        shape = RoundedCornerShape(16.dp),
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Palette.Text, selectedLabelColor = Palette.Bg, labelColor = Palette.Text,
                        ),
                    )
                }
            }
        }
        when {
            state.loading -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                CircularProgressIndicator(color = Palette.Text2)
            }
            state.error.isNotEmpty() -> EmptyState(AppIcons.Search, "Не получилось", state.error)
            state.searched && state.results.isEmpty() && state.items.isEmpty() -> EmptyState(AppIcons.Search, "Ничего не нашлось", "Попробуй написать иначе")
            !state.searched -> EmptyState(AppIcons.Search, "Что послушаем?", "Ищи на YouTube Music и SoundCloud")
            else -> LazyColumn(Modifier.fillMaxSize(), state = state.list) {
                if (state.cards.isNotEmpty()) item(key = "cards") {
                    Column(Modifier.padding(top = 4.dp, bottom = 12.dp)) {
                        CardRow(state.cards) { state.pages = state.pages + pageFor(state.foundSource, it) }
                    }
                }
                itemsIndexed(state.items, key = { i, it -> "card$i:${it.id}" }) { _, item ->
                    BrowseRow(item) { hideKeyboard(); state.pages = state.pages + pageFor(state.foundSource, item) }
                }
                itemsIndexed(state.results, key = { i, t -> "$i:${t.id}" }) { i, track ->
                    TrackRow(track, current = NowPlaying.track == track) { hideKeyboard(); NowPlaying.play(state.results, i) }
                }
            }
        }
    }
}

