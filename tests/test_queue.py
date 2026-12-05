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


def test_cycle_repeat():
    q = PlayQueue()
    assert [q.cycle_repeat() for _ in range(3)] == [Repeat.ALL, Repeat.ONE, Repeat.OFF]


def test_empty_queue():
    q = PlayQueue()
    assert q.next() is None and q.previous() is None and q.peek_next() is None
