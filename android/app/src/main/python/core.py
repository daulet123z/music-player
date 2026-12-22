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
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from player.library import Library
from player.lyrics import find_lyrics
from player.sources import ArtistPage, BrowseItem, RemotePlaylist, Source, Track
from player.vault import Cipher, Vault

_sources: dict[str, Source] = {}
_vault: Vault | None = None
_library: Library | None = None
_downloads_dir: Path | None = None  # скачанное — во внутренней папке приложения
_engine_dir: Path | None = None     # свежий yt-dlp, скачанный кнопкой «Обновить движок»
# SQLite в Python работает только из потока, где база открыта, а Kotlin зовёт
# нас из разных фоновых потоков. Поэтому вся работа с базой — в одном потоке.
_db_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="library")
_syncing: set[str] = set()
_checked_files: set[str] = set()  # скачанное, которое уже проверили mp4fix в этот запуск
_sync_lock = threading.Lock()
_login_changes: dict[str, int] = {}  # площадка -> сколько раз меняли вход: синхронизация узнаёт, что устарела


# --- Запуск -----------------------------------------------------------------

def start(data_dir: str, cipher: Cipher, sources: dict[str, Source] | None = None) -> str:
    """Открыть базу и хранилище в папке приложения, восстановить входы.

    sources — только для тестов (подменные площадки); в приложении None.
    Повторный вызов (Activity пересоздали) ничего не делает.
    """
    global _vault, _library, _downloads_dir, _engine_dir
    if _library is not None:
        return _accounts_json()
    data = Path(data_dir)
    _downloads_dir = data / "downloads"
    _engine_dir = data / "engine"
    _use_engine()
    # yt-dlp и requests ищут домашнюю папку для своего кэша; на Android её нет.
    os.environ.setdefault("HOME", str(data))
    os.environ.setdefault("XDG_CACHE_HOME", str(data / "cache"))

    _library = _db(lambda: Library(data / "library.db"))
    _vault = Vault(data / "accounts", cipher)
    if sources is None:
        from player.sources.soundcloud import SoundCloudSource
        from player.sources.ytmusic import YouTubeMusicSource
        sources = {"ytmusic": YouTubeMusicSource(), "soundcloud": SoundCloudSource()}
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


def search_collections(source: str, query: str) -> str:
    return _dumps([_item_dict(i) for i in _source(source).search_collections(query)])


def get_playlist(source: str, ref: str) -> str:
    return _dumps(_playlist_dict(_source(source).get_playlist(ref)))


def get_artist(source: str, artist_id: str, name: str = "") -> str:
    src = _source(source)
    artist_id = artist_id or src.find_artist(name)  # у старых записей сохранено только имя
    if not artist_id:
        raise LookupError(f"Не нашёл исполнителя «{name}»")
    page: ArtistPage = src.get_artist(artist_id, name)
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
    src = _source(source)
    return _tracks(src.get_artist_radio(src.get_artist(artist_id, name)))


def related(track_json: str) -> str:
    """Похожие на трек — для автоплея, когда очередь кончилась."""
    track = track_from_json(track_json)
    return _tracks(_source(track.source).get_related(track))


# --- Воспроизведение --------------------------------------------------------

def resolve(track_json: str) -> str:
    """Прямая ссылка на звук + заголовки, с которыми её качать."""
    track = track_from_json(track_json)
    downloaded = _db(lambda: _library.download_path(track))
    if downloaded:
        if downloaded.suffix == ".m4a" and str(downloaded) not in _checked_files:
            # Скачанное до починки: одно оглавление вместо кусочного (см. player/mp4fix.py).
            from player.mp4fix import merge_sidx
            merge_sidx(downloaded)
            _checked_files.add(str(downloaded))
        return _dumps({"uri": str(downloaded), "headers": {}, "offline": True})
    stream = _source(track.source).resolve(track)
    return _dumps({"uri": stream.uri, "headers": dict(stream.headers), "offline": False})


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
    path = _db(lambda: _library.forget_download(track))
    if path:
        path.unlink(missing_ok=True)


def delete_all_downloads() -> int:
    tracks = _db(_library.downloaded_tracks)
    for track in tracks:
        delete_download(json.dumps(_track_dict(track)))
    # Хвосты оборванных загрузок (*.part) тоже убрать.
    for part in (_downloads_dir.glob("*.part") if _downloads_dir and _downloads_dir.is_dir() else []):
        part.unlink(missing_ok=True)
    return len(tracks)


def track_url(track_json: str) -> str:
    """Страница трека на площадке ("" — нет): открыть в её приложении."""
    track = track_from_json(track_json)
    return _source(track.source).track_url(track)


def forget(track_json: str) -> None:
    """Ссылка протухла (плеер получил 403) — следующий resolve возьмёт свежую."""
    track = track_from_json(track_json)
    _source(track.source).forget(track)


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


def playlists() -> str:
    """synced — плейлист аккаунта (его ведёт площадка, обновляется сам);
    remote — импортирован по ссылке (можно обновить с площадки);
    editable — можно добавлять и убирать песни (чужой сохранённый — нельзя);
    pinned — закреплён (такие идут первыми)."""
    def collect():
        pinned = _library.pinned_playlists()
        return [{"id": pid, "name": name, "count": count, "synced": _library.playlist_synced(pid),
                 "remote": _library.playlist_remote(pid) is not None,
                 "editable": _library.playlist_editable(pid), "pinned": pid in pinned}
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


def remove_from_playlist(playlist_id: int, rows_json: str) -> None:
    """rows — номера строк в плейлисте (с нуля): одна песня может стоять дважды."""
    rows = [int(r) for r in json.loads(rows_json)]
    pid = int(playlist_id)
    synced = _db(lambda: _library.playlist_synced(pid))
    if synced:
        # Плейлист аккаунта — сначала убрать на площадке (иначе синхронизация вернёт песню).
        tracks = _db(lambda: _library.playlist_tracks(pid))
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


def _save_remote(remote: RemotePlaylist) -> dict:
    """Импортированный плейлист — в базу; уже был — обновить, а не плодить копии
    (название не трогаем: его могли переименовать). Как на ПК."""
    def save():
        pid = _library.find_remote_playlist(remote.source, remote.id)
        created = pid is None
        if created:
            pid = _library.create_playlist(remote.title, remote=(remote.source, remote.id))
        _library.replace_playlist_tracks(pid, remote.tracks)
        return {"id": pid, "title": remote.title, "count": len(remote.tracks),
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
    return _dumps(_save_remote(_source(source).get_playlist(ref)))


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

_ENGINE_API = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"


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
    release = requests.get(_ENGINE_API, timeout=20, headers={"Accept": "application/vnd.github+json"})
    release.raise_for_status()
    release = release.json()
    latest = str(release.get("tag_name") or "").strip()
    current = json.loads(engine_info())["version"]
    if not latest or _version_key(latest) <= _version_key(current):
        return _dumps({"version": current, "updated": False})
    assets = {a.get("name"): a.get("browser_download_url") for a in release.get("assets") or []}
    if not assets.get("yt-dlp") or not assets.get("SHA2-256SUMS"):
        raise RuntimeError("В релизе yt-dlp нет нужных файлов — попробуй позже")
    sums = requests.get(assets["SHA2-256SUMS"], timeout=20)
    sums.raise_for_status()
    expected = next((line.split()[0] for line in sums.text.splitlines()
                     if line.split()[-1:] == ["yt-dlp"]), "")
    blob = requests.get(assets["yt-dlp"], timeout=120)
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


# --- Новая версия самого приложения -------------------------------------------
# Раз в день спрашиваем GitHub, не вышла ли новая версия. Скачивает её браузер, а
# установку подтверждает человек: сами мы ничего не ставим. О пользователе
# GitHub не узнаёт ничего — это обычный запрос открытой страницы релизов.

_APP_API = "https://api.github.com/repos/daulet123z/music-player/releases/latest"
_APP_FILES = "https://github.com/daulet123z/music-player/releases/download/"
_APP_CHECK_EVERY = 24 * 3600.0
_APP_REMIND_AFTER = 3 * 24 * 3600.0  # «Позже» — напомнить через три дня


def _fetch_app_release() -> dict:
    import requests
    answer = requests.get(_APP_API, timeout=15, headers={"Accept": "application/vnd.github+json"})
    answer.raise_for_status()
    release = answer.json()
    url = next((a.get("browser_download_url") or "" for a in release.get("assets") or []
                if a.get("name") == "MusicPlayer.apk"), "")
    # Из описания берём только список изменений: «как поставить» в окне ни к чему.
    notes = [line.strip()[2:].strip() for line in str(release.get("body") or "").splitlines()
             if line.strip().startswith(("- ", "* "))]
    return {"version": str(release.get("tag_name") or "").strip().removeprefix("v"),
            "url": url if url.startswith(_APP_FILES) else "",
            "notes": "\n".join(f"• {n}" for n in notes)[:1500]}


def app_update(current: str, force: bool = False) -> str:
    """Новая версия приложения: {version, url, notes, remind} или null.

    remind — пора ли показать окно само (False — недавно нажали «Позже»).
    force — спросить сейчас, а не раз в день; тогда ошибка сети — исключение.
    """
    saved = _db(lambda: _library.get_setting("app_update")) or {}
    age = time.time() - float(saved.get("checked") or 0)
    if force or not 0 <= age < _APP_CHECK_EVERY:
        try:
            saved = {**_fetch_app_release(), "checked": time.time()}
            _db(lambda: _library.set_setting("app_update", saved))
        except Exception as err:
            if force:
                raise RuntimeError("Не получилось проверить обновление — нет сети?") from err
    version = str(saved.get("version") or "")
    if not saved.get("url") or _version_key(version) <= _version_key(current):
        return "null"
    later = _db(lambda: _library.get_setting("app_update_later")) or {}
    remind = later.get("version") != version or time.time() > float(later.get("until") or 0)
    return _dumps({"version": version, "url": saved["url"], "notes": saved.get("notes") or "", "remind": remind})


def app_update_later(version: str) -> None:
    _db(lambda: _library.set_setting("app_update_later", {"version": version, "until": time.time() + _APP_REMIND_AFTER}))


# --- «Сообщить о проблеме» ------------------------------------------------------
# Обращение идёт на сервер поддержки (server/feedback), а он пересылает его автору
# плеера в Telegram. Ключа бота в приложении нет. Отправляем ровно то, что человек
# видит в окне. На каждое обращение сервер даёт ключ: по нему плеер узнаёт, что с
# обращением стало и что ответил автор. Обращения храним здесь, в настройках.

_REPORT_URL = "https://music-player-feedback.jarvis-telegram-worker.workers.dev"
_REPORT_STAGES = ["new", "progress", "review", "done"]
_REPORT_NEWS = {"progress": "🔧 Взяли в работу", "review": "🧪 Исправлено, изменения придут с обновлением плеера",
                "done": "✅ Решено. Спасибо, что написал!"}
_REPORTS_KEEP = 30
_REPORTS_WATCH = 60 * 24 * 3600.0   # о старых обращениях больше не спрашиваем
_REPORTS_CHECK_EVERY = 10 * 60.0
_reports_checked = 0.0
_reports_lock = threading.Lock()


def _ask_support(path: str, **kwargs) -> dict:
    import requests
    try:
        answer = requests.post(_REPORT_URL + path, timeout=60, **kwargs)
        result = answer.json()
    except Exception as err:
        raise RuntimeError("Не получилось отправить — нет сети?") from err
    if not isinstance(result, dict) or not result.get("ok"):
        message = result.get("error") if isinstance(result, dict) else None
        raise RuntimeError(str(message or "Не получилось отправить. Попробуй позже"))
    return result


def _load_reports() -> list[dict]:
    return _db(lambda: _library.get_setting("reports")) or []


def _save_reports(items: list[dict]) -> None:
    _db(lambda: _library.set_setting("reports", items[:_REPORTS_KEEP]))


def send_report(kind: str, text: str, contact: str, info: str, log: str = "", photos: str = "[]") -> None:
    """photos — JSON-список путей к уже сжатым JPEG."""
    files = [("photo", (f"{i}.jpg", Path(path).read_bytes(), "image/jpeg")) for i, path in enumerate(json.loads(photos))]
    # Поля — тоже частями (None вместо имени файла): так запрос всегда multipart, и без фото.
    fields = {"kind": kind, "text": text, "contact": contact, "info": info, "log": log}
    result = _ask_support("/", files=[(name, (None, value)) for name, value in fields.items()] + files)
    with _reports_lock:
        _save_reports([{"id": result["id"], "key": result["key"], "kind": kind, "text": text, "created": time.time(),
                        "status": "new", "answers": [], "seen_status": "new", "seen_answers": 0}] + _load_reports())


def _report_news(item: dict) -> list[str]:
    """Чего автор обращения ещё не видел: карточка ушла вперёд, пришли ответы."""
    news = []
    if _REPORT_STAGES.index(item["status"]) > _REPORT_STAGES.index(item["seen_status"]):
        news.append(_REPORT_NEWS[item["status"]])
    return news + [f"💬 {a['text']}" for a in item["answers"][item["seen_answers"]:]]


def reports() -> str:
    """Мои обращения, новые сверху: {id, kind, text, created, status, answers, news}."""
    with _reports_lock:
        items = _load_reports()
    return _dumps([{**{k: i[k] for k in ("id", "kind", "text", "created", "status")},
                    "answers": [a["text"] for a in i["answers"]], "news": _report_news(i)} for i in items])


def check_reports(force: bool = False) -> str:
    """Спросить сервер, что с обращениями, и вернуть reports(). Обращений нет — в сеть не ходим."""
    global _reports_checked
    with _reports_lock:
        items = _load_reports()
        watched = [i for i in items if time.time() - i["created"] < _REPORTS_WATCH]
        due = force or not 0 <= time.time() - _reports_checked < _REPORTS_CHECK_EVERY
        if watched and due:
            answer = _ask_support("/status", json={"tickets": [{"id": i["id"], "key": i["key"]} for i in watched]})
            _reports_checked = time.time()
            fresh = {t["id"]: t for t in answer.get("tickets") or []}
            for item in watched:
                got = fresh.get(item["id"])
                if not got or got.get("status") not in _REPORT_STAGES:
                    continue
                item["status"] = got["status"]
                item["answers"] = [{"text": str(a.get("text") or "")} for a in got.get("answers") or []]
                # Вернули назад — молча; сдвинут вперёд снова — скажем ещё раз.
                if _REPORT_STAGES.index(item["status"]) < _REPORT_STAGES.index(item["seen_status"]):
                    item["seen_status"] = item["status"]
            _save_reports(items)
    return reports()


def reports_seen() -> None:
    with _reports_lock:
        items = _load_reports()
        for item in items:
            item["seen_status"], item["seen_answers"] = item["status"], len(item["answers"])
        _save_reports(items)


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
        _db(lambda: (_library.remove_synced_playlists(source),
                     _library.set_setting(f"last_sync_{source}", None)))
    finally:
        _syncing.discard(source)
    return _accounts_json()


def _login_changed(source: str) -> None:
    _login_changes[source] = _login_changes.get(source, 0) + 1


def logout(source: str) -> str:
    src = _source(source)
    src.logout()
    _login_changed(source)
    _vault.delete(source)
    _db(lambda: (_library.remove_synced_playlists(source),
                 _library.set_setting(f"last_sync_{source}", None)))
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
    for name, src in list(_sources.items()):
        if not getattr(src, "supports_account", False) or not src.account:
            continue
        last = _db(lambda: _library.get_setting(f"last_sync_{name}")) or 0
        if max_age and now - last < max_age:
            continue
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
