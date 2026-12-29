"""Своя библиотека: лайки, плейлисты и сохранённое состояние плеера.

Почему SQLite, а не JSON-файл:
- sqlite3 есть в стандартной библиотеке Python, ничего ставить не нужно;
- изменение пишется сразу и атомарно: если плеер упадёт посреди записи,
  база не превратится в обрезанный, нечитаемый файл (с JSON такое бывает);
- поиск, сортировка, «есть ли трек в лайках» — обычные SQL-запросы,
  и с тысячами треков всё остаётся быстрым.

Как устроено: метаданные трека (название, обложка...) лежат один раз в
таблице tracks, а лайки, плейлисты и очередь ссылаются на него по
(source, id). Один трек в трёх плейлистах — одна строка в tracks.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, NamedTuple

from .sources import Track

# Структура базы меняется по шагам — миграциям. Номер последнего выполненного
# шага хранится в самом файле базы (PRAGMA user_version). При запуске база
# проходит все шаги, которых ещё не видела: новая — с 1-го, существующая
# (созданная прошлой версией плеера) — только новые. Старые шаги НЕ меняем
# никогда: по ним уже обновились чьи-то базы. Нужны изменения — новый шаг.

SCHEMA_V1 = """
CREATE TABLE tracks (
    source    TEXT NOT NULL,
    id        TEXT NOT NULL,
    title     TEXT NOT NULL,
    artist    TEXT NOT NULL DEFAULT '',
    album     TEXT NOT NULL DEFAULT '',
    duration  REAL,
    kind      TEXT NOT NULL DEFAULT 'song',
    thumbnail TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (source, id)
);
CREATE TABLE likes (
    source   TEXT NOT NULL,
    id       TEXT NOT NULL,
    liked_at REAL NOT NULL,
    PRIMARY KEY (source, id),
    FOREIGN KEY (source, id) REFERENCES tracks (source, id)
);
CREATE TABLE playlists (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at REAL NOT NULL
);
-- Порядок треков в плейлисте хранится явно (position): у SQL-таблиц
-- своего порядка строк нет.
CREATE TABLE playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists (id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    source      TEXT NOT NULL,
    id          TEXT NOT NULL,
    PRIMARY KEY (playlist_id, position),
    FOREIGN KEY (source, id) REFERENCES tracks (source, id)
);
CREATE TABLE queue_items (
    position INTEGER PRIMARY KEY,
    source   TEXT NOT NULL,
    id       TEXT NOT NULL,
    FOREIGN KEY (source, id) REFERENCES tracks (source, id)
);
-- Прочее состояние (громкость, режим повтора...) — пары ключ/значение в JSON.
CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Шаг 2: плейлист может быть копией плейлиста из источника (импорт по ссылке).
# Запоминаем оригинал, чтобы кнопкой «Обновить» подтягивать изменения.
# ALTER TABLE ... ADD COLUMN не трогает существующие строки: у старых
# плейлистов новые колонки просто будут NULL (= «свой, не импортированный»).
SCHEMA_V2 = """
ALTER TABLE playlists ADD COLUMN remote_source TEXT;
ALTER TABLE playlists ADD COLUMN remote_id TEXT;
"""

# Кэш текстов песен. data — JSON (Lyrics.to_json) или NULL: «искали — не нашли».
# Без внешнего ключа на tracks: текст нужен и для треков, которых нет в библиотеке.
SCHEMA_V3 = """
CREATE TABLE lyrics (
    source     TEXT NOT NULL,
    id         TEXT NOT NULL,
    data       TEXT,
    fetched_at REAL NOT NULL,
    PRIMARY KEY (source, id)
);
"""

# Шаг 4: скачанные для офлайна треки. Сам файл — на диске (path, полный путь),
# в базе — какой трек где лежит. Метаданные — в tracks (по внешнему ключу):
# так скачанное можно показать списком даже без сети.
SCHEMA_V4 = """
CREATE TABLE downloads (
    source        TEXT NOT NULL,
    id            TEXT NOT NULL,
    path          TEXT NOT NULL,
    size          INTEGER NOT NULL,
    downloaded_at REAL NOT NULL,
    PRIMARY KEY (source, id),
    FOREIGN KEY (source, id) REFERENCES tracks (source, id)
);
"""

# Шаг 5: плейлисты, которые плеер сам держит в соответствии с аккаунтом
# площадки (страница «Подключения»). Отличаются от импортированных по ссылке:
# их состав и название ведёт площадка, а удалённые там — удаляются и здесь.
SCHEMA_V5 = """
ALTER TABLE playlists ADD COLUMN synced INTEGER NOT NULL DEFAULT 0;
"""

# Шаг 6: исполнители трека со ссылками на их страницы (Track.artists) —
# JSON [[имя, id], ...]; '' — неизвестны (старые записи, локальные файлы).
SCHEMA_V6 = """
ALTER TABLE tracks ADD COLUMN artists TEXT NOT NULL DEFAULT '';
"""

# Шаг 7: сдвиг текста песни (секунды; + — строки позже). Бывает, текст из
# базы спешит или отстаёт от записи; поправил один раз — запомнили для трека.
SCHEMA_V7 = """
ALTER TABLE lyrics ADD COLUMN shift REAL NOT NULL DEFAULT 0;
"""

# Шаг 8: можно ли менять состав плейлиста аккаунта (0 — чужой, только слушать).
# У старых записей 1: правильное значение проставит ближайшая синхронизация.
SCHEMA_V8 = """
ALTER TABLE playlists ADD COLUMN editable INTEGER NOT NULL DEFAULT 1;
"""

# Закреплённые плейлисты. Ключ — «площадка:id», а не номер строки: при смене
# аккаунта его плейлисты удаляются из базы и потом создаются заново, а
# закрепление должно остаться. У своих плейлистов ключ — «local:номер».
SCHEMA_V9 = """
CREATE TABLE playlist_pins (
    key       TEXT PRIMARY KEY,
    pinned_at REAL NOT NULL
);
"""

# Шаг 10: история — что и когда слушали (по-настоящему, а не пролистали). По ней
# строятся ряды «Недавно играло» и «Давно не слушали». Никуда не отправляется.
SCHEMA_V10 = """
CREATE TABLE plays (
    source    TEXT NOT NULL,
    id        TEXT NOT NULL,
    played_at REAL NOT NULL,
    FOREIGN KEY (source, id) REFERENCES tracks (source, id)
);
CREATE INDEX plays_time ON plays (played_at);
"""
MAX_PLAYS = 20_000   # лет на десять; старше — забываем
MIGRATIONS = [SCHEMA_V1, SCHEMA_V2, SCHEMA_V3, SCHEMA_V4, SCHEMA_V5, SCHEMA_V6, SCHEMA_V7,
              SCHEMA_V8, SCHEMA_V9, SCHEMA_V10]  # шаг N = MIGRATIONS[N - 1]
# «Не нашли текст» помним неделю: вдруг его потом добавят в базу.
LYRICS_NOT_FOUND_TTL = 7 * 24 * 3600
SCHEMA_VERSION = len(MIGRATIONS)

_PIN_KEY = "COALESCE(p.remote_source || ':' || p.remote_id, 'local:' || p.id)"
_TRACK_COLUMNS = "t.source, t.id, t.title, t.artist, t.album, t.duration, t.kind, t.thumbnail, t.artists"


def _artists_to_json(artists: tuple[tuple[str, str], ...]) -> str:
    return json.dumps([list(a) for a in artists], ensure_ascii=False) if artists else ""


def _artists_from_json(data: str) -> tuple[tuple[str, str], ...]:
    try:
        return tuple((str(name), str(aid)) for name, aid in json.loads(data)) if data else ()
    except (ValueError, TypeError):
        return ()  # испорченная запись — просто без ссылок


class SyncResult(NamedTuple):
    created: int
    updated: int              # сколько существующих плейлистов реально изменилось
    deleted: int
    changed: frozenset[int]   # id плейлистов, которые создали или изменили, — их и перерисовать


def _same_track(old: tuple, new: Track) -> bool:
    """Трек в базе (строка _TRACK_COLUMNS) совпадает с пришедшим с площадки?
    Пустые длительность и ссылки у нового не считаются отличием: _save_track
    их и так не затирает."""
    source, tid, title, artist, album, duration, kind, thumbnail, artists = old
    return ((source, tid, title, artist, album, kind, thumbnail) ==
            (new.source, new.id, new.title, new.artist, new.album, new.kind, new.thumbnail)
            and (new.duration is None or duration == new.duration)
            and (not new.artists or _artists_to_json(new.artists) == artists))


def _row_to_track(row: tuple) -> Track:
    *fields, artists = row  # порядок колонок = порядок полей Track
    return Track(*fields, artists=_artists_from_json(artists))


def _count(tracks: list[Track], track: Track) -> int:
    return sum((t.source, t.id) == (track.source, track.id) for t in tracks)


class Library:
    def __init__(self, path: str | Path) -> None:
        """path — файл базы; ":memory:" — база в памяти (для тестов)."""
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA foreign_keys = ON")  # в SQLite по умолчанию выключено
        self._edits = 0                        # счётчик изменений плейлистов — см. sync_mark
        self._edited_at: dict[int, int] = {}   # плейлист -> номер последнего изменения
        self._migrate()

    def close(self) -> None:
        self._db.close()

    @property
    def schema_version(self) -> int:
        # user_version — свободное число в заголовке файла SQLite. Храним в нём
        # номер последней миграции: 0 — база только что создана и пуста.
        return self._db.execute("PRAGMA user_version").fetchone()[0]

    def _migrate(self) -> None:
        version = self.schema_version
        if version > SCHEMA_VERSION:
            raise RuntimeError(
                f"База создана более новой версией плеера (схема {version}, а мы знаем до {SCHEMA_VERSION})"
            )
        for step in range(version + 1, SCHEMA_VERSION + 1):
            # Каждый шаг — отдельная транзакция вместе с новым номером версии:
            # если шаг упадёт, база останется на предыдущей версии целой.
            # (executescript сам завершает открытую транзакцию, поэтому
            # оборачиваем шаг в BEGIN/COMMIT внутри одного скрипта.)
            try:
                self._db.executescript(f"BEGIN; {MIGRATIONS[step - 1]} PRAGMA user_version = {step}; COMMIT;")
            except sqlite3.Error:
                if self._db.in_transaction:
                    self._db.execute("ROLLBACK")
                raise

    def _save_track(self, track: Track) -> None:
        # Вставить или обновить: метаданные могли поменяться (новая обложка и т.п.).
        self._db.execute(
            """INSERT INTO tracks (source, id, title, artist, album, duration, kind, thumbnail, artists)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (source, id) DO UPDATE SET
                 title = excluded.title, artist = excluded.artist, album = excluded.album,
                 duration = COALESCE(excluded.duration, duration),
                 kind = excluded.kind, thumbnail = excluded.thumbnail,
                 -- Трек без ссылок (например, из старой очереди) не стирает уже известные.
                 artists = CASE WHEN excluded.artists != '' THEN excluded.artists ELSE artists END""",
            (track.source, track.id, track.title, track.artist, track.album,
             track.duration, track.kind, track.thumbnail, _artists_to_json(track.artists)),
        )

    # --- Лайки ----------------------------------------------------------------

    def is_liked(self, track: Track) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM likes WHERE source = ? AND id = ?", (track.source, track.id)
        ).fetchone()
        return row is not None

    def set_liked(self, track: Track, liked: bool) -> None:
        self.set_liked_many([track], liked)

    def set_liked_many(self, tracks: list[Track], liked: bool) -> None:
        # `with self._db` — транзакция: либо все команды внутри выполнятся,
        # либо (при ошибке) ни одна. И запись на диск одна, а не на каждую песню.
        with self._db:
            for track in tracks:
                if liked:
                    self._save_track(track)
                    self._db.execute(
                        "INSERT OR IGNORE INTO likes VALUES (?, ?, ?)", (track.source, track.id, time.time())
                    )
                else:
                    self._db.execute("DELETE FROM likes WHERE source = ? AND id = ?", (track.source, track.id))

    def liked_tracks(self) -> list[Track]:
        """Сначала новые — как «Понравившаяся музыка» в YouTube Music."""
        rows = self._db.execute(
            f"""SELECT {_TRACK_COLUMNS} FROM likes l
                JOIN tracks t ON (t.source, t.id) = (l.source, l.id)
                ORDER BY l.liked_at DESC"""
        )
        return [_row_to_track(r) for r in rows]

    # --- Плейлисты -------------------------------------------------------------

    def create_playlist(self, name: str, remote: tuple[str, str] | None = None) -> int:
        """remote=(source, id) — плейлист импортирован, это ссылка на оригинал."""
        source, remote_id = remote or (None, None)
        with self._db:
            cur = self._db.execute(
                "INSERT INTO playlists (name, created_at, remote_source, remote_id) VALUES (?, ?, ?, ?)",
                (name, time.time(), source, remote_id),
            )
        return cur.lastrowid

    def playlist_remote(self, playlist_id: int) -> tuple[str, str] | None:
        row = self._db.execute(
            "SELECT remote_source, remote_id FROM playlists WHERE id = ?", (playlist_id,)
        ).fetchone()
        return (row[0], row[1]) if row and row[0] else None

    def find_remote_playlist(self, source: str, remote_id: str) -> int | None:
        """Уже импортировали этот плейлист? Тогда обновим его, а не создадим копию."""
        row = self._db.execute(
            "SELECT id FROM playlists WHERE remote_source = ? AND remote_id = ?", (source, remote_id)
        ).fetchone()
        return row[0] if row else None

    def replace_playlist_tracks(self, playlist_id: int, tracks: list[Track]) -> None:
        with self._db:
            self._db.execute("DELETE FROM playlist_tracks WHERE playlist_id = ?", (playlist_id,))
            for position, track in enumerate(tracks):
                self._save_track(track)
                self._db.execute(
                    "INSERT INTO playlist_tracks VALUES (?, ?, ?, ?)",
                    (playlist_id, position, track.source, track.id),
                )

    # --- Синхронизация с аккаунтами площадок -------------------------------------

    def sync_mark(self) -> int:
        """Взять перед загрузкой плейлистов с площадки и отдать в sync_playlists:
        плейлисты, которые изменили здесь за время загрузки, она не тронет."""
        return self._edits

    def edited_since(self, playlist_id: int, mark: int) -> bool:
        return self._edited_at.get(playlist_id, 0) > mark

    def _edited(self, playlist_id: int) -> None:
        self._edits += 1
        self._edited_at[playlist_id] = self._edits

    def finish_account_add(self, playlist_id: int, before: list[Track], tracks: list[Track]) -> None:
        """Песни добавлены на площадке — добавить и здесь. before — плейлист до
        этого: если синхронизация успела принести песню сама, второй раз не добавляем."""
        now = self.playlist_tracks(playlist_id)
        self.add_to_playlist(playlist_id, [t for t in tracks if _count(now, t) <= _count(before, t)])

    def finish_account_remove(self, playlist_id: int, before: list[Track], items: list[tuple[Track, int]]) -> None:
        """Песни убраны на площадке — убрать и здесь: items — (трек, какой он по счёту
        среди одинаковых). Ищем заново: пока ждали площадку, номера строк могли сдвинуться."""
        now = self.playlist_tracks(playlist_id)
        rows = []
        for track, occurrence in items:
            same = [row for row, t in enumerate(now) if (t.source, t.id) == (track.source, track.id)]
            if len(same) >= _count(before, track) and occurrence < len(same):
                rows.append(same[occurrence])
        self.remove_from_playlist(playlist_id, rows)

    def sync_playlists(self, source: str, remotes: list, complete: bool = True,
                       since: int | None = None) -> SyncResult:
        """Привести синхронизированные плейлисты источника к тому, что на площадке.

        remotes — RemotePlaylist'ы аккаунта (в порядке площадки). Найденные по
        (source, id) плейлисты обновляются (название и треки), новых — создаются.
        Импортированный раньше по ссылке плейлист, который есть в аккаунте,
        становится синхронизированным, а не дублируется.
        complete=False — часть плейлистов загрузить не удалось: тогда ничего
        не удаляем (не знаем, удалён плейлист на площадке или просто не дошёл).
        Плейлист, у которого на площадке ничего не поменялось, не трогаем вовсе.
        since (sync_mark) — плейлисты, изменённые здесь позже, тоже не трогаем:
        скачанный список старее нашего, изменения придут со следующей синхронизацией.
        Вернуть SyncResult. Всё — одной транзакцией.
        """
        created = updated = deleted = 0
        seen: set[int] = set()
        changed: set[int] = set()
        with self._db:
            for order, remote in enumerate(remotes):
                row = self._db.execute(
                    "SELECT id FROM playlists WHERE remote_source = ? AND remote_id = ?", (source, remote.id)
                ).fetchone()
                if row is None:
                    # created_at задаёт порядок в меню: держим порядок площадки.
                    cur = self._db.execute(
                        """INSERT INTO playlists (name, created_at, remote_source, remote_id, synced, editable)
                           VALUES (?, ?, ?, ?, 1, ?)""",
                        (remote.title, time.time() + order * 1e-3, source, remote.id, int(remote.editable)),
                    )
                    playlist_id = cur.lastrowid
                    created += 1
                else:
                    playlist_id = row[0]
                    if since is not None and self.edited_since(playlist_id, since):
                        seen.add(playlist_id)
                        continue
                    if self._own_songs(playlist_id, remote):
                        seen.add(playlist_id)   # добавлен по ссылке, и в нём свои песни: площадка их стёрла бы
                        continue
                    if self._synced_unchanged(playlist_id, remote):
                        seen.add(playlist_id)
                        continue
                    self._db.execute("UPDATE playlists SET name = ?, synced = 1, editable = ? WHERE id = ?",
                                     (remote.title, int(remote.editable), playlist_id))
                    updated += 1
                seen.add(playlist_id)
                changed.add(playlist_id)
                self._db.execute("DELETE FROM playlist_tracks WHERE playlist_id = ?", (playlist_id,))
                for track in remote.tracks:
                    self._save_track(track)
                self._db.executemany("INSERT INTO playlist_tracks VALUES (?, ?, ?, ?)",
                                     [(playlist_id, position, t.source, t.id)
                                      for position, t in enumerate(remote.tracks)])
            if complete:
                for (playlist_id,) in self._db.execute(
                    "SELECT id FROM playlists WHERE remote_source = ? AND synced = 1", (source,)
                ).fetchall():
                    if playlist_id not in seen:
                        self._db.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
                        deleted += 1
        return SyncResult(created, updated, deleted, frozenset(changed))

    def _own_songs(self, playlist_id: int, remote) -> bool:
        """Плейлист не из аккаунта, и в нём есть песни, которых нет на площадке?"""
        if self.playlist_synced(playlist_id):
            return False
        there = {(t.source, t.id) for t in remote.tracks}
        return any((t.source, t.id) not in there for t in self.playlist_tracks(playlist_id))

    def _synced_unchanged(self, playlist_id: int, remote) -> bool:
        """Название, состав, порядок и данные треков — те же, что пришли?"""
        name, synced, editable = self._db.execute(
            "SELECT name, synced, editable FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        if name != remote.title or not synced or bool(editable) != remote.editable:
            return False
        rows = self._db.execute(
            f"""SELECT {_TRACK_COLUMNS} FROM playlist_tracks pt
                JOIN tracks t ON (t.source, t.id) = (pt.source, pt.id)
                WHERE pt.playlist_id = ? ORDER BY pt.position""", (playlist_id,)).fetchall()
        return len(rows) == len(remote.tracks) and all(map(_same_track, rows, remote.tracks))

    def remove_synced_playlists(self, source: str) -> int:
        """Отключили площадку — убрать её синхронизированные плейлисты.
        Треки остаются в базе (на них могут ссылаться лайки, очередь, скачанное)."""
        with self._db:
            cur = self._db.execute("DELETE FROM playlists WHERE remote_source = ? AND synced = 1", (source,))
        return cur.rowcount

    def playlist_synced(self, playlist_id: int) -> str | None:
        """Имя источника, с аккаунтом которого синхронизирован плейлист, иначе None."""
        row = self._db.execute(
            "SELECT remote_source FROM playlists WHERE id = ? AND synced = 1", (playlist_id,)
        ).fetchone()
        return row[0] if row else None

    def playlist_editable(self, playlist_id: int) -> bool:
        """Можно ли добавлять и убирать песни. Свои — всегда; плейлисты аккаунта —
        если их владелец ты (чужие, сохранённые в библиотеку, — нет)."""
        row = self._db.execute("SELECT synced, editable FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        return bool(row) and (not row[0] or bool(row[1]))

    def rename_playlist(self, playlist_id: int, name: str) -> None:
        with self._db:
            self._db.execute("UPDATE playlists SET name = ? WHERE id = ?", (name, playlist_id))

    def delete_playlist(self, playlist_id: int) -> None:
        with self._db:  # треки плейлиста удалятся сами — ON DELETE CASCADE
            # Закрепление — тоже: номер удалённого плейлиста может достаться новому.
            self._db.execute(f"DELETE FROM playlist_pins WHERE key = (SELECT {_PIN_KEY} FROM playlists p WHERE p.id = ?)",
                             (playlist_id,))
            self._db.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))

    def playlists(self) -> list[tuple[int, str, int]]:
        """[(id, название, сколько треков)]: сначала закреплённые (последний
        закреплённый — первым), дальше в порядке создания."""
        return self._db.execute(
            f"""SELECT p.id, p.name, COUNT(pt.position) FROM playlists p
                LEFT JOIN playlist_tracks pt ON pt.playlist_id = p.id
                LEFT JOIN playlist_pins pin ON pin.key = {_PIN_KEY}
                GROUP BY p.id ORDER BY pin.pinned_at IS NULL, pin.pinned_at DESC, p.created_at"""
        ).fetchall()

    def playlist_covers(self) -> dict[int, str]:
        """{id плейлиста: обложка его первого трека с картинкой}."""
        # MIN(position) в SQLite: остальные колонки берутся из той же строки.
        return {pid: url for pid, url, _ in self._db.execute(
            """SELECT pt.playlist_id, t.thumbnail, MIN(pt.position) FROM playlist_tracks pt
               JOIN tracks t ON (t.source, t.id) = (pt.source, pt.id)
               WHERE t.thumbnail != '' GROUP BY pt.playlist_id""")}

    def pinned_playlists(self) -> set[int]:
        """id закреплённых плейлистов."""
        return {row[0] for row in self._db.execute(
            f"SELECT p.id FROM playlists p JOIN playlist_pins pin ON pin.key = {_PIN_KEY}")}

    def set_playlist_pinned(self, playlist_id: int, pinned: bool) -> None:
        with self._db:
            row = self._db.execute(f"SELECT {_PIN_KEY} FROM playlists p WHERE p.id = ?", (playlist_id,)).fetchone()
            if row is None:
                return
            if pinned:
                self._db.execute("INSERT OR REPLACE INTO playlist_pins VALUES (?, ?)", (row[0], time.time()))
            else:
                self._db.execute("DELETE FROM playlist_pins WHERE key = ?", row)

    def playlist_tracks(self, playlist_id: int) -> list[Track]:
        rows = self._db.execute(
            f"""SELECT {_TRACK_COLUMNS} FROM playlist_tracks pt
                JOIN tracks t ON (t.source, t.id) = (pt.source, pt.id)
                WHERE pt.playlist_id = ? ORDER BY pt.position""",
            (playlist_id,),
        )
        return [_row_to_track(r) for r in rows]

    def add_to_playlist(self, playlist_id: int, tracks: list[Track]) -> None:
        self._edited(playlist_id)
        with self._db:
            start = self._db.execute(
                "SELECT COALESCE(MAX(position) + 1, 0) FROM playlist_tracks WHERE playlist_id = ?",
                (playlist_id,),
            ).fetchone()[0]
            for offset, track in enumerate(tracks):
                self._save_track(track)
                self._db.execute(
                    "INSERT INTO playlist_tracks VALUES (?, ?, ?, ?)",
                    (playlist_id, start + offset, track.source, track.id),
                )

    def remove_from_playlist(self, playlist_id: int, rows: list[int]) -> None:
        """Удалить строки по их номерам в плейлисте (0, 1, 2... как на экране)."""
        self._edited(playlist_id)
        tracks = self.playlist_tracks(playlist_id)
        keep = [t for i, t in enumerate(tracks) if i not in set(rows)]
        with self._db:
            # Проще всего переписать плейлист заново — номера позиций останутся 0..n-1.
            self._db.execute("DELETE FROM playlist_tracks WHERE playlist_id = ?", (playlist_id,))
            self._db.executemany(
                "INSERT INTO playlist_tracks VALUES (?, ?, ?, ?)",
                [(playlist_id, i, t.source, t.id) for i, t in enumerate(keep)],
            )

    # --- Очередь и настройки -------------------------------------------------

    def save_queue(self, tracks: list[Track]) -> None:
        with self._db:
            self._db.execute("DELETE FROM queue_items")
            for position, track in enumerate(tracks):
                self._save_track(track)
                self._db.execute("INSERT INTO queue_items VALUES (?, ?, ?)", (position, track.source, track.id))

    def load_queue(self) -> list[Track]:
        rows = self._db.execute(
            f"""SELECT {_TRACK_COLUMNS} FROM queue_items q
                JOIN tracks t ON (t.source, t.id) = (q.source, q.id)
                ORDER BY q.position"""
        )
        return [_row_to_track(r) for r in rows]

    # --- История ------------------------------------------------------------------

    def add_play(self, track: Track) -> None:
        """Песню послушали (сколько это — LISTENED в player/history.py)."""
        with self._db:
            self._save_track(track)
            self._db.execute("INSERT INTO plays VALUES (?, ?, ?)", (track.source, track.id, time.time()))
            self._db.execute("DELETE FROM plays WHERE rowid <= (SELECT MAX(rowid) FROM plays) - ?", (MAX_PLAYS,))

    def last_plays(self, source: str) -> list[tuple[Track, float, int]]:
        """[(песня, когда слушали в последний раз, сколько раз)] — недавние первыми."""
        rows = self._db.execute(
            f"""SELECT {_TRACK_COLUMNS}, p.last, p.times FROM
                  (SELECT source, id, MAX(played_at) AS last, COUNT(*) AS times FROM plays WHERE source = ? GROUP BY source, id) p
                JOIN tracks t ON (t.source, t.id) = (p.source, p.id) ORDER BY p.last DESC""", (source,))
        return [(_row_to_track(row[:-2]), row[-2], row[-1]) for row in rows]

    # --- Кэш текстов песен ------------------------------------------------------

    def cached_lyrics(self, track: Track) -> tuple[bool, str | None]:
        """(есть ли запись в кэше, данные). (True, None) — недавно искали и не нашли:
        снова в сеть не идём. Старое «не нашли» считаем промахом."""
        row = self._db.execute(
            "SELECT data, fetched_at FROM lyrics WHERE source = ? AND id = ?", (track.source, track.id)
        ).fetchone()
        if row is None:
            return False, None
        data, fetched_at = row
        if data is None and time.time() - fetched_at > LYRICS_NOT_FOUND_TTL:
            return False, None
        return True, data

    def save_lyrics(self, track: Track, data: str | None) -> None:
        with self._db:
            self._db.execute(
                """INSERT INTO lyrics (source, id, data, fetched_at) VALUES (?, ?, ?, ?)
                   ON CONFLICT (source, id) DO UPDATE SET data = excluded.data, fetched_at = excluded.fetched_at""",
                (track.source, track.id, data, time.time()),
            )  # сдвиг (shift) при обновлении текста не трогаем

    def forget_lyrics(self, track: Track) -> None:
        """Трек играет теперь другой записью — текст и его сдвиг были от прежней."""
        with self._db:
            self._db.execute("DELETE FROM lyrics WHERE source = ? AND id = ?", (track.source, track.id))

    def lyrics_shift(self, track: Track) -> float:
        row = self._db.execute(
            "SELECT shift FROM lyrics WHERE source = ? AND id = ?", (track.source, track.id)
        ).fetchone()
        return row[0] if row else 0.0

    def set_lyrics_shift(self, track: Track, shift: float) -> None:
        with self._db:
            self._db.execute(
                """INSERT INTO lyrics (source, id, data, fetched_at, shift) VALUES (?, ?, NULL, 0, ?)
                   ON CONFLICT (source, id) DO UPDATE SET shift = excluded.shift""",
                (track.source, track.id, shift),
            )

    # --- Скачанное для офлайна ---------------------------------------------------
    # Файлы библиотека не трогает (ни качает, ни удаляет) — только помнит, где они.

    def save_download(self, track: Track, path: Path, size: int) -> None:
        with self._db:
            self._save_track(track)
            self._db.execute(
                """INSERT INTO downloads VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (source, id) DO UPDATE SET
                     path = excluded.path, size = excluded.size, downloaded_at = excluded.downloaded_at""",
                (track.source, track.id, str(path), size, time.time()),
            )

    def download_path(self, track: Track) -> Path | None:
        """Где лежит скачанный трек. Файл удалили руками — забываем запись и
        отвечаем None: тогда трек просто сыграет из сети."""
        row = self._db.execute(
            "SELECT path FROM downloads WHERE source = ? AND id = ?", (track.source, track.id)
        ).fetchone()
        if row is None:
            return None
        path = Path(row[0])
        if not path.is_file():
            self.forget_download(track)
            return None
        return path

    def downloads_moved(self, folder: Path) -> None:
        """Папка скачанного переехала: на iPhone её путь новый после каждой установки приложения.
        Файлы внутри лежат как лежали — поправить записи. А о файлах, которых нет, забыть: из
        резервной копии телефона база возвращается, а скачанное — нет."""
        with self._db:
            for source, track_id, old in self._db.execute("SELECT source, id, path FROM downloads").fetchall():
                path, parts = Path(old), Path(old).parts
                if folder not in path.parents and folder.name in parts:
                    path = folder.joinpath(*parts[len(parts) - parts[::-1].index(folder.name):])
                if not path.is_file():
                    self._db.execute("DELETE FROM downloads WHERE source = ? AND id = ?", (source, track_id))
                elif str(path) != old:
                    self._db.execute("UPDATE downloads SET path = ? WHERE source = ? AND id = ?", (str(path), source, track_id))

    def forget_download(self, track: Track) -> Path | None:
        """Убрать запись о скачанном; вернуть путь, чтобы вызывающий удалил файл."""
        return next(iter(self.forget_downloads([track])), None)

    def forget_downloads(self, tracks: list[Track]) -> list[Path]:
        """То же для многих — одной записью на диск."""
        paths = []
        with self._db:
            for track in tracks:
                key = (track.source, track.id)
                row = self._db.execute("SELECT path FROM downloads WHERE source = ? AND id = ?", key).fetchone()
                if row:
                    paths.append(Path(row[0]))
                    self._db.execute("DELETE FROM downloads WHERE source = ? AND id = ?", key)
        return paths

    def downloaded_keys(self) -> set[tuple[str, str]]:
        """(source, id) всех скачанных — чтобы быстро отметить их в списках."""
        return set(self._db.execute("SELECT source, id FROM downloads").fetchall())

    def downloaded_tracks(self) -> list[Track]:
        rows = self._db.execute(
            f"""SELECT {_TRACK_COLUMNS} FROM downloads d
                JOIN tracks t ON t.source = d.source AND t.id = d.id
                ORDER BY d.downloaded_at DESC"""
        )
        return [_row_to_track(r) for r in rows]

    def downloads_size(self) -> int:
        return self._db.execute("SELECT COALESCE(SUM(size), 0) FROM downloads").fetchone()[0]

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return default if row is None else json.loads(row[0])

    def set_setting(self, key: str, value: Any) -> None:
        with self._db:
            self._db.execute(
                "INSERT INTO settings VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )
