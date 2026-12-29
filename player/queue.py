"""Очередь воспроизведения: порядок, повтор, shuffle.

Чистый Python — без Qt и mpv. Поэтому её легко проверить тестами
(tests/test_queue.py) и не нужно ничего запускать, чтобы понять, верна ли логика.

Два списка:
  _entries — очередь, как её видит пользователь (в порядке добавления);
  _order   — порядок ВОСПРОИЗВЕДЕНИЯ. Без shuffle совпадает с _entries,
             с shuffle — перемешан. Список на экране при shuffle не меняется
             (как в Spotify), меняется только то, что заиграет следующим.
Элементы обоих списков связаны через uid: один и тот же трек можно добавить
в очередь дважды, и это будут разные записи.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from enum import Enum
from itertools import count

from .sources import Track


class Repeat(Enum):
    OFF = "off"   # дошли до конца — стоп
    ALL = "all"   # после последнего — снова первый
    ONE = "one"   # трек повторяется, пока не нажмёшь «следующий»

    def cycled(self) -> Repeat:
        return {Repeat.OFF: Repeat.ALL, Repeat.ALL: Repeat.ONE, Repeat.ONE: Repeat.OFF}[self]


@dataclass(frozen=True)
class Entry:
    uid: int
    track: Track


class PlayQueue:
    def __init__(self, rng: random.Random | None = None) -> None:
        self._entries: list[Entry] = []
        self._order: list[int] = []   # uid'ы в порядке воспроизведения
        self._pos = -1                # индекс текущего в _order; -1 — ещё ничего не играло
        # Текущую запись удалили из очереди, пока она играла: трек доигрывает,
        # а _pos указывает на элемент ПЕРЕД дырой, чтобы next() взял следующий.
        self._detached = False
        self.shuffle = False
        self.repeat = Repeat.OFF
        self._ids = count()
        self._rng = rng or random.Random()  # в тестах подставляем с фиксированным seed

    # --- Чтение ---------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def entries(self) -> tuple[Entry, ...]:
        return tuple(self._entries)

    @property
    def current(self) -> Entry | None:
        if self._detached or self._pos < 0:
            return None
        return self._entry_by_uid(self._order[self._pos])

    @property
    def current_row(self) -> int | None:
        """Номер строки текущего трека в списке на экране."""
        cur = self.current
        return None if cur is None else self._entries.index(cur)

    # --- Изменение состава ------------------------------------------------

    def add(self, tracks: list[Track]) -> None:
        """Добавить в конец очереди."""
        for track in tracks:
            entry = Entry(next(self._ids), track)
            self._entries.append(entry)
            if self.shuffle:
                # Случайное место среди ещё не сыгранных.
                self._order.insert(self._rng.randint(self._pos + 1, len(self._order)), entry.uid)
            else:
                self._order.append(entry.uid)

    def insert_next(self, tracks: list[Track]) -> list[Entry]:
        """Вставить сразу после текущего (и в списке, и в порядке игры)."""
        new = [Entry(next(self._ids), t) for t in tracks]
        cur_row = self.current_row
        if not self.shuffle:
            row = self._pos + 1  # список = порядок игры, даже если играющую уже убрали из очереди
        else:
            row = len(self._entries) if cur_row is None else cur_row + 1
        self._entries[row:row] = new
        self._order[self._pos + 1:self._pos + 1] = [e.uid for e in new]
        return new

    def remove(self, row: int) -> None:
        entry = self._entries.pop(row)
        i = self._order.index(entry.uid)
        del self._order[i]
        # Играющую уже убрали: _pos стоит на песне перед дырой, и если уходит и она — дыра сдвигается.
        if i < self._pos or (i == self._pos and self._detached):
            self._pos -= 1
        elif i == self._pos:
            self._pos -= 1
            self._detached = True

    def move(self, rows: list[int], to_row: int) -> list[int]:
        """Перенести строки rows (можно несколько, не подряд) так, чтобы они
        встали перед строкой to_row — номер в списке ДО переноса, как его
        показывает линия-указатель при перетаскивании (len — в самый конец).
        Возвращает новые номера перенесённых строк (чтобы их выделить).

        Без shuffle порядок игры = список на экране, поэтому меняется и он:
        перетащил трек под играющий — он заиграет следующим. С shuffle порядок
        игры свой и от списка на экране не зависит — его не трогаем.
        """
        picked = sorted(set(rows))
        moving = [self._entries[r] for r in picked]
        rest = [e for i, e in enumerate(self._entries) if i not in set(picked)]
        at = to_row - sum(1 for r in picked if r < to_row)  # строки выше места вставки ушли
        self._entries = rest[:at] + moving + rest[at:]
        if not self.shuffle:
            self._sync_order_with_entries()
        return list(range(at, at + len(moving)))

    def _sync_order_with_entries(self) -> None:
        """Без shuffle: сделать порядок игры равным списку, сохранив, что играет
        и что заиграет следующим."""
        if self._detached:
            # Текущий удалён: помним, кто должен заиграть следующим.
            after = self._order[self._pos + 1] if self._pos + 1 < len(self._order) else None
        cur = self.current
        self._order = [e.uid for e in self._entries]
        if cur is not None:
            self._pos = self._order.index(cur.uid)
        elif self._detached:
            self._pos = (self._order.index(after) if after is not None else len(self._order)) - 1
        # _pos == -1 (ещё ничего не играло) остаётся как есть

    def clear(self) -> None:
        self._entries.clear()
        self._order.clear()
        self._pos = -1
        self._detached = False

    # --- Навигация ------------------------------------------------------------

    def jump(self, row: int) -> Track:
        """Сделать текущим трек из строки row (двойной клик по очереди)."""
        entry = self._entries[row]
        if self.shuffle:
            # При shuffle трек может стоять где угодно в порядке игры. Если просто
            # встать на его место, всё, что было перед ним, окажется «сыгранным»
            # и пропустится. Поэтому переносим его сразу за текущий.
            i = self._order.index(entry.uid)
            del self._order[i]
            if i <= self._pos:
                self._pos -= 1  # удалили элемент до текущего — всё сдвинулось влево
            self._order.insert(self._pos + 1, entry.uid)
            self._pos += 1
        else:
            self._pos = self._order.index(entry.uid)
        self._detached = False
        return entry.track

    def replace(self, tracks: list[Track], start_row: int = 0) -> Track | None:
        """Заменить всю очередь и встать на start_row («играть плейлист с этого трека»).
        При shuffle выбранный трек — первый, остальные перемешаны после него."""
        self.clear()
        self._entries = [Entry(next(self._ids), t) for t in tracks]
        if not self._entries:
            return None
        start = self._entries[start_row]
        rest = [e.uid for e in self._entries if e is not start]
        if self.shuffle:
            self._rng.shuffle(rest)
            self._order, self._pos = [start.uid] + rest, 0
        else:
            self._order, self._pos = [e.uid for e in self._entries], start_row
        return start.track

    def restore(self, tracks: list[Track], current_row: int | None, shuffle: bool, repeat: Repeat) -> None:
        """Восстановить очередь после перезапуска плеера."""
        self.shuffle = False
        self.replace(tracks, current_row or 0)
        if current_row is None:
            self._pos = -1          # ничего не было выбрано
        self.repeat = repeat
        self.set_shuffle(shuffle)   # перемешанный порядок не храним — перемешаем заново

    def peek_next(self, auto: bool = True) -> Track | None:
        """Что заиграет следующим — без изменения состояния (для предзагрузки)."""
        pos = self._next_pos(auto)
        return None if pos is None else self._entry_by_uid(self._order[pos]).track

    def next(self, auto: bool = False) -> Track | None:
        """Перейти к следующему. auto=True — трек доиграл сам (важно для Repeat.ONE).
        None — очередь закончилась, играть нечего."""
        pos = self._next_pos(auto)
        if pos is None:
            return None
        self._pos, self._detached = pos, False
        return self._entry_by_uid(self._order[pos]).track

    def previous(self) -> Track | None:
        if not self._order:
            return None
        # Если текущий удалён, «предыдущий» — тот, на который указывает _pos.
        pos = self._pos if self._detached else self._pos - 1
        if pos < 0:
            pos = len(self._order) - 1 if self.repeat is not Repeat.OFF else 0
        self._pos, self._detached = pos, False
        return self._entry_by_uid(self._order[pos]).track

    def _next_pos(self, auto: bool) -> int | None:
        if not self._order:
            return None
        if auto and self.repeat is Repeat.ONE and self.current is not None:
            return self._pos
        pos = self._pos + 1
        if pos >= len(self._order):
            if self.repeat is Repeat.OFF:
                return None
            pos = 0
        return pos

    # --- Режимы ---------------------------------------------------------------

    def set_shuffle(self, on: bool) -> None:
        if on == self.shuffle:
            return
        self.shuffle = on
        cur = self.current
        if on:
            # Текущий остаётся первым, остальные — в случайном порядке после него.
            rest = [e.uid for e in self._entries if e is not cur]
            self._rng.shuffle(rest)
            self._order = ([cur.uid] if cur else []) + rest
            self._pos = 0 if cur else -1
        else:
            self._order = [e.uid for e in self._entries]
            self._pos = self._order.index(cur.uid) if cur else -1
        self._detached = False

    def cycle_repeat(self) -> Repeat:
        self.repeat = self.repeat.cycled()
        return self.repeat

    # ---------------------------------------------------------------------------

    def _entry_by_uid(self, uid: int) -> Entry:
        return next(e for e in self._entries if e.uid == uid)
