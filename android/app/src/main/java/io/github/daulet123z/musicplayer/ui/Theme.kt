package io.github.daulet123z.musicplayer.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

/** Цвета — те же, что у плеера на ПК (player/ui/theme.py). */
object Palette {
    val Bg = Color(0xFF030303)        // фон
    val Surface = Color(0xFF212121)   // мини-плеер, поля ввода
    val Card = Color(0xFF151515)      // карточки подключений
    val Border = Color(0xFF2E2E2E)
    val Selected = Color(0xFF333333)
    val Text = Color(0xFFFFFFFF)
    val Text2 = Color(0xFFAAAAAA)     // исполнитель, длительность
    val Text3 = Color(0xFF717171)     // подсказки
    val Accent = Color(0xFFFF0000)    // красный YouTube: прогресс
    val Like = Color(0xFFFF4E45)
    val Ok = Color(0xFF6FCF6F)        // «подключено»
    val Track = Color(0xFF4D4D4D)     // незаполненная часть ползунка
}

@Composable
fun MusicTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = darkColorScheme(
            primary = Palette.Text, onPrimary = Color.Black,
            secondary = Palette.Accent,
            background = Palette.Bg, onBackground = Palette.Text,
            surface = Palette.Bg, onSurface = Palette.Text,
            surfaceVariant = Palette.Surface, onSurfaceVariant = Palette.Text2,
            surfaceContainer = Palette.Bg,  // фон нижней навигации
            secondaryContainer = Palette.Selected, onSecondaryContainer = Palette.Text,
            outline = Palette.Border,
        ),
        content = content,
    )
}
