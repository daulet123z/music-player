"""Ядро Android-приложения: единственная дверь из Kotlin в общий код с ПК.

Kotlin зовёт функции этого модуля (через Chaquopy) из фоновых потоков и
получает ответы строкой JSON — так на стороне Kotlin не нужно разбирать
объекты Python, хватает обычного org.json.

Что внутри — тот же код, что у ПК-плеера: площадки (player/sources),
база (player/library.py), тексты (player/lyrics.py), хранилище входа
(player/vault.py). Здесь только склейка, своей логики минимум.

Ошибки: функция бросает исключение — Kotlin получает его как PyException
и показывает текст пользователю. Тексты ошибок площадок уже по-русски.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from player.home import FRESH, HomeCache, page_dict
from player.library import Library
from player.lyrics import find_lyrics
from player.sources import ArtistPage, BrowseItem, RemotePlaylist, Source, Track
from player.sources.base import TRACK_KINDS
from player.support import JsonStore, Support, latest_tag
from player.vault import Cipher, Vault

_sources: dict[str, Source] = {}
_vault: Vault | None = None
_library: Library | None = None
_home: HomeCache | None = None      # прошлая «Главная» каждой площадки, см. player/home.py
_downloads_dir: Path | None = None  # скачанное — во внутренней папке приложения
_engine_dir: Path | None = None     # свежий yt-dlp, скачанный кнопкой «Обновить движок»
# SQLite в Python работает только из потока, где база открыта, а Kotlin зовёт
# нас из разных фоновых потоков. Поэтому вся работа с базой — в одном потоке.
_db_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="library")
_opened: RemotePlaylist | None = None  # последний открытый чужой плейлист: «В библиотеку» не загружает его ещё раз
_syncing: set[str] = set()
_checked_files: set[str] = set()  # скачанное, которое уже проверили mp4fix в этот запуск
_sync_lock = threading.Lock()
_login_changes: dict[str, int] = {}  # площадка -> сколько раз меняли вход: синхронизация узнаёт, что устарела


# --- Запуск -----------------------------------------------------------------

def start(data_dir: str, cipher: Cipher, sources: dict[str, Source] | None = None, web: Any = None) -> str:
    """Открыть базу и хранилище в папке приложения, восстановить входы.

    sources — только для тестов (подменные площадки); в приложении None.
    web — невидимое окно с сайтом Spotify (core/SpotifyWindow.kt).
    Повторный вызов (Activity пересоздали) ничего не делает.
    """
    global _vault, _library, _home, _downloads_dir, _engine_dir
    if _library is not None:
        return _accounts_json()
    data = Path(data_dir)
    _downloads_dir = data / "downloads"
    _engine_dir = data / "engine"
    _use_engine()
    # yt-dlp и requests ищут домашнюю папку для своего кэша; на Android её нет.
    os.environ.setdefault("HOME", str(data))
    os.environ.setdefault("XDG_CACHE_HOME", str(data / "cache"))

    home_store = JsonStore(data / "home.json")
    _home = HomeCache(home_store.get, home_store.set)
    _library = _db(lambda: Library(data / "library.db"))
    _db(lambda: _library.downloads_moved(_downloads_dir))
    _vault = Vault(data / "accounts", cipher)
    if sources is None:
        from player.sources.soundcloud import SoundCloudSource
        from player.sources.spotify import SpotifySource
        from player.sources.ytmusic import YouTubeMusicSource
        from player.spotify_page import PhonePage
        matches = JsonStore(data / "spotify.json")   # какая запись подошла песне Spotify
        youtube, soundcloud = YouTubeMusicSource(), SoundCloudSource()
        sources = {"ytmusic": youtube, "soundcloud": soundcloud,
                   "spotify": SpotifySource(youtube, lambda cookies: PhonePage(web, cookies), matches.get, matches.set,
                                            spare=soundcloud)}
    _sources.update(sources)
    for name, source in _sources.items():
        # Токены, обновлённые площадкой сами (SoundCloud — раз в сутки), сразу
        # в хранилище: старые после обновления уже не действуют.
        source.secret_changed = lambda secret, name=name: _vault.save(name, secret)
        secret = _vault.load(name)
        if secret:
            try:
                source.restore_login(secret)
            except Exception as err:  # испорченная запись — просто «не подключено»
                print(f"Не удалось восстановить вход {name}: {err}")
    return _accounts_json()


def _db(fn: Callable[[], Any]) -> Any:
    return _db_thread.submit(fn).result()


def _source(name: str) -> Source:
    try:
        return _sources[name]
    except KeyError:
        raise ValueError(f"Неизвестная площадка: {name}") from None


# --- JSON туда и обратно ----------------------------------------------------

def _track_dict(track: Track) -> dict:
    return asdict(track)


def track_from_json(text: str | dict) -> Track:
    d = json.loads(text) if isinstance(text, str) else dict(text)
    d["artists"] = tuple(tuple(a) for a in d.get("artists") or ())
    return Track(**d)


def _tracks(tracks: list[Track]) -> str:
    return json.dumps([_track_dict(t) for t in tracks], ensure_ascii=False)


def _item_dict(item: BrowseItem) -> dict:
    return asdict(item)


def _playlist_dict(p: RemotePlaylist) -> dict:
    return {"source": p.source, "id": p.id, "title": p.title, "skipped": p.skipped,
            "tracks": [_track_dict(t) for t in p.tracks]}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


# --- Поиск и просмотр -------------------------------------------------------

def search(source: str, query: str) -> str:
    return _tracks(_source(source).search(query))


def search_kinds(source: str) -> str:
    """Фильтры поиска площадки: [[вид, название], …]."""
    return _dumps(_source(source).search_kinds)


def search_kind(source: str, query: str, kind: str) -> str:
    """Поиск с фильтром: {tracks, items} — песни или карточки, смотря по виду."""
    found = _source(source).search_kind(query, kind)
    songs = kind in TRACK_KINDS
    return _dumps({"tracks": [_track_dict(t) for t in found] if songs else [],
                   "items": [] if songs else [_item_dict(i) for i in found]})


def search_collections(source: str, query: str) -> str:
    return _dumps([_item_dict(i) for i in _source(source).search_collections(query)])


def _home_dict(page, fresh: bool) -> dict:
    return {**page_dict(page), "connected": bool(_source(page.source).account), "fresh": fresh}


def home_saved(source: str) -> str:
    """Главная, загруженная в прошлый раз (сеть не нужна), или null. Ещё не загружали —
    то, что площадка умеет показать сразу (у Spotify — ряды из любимых песен)."""
    saved = _home.load(source)
    if saved:
        return _dumps(_home_dict(saved[0], saved[1] < FRESH))
    src = _source(source)
    _db(lambda: src.prepare_home(_library))
    local = src.local_home()
    return _dumps(_home_dict(local, False) if local else None)


def home(source: str, chip: str = "") -> str:
    """Главная площадки из сети; chip — параметр кнопки настроения из её же ответа."""
    login_no = _login_changes.get(source, 0)
    src = _source(source)
    _db(lambda: src.prepare_home(_library))
    page = src.get_home(chip)
    if not chip and login_no == _login_changes.get(source, 0):  # вход не сменили, пока грузилась
        _home.save(page)
    return _dumps(_home_dict(page, True))


def get_playlist(source: str, ref: str) -> str:
    """Чужой плейлист или альбом; saved — он уже в библиотеке."""
    global _opened
    remote = _opened = _source(source).get_playlist(ref)
    saved = _db(lambda: _library.find_remote_playlist(remote.source, remote.id))
    return _dumps({**_playlist_dict(remote), "saved": saved is not None})


def add_to_library(source: str, ref: str) -> str:
    """Открытый чужой плейлист — в библиотеку. Уже там — не трогаем: в нём могли что-то поменять."""
    remote = _opened
    if remote is None or (remote.source, remote.id) != (source, ref):
        remote = _source(source).get_playlist(ref)
    pid = _db(lambda: _library.find_remote_playlist(remote.source, remote.id))
    if pid is not None:
        return _dumps({"id": pid, "title": remote.title, "count": len(remote.tracks), "skipped": 0, "created": False})
    return _dumps(_save_remote(remote))


def _artist_page(source: str, artist_id: str, name: str) -> ArtistPage:
    src = _source(source)
    if src.artist_source:  # своих страниц у площадки нет (Spotify) — ищем по имени там, откуда играем
        src, artist_id = _source(src.artist_source), ""
    artist_id = artist_id or src.find_artist(name)  # у старых записей сохранено только имя
    if not artist_id:
        raise LookupError(f"Не нашёл исполнителя «{name}»")
    return src.get_artist(artist_id, name)


def get_artist(source: str, artist_id: str, name: str = "") -> str:
    page = _artist_page(source, artist_id, name)
    return _dumps({
        "source": page.source, "id": page.id, "name": page.name, "thumbnail": page.thumbnail,
        "about": page.about, "kind": page.kind, "radio_id": page.radio_id,
        "sections": [{"title": s.title,
                      "tracks": [_track_dict(t) for t in s.tracks],
                      "items": [_item_dict(i) for i in s.items]} for s in page.sections],
    })


def radio(track_json: str) -> str:
    track = track_from_json(track_json)
    return _tracks(_source(track.source).get_radio(track))


def artist_radio(source: str, artist_id: str, name: str = "") -> str:
    """Радио исполнителя (как кнопка «Радио» на его странице на ПК)."""
    page = _artist_page(source, artist_id, name)
    return _tracks(_source(page.source).get_artist_radio(page))


def related(track_json: str) -> str:
    """Похожие на трек — для автоплея, когда очередь кончилась."""
    track = track_from_json(track_json)
    return _tracks(_source(track.source).get_related(track))


# --- Воспроизведение --------------------------------------------------------

def resolve(track_json: str) -> str:
    """Прямая ссылка на звук + заголовки, с которыми её качать."""
    track = track_from_json(track_json)
    downloaded = _db(lambda: _library.download_path(track))
    # duration — длина той записи, что играет: у песни Spotify она своя, а подобранная бывает длиннее.
    known = getattr(_source(track.source), "known_match", None)

    def duration():
        played = known(track) if known else track
        return played.duration if played else None
    if downloaded:
        if downloaded.suffix == ".m4a" and str(downloaded) not in _checked_files:
            # Скачанное до починки: одно оглавление вместо кусочного (см. player/mp4fix.py).
            from player.mp4fix import merge_sidx
            merge_sidx(downloaded)
            _checked_files.add(str(downloaded))
        return _dumps({"uri": str(downloaded), "headers": {}, "offline": True, "duration": duration()})
    stream = _source(track.source).resolve(track)
    return _dumps({"uri": stream.uri, "headers": dict(stream.headers), "offline": False, "duration": duration()})


def resolve_video(track_json: str) -> str:
    """Картинка клипа — без звука: звук играет основной плеер."""
    track = track_from_json(track_json)
    src = _source(track.source)
    stream = src.resolve(track, video=True) if src.has_video(track) else None
    if stream is None or not stream.video:
        raise LookupError("У этой песни нет видео")
    return _dumps({"uri": stream.uri, "headers": dict(stream.headers)})


# --- Скачанное для офлайна ---------------------------------------------------

def _key(track: Track) -> str:
    return f"{track.source}:{track.id}"


def download(track_json: str, listener: Any = None) -> str:
    """Скачать трек (как на ПК: yt-dlp, звук как есть, без перекодирования).
    listener.onProgress(доля 0..1) — для уведомления. Уже скачан — сразу ответ.
    Долго (сеть) — только из фона."""
    track = track_from_json(track_json)
    existing = _db(lambda: _library.download_path(track))
    if existing:
        return _dumps({"path": str(existing), "size": existing.stat().st_size})
    src = _source(track.source)
    if not src.can_download(track):
        raise ValueError("Этот трек скачать нельзя")

    def progress(fraction: float) -> None:
        if listener is not None:
            listener.onProgress(float(fraction))
    path = src.download(track, _downloads_dir, progress)
    size = path.stat().st_size
    _db(lambda: _library.save_download(track, path, size))
    return _dumps({"path": str(path), "size": size})


def downloads() -> str:
    """Скачанные треки (новые сверху) и сколько места они занимают."""
    return _dumps({"tracks": [_track_dict(t) for t in _db(_library.downloaded_tracks)],
                   "size": _db(_library.downloads_size)})


def downloaded_keys() -> str:
    """«source:id» всех скачанных — отметить их в списках."""
    return _dumps(sorted(f"{s}:{i}" for s, i in _db(_library.downloaded_keys)))


def delete_download(track_json: str) -> None:
    track = track_from_json(track_json)
    try:
        path = _db(lambda: _library.forget_download(track))
    except sqlite3.OperationalError:   # память полна — базе некуда писать; удалим файл, и место появится
        path = _db(lambda: _library.download_path(track))
        if path:
            path.unlink(missing_ok=True)
        _db(lambda: _library.forget_download(track))
    if path:
        path.unlink(missing_ok=True)
        if path.parent != _downloads_dir:   # у песен Spotify — своя папка на каждую
            try:
                path.parent.rmdir()
            except OSError:
                pass  # в ней ещё что-то есть


def delete_all_downloads() -> int:
    tracks = _db(_library.downloaded_tracks)
    for track in tracks:
        delete_download(json.dumps(_track_dict(track)))
    # Хвосты оборванных загрузок (*.part) тоже убрать.
    for part in (_downloads_dir.rglob("*.part") if _downloads_dir and _downloads_dir.is_dir() else []):
        part.unlink(missing_ok=True)
    return len(tracks)


def track_url(track_json: str) -> str:
    """Страница трека на площадке ("" — нет): открыть в её приложении."""
    track = track_from_json(track_json)
    return _source(track.source).track_url(track)


def recordings(track_json: str, query: str) -> str:
    """Из чего выбрать запись для песни Spotify: {tracks, current} (current — «площадка:id» нынешней или "")."""
    track = track_from_json(track_json)
    src = _source(track.source)
    known = src.known_match(track)
    return _dumps({"tracks": [_track_dict(t) for t in src.candidates(query)], "current": _key(known) if known else ""})


def choose_recording(track_json: str, chosen_json: str) -> None:
    """Человек выбрал, какой записью играть песню Spotify, — запомнить навсегда."""
    track = track_from_json(track_json)
    _source(track.source).set_match(track, track_from_json(chosen_json))
    _db(lambda: _library.forget_lyrics(track))


def forget(track_json: str) -> None:
    """Ссылка протухла (плеер получил 403) — следующий resolve возьмёт свежую."""
    track = track_from_json(track_json)
    _source(track.source).forget(track)


def online() -> bool:
    """Интернет действительно есть, а не только значок сети. Без него ответ — через несколько секунд."""
    from player import net
    return net.online()


# --- Тексты песен -----------------------------------------------------------

def lyrics(track_json: str) -> str:
    """Текст песни: из кэша базы, иначе из сети (и в кэш). "null" — текста нет."""
    track = track_from_json(track_json)
    hit, data = _db(lambda: _library.cached_lyrics(track))
    if not hit:
        found = find_lyrics(track, _source(track.source))
        data = found.to_json() if found else None
        _db(lambda: _library.save_lyrics(track, data))
    if not data:
        return "null"
    result = json.loads(data)
    result["shift"] = _db(lambda: _library.lyrics_shift(track))
    return _dumps(result)


def set_lyrics_shift(track_json: str, shift: float) -> None:
    track = track_from_json(track_json)
    _db(lambda: _library.set_lyrics_shift(track, float(shift)))


# --- Библиотека: лайки, плейлисты, очередь, настройки -----------------------

def liked() -> str:
    return _tracks(_db(_library.liked_tracks))


def is_liked(track_json: str) -> bool:
    track = track_from_json(track_json)
    return _db(lambda: _library.is_liked(track))


def set_liked(track_json: str, value: bool) -> None:
    track = track_from_json(track_json)
    _db(lambda: _library.set_liked(track, bool(value)))


def add_play(track_json: str) -> None:
    """Песню послушали (не пролистнули) — в историю. Она остаётся на телефоне."""
    track = track_from_json(track_json)
    _db(lambda: _library.add_play(track))


def playlists() -> str:
    """synced — плейлист аккаунта (его ведёт площадка, обновляется сам);
    remote — импортирован по ссылке (можно обновить с площадки); remote_id — его id там;
    source — с какой он площадки: и из аккаунта, и добавленный самим ("" — свой);
    editable — можно добавлять и убирать песни (чужой сохранённый — нельзя);
    pinned — закреплён (такие идут первыми); cover — обложка (первой песни)."""
    def collect():
        pinned, covers = _library.pinned_playlists(), _library.playlist_covers()
        return [{"id": pid, "name": name, "count": count, "synced": _library.playlist_synced(pid),
                 "source": _library.playlist_synced(pid) or (_library.playlist_remote(pid) or ("",))[0],
                 "remote": _library.playlist_remote(pid) is not None,
                 "remote_id": (_library.playlist_remote(pid) or ("", ""))[1],
                 "editable": _library.playlist_editable(pid), "pinned": pid in pinned, "cover": covers.get(pid, "")}
                for pid, name, count in _library.playlists()]
    return _dumps(_db(collect))


def playlist_tracks(playlist_id: int) -> str:
    return _tracks(_db(lambda: _library.playlist_tracks(int(playlist_id))))


def create_playlist(name: str) -> int:
    return _db(lambda: _library.create_playlist(name))


def add_to_playlist(playlist_id: int, tracks_json: str) -> None:
    """В свой плейлист — в базу. В плейлист аккаунта — сначала на площадку
    (иначе следующая синхронизация стёрла бы песню), потом и в базу, чтобы
    она появилась сразу."""
    tracks = [track_from_json(d) for d in json.loads(tracks_json)]
    pid = int(playlist_id)
    synced = _db(lambda: _library.playlist_synced(pid))
    if synced:
        before = _db(lambda: _library.playlist_tracks(pid))
        _, remote_id = _db(lambda: _library.playlist_remote(pid))
        _source(synced).add_to_account_playlist(remote_id, tracks)
        _db(lambda: _library.finish_account_add(pid, before, tracks))
    else:
        _db(lambda: _library.add_to_playlist(pid, tracks))


def rename_playlist(playlist_id: int, name: str) -> None:
    name = name.strip()
    if not name:
        raise ValueError("Название не может быть пустым")
    _db(lambda: _library.rename_playlist(int(playlist_id), name))


def set_playlist_pinned(playlist_id: int, pinned: bool) -> None:
    _db(lambda: _library.set_playlist_pinned(int(playlist_id), bool(pinned)))


def delete_playlist(playlist_id: int) -> None:
    _db(lambda: _library.delete_playlist(int(playlist_id)))


def _rows_of(tracks: list[Track], rows: list[int], keys: list[str]) -> list[int]:
    """Номера строк — с экрана, а плейлист тем временем мог обновиться. Под номером другая песня — ищем нужную."""
    found = []
    for row, key in zip(rows, keys):
        if not (row < len(tracks) and _key(tracks[row]) == key):
            places = [i for i, t in enumerate(tracks) if _key(t) == key]
            if not places:
                raise ValueError("Этой песни в плейлисте уже нет")
            if len(places) > 1:
                raise ValueError("Плейлист обновился — попробуй ещё раз")
            row = places[0]
        found.append(row)
    return found


def remove_from_playlist(playlist_id: int, rows_json: str, keys_json: str = "[]") -> None:
    """rows — номера строк в плейлисте (с нуля): одна песня может стоять дважды.
    keys — «площадка:id» песен, которые человек видел под этими номерами."""
    rows, keys = [int(r) for r in json.loads(rows_json)], json.loads(keys_json)
    pid = int(playlist_id)
    synced = _db(lambda: _library.playlist_synced(pid))
    tracks = _db(lambda: _library.playlist_tracks(pid))
    if keys:
        rows = _rows_of(tracks, rows, keys)
    if synced:
        # Плейлист аккаунта — сначала убрать на площадке (иначе синхронизация вернёт песню).
        items = []
        for row in rows:
            track = tracks[row]
            occurrence = sum(1 for t in tracks[:row] if (t.source, t.id) == (track.source, track.id))
            items.append((track, occurrence))
        _, remote_id = _db(lambda: _library.playlist_remote(pid))
        _source(synced).remove_from_account_playlist(remote_id, items)
        _db(lambda: _library.finish_account_remove(pid, tracks, items))
    else:
        _db(lambda: _library.remove_from_playlist(pid, rows))


def _save_remote(remote: RemotePlaylist, refreshing: int | None = None) -> dict:
    """Импортированный плейлист — в базу; уже был — обновить, а не плодить копии
    (название не трогаем: его могли переименовать). Как на ПК, но без вопроса: песни,
    которых на площадке нет, остаются в конце — их мог добавить сам человек."""
    def save():
        pid = _library.find_remote_playlist(remote.source, remote.id)
        created = pid is None
        if refreshing is not None and pid != refreshing:
            raise ValueError("Плейлист удалили, пока он обновлялся")
        if created:
            pid = _library.create_playlist(remote.title, remote=(remote.source, remote.id))
        tracks = list(remote.tracks)
        if not created and not _library.playlist_synced(pid):
            there = {_key(t) for t in tracks}
            tracks += [t for t in _library.playlist_tracks(pid) if _key(t) not in there]
        _library.replace_playlist_tracks(pid, tracks)
        return {"id": pid, "title": remote.title, "count": len(tracks),
                "skipped": remote.skipped, "created": created}
    return _db(save)


def import_playlist(text: str) -> str:
    """Импорт по ссылке на плейлист или альбом."""
    link = _open_link(text)
    if link.kind != "playlist":
        raise ValueError("Это ссылка не на плейлист и не на альбом")
    return _dumps(_save_remote(_source(link.source).get_playlist(link.id)))


def refresh_playlist(playlist_id: int) -> str:
    """Импортированный плейлист — заново с площадки."""
    remote = _db(lambda: _library.playlist_remote(int(playlist_id)))
    if not remote:
        raise ValueError("Этот плейлист не с площадки")
    source, ref = remote
    return _dumps(_save_remote(_source(source).get_playlist(ref), refreshing=int(playlist_id)))


def _open_link(text: str):
    from player.links import open_link as find
    return find(text, _sources)


def open_link(text: str) -> str:
    """Что открыть по «Поделиться»: трек (сразу играть), плейлист или исполнитель."""
    link = _open_link(text)
    return _dumps({"kind": link.kind, "source": link.source, "id": link.id, "title": link.title,
                   "track": _track_dict(link.track) if link.track else None})


def save_queue(tracks_json: str) -> None:
    tracks = [track_from_json(d) for d in json.loads(tracks_json)]
    _db(lambda: _library.save_queue(tracks))


def load_queue() -> str:
    return _tracks(_db(_library.load_queue))


def get_setting(key: str) -> str:
    return _dumps(_db(lambda: _library.get_setting(key)))


def set_setting(key: str, value_json: str) -> None:
    value = json.loads(value_json)
    _db(lambda: _library.set_setting(key, value))


# --- Движок: yt-dlp ------------------------------------------------------------
# YouTube часто меняет сайт, и старый yt-dlp перестаёт доставать звук. Кнопка
# «Обновить движок» скачивает свежий yt-dlp с его официальных релизов на GitHub
# (один zip-файл чистого Python), сверяет контрольную сумму из того же релиза
# и кладёт в папку приложения. Python берёт модули оттуда раньше встроенных.

_ENGINE_REPO = "yt-dlp/yt-dlp"


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in version.strip().split("."))
    except ValueError:
        return ()


def _bundled_engine_version() -> str:
    from importlib.metadata import PackageNotFoundError, version
    try:
        return version("yt-dlp")
    except PackageNotFoundError:
        return ""


def _downloaded_engine() -> tuple[Path, str] | None:
    if _engine_dir is None:
        return None
    zip_path, ver = _engine_dir / "yt-dlp.zip", _engine_dir / "version.txt"
    if zip_path.is_file() and ver.is_file():
        return zip_path, ver.read_text(encoding="utf-8").strip()
    return None


def _use_engine() -> None:
    """Скачанный yt-dlp — в начало путей поиска, если он новее встроенного."""
    got = _downloaded_engine()
    if not got or _version_key(got[1]) <= _version_key(_bundled_engine_version()):
        return
    path = str(got[0])
    if path not in sys.path:
        sys.path.insert(0, path)
    # Уже загруженный старый yt-dlp выгружаем: следующий импорт возьмёт новый.
    for name in [m for m in sys.modules if m == "yt_dlp" or m.startswith("yt_dlp.")]:
        del sys.modules[name]


def engine_info() -> str:
    got = _downloaded_engine()
    bundled = _bundled_engine_version()
    active = got[1] if got and _version_key(got[1]) > _version_key(bundled) else bundled
    return _dumps({"version": active, "bundled": bundled})


def update_engine() -> str:
    """Скачать свежий yt-dlp, если он новее. Ответ: {version, updated}."""
    import requests
    latest = latest_tag(_ENGINE_REPO)
    current = json.loads(engine_info())["version"]
    if not latest or _version_key(latest) <= _version_key(current):
        return _dumps({"version": current, "updated": False})
    files = f"https://github.com/{_ENGINE_REPO}/releases/download/{latest}/"
    sums = requests.get(files + "SHA2-256SUMS", timeout=20)
    sums.raise_for_status()
    expected = next((line.split()[0] for line in sums.text.splitlines()
                     if line.split()[-1:] == ["yt-dlp"]), "")
    blob = requests.get(files + "yt-dlp", timeout=120)
    blob.raise_for_status()
    if not expected or hashlib.sha256(blob.content).hexdigest() != expected.lower():
        raise RuntimeError("Файл yt-dlp не совпал с контрольной суммой — не ставлю")
    _engine_dir.mkdir(parents=True, exist_ok=True)
    tmp = _engine_dir / "yt-dlp.zip.part"
    tmp.write_bytes(blob.content)
    # Старый путь из sys.path убираем, файл заменяем, новый подключаем.
    target = _engine_dir / "yt-dlp.zip"
    if str(target) in sys.path:
        sys.path.remove(str(target))
    import zipimport
    getattr(zipimport, "_zip_directory_cache", {}).pop(str(target), None)  # старое оглавление zip
    sys.path_importer_cache.pop(str(target), None)
    os.replace(tmp, target)
    (_engine_dir / "version.txt").write_text(latest, encoding="utf-8")
    _use_engine()
    return _dumps({"version": latest, "updated": True})


# --- Новая версия приложения и «Сообщить о проблеме» ----------------------------
# Всё устройство — в player/support.py, общем с ПК. Храним в настройках базы.

_support = Support(lambda key: _db(lambda: _library.get_setting(key)),
                   lambda key, value: _db(lambda: _library.set_setting(key, value)), "MusicPlayer.apk")


def app_update(current: str, force: bool = False) -> str:
    return _dumps(_support.update(current, force))


def app_update_later(version: str) -> None:
    _support.update_later(version)


def send_report(kind: str, text: str, contact: str, info: str, log: str = "", photos: str = "[]") -> None:
    """photos — JSON-список путей к уже сжатым JPEG."""
    _support.send(kind, text, contact, info, log, [Path(path).read_bytes() for path in json.loads(photos)])


def reports() -> str:
    return _dumps(_support.reports())


def check_reports(force: bool = False) -> str:
    return _dumps(_support.check(force))


def reports_seen() -> None:
    _support.seen()


# --- Звук: эквалайзер, выравнивание громкости, плавный переход --------------
# Те же полосы, пресеты и ключи настроек, что на ПК (player/equalizer.py).

def sound_settings() -> str:
    from player.equalizer import BANDS, MAX_GAIN, PRESETS, EqualizerSettings
    eq = EqualizerSettings.from_dict(_db(lambda: _library.get_setting("equalizer")))
    return _dumps({
        "bands": list(BANDS), "max_gain": MAX_GAIN,
        "presets": {name: list(map(float, gains)) for name, gains in PRESETS.items()},
        "equalizer": eq.to_dict(),
        "normalize": bool(_db(lambda: _library.get_setting("normalize", False))),
        "crossfade": int(_db(lambda: _library.get_setting("crossfade", 0)) or 0),
    })


def set_equalizer(enabled: bool, preset: str = "", gains_json: str = "") -> str:
    """Пресет (preset) или свои полосы (gains); ответ — что получилось (имя пресета
    «Свой», если полосы двигали руками)."""
    from player.equalizer import EqualizerSettings
    eq = EqualizerSettings.from_dict(_db(lambda: _library.get_setting("equalizer")))
    eq.enabled = bool(enabled)
    if preset:
        eq.apply_preset(preset)
    elif gains_json:
        for band, gain in enumerate(json.loads(gains_json)):
            eq.set_gain(band, gain)
    _db(lambda: _library.set_setting("equalizer", eq.to_dict()))
    return _dumps(eq.to_dict())


# --- Аккаунты площадок ------------------------------------------------------

def _accounts_json() -> str:
    def last_sync(name):
        return _db(lambda: _library.get_setting(f"last_sync_{name}"))
    return _dumps([{
        "source": name, "title": getattr(s, "title", name), "account": s.account,
        "warning": s.account_warning() if s.account else "",
        "syncing": name in _syncing, "last_sync": last_sync(name),
        "can_switch": bool(s.account) and s.supports_account_choice,
        "dead": s.login_dead,
    } for name, s in _sources.items()])


def accounts() -> str:
    return _accounts_json()


def login(source: str, text: str) -> str:
    """Войти по cookie/токену (как в окне «Подключения» на ПК); затем — sync."""
    src = _source(source)
    secret = src.login(text)
    _login_changed(source)
    _vault.save(source, secret)
    return _accounts_json()


def import_login(payload: str) -> str:
    """Вход из QR с ПК (player/login_transfer.py): обычный login с проверкой."""
    from player.login_transfer import parse_payload
    source, text = parse_payload(payload)
    return login(source, text)


def account_choices(source: str) -> str:
    """Аккаунты, доступные с этим входом (в браузере их бывает несколько)."""
    return _dumps([asdict(c) for c in _source(source).account_choices()])


def choose_account(source: str, choice_id: str) -> str:
    """Перейти на другой аккаунт того же входа; затем — sync."""
    src = _source(source)
    with _sync_lock:  # синхронизация старого аккаунта записала бы его плейлисты поверх
        if source in _syncing:
            raise ValueError("Идёт синхронизация — подожди немного и попробуй ещё раз")
        _syncing.add(source)
    try:
        _vault.save(source, src.choose_account(choice_id))
        _login_changed(source)
        _db(lambda: _library.remove_synced_playlists(source))
    finally:
        _syncing.discard(source)
    return _accounts_json()


def _login_changed(source: str) -> None:
    _login_changes[source] = _login_changes.get(source, 0) + 1
    _home.drop(source)  # главная была для прежнего входа
    _db(lambda: (_library.set_setting(f"last_sync_{source}", None),   # и плейлисты — тоже: загрузить заново
                 _library.set_setting(f"last_try_{source}", None)))


def logout(source: str) -> str:
    src = _source(source)
    src.logout()
    _login_changed(source)
    _vault.delete(source)
    _db(lambda: _library.remove_synced_playlists(source))
    return _accounts_json()


def sync(source: str) -> str:
    """Загрузить плейлисты аккаунта в базу. Ответ — что изменилось."""
    src = _source(source)
    if not src.account:
        raise ValueError(f"{getattr(src, 'title', source)}: аккаунт не подключён")
    with _sync_lock:
        if source in _syncing:
            return _dumps({"busy": True})
        _syncing.add(source)
    try:
        while True:
            login_no, mark = _login_changes.get(source, 0), _db(_library.sync_mark)

            def save():
                # Проверяем в потоке базы: выход из аккаунта убирает плейлисты там же.
                if login_no != _login_changes.get(source, 0):
                    return None
                done = _library.sync_playlists(source, remotes, complete=failed == 0, since=mark)
                _library.set_setting(f"last_sync_{source}", time.time())
                return done
            try:
                remotes, failed = src.get_account_playlists()
                if failed and not remotes:   # SoundCloud без сети не ругается, а просто ничего не отдаёт
                    raise ValueError("площадка не ответила — проверь интернет")
            except Exception:
                if login_no == _login_changes.get(source, 0):
                    raise
                result = None
            else:
                result = _db(save)
            if result is not None:
                break
            # Пока грузилось, вход сменили: вышли — всё, вошли заново — грузим для нового.
            if not src.account:
                return _dumps({"playlists": 0, "failed": 0, "created": 0, "updated": 0, "deleted": 0})
    finally:
        _syncing.discard(source)
    return _dumps({"playlists": len(remotes), "failed": failed, "created": result.created,
                   "updated": result.updated, "deleted": result.deleted})


def sync_all(max_age: float = 0) -> str:
    """Синхронизировать все подключённые аккаунты, у которых последняя
    синхронизация старше max_age секунд (0 — все). Для фоновой работы
    раз в 3 часа и для запуска приложения. Ошибка одного не мешает другим."""
    report = {}
    now = time.time()
    ages = {name: _db(lambda: _library.get_setting(f"last_sync_{name}")) or 0 for name in _sources}
    for name in sorted(ages, key=ages.get):   # сначала те, что дольше ждут: до последних очередь может не дойти
        src, last = _sources[name], ages[name]
        if not getattr(src, "supports_account", False) or not src.account:
            continue
        if max_age and now - last < max(max_age, src.sync_pause - 600):  # Spotify — не при каждом открытии
            continue
        if src.sync_pause:   # и не при каждом, если в прошлый раз не вышло: это окно с сайтом на минуту
            tried = _db(lambda: _library.get_setting(f"last_try_{name}")) or 0
            if max_age and (src.login_dead or now - tried < 3600):
                continue
            _db(lambda: _library.set_setting(f"last_try_{name}", now))
        try:
            report[name] = json.loads(sync(name))
        except Exception as err:  # noqa: BLE001 — отчёт, а не падение
            report[name] = {"error": str(err)}
    return _dumps(report)


def vault_selftest() -> str:
    """Проверка шифра телефона: записать, прочитать, удалить пробную запись."""
    data = {"check": "проверка", "time": time.time()}
    _vault.save("_selftest", data)
    on_disk = (_vault.folder / "_selftest.bin").read_bytes()
    ok = _vault.load("_selftest") == data and "проверка".encode() not in on_disk
    _vault.delete("_selftest")
    return _dumps({"ok": ok, "bytes": len(on_disk)})
