"""Починка скачанных с SoundCloud .m4a: одно оглавление (sidx) на весь файл.

SoundCloud отдаёт звук кусочками HLS по ~10 с; yt-dlp без ffmpeg склеивает их
как есть: заголовок (ftyp, moov), затем у каждого кусочка свои styp + sidx +
moof + mdat. ПК-плеер (mpv) такое понимает, а ExoPlayer на телефоне читает
только первое оглавление — думает, что песня длиной в один кусочек, и не
умеет перематывать дальше.

Здесь мы выбрасываем styp и маленькие sidx у кусочков и ставим один sidx
перед первым кусочком — со ссылками на все. Сам звук (moof + mdat) не
трогаем: смещения внутри moof считаются от его начала (default-base-is-moof),
так что переезд кусочков им не мешает. Без сторонних библиотек.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path


def _boxes(data: bytes) -> list[tuple[bytes, int, int]]:
    """Верхнеуровневые блоки: (тип, начало, размер)."""
    out, pos = [], 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        if size == 1:
            size = struct.unpack(">Q", data[pos + 8:pos + 16])[0]
        elif size == 0:
            size = len(data) - pos
        if size < 8 or pos + size > len(data):
            raise ValueError("битый MP4")
        out.append((kind, pos, size))
        pos += size
    return out


def _parse_sidx(box: bytes) -> tuple[int, int, list[tuple[int, int]]]:
    """(timescale, earliest_presentation_time, [(длительность, SAP-поле)])."""
    body = box[8:]
    version = body[0]
    timescale = struct.unpack(">I", body[8:12])[0]
    if version == 0:
        ept = struct.unpack(">I", body[12:16])[0]
        rest = body[20:]
    else:
        ept = struct.unpack(">Q", body[12:20])[0]
        rest = body[28:]
    count = struct.unpack(">H", rest[2:4])[0]
    refs = []
    for i in range(count):
        _, duration, sap = struct.unpack(">III", rest[4 + 12 * i:16 + 12 * i])
        refs.append((duration, sap))
    return timescale, ept, refs


def _build_sidx(timescale: int, ept: int, refs: list[tuple[int, int, int]]) -> bytes:
    """refs: (размер кусочка в байтах, длительность, SAP-поле)."""
    body = struct.pack(">B3xII", 1, 1, timescale)          # версия 1, флаги 0, reference_ID 1
    body += struct.pack(">QQ", ept, 0)                       # first_offset 0: кусочки сразу после
    body += struct.pack(">HH", 0, len(refs))
    for size, duration, sap in refs:
        body += struct.pack(">III", size & 0x7FFFFFFF, duration, sap)
    return struct.pack(">I4s", 8 + len(body), b"sidx") + body


def merge_sidx(path: str | Path) -> bool:
    """Переписать файл с одним общим sidx. True — переписали; False — не нужно
    (одно оглавление или вовсе не такой файл). Ошибки разбора — False, файл цел."""
    path = Path(path)
    try:
        data = path.read_bytes()
        boxes = _boxes(data)
    except (OSError, ValueError):
        return False
    if sum(1 for kind, _, _ in boxes if kind == b"sidx") < 2:
        return False
    first = next(i for i, (kind, _, _) in enumerate(boxes) if kind in (b"styp", b"sidx", b"moof"))
    head = b"".join(data[pos:pos + size] for _, pos, size in boxes[:first])

    timescale = ept = None
    pending: list[tuple[int, int]] = []     # длительности из sidx, ждущие свои moof+mdat
    fragments: list[bytes] = []
    refs: list[tuple[int, int, int]] = []
    current = b""
    for kind, pos, size in boxes[first:]:
        chunk = data[pos:pos + size]
        if kind == b"styp":
            continue
        if kind == b"sidx":
            ts, start, entries = _parse_sidx(chunk)
            if timescale is None:
                timescale, ept = ts, start
            elif ts != timescale:
                return False  # разные шкалы времени — не наш случай, не трогаем
            pending.extend(entries)
            continue
        if kind == b"moof" and current:
            fragments.append(current)
            current = b""
        current += chunk
    if current:
        fragments.append(current)
    if timescale is None or len(fragments) != len(pending):
        return False  # кусочков не столько, сколько записей — не рискуем
    for fragment, (duration, sap) in zip(fragments, pending):
        refs.append((len(fragment), duration, sap))

    out = head + _build_sidx(timescale, ept or 0, refs) + b"".join(fragments)
    tmp = path.with_suffix(path.suffix + ".fix")
    tmp.write_bytes(out)
    os.replace(tmp, path)
    return True
