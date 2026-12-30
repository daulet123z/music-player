"""Хранилище данных входа (cookie площадок) — в зашифрованном виде.

Cookie аккаунта = доступ к аккаунту, держать их открытым текстом нельзя.
Шифруем через Windows DPAPI (CryptProtectData): ключ привязан к учётной
записи Windows. Файл, скопированный на другой компьютер или открытый под
другим пользователем, не расшифруется; нам самим не нужно ни хранить ключ,
ни спрашивать пароль.

Почему не «Диспетчер учётных данных» Windows (keyring): у него предел
~2.5 КБ на запись, а cookie Google бывают больше.

Хранилище общее для ПК и телефона; разный только шифр — объект с методами
protect(bytes) -> bytes и unprotect(bytes) -> bytes. На Windows это DPAPI
(ниже), на Linux — ключ в связке ключей системы (тоже ниже), на Android — ключ из Android Keystore (передаёт приложение на Kotlin).
"""
from __future__ import annotations

import ctypes
import json
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Protocol

CRYPTPROTECT_UI_FORBIDDEN = 0x1  # никаких окон: если нужен диалог — пусть лучше ошибка
# Добавочная «соль»: чужая программа, расшифровывающая DPAPI-блобы этого
# пользователя, без неё наш файл не откроет.
_ENTROPY = b"MusicPlayer-vault-v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _call(func, data: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Шифрование данных входа сделано только для Windows")
    blob_in, _keep1 = _blob(data)
    entropy, _keep2 = _blob(_ENTROPY)
    blob_out = _Blob()
    if not func(ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)):
        raise OSError(ctypes.GetLastError(), "DPAPI: не удалось обработать данные входа")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)  # память выделила Windows — она и освобождает


def protect(data: bytes) -> bytes:
    return _call(ctypes.windll.crypt32.CryptProtectData, data)


def unprotect(data: bytes) -> bytes:
    return _call(ctypes.windll.crypt32.CryptUnprotectData, data)


class Cipher(Protocol):
    def protect(self, data: bytes) -> bytes: ...
    def unprotect(self, data: bytes) -> bytes: ...


class DpapiCipher:
    """Шифр Windows: ключ привязан к учётной записи Windows."""

    def protect(self, data: bytes) -> bytes:
        return protect(data)

    def unprotect(self, data: bytes) -> bytes:
        return unprotect(data)


class KeyringCipher:
    """Шифр для Linux: ключ — в связке ключей (GNOME Keyring, KWallet), которая открывается
    вместе с входом в систему. Самих данных там нет: см. про предел размера выше."""

    def __init__(self) -> None:
        self._fernet = None

    def _open(self):
        if self._fernet is None:
            import keyring
            from cryptography.fernet import Fernet
            from keyring.backends import SecretService, kwallet
            backend = keyring.get_keyring()
            parts = getattr(backend, "backends", [backend])   # цепочка: берём первую подходящую
            safe = next((b for b in parts if isinstance(b, (SecretService.Keyring, kwallet.DBusKeyring))), None)
            if safe is None:   # бывают связки, которые хранят открытым текстом, — в них нельзя
                raise RuntimeError("в системе нет связки ключей (GNOME Keyring или KWallet)")
            key = safe.get_password("MusicPlayer", "vault")
            if not key:
                key = Fernet.generate_key().decode()
                safe.set_password("MusicPlayer", "vault", key)
            self._fernet = Fernet(key)
        return self._fernet

    def protect(self, data: bytes) -> bytes:
        return self._open().encrypt(data)

    def unprotect(self, data: bytes) -> bytes:
        return self._open().decrypt(data)


class Vault:
    """Папка с зашифрованными записями: имя -> словарь (JSON внутри)."""

    def __init__(self, folder: Path, cipher: Cipher | None = None) -> None:
        self.folder = folder
        self.cipher = cipher or (DpapiCipher() if sys.platform == "win32" else KeyringCipher())

    def _path(self, name: str) -> Path:
        return self.folder / f"{name}.bin"

    def save(self, name: str, data: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        blob = bytes(self.cipher.protect(json.dumps(data, ensure_ascii=False).encode("utf-8")))
        tmp = self._path(name).with_suffix(".tmp")
        tmp.write_bytes(blob)
        tmp.replace(self._path(name))  # подмена целиком: недописанного файла не бывает

    def load(self, name: str) -> dict | None:
        """None — записи нет или она не читается (например, другой пользователь Windows)."""
        path = self._path(name)
        try:
            # bytes(): шифр с Android возвращает массив Java, а не bytes
            return json.loads(bytes(self.cipher.unprotect(path.read_bytes())).decode("utf-8"))
        except Exception as err:  # нет файла, чужой ключ, испорченный файл — всё это «входа нет»
            if path.exists():  # файл есть, но не читается — пусть будет видно в журнале
                print(f"Хранилище: не удалось прочитать вход {name}: {type(err).__name__}: {err}")
            return None

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
