"""Обращения к автору плеера и проверка новой версии — общее для ПК и телефона.

Обращение идёт на сервер поддержки (server/feedback), а он пересылает его автору
плеера в Telegram. Ключа бота в плеере нет. Отправляем ровно то, что человек видит
в окне. На каждое обращение сервер даёт ключ: по нему плеер узнаёт, что с
обращением стало и что ответил автор.

О новой версии раз в день спрашиваем GitHub. Скачивает её браузер, а установку
подтверждает человек: сами мы ничего не ставим. О пользователе GitHub не узнаёт
ничего — это обычный запрос открытой страницы релизов.

Где хранить, решает вызывающий: get(key) и set(key, value) — настройки в базе (телефон)
или JsonStore (ПК). Сеть — на вызывающем потоке, поэтому из окна — только в фоне.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

SERVER = "https://music-player-feedback.jarvis-telegram-worker.workers.dev"
REPO = "daulet123z/music-player"
RELEASE_FILES = f"https://github.com/{REPO}/releases/download/"

STAGES = ["new", "progress", "review", "done"]
NEWS = {"progress": "🔧 Взяли в работу", "review": "🧪 Исправлено, изменения придут с обновлением плеера",
        "done": "✅ Решено. Спасибо, что написал!"}
KEEP = 30
WATCH = 60 * 24 * 3600.0            # о старых обращениях больше не спрашиваем
CHECK_EVERY = 10 * 60.0
UPDATE_EVERY = 24 * 3600.0
REMIND_AFTER = 3 * 24 * 3600.0      # «Позже» — напомнить через три дня

# Ключей в журнале быть не должно, но на всякий случай вырезаем всё, что на них похоже,
# а ещё ссылки (в адресах YouTube бывает IP-адрес человека), почту, сами IP и имя
# пользователя в путях Windows. На телефоне то же делает PlayerLog.kt.
_PRIVATE = [
    (re.compile(r"\w+://\S+"), "<ссылка>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "<почта>"),
    (re.compile(r"(?i)(bearer|oauth|sapisidhash|cookie:?)\s+\S.*"), r"\1 <скрыто>"),
    (re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b"), "<ip>"),
    (re.compile(r"(?i)([\\/]users[\\/]+)[^\\/\r\n]+"), r"\1<имя>"),
    (re.compile(r"[A-Za-z0-9_\-+/=%]{28,}"), "<скрыто>"),
]


def redact(text: str) -> str:
    for pattern, replacement in _PRIVATE:
        text = pattern.sub(replacement, text)
    return text


def latest_tag(repo: str) -> str:
    """Тег последнего релиза: страница releases/latest сама пересылает на него.

    Не через API: тот отвечает 60 раз в час на один интернет-адрес, а за одним
    адресом бывает целое общежитие — тогда о новой версии никто не узнавал."""
    import requests
    answer = requests.get(f"https://github.com/{repo}/releases/latest", timeout=15, allow_redirects=False)
    answer.raise_for_status()
    found = re.fullmatch(rf"https://github\.com/{re.escape(repo)}/releases/tag/([\w.\-]+)", answer.headers.get("Location") or "")
    if not found:
        raise ValueError("GitHub не сказал, какая версия последняя")
    return found.group(1)


def _changes(lines: list[str]) -> str:
    return "\n".join(f"• {line}" for line in lines)[:1500]


def version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in version.strip().split("."))
    except ValueError:
        return ()


class JsonStore:
    """Настройки в маленьком файле: их можно читать и писать из любого потока."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, key: str) -> Any:
        with self._lock:
            return self._load().get(key)

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            data = {**self._load(), key: value}
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")   # сначала рядом: сбой на середине не испортит файл
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._path)


def _notes_from_feed(feed: bytes, tag: str) -> str:
    """Список изменений релиза из ленты GitHub (Atom): там описание — кусок HTML."""
    from html.parser import HTMLParser
    from xml.etree import ElementTree
    atom = "{http://www.w3.org/2005/Atom}"
    content = next((e.findtext(atom + "content") or "" for e in ElementTree.fromstring(feed).iter(atom + "entry")
                    if (e.findtext(atom + "id") or "").endswith("/" + tag)), "")

    class Items(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.items: list[str] = []
            self.inside = False

        def handle_starttag(self, name, attrs) -> None:
            if name == "li":
                self.items.append("")
                self.inside = True

        def handle_endtag(self, name) -> None:
            if name == "li":
                self.inside = False

        def handle_data(self, data) -> None:
            if self.inside:
                self.items[-1] += data
    parser = Items()
    parser.feed(content)
    return _changes([" ".join(item.split()) for item in parser.items if item.strip()])


class Support:
    def __init__(self, get: Callable[[str], Any], set: Callable[[str, Any], None], asset: str) -> None:
        """asset — имя файла этой версии плеера в релизе на GitHub."""
        self._get, self._set, self._asset = get, set, asset
        self._lock = threading.Lock()   # на время сети не держим: окно не должно ждать
        self._checked = 0.0

    # --- Обращения ---------------------------------------------------------------

    @staticmethod
    def _ask(path: str, **kwargs) -> dict:
        import requests
        try:
            answer = requests.post(SERVER + path, timeout=60, **kwargs)
            result = answer.json()
        except Exception as err:
            raise RuntimeError("Не получилось отправить — нет сети?") from err
        if not isinstance(result, dict) or not result.get("ok"):
            message = result.get("error") if isinstance(result, dict) else None
            raise RuntimeError(str(message or "Не получилось отправить. Попробуй позже"))
        return result

    def _load(self) -> list[dict]:
        return self._get("reports") or []

    def send(self, kind: str, text: str, contact: str, info: str, log: str = "", photos: list[bytes] = ()) -> None:
        """photos — уже сжатые JPEG."""
        fields = {"kind": kind, "text": text, "contact": contact, "info": info, "log": log}
        # Поля — тоже частями (None вместо имени файла): так запрос всегда multipart, и без фото.
        parts = [(name, (None, value)) for name, value in fields.items()]
        parts += [("photo", (f"{i}.jpg", data, "image/jpeg")) for i, data in enumerate(photos)]
        result = self._ask("/", files=parts)
        with self._lock:
            self._set("reports", ([{
                "id": result["id"], "key": result["key"], "kind": kind, "text": text, "created": time.time(),
                "status": "new", "answers": [], "seen_status": "new", "seen_answers": 0}] + self._load())[:KEEP])

    @staticmethod
    def _news(item: dict) -> list[str]:
        """Чего автор обращения ещё не видел: карточка ушла вперёд, пришли ответы."""
        news = []
        if STAGES.index(item["status"]) > STAGES.index(item["seen_status"]):
            news.append(NEWS[item["status"]])
        return news + [f"💬 {a['text']}" for a in item["answers"][item["seen_answers"]:]]

    def reports(self) -> list[dict]:
        """Мои обращения, новые сверху: {id, kind, text, created, status, answers, news}."""
        with self._lock:
            items = self._load()
        return [{**{k: i[k] for k in ("id", "kind", "text", "created", "status")},
                 "answers": [a["text"] for a in i["answers"]], "news": self._news(i)} for i in items]

    def check(self, force: bool = False) -> list[dict]:
        """Спросить сервер, что с обращениями, и вернуть reports(). Обращений нет — в сеть не ходим."""
        with self._lock:
            watched = [i for i in self._load() if time.time() - i["created"] < WATCH]
        if watched and (force or not 0 <= time.time() - self._checked < CHECK_EVERY):
            answer = self._ask("/status", json={"tickets": [{"id": i["id"], "key": i["key"]} for i in watched]})
            self._checked = time.time()
            fresh = {t["id"]: t for t in answer.get("tickets") or []}
            with self._lock:
                items = self._load()   # заново: пока ждали ответ, могли отправить ещё одно
                for item in items:
                    got = fresh.get(item["id"])
                    if not got or got.get("status") not in STAGES:
                        continue
                    item["status"] = got["status"]
                    item["answers"] = [{"text": str(a.get("text") or "")} for a in got.get("answers") or []]
                    # Вернули назад — молча; сдвинут вперёд снова — скажем ещё раз.
                    if STAGES.index(item["status"]) < STAGES.index(item["seen_status"]):
                        item["seen_status"] = item["status"]
                self._set("reports", items)
        return self.reports()

    def seen(self) -> None:
        with self._lock:
            items = self._load()
            for item in items:
                item["seen_status"], item["seen_answers"] = item["status"], len(item["answers"])
            self._set("reports", items)

    # --- Новая версия --------------------------------------------------------------

    def _fetch_release(self) -> dict:
        try:
            return self._release_from_site()
        except Exception as err:   # поменяли сайт или он не ответил — спросим API
            print(f"Новая версия: сайт GitHub не помог ({type(err).__name__}: {err})")
            return self._release_from_api()

    def _release_from_site(self) -> dict:
        import requests
        tag = latest_tag(REPO)
        url = f"{RELEASE_FILES}{tag}/{self._asset}"
        found = requests.head(url, timeout=15, allow_redirects=False).status_code   # файл есть — перешлёт на него
        if found != 404 and found >= 400:
            raise ValueError(f"файл релиза: ответ {found}")
        try:   # что нового — из ленты релизов; не вышло — предложим и без списка
            feed = requests.get(f"https://github.com/{REPO}/releases.atom", timeout=15)
            feed.raise_for_status()
            notes = _notes_from_feed(feed.content, tag)
        except Exception as err:
            print(f"Новая версия: описание не загрузилось ({type(err).__name__}: {err})")
            notes = ""
        return {"version": tag.removeprefix("v"), "url": "" if found == 404 else url, "notes": notes}

    def _release_from_api(self) -> dict:
        import requests
        answer = requests.get(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15, headers={"Accept": "application/vnd.github+json"})
        answer.raise_for_status()
        release = answer.json()
        url = next((a.get("browser_download_url") or "" for a in release.get("assets") or []
                    if a.get("name") == self._asset), "")
        # Из описания берём только список изменений: «как поставить» в окне ни к чему.
        notes = [line.strip()[2:].strip() for line in str(release.get("body") or "").splitlines()
                 if line.strip().startswith(("- ", "* "))]
        return {"version": str(release.get("tag_name") or "").strip().removeprefix("v"),
                "url": url if url.startswith(RELEASE_FILES) else "",
                "notes": _changes(notes)}

    def update(self, current: str, force: bool = False) -> dict | None:
        """Новая версия: {version, url, notes, remind} или None.

        remind — пора ли показать окно само (False — недавно нажали «Позже»).
        force — спросить сейчас, а не раз в день; тогда ошибка сети — исключение.
        """
        saved = self._get("app_update") or {}
        age = time.time() - float(saved.get("checked") or 0)
        if force or not 0 <= age < UPDATE_EVERY:
            try:
                saved = {**self._fetch_release(), "checked": time.time()}
                self._set("app_update", saved)
            except Exception as err:
                if force:
                    from .net import online
                    raise RuntimeError("Не получилось проверить обновление — " + (
                        "GitHub не отвечает, попробуй позже" if online() else "нет интернета")) from err
        version = str(saved.get("version") or "")
        if not saved.get("url") or version_key(version) <= version_key(current):
            return None
        later = self._get("app_update_later") or {}
        remind = later.get("version") != version or time.time() > float(later.get("until") or 0)
        return {"version": version, "url": saved["url"], "notes": saved.get("notes") or "", "remind": remind}

    def update_later(self, version: str) -> None:
        self._set("app_update_later", {"version": version, "until": time.time() + REMIND_AFTER})
