package io.github.daulet123z.musicplayer.ui

import androidx.compose.runtime.mutableIntStateOf
import android.widget.Toast
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.daulet123z.musicplayer.core.Core
import io.github.daulet123z.musicplayer.core.Track
import io.github.daulet123z.musicplayer.downloads.Downloads
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** Для какой песни Spotify выбираем запись; null — окно закрыто. */
object RecordingPicker {
    var track by mutableStateOf<Track?>(null)
}

/**
 * «Выбрать другую запись», как на ПК: плеер подбирает песне Spotify запись сам, но
 * иногда ошибается или не находит. Здесь её выбирают руками — выбор запоминается навсегда.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RecordingSheet() {
    val track = RecordingPicker.track ?: return
    val context = LocalContext.current
    val focus = LocalFocusManager.current
    var query by remember(track) { mutableStateOf("${track.artist} ${track.title}") }
    var asked by remember(track) { mutableStateOf(query) }  // что ищем сейчас
    var found by remember(track) { mutableStateOf<List<Track>?>(null) }
    var current by remember(track) { mutableStateOf("") }
    var error by remember(track) { mutableStateOf("") }
    var attempt by remember(track) { mutableIntStateOf(0) }  // тот же запрос ещё раз — после ошибки сети
    LaunchedEffect(track, asked, attempt) {
        found = null
        error = ""
        try {
            Core.recordings(track, asked).let { (tracks, now) -> found = tracks; current = now }
        } catch (err: CancellationException) {
            throw err
        } catch (err: Exception) {
            error = err.message ?: "Поиск не удался"
        }
    }

    fun choose(chosen: Track) {
        RecordingPicker.track = null
        LibraryStore.scope.launch {
            try {
                Core.chooseRecording(track, chosen)
                if (Downloads.key(track) in Downloads.done) Downloads.delete(track)  // скачана была прежняя запись
                NowPlaying.reload(track)
                Toast.makeText(context, "Теперь играет так: ${chosen.artist} — ${chosen.title}", Toast.LENGTH_LONG).show()
            } catch (err: CancellationException) {
                throw err
            } catch (err: Exception) {
                Toast.makeText(context, err.message ?: "Не получилось", Toast.LENGTH_LONG).show()
            }
        }
    }

    ModalBottomSheet(onDismissRequest = { RecordingPicker.track = null }, containerColor = Palette.Surface,
                     sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)) {
        Column(Modifier.fillMaxWidth().fillMaxHeight(0.85f).padding(horizontal = 16.dp)) {
            Text("Какой записью играть?", color = Palette.Text, fontSize = 18.sp, fontWeight = FontWeight.Bold)
            Text("В Spotify: ${track.artist} — ${track.title}" + (track.duration?.let { " • ${formatTime(it)}" } ?: ""),
                 color = Palette.Text2, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(10.dp))
            OutlinedTextField(query, { query = it }, singleLine = true, colors = fieldColors(), modifier = Modifier.fillMaxWidth(),
                              keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                              keyboardActions = KeyboardActions(onSearch = { focus.clearFocus(); if (query.isNotBlank()) { asked = query.trim(); attempt++ } }))
            Spacer(Modifier.height(8.dp))
            val list = found
            when {
                error.isNotEmpty() -> Text(error, color = Palette.Like, fontSize = 14.sp)
                list == null -> Box(Modifier.fillMaxWidth().padding(32.dp), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(color = Palette.Text2)
                }
                list.isEmpty() -> Text("Ничего не нашлось. Попробуй написать иначе.", color = Palette.Text2, fontSize = 14.sp)
                else -> LazyColumn(Modifier.weight(1f)) {
                    itemsIndexed(list, key = { i, t -> "$i:${t.id}" }) { _, t -> RecordingRow(t, "${t.source}:${t.id}" == current) { choose(t) } }
                }
            }
        }
    }
}

@Composable
private fun RecordingRow(track: Track, current: Boolean, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        Cover(track.thumbnail, 48.dp)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(track.title, color = Palette.Text, fontSize = 15.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(listOfNotNull(track.artist, "видео".takeIf { track.kind == "video" }, "SoundCloud".takeIf { track.source == "soundcloud" })
                     .joinToString(" • "), color = Palette.Text2, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (current) Text("сейчас играет эта", color = Palette.Ok, fontSize = 12.sp)
        }
        track.duration?.let { Text(formatTime(it), color = Palette.Text2, fontSize = 13.sp) }
    }
}
