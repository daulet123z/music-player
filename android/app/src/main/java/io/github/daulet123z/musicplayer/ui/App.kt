package io.github.daulet123z.musicplayer.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core

/** Текст, которым поделились с приложением (MainActivity кладёт, App открывает). */
object SharedLink {
    var text by mutableStateOf<String?>(null)
}

/** Просьба открыть страницу исполнителя — из плеера или меню песни (App откроет в поиске). */
object ArtistLink {
    var page by mutableStateOf<Page.Artist?>(null)
        private set

    fun open(source: String, link: Pair<String, String>) { page = Page.Artist(source, link.second, link.first) }

    fun done() { page = null }
}

private data class Tab(val title: String, val icon: ImageVector)

private const val HOME_TAB = 0
private const val SEARCH_TAB = 1
const val LIBRARY_TAB = 2
private const val DOWNLOADS_TAB = 3
private const val CONNECTIONS_TAB = 4

private val TABS = listOf(
    Tab("Главная", AppIcons.Home),
    Tab("Поиск", AppIcons.Search),
    Tab("Библиотека", AppIcons.Library),
    Tab("Скачанное", AppIcons.Download),
    Tab("Подключения", AppIcons.Link),
)

/** Каркас приложения: экран вкладки, мини-плеер, нижняя навигация; поверх — полноэкранный плеер. */
@Composable
fun App(startTab: Int = HOME_TAB) {
    var tab by rememberSaveable { mutableIntStateOf(startTab) }
    var fullPlayer by rememberSaveable { mutableStateOf(false) }
    val search = remember { SearchState() }
    val home = remember { HomeState() }
    val library = remember { LibraryState() }
    val context = androidx.compose.ui.platform.LocalContext.current
    LaunchedEffect(Unit) {
        NowPlaying.loadSettings()
        // Плейлисты аккаунтов — при запуске (если давно не обновлялись); дальше — фоновая работа раз в 3 часа.
        if (runCatching { Core.syncAll(maxAge = 30 * 60.0) }.getOrDefault(emptyMap()).isNotEmpty()) LibraryStore.changed()
    }
    // Вышла ли новая версия — каждый раз, когда приложение открывают (на GitHub — не чаще раза в день).
    androidx.lifecycle.compose.LifecycleStartEffect(Unit) {
        Updates.check(context)
        Reports.check()
        onStopOrDispose { }
    }
    // «Поделиться → Music Player»: песню — играть, плейлист или исполнителя — открыть в поиске.
    // Ключ эффекта не трогаем: раньше обнуление SharedLink.text перезапускало
    // эффект и отменяло открытие ссылки на полпути («coroutine was canceled»).
    LaunchedEffect(Unit) {
        androidx.compose.runtime.snapshotFlow { SharedLink.text }.collect { shared ->
        val text = shared ?: return@collect
        SharedLink.text = null
        android.widget.Toast.makeText(context, "Открываю ссылку…", android.widget.Toast.LENGTH_SHORT).show()
        try {
            val link = Core.openLink(text)
            when (link.kind) {
                "track" -> { NowPlaying.play(listOfNotNull(link.track), 0); fullPlayer = true }
                "artist" -> { tab = SEARCH_TAB; fullPlayer = false; search.pages = search.pages + Page.Artist(link.source, link.id, link.title) }
                else -> {
                    tab = SEARCH_TAB
                    fullPlayer = false
                    val item = io.github.daulet123z.musicplayer.core.BrowseItem("playlist", link.id, link.title, "", "")
                    search.pages = search.pages + Page.Collection(link.source, item)
                }
            }
        } catch (err: kotlinx.coroutines.CancellationException) {
            throw err
        } catch (err: Exception) {
            android.widget.Toast.makeText(context, err.message ?: "Не получилось открыть ссылку", android.widget.Toast.LENGTH_LONG).show()
        }
        }
    }
    LaunchedEffect(ArtistLink.page) {
        val page = ArtistLink.page ?: return@LaunchedEffect
        tab = SEARCH_TAB
        fullPlayer = false
        if (search.pages.lastOrNull() != page) search.pages = search.pages + page
        ArtistLink.done()
    }
    // Позиция песни для ползунков: плеер о ней не сообщает, спрашиваем сами, пока играет.
    LaunchedEffect(NowPlaying.playing) {
        while (NowPlaying.playing) {
            NowPlaying.tick()
            kotlinx.coroutines.delay(500)
        }
    }

    Box(Modifier.fillMaxSize().background(Palette.Bg)) {
        Column(Modifier.fillMaxSize()) {
            Box(Modifier.weight(1f).windowInsetsPadding(WindowInsets.statusBars)) {
                when (tab) {
                    HOME_TAB -> HomeScreen(home, onLogin = { tab = CONNECTIONS_TAB })
                    SEARCH_TAB -> SearchScreen(search)
                    LIBRARY_TAB -> LibraryScreen(library)
                    DOWNLOADS_TAB -> DownloadsScreen()
                    else -> ConnectionsScreen()
                }
            }
            NowPlaying.track?.let { MiniPlayer(it, onOpen = { fullPlayer = true }) }
            // Навигация сама отступает от системной полосы жестов Samsung.
            NavigationBar(containerColor = Palette.Bg) {
                TABS.forEachIndexed { i, t ->
                    NavigationBarItem(
                        selected = tab == i,
                        onClick = { tab = i },
                        icon = { Icon(t.icon, null) },
                        label = { Text(t.title, fontSize = 11.sp, maxLines = 1, softWrap = false) },
                        colors = NavigationBarItemDefaults.colors(
                            selectedIconColor = Palette.Text, selectedTextColor = Palette.Text,
                            unselectedIconColor = Palette.Text2, unselectedTextColor = Palette.Text2,
                            indicatorColor = Palette.Selected,
                        ),
                    )
                }
            }
        }
        AnimatedVisibility(fullPlayer && NowPlaying.track != null,
                           enter = slideInVertically { it }, exit = slideOutVertically { it }) {
            FullPlayer(onClose = { fullPlayer = false })
        }
        TrackMenuSheet()
        RecordingSheet()
        UpdateDialog()
        if (!Updates.asking) ReportNewsDialog()  // два окна сразу — путаница
    }
    // «Назад» (жест с края экрана) сначала сворачивает плеер, а не закрывает приложение.
    // Появляется вместе с плеером: из нескольких обработчиков срабатывает тот, что добавлен последним.
    if (fullPlayer && NowPlaying.track != null) BackHandler { fullPlayer = false }
}
