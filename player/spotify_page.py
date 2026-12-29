"""Сайт Spotify, открытый под входом человека: общее для ПК и телефона.

Сайт сам спрашивает у Spotify плейлисты; мы запоминаем эти вопросы и повторяем
их со следующей страницей списка или с другим плейлистом (почему так — в
player/sources/spotify.py). Чем сайт открыт, решает наследник: на ПК это
невидимый Chrome (spotify_web.py), на телефоне — невидимое окно WebView.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any

SITE = "https://open.spotify.com"
PAGE_TIMEOUT = 40.0    # сайт открылся и спросил то, что нам нужно
QUERY_TIMEOUT = 40.0
STUCK_AFTER = 18.0     # обычно вопрос приходит за 5–10 с
AT_ONCE = 3            # запросов одновременно: сайт и сам шлёт по несколько
RETRY_AFTER = (3.0, 8.0, 20.0)   # «слишком часто» — подождать и повторить
CHANGED = "Сайт Spotify отвечает не так, как раньше: плееру нужно обновление"


class SpotifyWebError(Exception):
    """Текст — для человека."""


class SignedOut(SpotifyWebError):
    """Сайт открылся как для гостя: сохранённый вход больше не действует."""


class TooOften(SpotifyWebError):
    """Spotify просит подождать — и просит один раз на всё: следующий вопрос получит тот же ответ."""


class SpotifyPage:
    """with …Page(cookies) as web: web.open("/collection/tracks"); web.query("libraryV3", offset=50)

    Медленно — только из фона и из одного потока; stop() — из любого."""

    def __init__(self, cookies: dict[str, str]) -> None:
        self._cookies = cookies
        self._signed_in: bool | None = None    # None — сайт ещё не спросил доступ
        self._stopped = threading.Event()

    # --- Это умеет наследник ----------------------------------------------------------

    def open(self, path: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def cookies(self) -> dict[str, str]:
        """Те же cookie, что нам дали, — в нынешнем виде: сайт их иногда продлевает."""
        raise NotImplementedError

    def describe(self) -> str:
        """Что с сайтом — одной строкой в журнал, без данных человека."""
        return str(sorted(self._names()))

    def asked(self, name: str) -> dict:
        """С какими значениями сайт задал этот вопрос последний раз."""
        raise NotImplementedError

    def _names(self) -> Any:
        """Какие вопросы сайт уже задавал."""
        raise NotImplementedError

    def _listen(self, timeout: float) -> None:
        """Подождать новостей от сайта (не дольше timeout) и обновить _names и _signed_in."""
        raise NotImplementedError

    def _ask_all(self, name: str, variables: list[dict]) -> list[tuple[int, str]]:
        """Повторить вопрос сайта с другими значениями — все сразу. Ответы: (код HTTP, текст)."""
        raise NotImplementedError

    # --- Общее --------------------------------------------------------------------------

    def stop(self) -> None:
        """Бросить работу: ожидание оборвётся, with закончится ошибкой."""
        self._stopped.set()

    def __exit__(self, *_) -> None:
        self.close()

    def wait_for(self, *names: str, timeout: float = PAGE_TIMEOUT) -> str:
        """Дождаться, пока сайт сам задаст Spotify один из этих вопросов, и сказать какой. "" — не задал."""
        end = time.monotonic() + timeout
        while not (found := next((n for n in names if n in self._names()), "")):
            if self._signed_in is False and self._cookies:
                raise SignedOut("Вход в Spotify больше не действует — войди заново")
            left = end - time.monotonic()
            if left <= 0:
                return ""
            if self._stopped.is_set():
                raise SpotifyWebError("Остановлено")
            self._listen(min(left, 1.0))
        return found

    def visit(self, path: str, name: str) -> None:
        """Открыть страницу и дождаться её вопроса name. Бывает, что сайт замирает на полпути
        (сеть моргнула) и вопроса не задаёт никогда — тогда открываем ещё раз."""
        self.open(path)
        if self.wait_for(name, timeout=STUCK_AFTER):
            return
        print(f"Spotify: страница замерла, открываю ещё раз; {self.describe()}")
        self.open(path)
        self.wait_for(name)   # не дождались и теперь — скажет query

    def query(self, name: str, **variables) -> dict:
        return self.query_many(name, [variables])[0]

    def query_many(self, name: str, variables: list[dict]) -> list[dict]:
        """Повторить запрос сайта с другими значениями. Ответы — в том же порядке."""
        if not self.wait_for(name):
            print(f"Spotify: сайт не прислал запрос {name}; {self.describe()}")   # в журнал — для починки
            raise SpotifyWebError(CHANGED)
        result: list[dict] = []
        for start in range(0, len(variables), AT_ONCE):
            result += self._batch(name, variables[start:start + AT_ONCE])
        return result

    def _batch(self, name: str, variables: list[dict]) -> list[dict]:
        done: dict[int, dict] = {}
        status = 0
        for pause in (*RETRY_AFTER, None):
            left = [i for i in range(len(variables)) if i not in done]
            for i, (code, text) in zip(left, self._ask_all(name, [variables[i] for i in left])):
                if code == 200:
                    done[i] = _data(name, text)
                else:
                    status = code
            if len(done) == len(variables):
                return [done[i] for i in range(len(variables))]
            if status not in (429, 500, 502, 503, 504) or pause is None:
                break
            if self._stopped.wait(pause):
                raise SpotifyWebError("Остановлено")
        if status == 429:
            raise TooOften("Spotify просит подождать: слишком много запросов. Попробуй через час")
        raise SpotifyWebError(f"Spotify не отдал список (ошибка {status}). Попробуй позже")


def _data(name: str, text: str) -> dict:
    try:
        answer = json.loads(text)
    except ValueError:
        answer = {}
    data = answer.get("data")
    if not isinstance(data, dict):
        errors = [str(e.get("message"))[:120] for e in answer.get("errors") or [] if isinstance(e, dict)]
        print(f"Spotify: {name} без данных: {errors}")
        raise SpotifyWebError(CHANGED)
    return data


# --- Телефон ------------------------------------------------------------------------------

# Скрипт, который телефонное окно выполняет раньше скриптов сайта. Сам ничего не
# отправляет: запоминает вопросы сайта (вместе с ключом доступа — он не покидает
# страницу) и видит, гость это или вошедший.
PAGE_SCRIPT = """(() => {
  if (window.__mp) return;
  const plain = window.fetch.bind(window);
  const M = window.__mp = { q: {}, guest: null };
  const keep = /^(accept|accept-language|app-platform|authorization|client-token|content-type|spotify-app-version)$/i;
  const note = (url, headers, body) => {
    try {
      const b = JSON.parse(body);
      if (!b.operationName) return;
      const h = {};
      new Headers(headers || {}).forEach((v, k) => { if (keep.test(k)) h[k] = v; });
      M.q[b.operationName] = { url, h, b };
    } catch (e) {}
  };
  window.fetch = function (input, init) {
    let url = '';
    try {
      url = new URL(typeof input === 'string' ? input : input.url || String(input), location.href).href;
      if (url.includes('/pathfinder/')) {
        const request = input instanceof Request ? input : null;
        const headers = (init && init.headers) || (request && request.headers);
        if (init && typeof init.body === 'string') note(url, headers, init.body);
        // Копию снимаем до отправки: у отправленного запроса тело уже прочитано.
        else if (request) request.clone().text().then(t => note(url, headers, t), () => {});
      }
    } catch (e) {}
    const answer = plain(input, init);
    if (url.startsWith(location.origin + '/api/token'))
      answer.then(r => r.clone().json()).then(t => { if (typeof t.isAnonymous === 'boolean') M.guest = t.isAnonymous; }).catch(() => {});
    return answer;
  };
  M.ask = (name, list) => Promise.all(list.map(v => {
    const q = M.q[name];
    return plain(q.url, { method: 'POST', headers: q.h, body: JSON.stringify({ ...q.b, variables: { ...(q.b.variables || {}), ...v } }) })
      .then(async r => [r.status, await r.text()], () => [503, '']);
  }));
})();"""
# Не загружать: картинки, шрифты, видео, рекламные счётчики. И track-playback — им сайт
# объявляет себя проигрывателем: в приложении Spotify появилось бы лишнее устройство.
BLOCKED = (r"i\.scdn\.co|\.woff2|\.png|\.jpe?g|\.webp|\.mp4|/track-playback/|/service-worker\.js|googletagmanager|"
           r"google-analytics|doubleclick|retargeting-pixels")


class PhonePage(SpotifyPage):
    """window — окно на Kotlin (core/SpotifyWindow.kt): start, open, run, cookies, close."""

    def __init__(self, window: Any, cookies: dict[str, str]) -> None:
        super().__init__(cookies)
        self._window = window
        self._seen: list[str] = []

    def __enter__(self) -> PhonePage:
        try:
            self._window.start(json.dumps(self._cookies), PAGE_SCRIPT, BLOCKED)
        except BaseException:
            self.close()
            raise
        return self

    def close(self) -> None:
        self._window.close()

    def stop(self) -> None:
        super().stop()
        self._window.close()

    def open(self, path: str) -> None:
        self._seen = []
        self._window.open(SITE + path)

    def _run(self, code: str, timeout: float) -> Any:
        """Выполнить на странице; ответ — то, во что превратится code (обещание — дождёмся)."""
        text = self._window.run(code, int(timeout * 1000))
        return json.loads(text) if text else None

    def _names(self) -> list[str]:
        return self._seen

    def _listen(self, timeout: float) -> None:
        self._stopped.wait(min(timeout, 0.4))
        state = self._run("window.__mp ? [Object.keys(__mp.q), __mp.guest] : null", 10)
        if state:
            self._seen = state[0]
            if state[1] is not None:
                self._signed_in = not state[1]

    def describe(self) -> str:
        return str(self._run("[location.pathname, innerWidth, innerHeight, document.visibilityState, document.readyState, "
                             "__mp.guest, Object.keys(__mp.q)]", 5))

    def asked(self, name: str) -> dict:
        return self._run(f"(__mp.q[{json.dumps(name)}] || {{b: {{}}}}).b.variables || {{}}", 10) or {}

    def _ask_all(self, name: str, variables: list[dict]) -> list[tuple[int, str]]:
        answers = self._run(f"__mp.ask({json.dumps(name)}, {json.dumps(variables)})", QUERY_TIMEOUT)
        return [(int(code), text) for code, text in answers or [[503, ""]] * len(variables)]

    def cookies(self) -> dict[str, str]:
        found = json.loads(self._window.cookies() or "{}")
        return {name: found.get(name) or value for name, value in self._cookies.items()}
