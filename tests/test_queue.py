"""Тесты очереди. Запуск:  .venv\\Scripts\\python -m pytest"""
import random

from player.queue import PlayQueue, Repeat
from player.sources import Track


def tracks(*names: str) -> list[Track]:
    return [Track(source="test", id=n, title=n) for n in names]


def titles(q: PlayQueue) -> list[str]:
    return [e.track.title for e in q.entries]


def play_all(q: PlayQueue, limit: int = 20) -> list[str]:
    """Имитируем «трек доиграл сам» до конца очереди."""
    out = []
    while (t := q.next(auto=True)) is not None and len(out) < limit:
        out.append(t.title)
    return out


def test_plays_in_order_and_stops():
    q = PlayQueue()
    q.add(tracks("a", "b", "c"))
    assert q.current is None
    assert play_all(q) == ["a", "b", "c"]
    assert q.current.track.title == "c"  # остался на последнем


def test_repeat_all_wraps():
    q = PlayQueue()
    q.add(tracks("a", "b"))
    q.repeat = Repeat.ALL
    assert play_all(q, limit=5) == ["a", "b", "a", "b", "a"]


def test_repeat_one_repeats_only_on_auto():
    q = PlayQueue()
    q.add(tracks("a", "b"))
    q.repeat = Repeat.ONE
    q.next()
    assert q.next(auto=True).title == "a"   # доиграл — тот же
    assert q.next(auto=False).title == "b"  # нажали «следующий» — идём дальше


def test_previous_at_start():
    q = PlayQueue()
    q.add(tracks("a", "b"))
    q.next()
    assert q.previous().title == "a"        # без повтора — остаёмся на первом
    q.repeat = Repeat.ALL
    assert q.previous().title == "b"        # с повтором — на последний


def test_jump_and_continue():
    q = PlayQueue()
    q.add(tracks("a", "b", "c"))
    assert q.jump(1).title == "b"
    assert q.next().title == "c"


def test_insert_next():
    q = PlayQueue()
    q.add(tracks("a", "b"))
    q.next()                                 # играет a
    q.insert_next(tracks("x", "y"))
    assert titles(q) == ["a", "x", "y", "b"]
    assert play_all(q) == ["x", "y", "b"]


def test_insert_next_into_empty_queue():
    q = PlayQueue()
    new = q.insert_next(tracks("x"))
    assert q.jump(q.entries.index(new[0])).title == "x"


def test_remove_before_current_keeps_current():
    q = PlayQueue()
    q.add(tracks("a", "b", "c"))
    q.jump(1)
    q.remove(0)
    assert q.current.track.title == "b"
    assert q.next().title == "c"


def test_remove_current_continues_with_following():
    q = PlayQueue()
    q.add(tracks("a", "b", "c"))
    q.jump(1)
    q.remove(1)                              # удалили играющий b
    assert q.current is None                 # подсветки нет, но...
    assert q.peek_next().title == "c"        # ...следующим будет c
    assert q.previous().title == "a"


def test_peek_does_not_move():
    q = PlayQueue()
    q.add(tracks("a", "b"))
    q.next()
    assert q.peek_next().title == "b"
    assert q.current.track.title == "a"


def test_shuffle_plays_everything_once_current_first():
    q = PlayQueue(rng=random.Random(42))
    names = [str(i) for i in range(10)]
    q.add(tracks(*names))
    q.jump(3)
    q.set_shuffle(True)
    assert q.current.track.title == "3"
    played = play_all(q)
    assert sorted(played + ["3"]) == sorted(names)   # каждый ровно один раз
    assert played != names[4:]                        # и порядок действительно другой
    assert titles(q) == names                         # список на экране не перемешался


def test_shuffle_off_restores_order_from_current():
    q = PlayQueue(rng=random.Random(1))
    q.add(tracks("a", "b", "c", "d"))
    q.set_shuffle(True)
    q.next()
    cur = q.current.track.title
    q.set_shuffle(False)
    assert q.current.track.title == cur
    expected = ["a", "b", "c", "d"]
    assert play_all(q) == expected[expected.index(cur) + 1:]


def test_add_while_shuffled_goes_to_unplayed_part():
    q = PlayQueue(rng=random.Random(7))
    q.add(tracks("a", "b", "c"))
    q.set_shuffle(True)
    first = q.next().title
    q.add(tracks("new"))
    rest = play_all(q)
    assert "new" in rest and first not in rest


def test_jump_while_shuffled_skips_nothing():
    q = PlayQueue(rng=random.Random(3))
    names = [str(i) for i in range(8)]
    q.add(tracks(*names))
    q.set_shuffle(True)
    first = q.next().title
    # Прыгаем на трек, который в перемешанном порядке стоит последним.
    last_in_order = q._entry_by_uid(q._order[-1]).track.title
    q.jump(names.index(last_in_order))
    rest = play_all(q)
    assert sorted([first, last_in_order] + rest) == sorted(names)  # ничего не потерялось


def test_jump_back_to_played_while_shuffled():
    q = PlayQueue(rng=random.Random(4))
    names = [str(i) for i in range(6)]
    q.add(tracks(*names))
    q.set_shuffle(True)
    played = [q.next().title for _ in range(3)]
    q.jump(names.index(played[0]))          # вернулись к уже сыгранному
    assert q.current.track.title == played[0]
    rest = play_all(q)
    # Дальше — ровно те, что ещё не играли, без пропусков и повторов.
    assert sorted(rest) == sorted(set(names) - set(played))


def test_replace_starts_from_row():
    q = PlayQueue()
    q.add(tracks("old"))
    assert q.replace(tracks("a", "b", "c"), start_row=1).title == "b"
    assert titles(q) == ["a", "b", "c"]
    assert play_all(q) == ["c"]


def test_replace_shuffled_plays_all_starting_with_chosen():
    q = PlayQueue(rng=random.Random(5))
    q.set_shuffle(True)
    names = [str(i) for i in range(6)]
    assert q.replace(tracks(*names), start_row=4).title == "4"
    assert sorted(play_all(q) + ["4"]) == sorted(names)


def test_restore():
    q = PlayQueue(rng=random.Random(2))
    q.restore(tracks("a", "b", "c"), current_row=1, shuffle=False, repeat=Repeat.ALL)
    assert q.current.track.title == "b" and q.repeat is Repeat.ALL
    assert play_all(q, limit=3) == ["c", "a", "b"]

    q.restore(tracks("a", "b"), current_row=None, shuffle=True, repeat=Repeat.OFF)
    assert q.current is None and q.shuffle
    assert sorted(play_all(q)) == ["a", "b"]


def test_cycle_repeat():
    q = PlayQueue()
    assert [q.cycle_repeat() for _ in range(3)] == [Repeat.ALL, Repeat.ONE, Repeat.OFF]


def test_empty_queue():
    q = PlayQueue()
    assert q.next() is None and q.previous() is None and q.peek_next() is None


# --- Перестановка (перетаскивание мышкой) -----------------------------------

def test_move_down_and_up():
    q = PlayQueue()
    q.add(tracks("a", "b", "c", "d"))
    assert q.move([0], 3) == [2]            # «a» перед «d»
    assert titles(q) == ["b", "c", "a", "d"]
    assert q.move([3], 0) == [0]            # «d» в начало
    assert titles(q) == ["d", "b", "c", "a"]
    assert q.move([1], 4) == [3]            # в самый конец
    assert titles(q) == ["d", "c", "a", "b"]


def test_move_several_rows_keeps_their_order():
    q = PlayQueue()
    q.add(tracks("a", "b", "c", "d", "e"))
    assert q.move([3, 0], 2) == [1, 2]      # выделены не подряд; порядок между ними — как был
    assert titles(q) == ["b", "a", "d", "c", "e"]


def test_move_under_current_plays_next():
    q = PlayQueue()
    q.add(tracks("a", "b", "c", "d"))
    q.next()                                # играет «a»
    q.move([3], 1)                          # «d» сразу под играющим
    assert q.current.track.title == "a"     # играющий не сменился
    assert play_all(q) == ["d", "b", "c"]


def test_move_current_track_itself():
    q = PlayQueue()
    q.add(tracks("a", "b", "c"))
    q.next(); q.next()                      # играет «b»
    q.move([1], 3)                          # унесли играющий в конец
    assert q.current.track.title == "b" and q.current_row == 2
    assert q.next(auto=True) is None        # после него ничего — он последний
    assert q.previous().title == "c"


def test_move_while_current_was_removed():
    q = PlayQueue()
    q.add(tracks("a", "b", "c", "d"))
    q.next(); q.next()                      # играет «b»
    q.remove(1)                             # удалили его — доигрывает, следующим будет «c»
    q.move([2], 0)                          # «d» в начало: следующим всё равно «c»
    assert titles(q) == ["d", "a", "c"]
    assert play_all(q) == ["c"]


def test_move_with_shuffle_keeps_play_order():
    q = PlayQueue(rng=random.Random(1))
    q.add(tracks("a", "b", "c", "d", "e"))
    q.next()
    q.set_shuffle(True)
    order_before = list(q._order)
    q.move([4], 0)
    assert titles(q)[0] == "e"              # на экране переставили
    assert q._order == order_before         # а порядок игры при shuffle свой — не тронут
