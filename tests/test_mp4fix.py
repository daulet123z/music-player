"""Склейка оглавлений в скачанных с SoundCloud .m4a (player/mp4fix.py)."""
import struct

from player.mp4fix import _boxes, _parse_sidx, merge_sidx


def box(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I4s", 8 + len(body), kind) + body


def sidx(ept: int, size: int, duration: int) -> bytes:
    body = struct.pack(">B3xII", 1, 1, 44100) + struct.pack(">QQ", ept, 0) + struct.pack(">HH", 0, 1)
    body += struct.pack(">III", size, duration, 0x90000000)
    return box(b"sidx", body)


def segmented(n: int) -> tuple[bytes, list[bytes]]:
    head = box(b"ftyp", b"iso6") + box(b"moov", b"x" * 20)
    out, frags = head, []
    for i in range(n):
        frag = box(b"moof", bytes([i]) * 30) + box(b"mdat", bytes([i]) * (100 + i))
        frags.append(frag)
        out += box(b"styp", b"msdh") + sidx(441344 * i, len(frag), 441344) + frag
    return out, frags


def test_merges_into_one_index(tmp_path):
    data, frags = segmented(3)
    f = tmp_path / "sc-1.m4a"
    f.write_bytes(data)
    assert merge_sidx(f) is True
    out = f.read_bytes()
    kinds = [k for k, _, _ in _boxes(out)]
    assert kinds == [b"ftyp", b"moov", b"sidx", b"moof", b"mdat", b"moof", b"mdat", b"moof", b"mdat"]
    _, pos, size = next(b for b in _boxes(out) if b[0] == b"sidx")
    ts, ept, refs = _parse_sidx(out[pos:pos + size])
    assert ts == 44100 and ept == 0 and [d for d, _ in refs] == [441344] * 3
    assert out.endswith(b"".join(frags))  # звук не тронут
    assert merge_sidx(f) is False         # повторно — нечего чинить


def test_leaves_other_files_alone(tmp_path):
    plain = tmp_path / "a.m4a"
    plain.write_bytes(box(b"ftyp", b"M4A ") + box(b"moov", b"y" * 10) + box(b"mdat", b"z" * 50))
    before = plain.read_bytes()
    assert merge_sidx(plain) is False and plain.read_bytes() == before
    junk = tmp_path / "b.m4a"
    junk.write_bytes(b"not an mp4 at all")
    assert merge_sidx(junk) is False
