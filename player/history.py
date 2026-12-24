"""Когда считать, что песню послушали, — одно правило для ПК и телефона.

Полминуты или половина песни (мемы бывают по 15 секунд). Пролистнул — не считается.
На телефоне это же считает PlaybackService.kt.
"""
LISTENED = 30.0


def listened(position: float, duration: float | None) -> bool:
    return position >= (min(LISTENED, duration / 2) if duration else LISTENED)
