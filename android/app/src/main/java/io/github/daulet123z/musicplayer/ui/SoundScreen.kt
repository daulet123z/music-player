package io.github.daulet123z.musicplayer.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.playback.Sound
import kotlinx.coroutines.launch
import java.util.Locale
import kotlin.math.roundToInt

/** Варианты плавного перехода — как на ПК, секунды; 0 — выключен. */
private val CROSSFADE = listOf(0, 2, 3, 5, 8, 12)

/**
 * «Звук» — как окно эквалайзера на ПК: включатель, пресеты, 10 полос,
 * выравнивание громкости и плавный переход. Всё слышно сразу.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SoundSheet(onClose: () -> Unit) {
    LaunchedEffect(Unit) { runCatching { Sound.load() } }
    val scope = LibraryStore.scope  // закрыли панель посреди сохранения — пусть всё равно сохранится
    ModalBottomSheet(onDismissRequest = onClose, containerColor = Palette.Surface,
                     sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        val c = Sound.config ?: return@ModalBottomSheet
        Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 20.dp).padding(bottom = 24.dp)) {
            Text("Звук", color = Palette.Text, fontSize = 20.sp, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(8.dp))

            Toggle("Эквалайзер", c.eq.preset.takeIf { c.eq.enabled } ?: "Выключен", c.eq.enabled) { on ->
                scope.launch { runCatching { Sound.setEqualizer(on) } }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()).padding(vertical = 8.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                c.presets.keys.forEach { name ->
                    Chip(name, c.eq.enabled && c.eq.preset == name) { scope.launch { runCatching { Sound.setEqualizer(true, preset = name) } } }
                }
            }
            c.bands.forEachIndexed { i, freq ->
                val gain = c.eq.gains.getOrElse(i) { 0.0 }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(if (freq >= 1000) "${freq / 1000}к" else "$freq", color = Palette.Text2, fontSize = 12.sp,
                         modifier = Modifier.width(40.dp))
                    Slider(
                        value = gain.toFloat(),
                        onValueChange = { v ->
                            val g = (v * 2).roundToInt() / 2.0  // шаг 0,5 дБ
                            Sound.preview(c.eq.gains.toMutableList().also { it[i] = g })
                        },
                        onValueChangeFinished = { scope.launch { runCatching { Sound.setEqualizer(true, gains = Sound.config?.eq?.gains) } } },
                        valueRange = -c.maxGain.toFloat()..c.maxGain.toFloat(),
                        colors = SliderDefaults.colors(
                            thumbColor = Palette.Text,
                            activeTrackColor = if (c.eq.enabled) Palette.Accent else Palette.Text3,
                            inactiveTrackColor = Palette.Bg,
                        ),
                        modifier = Modifier.weight(1f).height(36.dp),
                    )
                    Text(if (gain == 0.0) "0" else String.format(Locale("ru"), "%+.1f", gain),
                         color = Palette.Text2, fontSize = 12.sp, modifier = Modifier.width(44.dp).padding(start = 6.dp))
                }
            }

            Spacer(Modifier.height(12.dp))
            Toggle("Выравнивать громкость", "Тихие и громкие песни звучат ровнее", c.normalize) { on ->
                scope.launch { runCatching { Sound.setNormalize(on) } }
            }

            Spacer(Modifier.height(12.dp))
            Text("Плавный переход", color = Palette.Text, fontSize = 15.sp)
            Text("Конец песни затихает, следующая нарастает", color = Palette.Text2, fontSize = 12.sp)
            Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CROSSFADE.forEach { s ->
                    Chip(if (s == 0) "Выкл." else "$s с", c.crossfade == s) { scope.launch { runCatching { Sound.setCrossfade(s) } } }
                }
            }
        }
    }
}

@Composable
private fun Toggle(title: String, hint: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().clickable { onChange(!checked) }.padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f)) {
            Text(title, color = Palette.Text, fontSize = 15.sp)
            Text(hint, color = Palette.Text2, fontSize = 12.sp)
        }
        Switch(checked = checked, onCheckedChange = onChange, colors = SwitchDefaults.colors(
            checkedThumbColor = Palette.Bg, checkedTrackColor = Palette.Text,
            uncheckedThumbColor = Palette.Text2, uncheckedTrackColor = Palette.Bg,
        ))
    }
}

@Composable
private fun Chip(text: String, selected: Boolean, onClick: () -> Unit) {
    Text(text, color = if (selected) Palette.Bg else Palette.Text, fontSize = 13.sp,
         modifier = Modifier.clip(RoundedCornerShape(16.dp))
             .background(if (selected) Palette.Text else Palette.Bg)
             .clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 8.dp))
}
