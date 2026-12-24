"""Передача входа с ПК на телефон через QR-код.

В QR — то же, что вставляют в окно входа на ПК («текст входа»: cookie,
токены), сжатое zlib и записанное base64. Телефон разбирает его и проходит
обычный вход площадки (Source.login) — с той же проверкой, что на ПК.

Это данные входа в аккаунт, поэтому QR показывается только по нажатию,
сам закрывается через полторы минуты и нигде не сохраняется.
"""
from __future__ import annotations

import base64
import binascii
import json
import zlib

PREFIX = "MPLOGIN1."


class TransferError(ValueError):
    pass


def make_payload(source: str, text: str) -> str:
    data = json.dumps({"s": source, "t": text}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return PREFIX + base64.urlsafe_b64encode(zlib.compress(data, 9)).decode("ascii").rstrip("=")


def parse_payload(payload: str) -> tuple[str, str]:
    """(площадка, текст входа). TransferError — это не наш QR или он повреждён."""
    payload = payload.strip()
    if not payload.startswith(PREFIX):
        raise TransferError("Это не QR входа из Music Player на ПК")
    body = payload[len(PREFIX):]
    try:
        raw = zlib.decompress(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        data = json.loads(raw.decode("utf-8"))
        return str(data["s"]), str(data["t"])
    except (binascii.Error, zlib.error, ValueError, KeyError, TypeError) as err:
        raise TransferError("QR прочитался не полностью — попробуй ещё раз") from err


def spotify_login_text(secret: dict) -> str:
    """Сохранённый вход Spotify -> текст входа. Вход не одноразовый: ПК и телефон живут с одним."""
    return "; ".join(f"{name}={value}" for name, value in secret["cookies"].items())


def ytmusic_login_text(secret: dict) -> str:
    """Сохранённый вход YouTube Music -> текст входа. Подпись authorization
    ytmusicapi считает сам, поэтому хватает cookie и номера аккаунта."""
    headers = secret["headers"]
    return f"cookie: {headers['cookie']}\nx-goog-authuser: {headers.get('x-goog-authuser', '0')}"
