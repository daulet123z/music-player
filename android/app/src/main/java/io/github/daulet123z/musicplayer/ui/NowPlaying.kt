package io.github.daulet123z.musicplayer.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.daulet123z.musicplayer.core.Track

/**
 * Что сейчас «играет» — для мини-плеера и полноэкранного плеера.
 *
 * Этап A3: только состояние, без звука. На этапе A4 его заменит связь с
 * сервисом воспроизведения (ExoPlayer), а экраны останутся как есть.
 */
object NowPlaying {
    var queue by mutableStateOf<List<Track>>(emptyList())
        private set
    var index by mutableStateOf(-1)
        private set
    var playing by mutableStateOf(false)
    var position by mutableStateOf(0.0)

    val track: Track? get() = queue.getOrNull(index)

    fun play(tracks: List<Track>, start: Int) {
        queue = tracks
        index = start
        position = 0.0
        playing = true
    }

    fun next() {
        if (index < queue.lastIndex) { index++; position = 0.0 }
    }

    fun previous() {
        if (position > 3 || index == 0) position = 0.0 else { index--; position = 0.0 }
    }
}
