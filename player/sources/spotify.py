"""Источник Spotify: плейлисты и любимые песни — оттуда, звук — из YouTube Music или SoundCloud.

Сам Spotify чужим плеерам песни не отдаёт (они зашифрованы, а обходить защиту
мы не станем). Поэтому трек Spotify у нас — это название, исполнитель, обложка и
длина, а при запуске ищем ту же запись в YouTube Music (player/matching.py), а
если там её нет — в SoundCloud, и играем её. Что чему подошло, запоминаем; ошиблись — человек выбирает песню сам.

Библиотеку читает open_web — на ПК это сайт Spotify в скрытом окне браузера
(player/spotify_web.py). Источник только читает: менять что-либо в аккаунте он не умеет.
"""
from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from ..matching import DOUBT, GOOD, SURE, VERSION, best, queries
from .base import Link, RemotePlaylist, Source, Stream, Track

LIKED_ID = "liked"
LIKED_TITLE = "Любимые треки"
PAGE = 100            # песен за один запрос
_PLAYLIST = re.compile(r"(?:spotify:playlist:|open\.spotify\.com/(?:intl-[\w-]+/)?(?:embed/)?playlist/)([0-9A-Za-z]{22})")
_ID = re.compile(r"[0-9A-Za-z]{22}")


class LoginError(Exception):
    pass


class NotFound(LookupError):
    """Такой записи не нашлось нигде. Текст — для человека."""


def parse_cookies(text: str) -> dict[str, str]:
    pairs = (part.partition("=") for part in text.replace("\n", ";").split(";"))
    cookies = {name.strip(): value.strip() for name, eq, value in pairs if eq}
    if not cookies.get("sp_dc"):
        raise LoginError("В этих данных нет входа в Spotify (sp_dc)")
    return {name: cookies[name] for name in ("sp_dc", "sp_key") if cookies.get(name)}


def _picture(sources: Any) -> str:
    return max(sources or [{}], key=lambda s: s.get("width") or 0).get("url") or ""


def _last(uri: str) -> str:
    return uri.rsplit(":", 1)[-1]


def to_track(wrapper: dict | None) -> Track | None:
    """Песня из ответа Spotify. None — не песня (подкаст, файл с компьютера) или удалена."""
    data = (wrapper or {}).get("data") or {}
    uri = data.get("uri") or (wrapper or {}).get("_uri") or ""
    if not uri.startswith("spotify:track:") or not data.get("name"):
        return None
    album = data.get("albumOfTrack") or {}
    names = [name for a in (data.get("artists") or {}).get("items") or [] if (name := (a.get("profile") or {}).get("name"))]
    length = (data.get("trackDuration") or data.get("duration") or {}).get("totalMilliseconds")
    return Track("spotify", _last(uri), data["name"], ", ".join(names), album.get("name") or "",
                 length / 1000 if length else None, thumbnail=_picture((album.get("coverArt") or {}).get("sources")),
                 artists=tuple((name, "") for name in names))  # "" — страницу исполнителя ищем по имени


class SpotifySource(Source):
    name = "spotify"
    title = "Spotify"
    supports_account = True
    supports_artists = True
    artist_source = "ytmusic"
    sync_pause = 3 * 3600   # ради плейлистов запускается браузер — не при каждом открытии плеера

    def __init__(self, sound: Source, open_web: Callable[[dict[str, str]], Any],
                 load: Callable[[str], Any] = lambda key: None,
                 save: Callable[[str, Any], None] = lambda key, value: None, spare: Source | None = None) -> None:
        """sound — YouTube Music, spare — SoundCloud: там ищем, чего нет в первом.
        load/save — где помнить подобранные песни (файл, из любого потока)."""
        self._sound, self._spare, self._open_web, self._save = sound, spare, open_web, save
        self._players = {s.name: s for s in (sound, spare) if s}
        self._cookies: dict[str, str] = {}
        self._account = ""
        self._dead = False
        self._lock = threading.Lock()
        self._one_window = threading.Lock()   # скрытый браузер — один за раз
        self._web: Any = None                 # он же, пока работает
        saved = load("matches")
        self._matches: dict[str, dict] = saved if isinstance(saved, dict) else {}

    # --- Какая это песня там, откуда играем ----------------------------------------------------

    def known_match(self, track: Track) -> Track | None:
        """Уже подобранная песня (без сети) или None."""
        with self._lock:
            m = self._matches.get(track.id)
        # Подобранное прежними правилами подбираем заново; выбранное человеком — навсегда.
        if not m or not m.get("by_hand") and m.get("rules") != VERSION:
            return None
        if m.get("source", self._sound.name) not in self._players:
            return None
        return Track(m.get("source", self._sound.name), m["id"], m.get("title") or track.title, m.get("artist") or track.artist,
                     duration=m.get("duration"), kind=m.get("kind") or "song", thumbnail=m.get("thumbnail") or "")

    def match(self, track: Track) -> Track:
        known = self.known_match(track)
        if known:
            return known
        # Сначала среди песен. Видео (клипы со вступлениями, перезаливы) и другие запросы —
        # пока не нашлась та, в которой нет сомнений. Не нашлась — лучшая из похожих.
        tracks: list[Track] = []
        found, value = None, 0.0
        for query, kind in ((q, k) for q in queries(track) for k in ("songs", "videos")):
            tracks += self._sound.find(query, kind)
            found, value = best(track, tracks)
            if value >= SURE:
                break
        if self._spare and value < DOUBT:
            for query in queries(track)[:2]:
                try:
                    tracks += self._spare.search(query)
                except Exception as err:   # запасной не ответил — это не повод не играть найденное
                    print(f"Spotify: запасной поиск не удался: {type(err).__name__}: {err}")
                    break
            found, value = best(track, tracks)
        if found is not None and value >= GOOD:
            self._remember(track, found, by_hand=False)
            return found
        raise NotFound(f"Не нашёл «{track.title}». Правый клик по песне → «Выбрать другую запись»")

    def set_match(self, track: Track, found: Track) -> None:
        """Человек выбрал запись сам — его выбор не меняем."""
        self._remember(track, found, by_hand=True)

    def candidates(self, query: str) -> list[Track]:
        """Из чего выбрать замену. Сеть — только из фона."""
        with ThreadPoolExecutor(max_workers=2) as pool:
            spare = pool.submit(self._spare.search, query, 10) if self._spare else None
            tracks = self._sound.search(query)
            try:
                return tracks + (spare.result() if spare else [])
            except Exception as err:
                print(f"Spotify: запасной поиск не удался: {type(err).__name__}: {err}")
                return tracks

    def _remember(self, track: Track, found: Track, by_hand: bool) -> None:
        with self._lock:
            if not by_hand and (self._matches.get(track.id) or {}).get("by_hand"):
                return   # пока искали, человек выбрал сам
            self._matches[track.id] = {"source": found.source, "id": found.id, "title": found.title, "artist": found.artist,
                                       "duration": found.duration, "kind": found.kind, "thumbnail": found.thumbnail,
                                       "by_hand": by_hand, "rules": VERSION}
            self._save("matches", dict(self._matches))

    # --- Звук и всё, что к нему относится — у той площадки, где нашли ---------------------------------

    def resolve(self, track: Track, video: bool = False) -> Stream:
        found = self.match(track)
        return self._players[found.source].resolve(found, video)

    def is_ready(self, track: Track, video: bool = False) -> bool:
        known = self.known_match(track)
        is_ready = getattr(self._players[known.source], "is_ready", None) if known else None
        return is_ready is not None and is_ready(known, video)

    def forget(self, track: Track) -> None:
        known = self.known_match(track)
        if known:
            self._players[known.source].forget(known)

    def has_video(self, track: Track) -> bool:
        known = self.known_match(track)
        return known is not None and self._players[known.source].has_video(known)

    def get_lyrics(self, track: Track):
        found = self.match(track)
        return self._players[found.source].get_lyrics(found)

    def can_download(self, track: Track) -> bool:
        return True

    def download(self, track: Track, folder: Path, progress: Callable[[float], None]) -> Path:
        # Своя папка: та же песня, скачанная из YouTube Music, — другой файл, и удаляют их порознь.
        found = self.match(track)
        return self._players[found.source].download(found, folder / self.name / track.id, progress)

    def get_related(self, track: Track, limit: int = 20) -> list[Track]:
        found = self.match(track)
        return self._players[found.source].get_related(found, limit)

    def get_radio(self, track: Track, limit: int = 50) -> list[Track]:
        found = self.match(track)
        return [track] + self._players[found.source].get_radio(found, limit)[1:]

    def track_url(self, track: Track) -> str:
        return f"https://open.spotify.com/track/{track.id}"

    # --- Аккаунт -----------------------------------------------------------------------------

    @property
    def account(self) -> str:
        return self._account

    @property
    def login_dead(self) -> bool:
        return self._dead

    def login(self, text: str) -> dict:
        cookies = parse_cookies(text)
        with self._browser(cookies) as web:
            web.open("/collection/tracks")
            # Гостю сайт этого не спросит, а скажет, что он гость, — будет SignedOut. Молчит —
            # вход всё равно сохраняем: sp_dc ставят только вошедшим, а плейлисты дочитает синхронизация.
            name = "аккаунт"
            if not web.wait_for("profileAttributes"):
                print(f"Spotify: вход не проверить: {web.describe()}")
            else:
                profile = (web.query("profileAttributes").get("me") or {}).get("profile") or {}
                name = profile.get("name") or profile.get("username") or name
            cookies = web.cookies()
        with self._lock:
            self._cookies, self._account, self._dead = cookies, name, False
        return {"cookies": cookies, "account": name}

    def restore_login(self, secret: dict) -> None:
        with self._lock:
            self._cookies, self._account = dict(secret["cookies"]), secret.get("account") or "аккаунт"
            self._dead = False

    def logout(self) -> None:
        with self._lock:
            self._cookies, self._account, self._dead = {}, "", False

    def account_warning(self) -> str:
        return "Вход в Spotify больше не действует — войди заново" if self._dead else ""

    @contextmanager
    def _browser(self, cookies: dict[str, str]):
        with self._one_window, self._open_web(cookies) as web:
            self._web = web
            try:
                yield web
            finally:
                self._web = None

    def stop(self) -> None:
        """Плеер закрывают: недочитанное бросить, чтобы выход не ждал браузер."""
        web = self._web
        if web is not None:
            web.stop()

    # --- Плейлисты -------------------------------------------------------------------------------

    def get_account_playlists(self) -> tuple[list[RemotePlaylist], int]:
        with self._lock:
            cookies, account = dict(self._cookies), self._account
        if not cookies:
            return [], 0
        try:
            with self._browser(cookies) as web:
                web.open("/collection/tracks")
                playlists, failed = self._own_playlists(web), 0
                liked = self._liked(web, {playlist_id for playlist_id, _ in playlists})
                result = [liked] if liked else []
                failed += liked is None
                if playlists and not web.wait_for("fetchPlaylist", timeout=0):
                    # Как сайт спрашивает плейлист, узнаём, открыв первый из них.
                    web.open("/playlist/" + playlists[0][0])
                for playlist_id, title in playlists:
                    try:
                        result.append(self._playlist(web, playlist_id, title))
                    except Exception as err:
                        if type(err).__name__ == "SignedOut":
                            raise
                        print(f"Spotify: плейлист не загрузился: {type(err).__name__}: {err}")
                        failed += 1
                fresh = web.cookies()
        except Exception as err:
            if type(err).__name__ == "SignedOut":   # класс — из ПК-модуля, а источник общий с телефоном
                with self._lock:
                    self._dead = self._cookies == cookies
            raise
        with self._lock:
            renewed = fresh != cookies and self._cookies == cookies   # пока грузили, могли выйти или войти иначе
            if renewed:
                self._cookies = fresh
        if renewed and self.secret_changed:
            self.secret_changed({"cookies": fresh, "account": account})
        return result, failed

    @staticmethod
    def _pages(web, name: str, variables: dict, pick: Callable[[dict], dict]) -> tuple[dict, list[dict]]:
        """Весь список по страницам: (первый ответ целиком, строки). pick находит в ответе {items, totalCount}."""
        first = web.query(name, **variables, offset=0, limit=PAGE)
        page = pick(first)
        items = list(page.get("items") or [])
        step = len(items)   # Spotify может отдавать меньше, чем просили
        total = page.get("totalCount") or 0
        if total and not step:   # не принять сбой за пустой плейлист: песни стёрлись бы и у нас
            raise ValueError(f"в списке {total} песен, но Spotify не прислал ни одной")
        if total > step:
            rest = [{**variables, "offset": offset, "limit": PAGE} for offset in range(step, total, step)]
            for answer in web.query_many(name, rest):
                items += pick(answer).get("items") or []
        return first, items

    def _liked(self, web, own: set[str]) -> RemotePlaylist | None:
        """«Любимые треки» — открыта их страница. None — прочитать не вышло.

        С декабря 2026 это у Spotify обычный плейлист с личным id: какой он, видно из
        вопроса, который задаёт сама страница. Раньше был отдельный список — вдруг
        у кого-то он ещё остался, понимаем оба."""
        way = web.wait_for("fetchLibraryTracks", "fetchPlaylist", timeout=20)
        if way == "fetchLibraryTracks":
            _, items = self._pages(web, way, {}, lambda d: d["me"]["library"]["tracks"])
            return self._remote(LIKED_ID, LIKED_TITLE, [i.get("track") for i in items])
        playlist_id = _last(web.asked(way).get("uri") or "") if way else ""
        if not playlist_id or playlist_id in own:
            print(f"Spotify: не понял, откуда страница берёт любимые треки ({way or 'запроса нет'})")
            return None
        return replace(self._playlist(web, playlist_id), id=LIKED_ID, title=LIKED_TITLE)

    def _own_playlists(self, web) -> list[tuple[str, str]]:
        """[(id, название)] — всё, что в «Моей медиатеке», и из папок тоже, в её порядке."""
        variables = {"filters": ["Playlists"], "flatten": True, "includeFoldersWhenFlattening": False,
                     "textFilter": "", "expandedFolders": [], "folderUri": None}
        _, items = self._pages(web, "libraryV3", variables, lambda d: d["me"]["libraryV3"])
        found: dict[str, str] = {}
        for row in items:
            item = row.get("item") or {}
            data = item.get("data") or {}
            uri = data.get("uri") or item.get("_uri") or ""
            if ":playlist:" in uri and data.get("__typename") != "NotFound":   # удалённый, осталась только ссылка
                found.setdefault(_last(uri), data.get("name") or "Без названия")
        return list(found.items())

    def _playlist(self, web, playlist_id: str, title: str = "") -> RemotePlaylist:
        first, items = self._pages(web, "fetchPlaylist", {"uri": f"spotify:playlist:{playlist_id}"},
                                   lambda d: d["playlistV2"].get("content") or {})
        return self._remote(playlist_id, first["playlistV2"].get("name") or title, [i.get("itemV2") for i in items])

    @staticmethod
    def _remote(playlist_id: str, title: str, rows: list) -> RemotePlaylist:
        tracks = [t for t in map(to_track, rows) if t]
        return RemotePlaylist("spotify", playlist_id, title, tracks, len(rows) - len(tracks), editable=False)

    def open_link(self, url: str) -> Link | None:
        if not re.search(r"(?:^|[/.])spotify\.(?:com|link)/", url):
            return None
        found = _PLAYLIST.search(url)
        if not found:
            raise ValueError("Из Spotify по ссылке открываются только плейлисты")
        return Link("playlist", self.name, found.group(1))

    def get_playlist(self, ref: str) -> RemotePlaylist:
        """Плейлист по ссылке. Открытые читаются и без входа."""
        found = _PLAYLIST.search(ref)
        playlist_id = found.group(1) if found else ref.strip()
        if not _ID.fullmatch(playlist_id):
            raise ValueError("Это не ссылка на плейлист Spotify (open.spotify.com/playlist/…)")
        with self._lock:
            cookies = {} if self._dead else dict(self._cookies)
        with self._browser(cookies) as web:
            web.open("/playlist/" + playlist_id)
            return self._playlist(web, playlist_id)
