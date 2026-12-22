// Канбан-доска поддержки внутри бота: колонки, карточка, перенос, заметка, ответ автору (как у Jarvis).
// Данные — /api/* с подписью Telegram (initData).
"use strict";

const tg = window.Telegram?.WebApp;
const ORDER = ["new", "progress", "review", "done"];
const state = { columns: {}, kinds: {}, tickets: [], tab: "new", open: null };
const blobs = [];                      // адреса фото текущей карточки: освобождаются при закрытии
const $ = (id) => document.getElementById(id);

// ---------- запросы ----------

async function api(path, body) {
  const response = await fetch(`/api/${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { authorization: `tma ${tg?.initData ?? ""}`, ...(body === undefined ? {} : { "content-type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (path.startsWith("file")) {
    if (!response.ok) throw new Error("Файл не загрузился.");
    return response.blob();
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok || !data.ok) {
    throw new Error(response.status === 403 ? "Доска открывается только у владельца, из бота." : (data.error || "Не получилось."));
  }
  return data;
}

// ---------- доска ----------

function when(seconds) {
  const d = new Date(seconds * 1000);
  const today = new Date();
  const time = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === today.toDateString() ? time : `${d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" })} ${time}`;
}

function showMessage(text, error = false) {
  $("message").hidden = !text;
  $("message").textContent = text || "";
  $("message").className = `message${error ? " err" : ""}`;
}

async function load() {
  try {
    const data = await api("board");
    Object.assign(state, { columns: data.columns, kinds: data.kinds, tickets: data.tickets });
    showMessage("");
    render();
  } catch (error) {
    showMessage(error.message, true);
  }
}

function cardElement(t) {
  const card = document.createElement("button");
  card.type = "button";
  card.className = `card c-${t.status}`;
  const head = document.createElement("div");
  head.className = "head";
  head.append(Object.assign(document.createElement("span"), { textContent: `№${t.id} · ${state.kinds[t.kind] ?? t.kind}` }),
    Object.assign(document.createElement("span"), { textContent: when(t.createdAt) }));
  const text = Object.assign(document.createElement("div"), { className: "text", textContent: t.text });
  const foot = document.createElement("div");
  foot.className = "foot";
  for (const part of [t.contact, t.photos ? `📷 ${t.photos}` : "", t.log ? "📄 журнал" : "", t.answers.length ? "💬 отвечено" : ""]) {
    if (part) foot.append(Object.assign(document.createElement("span"), { textContent: part }));
  }
  card.append(head, text, foot);
  if (t.note) card.append(Object.assign(document.createElement("div"), { className: "note", textContent: `📝 ${t.note}` }));
  card.addEventListener("click", () => openTicket(t.id));
  return card;
}

function render() {
  const counts = Object.fromEntries(ORDER.map((s) => [s, state.tickets.filter((t) => t.status === s).length]));
  $("tabs").replaceChildren(...ORDER.map((s) => {
    const b = document.createElement("button");
    b.type = "button";
    b.role = "tab";
    b.className = s === state.tab ? "active" : "";
    b.setAttribute("aria-selected", String(s === state.tab));
    b.append(state.columns[s] ?? s, Object.assign(document.createElement("span"), { className: "n", textContent: counts[s] }));
    b.addEventListener("click", () => { state.tab = s; render(); });
    return b;
  }));
  $("board").replaceChildren(...ORDER.map((s) => {
    const column = document.createElement("section");
    column.className = `column${s === state.tab ? " active" : ""}`;
    const h = document.createElement("h2");
    h.append(state.columns[s] ?? s, Object.assign(document.createElement("span"), { className: "n", textContent: counts[s] }));
    const items = state.tickets.filter((t) => t.status === s);
    column.append(h, ...(items.length ? items.map(cardElement) : [Object.assign(document.createElement("div"), { className: "empty", textContent: "Пусто" })]));
    return column;
  }));
}

// ---------- карточка ----------

function detailMessage(text, kind = "") {
  $("d-msg").textContent = text || "";
  $("d-msg").className = `d-msg ${kind}`;
}

function fillDetail(t) {
  $("d-title").textContent = `№${t.id} · ${state.kinds[t.kind] ?? t.kind}`;
  $("d-meta").textContent = [t.contact || "без контакта", when(t.createdAt)].join(" · ");
  $("d-info").textContent = t.info;
  $("d-answers").replaceChildren(...t.answers.map((a) => Object.assign(document.createElement("p"),
    { className: "d-text", textContent: `💬 ${when(a.at)}\n${a.text}` })));
  $("d-text").textContent = t.text;
  $("d-columns").replaceChildren(...ORDER.map((s) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = state.columns[s] ?? s;
    b.className = s === t.status ? "on" : "";
    b.addEventListener("click", () => move(t.id, s));
    return b;
  }));
}

async function openTicket(id) {
  const t = state.tickets.find((x) => x.id === id);
  if (!t) return;
  state.open = id;
  fillDetail(t);
  $("d-note").value = t.note || "";
  $("d-reply").value = "";
  $("d-logtext").hidden = true;
  $("d-log").hidden = !t.log;
  detailMessage("");
  $("sheet").hidden = false;
  tg?.BackButton?.show();
  // Фото загружаются с подписью: обычный <img src> заголовок не передаст
  $("d-photos").replaceChildren(...Array.from({ length: t.photos }, () => Object.assign(document.createElement("a"), { className: "wait", textContent: "…" })));
  for (let n = 0; n < t.photos; n++) {
    try {
      const url = URL.createObjectURL(await api(`file?id=${id}&n=${n}`));
      blobs.push(url);
      if (state.open !== id) return;
      const a = $("d-photos").children[n];
      a.className = "";
      a.textContent = "";
      a.href = url;
      a.target = "_blank";
      a.append(Object.assign(document.createElement("img"), { src: url, alt: `Фото ${n + 1}` }));
    } catch {
      if (state.open === id) $("d-photos").children[n].textContent = "нет";
    }
  }
}

function closeTicket() {
  state.open = null;
  $("sheet").hidden = true;
  tg?.BackButton?.hide();
  while (blobs.length) URL.revokeObjectURL(blobs.pop());
}

function replaceTicket(ticket) {
  state.tickets = state.tickets.map((t) => (t.id === ticket.id ? ticket : t));
  render();
  if (state.open === ticket.id) fillDetail(ticket);
}

async function act(button, path, body, done) {
  button.disabled = true;
  detailMessage("…");
  try {
    const r = await api(path, body);
    replaceTicket(r.ticket);
    detailMessage(done(r), "ok");
    tg?.HapticFeedback?.notificationOccurred("success");
  } catch (error) {
    detailMessage(error.message, "err");
  } finally {
    button.disabled = false;
  }
}

function move(id, status) {
  const button = [...$("d-columns").children][ORDER.indexOf(status)];
  act(button, "move", { id, value: status }, () => `Перенесено: ${state.columns[status]}`);
}

$("d-note-save").addEventListener("click", () => act($("d-note-save"), "note", { id: state.open, value: $("d-note").value }, () => "Заметка сохранена."));
$("d-reply-send").addEventListener("click", () => {
  const text = $("d-reply").value.trim();
  if (!text) { detailMessage("Напиши ответ.", "err"); return; }
  act($("d-reply-send"), "reply", { id: state.open, value: text }, () => { $("d-reply").value = ""; return "Готово: автор увидит ответ в плеере."; });
});
$("d-log").addEventListener("click", async () => {
  const t = state.tickets.find((x) => x.id === state.open);
  const n = t.photos;                                  // журнал лежит после фото
  try {
    $("d-logtext").textContent = await (await api(`file?id=${t.id}&n=${n}`)).text();
    $("d-logtext").hidden = false;
  } catch (error) {
    detailMessage(error.message, "err");
  }
});
$("d-close").addEventListener("click", closeTicket);
$("sheet").addEventListener("click", (e) => { if (e.target === $("sheet")) closeTicket(); });
$("refresh").addEventListener("click", load);
tg?.BackButton?.onClick(closeTicket);

// ---------- запуск ----------

tg?.ready();
tg?.expand();
if (!tg?.initData) showMessage("Открой доску кнопкой «Доска» в боте.", true);
else load();
