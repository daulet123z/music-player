package io.github.daulet123z.musicplayer

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.ui.App
import io.github.daulet123z.musicplayer.ui.AppIcons
import io.github.daulet123z.musicplayer.ui.MusicTheme
import io.github.daulet123z.musicplayer.ui.Palette

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MusicTheme {
                // Сначала запускаем ядро (Python, база, вход) — это доли секунды;
                // до тех пор — заставка с нотой.
                var ready by remember { mutableStateOf(false) }
                var error by remember { mutableStateOf("") }
                LaunchedEffect(Unit) {
                    try { Core.start(this@MainActivity); ready = true }
                    catch (err: Exception) { error = err.message ?: "Не удалось запустить" }
                }
                if (ready) App()
                else Box(Modifier.fillMaxSize().background(Palette.Bg), contentAlignment = Alignment.Center) {
                    if (error.isEmpty()) Icon(AppIcons.Music, null, tint = Palette.Accent, modifier = Modifier.size(64.dp))
                    else Text(error, color = Palette.Text, modifier = Modifier.padding(32.dp))
                }
            }
        }
    }
}
