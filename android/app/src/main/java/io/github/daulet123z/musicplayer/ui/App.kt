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

private data class Tab(val title: String, val icon: ImageVector)

private val TABS = listOf(
    Tab("Поиск", AppIcons.Search),
    Tab("Библиотека", AppIcons.Library),
    Tab("Скачанное", AppIcons.Download),
    Tab("Подключения", AppIcons.Link),
)

/** Каркас приложения: экран вкладки, мини-плеер, нижняя навигация; поверх — полноэкранный плеер. */
@Composable
fun App() {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    var fullPlayer by rememberSaveable { mutableStateOf(false) }
    val search = remember { SearchState() }
    LaunchedEffect(Unit) { NowPlaying.loadSettings() }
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
                    0 -> SearchScreen(search)
                    1 -> LibraryScreen()
                    2 -> DownloadsScreen()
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
                        label = { Text(t.title, maxLines = 1) },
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
    }
    // «Назад» (жест с края экрана) сначала сворачивает плеер, а не закрывает приложение.
    BackHandler(enabled = fullPlayer) { fullPlayer = false }
}
