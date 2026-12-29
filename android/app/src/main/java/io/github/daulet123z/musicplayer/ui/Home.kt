package io.github.daulet123z.musicplayer.ui

import androidx.compose.runtime.remember
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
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
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.BrowseItem
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.HomePage
import kotlinx.coroutines.CancellationException

/** Состояние «Главной» живёт выше экрана: ушёл на другую вкладку и вернулся — всё на месте. */
class HomeState {
    var source by mutableStateOf("")
    /** Нажатая кнопка настроения («Тренировка»), "" — вся главная. */
    var chip by mutableStateOf("")
    var page by mutableStateOf<HomePage?>(null)
    var chips by mutableStateOf<List<Pair<String, String>>>(emptyList())
    var loading by mutableStateOf(false)
    var error by mutableStateOf("")
    /** Растёт от кнопки «Обновить»: эффект загрузки запускается заново. */
    var refresh by mutableIntStateOf(0)
    var pages by mutableStateOf<List<Page>>(emptyList())
    val list = LazyListState()
    private var refreshed = 0
    private var loaded = "" to ""   // для какой площадки и настроения страница на экране

    /** Сразу показать прошлую главную, а если она старая — подгрузить свежую. */
    suspend fun load() {
        if (source.isEmpty()) {
            val saved = runCatching { Core.setting("home_source") }.getOrDefault("").trim('"')
            source = saved.takeIf { s -> HOME_SOURCES.any { it.first == s } } ?: HOME_SOURCES.first().first
            return  // эффект запустится снова: сменилась площадка
        }
        val force = refresh != refreshed
        // Настроение выбрано и уже загружено — возвращение на вкладку его не сбрасывает.
        if (chip.isNotEmpty() && !force && page != null && loaded == source to chip) return
        refreshed = refresh
        loaded = "" to ""   // на экране сейчас окажется другая страница
        error = ""
        val saved = if (chip.isEmpty()) runCatching { Core.homeSaved(source) }.getOrNull() else null
        show(saved)
        if (saved != null && saved.fresh && !force) { loading = false; return }
        loading = true
        try {
            val asked = source to chip
            show(Core.home(source, chip))
            loaded = asked
        } catch (err: CancellationException) {
            throw err
        } catch (err: Exception) {
            error = err.message ?: "Не удалось загрузить"
        }
        loading = false
    }

    private fun show(new: HomePage?) {
        if (new != null && chip.isEmpty()) chips = new.chips
        // Свои ряды показали сразу, остальные приехали ниже — список с места не двигаем.
        val shown = page?.rows?.map { it.title }.orEmpty()
        val same = new?.source == page?.source && shown.isNotEmpty() && new?.rows?.take(shown.size)?.map { it.title } == shown
        page = new
        if (!same) list.requestScrollToItem(0)   // scrollToItem ждал бы, пока список появится, — и загрузка встала бы
    }

    fun pick(name: String) {
        if (name == source) return
        source = name
        chip = ""
        chips = emptyList()
        page = null
    }
}

@Composable
private fun Chip(text: String, selected: Boolean, onClick: () -> Unit) {
    FilterChip(
        selected = selected, onClick = onClick, label = { Text(text, maxLines = 1) },
        shape = RoundedCornerShape(16.dp),
        colors = FilterChipDefaults.filterChipColors(
            selectedContainerColor = Palette.Text, selectedLabelColor = Palette.Bg, labelColor = Palette.Text,
        ),
    )
}

/** Главная площадки — те же ряды, что на её сайте. */
@Composable
fun HomeScreen(state: HomeState, onLogin: () -> Unit) {
    // Приложение свернули и открыли снова: подборки могли устареть (load сам решит, пора ли в сеть).
    var returns by remember { mutableIntStateOf(0) }
    val away = remember { booleanArrayOf(false) }
    androidx.lifecycle.compose.LifecycleStartEffect(Unit) {
        if (away[0]) returns++
        away[0] = false
        onStopOrDispose { away[0] = true }
    }
    LaunchedEffect(state.source, state.chip, state.refresh, returns) { state.load() }
    LaunchedEffect(state.source) {
        if (state.source.isNotEmpty()) runCatching { Core.setSetting("home_source", "\"${state.source}\"") }
    }
    state.pages.lastOrNull()?.let { page ->
        val back = { state.pages = state.pages.dropLast(1) }
        BackHandler(onBack = back)
        PageScreen(page, onBack = back, onOpen = { state.pages = state.pages + it })
        return
    }
    fun open(item: BrowseItem) {
        // Песня играет сразу; дальше похожие подберёт автоплей.
        if (item.track != null) NowPlaying.play(listOf(item.track), 0)
        else state.pages = state.pages + pageFor(state.source, item)
    }
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().padding(start = 16.dp, end = 4.dp, top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
            Row(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                HOME_SOURCES.forEach { (name, title) -> Chip(title, state.source == name) { state.pick(name) } }
            }
            if (state.loading && state.page != null) {
                Box(Modifier.size(48.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(Modifier.size(20.dp), color = Palette.Text2, strokeWidth = 2.dp)
                }
            } else IconButton(onClick = { state.refresh++ }) { Icon(AppIcons.Refresh, "Обновить", tint = Palette.Text2) }
        }
        if (state.chips.isNotEmpty()) {
            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(state.chips) { (text, param) ->
                    // Нажать ещё раз — вернуть всю главную.
                    Chip(text, state.chip == param) { state.chip = if (state.chip == param) "" else param }
                }
            }
        }
        val page = state.page
        when {
            page != null -> LazyColumn(Modifier.fillMaxSize(), state = state.list) {
                item { HomeNote(page, onLogin) }
                if (state.error.isNotEmpty()) item {
                    Text("Не удалось обновить: ${state.error}", color = Palette.Text2, fontSize = 13.sp,
                         modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
                }
                itemsIndexed(page.rows) { _, row ->
                    Column(Modifier.padding(bottom = 12.dp)) {
                        Text(row.title, color = Palette.Text, fontSize = 20.sp, fontWeight = FontWeight.Bold,
                             modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 10.dp, bottom = 10.dp))
                        CardRow(row.items, ::open)
                    }
                }
                if (page.rows.isEmpty()) item {
                    Text("Здесь пока пусто.", color = Palette.Text2, fontSize = 14.sp, modifier = Modifier.padding(16.dp))
                }
            }
            state.error.isNotEmpty() -> EmptyState(AppIcons.Music, "Не получилось загрузить", state.error)
            else -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Palette.Text2) }
        }
    }
}

/** Без входа главная общая, с недействительным — тоже: говорим об этом и ведём в «Подключения». */
@Composable
private fun HomeNote(page: HomePage, onLogin: () -> Unit) {
    if (page.personal) return
    val title = HOME_SOURCES.firstOrNull { it.first == page.source }?.second ?: page.source
    Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp))
               .background(Palette.Surface).padding(14.dp)) {
        Text(if (page.connected) "$title больше не принимает сохранённый вход, поэтому главная общая. Войди заново — появятся твои подборки."
             else "Это общая главная. Войди в $title — появятся твои подборки.", color = Palette.Text, fontSize = 14.sp)
        Spacer(Modifier.height(10.dp))
        PillButton(if (page.connected) "Войти заново" else "Войти", AppIcons.Link, onClick = onLogin)
    }
}
