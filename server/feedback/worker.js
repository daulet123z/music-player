/**
 * Поддержка плеера: обращения → Telegram-бот владельца и канбан-доска (Cloudflare Worker).
 * Устроено как служба поддержки Jarvis.
 *
 * Плеер открытый: ключ бота из APK достал бы кто угодно. Поэтому ключ лежит только
 * здесь, секретом Cloudflare (BOT_TOKEN), а плеер умеет прислать обращение и узнать,
 * что с ним стало (по ключу обращения, который есть только у него).
 *
 *   POST /             обращение: multipart (kind, text, contact, info, log, photo…) или JSON (плеер 0.12.77)
 *   POST /status       {tickets: [{id, key}]} → колонка и ответы, для автора
 *   POST /webhook      Telegram: кнопки и сообщения владельца
 *   /api/*             доска (public/app), только владельцу: подпись Telegram
 *
 * Владелец — первый, кто нажал Start до первого обращения; хранится в STORE и не меняется.
 * IP отправителя никуда не пишем. Текст обращений в журнал Cloudflare не пишем.
 */
export const KINDS = { idea: "💡 Идея", broken: "🛠 Что-то сломалось", not_working: "⚠️ Не работает" };
export const COLUMNS = { new: "📥 Новые", progress: "🔧 В работе", review: "🧪 Проверить", done: "✅ Готово" };
const MOVE_LABELS = { new: "📥 В новые", progress: "🔧 В работу", review: "🧪 На проверку", done: "✅ Готово" };
const ORDER = Object.keys(COLUMNS);
export const LIMITS = { text: 2000, contact: 200, info: 1500, note: 2000, answer: 3000, log: 64 * 1024 };
export const MAX_PHOTOS = 5;
const MAX_PHOTO_BYTES = 3 * 1024 * 1024;   // плеер сжимает до ~0,5 МБ
const MAX_BODY_BYTES = 16 * 1024 * 1024;
export const PER_DAY = 200;                // всего за сутки: столько настоящих жалоб не бывает, это уже спам
const MAX_ANSWERS = 20;
const DONE_DAYS = 30;                      // на доске «Готово» — за последний месяц
const INIT_DATA_AGE = 24 * 3600;
const encoder = new TextEncoder();

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const now = Math.floor(Date.now() / 1000);
    try {
      if (url.pathname.startsWith("/api/")) return await boardApi(request, env, url, now);
      if (request.method !== "POST") return fail(405, "Только POST");
      if (url.pathname === "/") return await newTicket(request, env, url.origin, now);
      if (url.pathname === "/status") return await ticketStatus(request, env);
      if (url.pathname === "/webhook") return await webhook(request, env, url.origin, now);
      return fail(404, "Не найдено");
    } catch (err) {
      console.log(safe(err));
      return fail(502, "Не получилось. Попробуй позже");
    }
  },
};

// ── Общее ──

const json = (body, status = 200) => Response.json(body, { status });
const fail = (status, error) => json({ ok: false, error }, status);
const safe = (err) => String(err?.message ?? err).replace(/bot\d+:[\w-]+/g, "bot<скрыто>");

function clean(value, limit) {
  return typeof value === "string"
    ? value.replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "").trim().slice(0, limit) : "";
}

const hex = (bytes) => [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
const sha256 = async (text) => hex(await crypto.subtle.digest("SHA-256", encoder.encode(text)));

async function hmac(key, text) {
  const k = await crypto.subtle.importKey("raw", typeof key === "string" ? encoder.encode(key) : key,
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", k, encoder.encode(text)));
}

function same(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

const list = (text) => { try { return JSON.parse(text) || []; } catch { return []; } };
const ownerId = async (env) => Number(await env.STORE.get("owner")) || null;

/** Запрос к Telegram. Отказ — исключение; soft — вернуть null (не важное: обновить карточку, меню). */
async function tg(env, method, body, soft = false) {
  try {
    const form = body instanceof FormData;
    const answer = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
      method: "POST", body: form ? body : JSON.stringify(body ?? {}),
      headers: form ? {} : { "content-type": "application/json" },
    });
    const data = await answer.json().catch(() => ({}));
    if (!data.ok) throw new Error(`Telegram ${method}: ${answer.status} ${data.description || ""}`);
    return data.result;
  } catch (err) {
    if (!soft) throw err;
    console.log(safe(err));
    return null;
  }
}

async function findOwner(env) {
  const saved = await ownerId(env);
  if (saved) return saved;
  const updates = await tg(env, "getUpdates", { allowed_updates: ["message"] });
  const chat = updates.map((u) => u.message?.chat).find((c) => c?.type === "private");
  if (!chat) return null;
  await env.STORE.put("owner", String(chat.id));
  return chat.id;
}

/** Секрет webhook выводится из ключа бота: отдельно его хранить не нужно. */
export const webhookSecret = async (token) => hex(await hmac(token, "music-player-feedback-webhook")).slice(0, 48);

/** Webhook, команды и кнопка «Доска». Делается один раз; SETUP меняем, если изменили настройку. */
const SETUP = "1";
async function setupBot(env, origin) {
  const mark = `${SETUP} ${origin}`;
  if (await env.STORE.get("setup") === mark) return;
  await tg(env, "setWebhook", {
    url: `${origin}/webhook`, secret_token: await webhookSecret(env.BOT_TOKEN), allowed_updates: ["message", "callback_query"],
  });
  await tg(env, "setMyCommands", { commands: [
    { command: "board", description: "Доска: сколько в каждой колонке" },
    { command: "list", description: "Нерешённые обращения списком" },
    { command: "help", description: "Как работать с обращениями" },
  ] });
  await tg(env, "setChatMenuButton", { menu_button: { type: "web_app", text: "Доска", web_app: { url: `${origin}/app/` } } });
  await env.STORE.put("setup", mark);
}

// ── Обращение из плеера ──

/** Только JPEG и PNG: по первым байтам, а не по тому, что сказал отправитель. */
export function photoType(b) {
  if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "jpeg";
  if (b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47) return "png";
  return null;
}

async function readTicket(request) {
  const multipart = (request.headers.get("content-type") || "").startsWith("multipart/form-data");
  let get, files = [];
  try {
    if (multipart) {
      const form = await request.formData();
      get = (k) => form.get(k);
      files = form.getAll("photo").filter((f) => typeof f !== "string");
    } else {
      const data = await request.json();
      get = (k) => data?.[k];
    }
  } catch { return { error: "Не разобрал сообщение" }; }
  const kind = get("kind") ?? "broken";   // плеер 0.12.77 вид не присылал
  if (!Object.hasOwn(KINDS, kind)) return { error: "Выбери вид обращения" };
  const text = clean(get("text"), LIMITS.text);
  if (!text) return { error: "Напиши, что случилось" };
  if (files.length > MAX_PHOTOS) return { error: `Не больше ${MAX_PHOTOS} фото` };
  const photos = [];
  for (const file of files) {
    if (file.size > MAX_PHOTO_BYTES) return { error: "Фото слишком большое" };
    const bytes = new Uint8Array(await file.arrayBuffer());
    const type = photoType(bytes);
    if (!type) return { error: "Фото должно быть картинкой JPEG или PNG" };
    photos.push({ bytes, type });
  }
  const log = get("log");
  return { kind, text, photos, contact: clean(get("contact"), LIMITS.contact), info: clean(get("info"), LIMITS.info),
    log: typeof log === "string" ? log.slice(-LIMITS.log).trim() : "" };
}

async function newTicket(request, env, origin, now) {
  const ip = request.headers.get("CF-Connecting-IP") || "?";
  if (!(await env.LIMITER.limit({ key: ip })).success) return fail(429, "Слишком часто. Подожди минуту");
  if (Number(request.headers.get("content-length") || 0) > MAX_BODY_BYTES) return fail(413, "Слишком большое сообщение: убери часть фото");
  const parsed = await readTicket(request);
  if (parsed.error) return fail(400, parsed.error);
  const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM tickets WHERE created_at > ?").bind(now - 86400).first();
  if (n >= PER_DAY) return fail(429, "Сегодня сообщений слишком много. Попробуй завтра");
  const owner = await findOwner(env);
  if (!owner) return fail(503, "Бот ещё не настроен");
  await setupBot(env, origin);

  const key = hex(crypto.getRandomValues(new Uint8Array(16)));
  const ticket = await env.DB.prepare(
    `INSERT INTO tickets (key_hash, kind, text, contact, info, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *`,
  ).bind(await sha256(key), parsed.kind, parsed.text, parsed.contact, parsed.info, now, now).first();
  try {
    await deliver(env, owner, ticket, parsed, origin);
  } catch (err) {
    // Карточка не ушла — владелец её не увидит: убираем, пусть человек отправит ещё раз.
    await env.DB.prepare("DELETE FROM tickets WHERE id = ?").bind(ticket.id).run();
    throw err;
  }
  return json({ ok: true, id: ticket.id, key });
}

/** Карточка владельцу, под ней фото и журнал файлом. Без parse_mode: чужой текст — просто текст. */
async function deliver(env, owner, ticket, parsed, origin) {
  const files = [];
  const counts = { photos: parsed.photos.length };
  const card = await tg(env, "sendMessage", {
    chat_id: owner, text: cardText(ticket, counts.photos), reply_markup: cardButtons(ticket, origin),
    link_preview_options: { is_disabled: true },
  });
  const reply = JSON.stringify({ message_id: card.message_id, allow_sending_without_reply: true });
  const form = (fields) => {
    const f = new FormData();
    for (const [k, v] of Object.entries({ chat_id: String(owner), reply_parameters: reply, ...fields })) f.append(k, v);
    return f;
  };
  const caption = `Фото к обращению №${ticket.id}`;
  const blob = (p) => new Blob([p.bytes], { type: `image/${p.type}` });
  let sent = [];
  if (parsed.photos.length === 1) {
    const f = form({ caption });
    f.append("photo", blob(parsed.photos[0]), `photo.${parsed.photos[0].type}`);
    sent = [await tg(env, "sendPhoto", f, true)];
  } else if (parsed.photos.length) {
    const f = form({ media: JSON.stringify(parsed.photos.map((_, i) => ({ type: "photo", media: `attach://p${i}`, ...(i ? {} : { caption }) }))) });
    parsed.photos.forEach((p, i) => f.append(`p${i}`, blob(p), `p${i}.${p.type}`));
    sent = await tg(env, "sendMediaGroup", f, true) ?? [];
  }
  for (const m of sent) if (m?.photo?.length) files.push({ type: "photo", id: m.photo[m.photo.length - 1].file_id });
  if (parsed.log) {
    const f = form({ caption: `Журнал к обращению №${ticket.id}` });
    f.append("document", new Blob([parsed.log], { type: "text/plain;charset=utf-8" }), `player-log-${ticket.id}.txt`);
    const id = (await tg(env, "sendDocument", f, true))?.document?.file_id;
    if (id) files.push({ type: "log", id });
  }
  await env.DB.prepare("UPDATE tickets SET card_message_id = ?, files = ? WHERE id = ?")
    .bind(card.message_id, JSON.stringify(files), ticket.id).run();
}

/** Что стало с обращениями: для плеера автора. Чужое или неверный ключ — просто нет в ответе. */
async function ticketStatus(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "?";
  if (!(await env.STATUS_LIMITER.limit({ key: ip })).success) return fail(429, "Слишком часто. Подожди минуту");
  const data = await request.json().catch(() => null);
  const asked = Array.isArray(data?.tickets) ? data.tickets.slice(0, 30) : [];
  const tickets = [];
  for (const { id, key } of asked.filter((t) => t && typeof t === "object")) {
    const ticket = await getTicket(env, id);
    if (ticket && typeof key === "string" && same(await sha256(key), ticket.key_hash)) {
      tickets.push({ id: ticket.id, status: ticket.status, answers: list(ticket.answers) });
    }
  }
  return json({ ok: true, tickets });
}

// ── Карточка ──

const getTicket = async (env, id) =>
  Number.isSafeInteger(id) ? env.DB.prepare("SELECT * FROM tickets WHERE id = ?").bind(id).first() : null;
const photoCount = (ticket) => list(ticket.files).filter((f) => f.type === "photo").length;

function cardText(ticket, photos = photoCount(ticket)) {
  return [
    `${KINDS[ticket.kind]} · №${ticket.id}`,
    ticket.text,
    [ticket.contact && `Контакт: ${ticket.contact}`, photos && `Фото: ${photos}`].filter(Boolean).join("\n"),
    ticket.info.slice(0, 1200),   // всё вместе — до 4096 знаков, больше Telegram не примет
    ticket.note && `📝 ${ticket.note.slice(0, 300)}`,
    COLUMNS[ticket.status] + (list(ticket.answers).length ? " · 💬 отвечено" : ""),
  ].filter(Boolean).join("\n\n");
}

const boardButton = (origin) => ({ text: "📋 Доска", web_app: { url: `${origin}/app/` } });

function cardButtons(ticket, origin) {
  return { inline_keyboard: [
    ORDER.filter((s) => s !== ticket.status).map((s) => ({ text: MOVE_LABELS[s], callback_data: `m:${s}:${ticket.id}` })),
    [{ text: "💬 Ответить", callback_data: `r:${ticket.id}` }, boardButton(origin)],
  ] };
}

/** Изменить обращение и обновить карточку в чате. Автор узнает из плеера (POST /status). */
async function change(env, id, column, value, now, origin) {
  const ticket = await env.DB.prepare(`UPDATE tickets SET ${column} = ?, updated_at = ? WHERE id = ? RETURNING *`).bind(value, now, id).first();
  if (ticket?.card_message_id) {
    await tg(env, "editMessageText", {
      chat_id: await ownerId(env), message_id: ticket.card_message_id, text: cardText(ticket),
      reply_markup: cardButtons(ticket, origin), link_preview_options: { is_disabled: true },
    }, true);
  }
  return { ticket };
}

const ACTIONS = {
  async move(env, id, status, now, origin) {
    if (!Object.hasOwn(COLUMNS, status)) return { error: "Нет такой колонки" };
    const ticket = await getTicket(env, id);
    if (!ticket) return { error: "Обращение не найдено" };
    return ticket.status === status ? { ticket } : change(env, id, "status", status, now, origin);
  },
  async note(env, id, note, now, origin) {
    if (!await getTicket(env, id)) return { error: "Обращение не найдено" };
    return change(env, id, "note", clean(note, LIMITS.note), now, origin);
  },
  async reply(env, id, text, now, origin) {
    const ticket = await getTicket(env, id);
    if (!ticket) return { error: "Обращение не найдено" };
    const answer = clean(text, LIMITS.answer);
    if (!answer) return { error: "Пустой ответ" };
    const answers = [...list(ticket.answers), { text: answer, at: now }].slice(-MAX_ANSWERS);
    return change(env, id, "answers", JSON.stringify(answers), now, origin);
  },
};

// ── Доска ──

/** Подпись мини-приложения: https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app */
export async function verifyInitData(initData, token, now) {
  const params = new URLSearchParams(initData || "");
  const hash = params.get("hash");
  if (!hash || !token) return null;
  params.delete("hash");
  const check = [...params.entries()].map(([k, v]) => `${k}=${v}`).sort().join("\n");
  if (!same(hash.toLowerCase(), hex(await hmac(await hmac("WebAppData", token), check)))) return null;
  const at = Number(params.get("auth_date"));
  if (!Number.isSafeInteger(at) || now - at > INIT_DATA_AGE || at - now > 300) return null;
  try { return JSON.parse(params.get("user")); } catch { return null; }
}

function boardView(t) {
  const files = list(t.files);
  return { id: t.id, kind: t.kind, text: t.text, contact: t.contact, info: t.info, status: t.status, note: t.note,
    answers: list(t.answers), photos: files.filter((f) => f.type === "photo").length, log: files.some((f) => f.type === "log"),
    createdAt: t.created_at };
}

async function board(env, now) {
  const { results } = await env.DB.prepare(
    "SELECT * FROM tickets WHERE status != 'done' OR updated_at > ? ORDER BY updated_at DESC, id DESC LIMIT 300",
  ).bind(now - DONE_DAYS * 86400).all();
  return results.map(boardView);
}

async function boardApi(request, env, url, now) {
  const auth = request.headers.get("authorization") || "";
  const user = auth.startsWith("tma ") ? await verifyInitData(auth.slice(4), env.BOT_TOKEN, now) : null;
  const owner = await ownerId(env);
  if (!owner || user?.id !== owner) return fail(403, "Доска только для владельца");
  const action = url.pathname.slice("/api/".length);
  if (request.method === "GET" && action === "board") return json({ ok: true, columns: COLUMNS, kinds: KINDS, tickets: await board(env, now) });
  if (request.method === "GET" && action === "file") return fileBytes(env, Number(url.searchParams.get("id")), Number(url.searchParams.get("n")));
  if (request.method !== "POST" || !Object.hasOwn(ACTIONS, action)) return fail(404, "Не найдено");
  const body = await request.json().catch(() => null);
  const result = await ACTIONS[action](env, Number(body?.id), body?.value, now, url.origin);
  return result.error ? fail(400, result.error) : json({ ok: true, ticket: boardView(result.ticket) });
}

/** Фото или журнал из Telegram: адрес файла содержит ключ бота, поэтому наружу — только байты. */
async function fileBytes(env, id, n) {
  const ticket = await getTicket(env, id);
  const file = ticket && Number.isInteger(n) ? list(ticket.files)[n] : null;
  const path = file && (await tg(env, "getFile", { file_id: file.id }, true))?.file_path;
  if (!path) return fail(404, "Файла нет");
  const answer = await fetch(`https://api.telegram.org/file/bot${env.BOT_TOKEN}/${path}`);
  if (!answer.ok) return fail(404, "Файла нет");
  return new Response(answer.body, { headers: {
    "content-type": file.type === "log" ? "text/plain; charset=utf-8" : path.endsWith(".png") ? "image/png" : "image/jpeg",
    "cache-control": "private, max-age=3600", "x-content-type-options": "nosniff",
  } });
}

// ── Бот: кнопки и сообщения владельца ──

const HELP = `Сюда приходят обращения из плеера: «Подключения» → «Сообщить о проблеме».

Доска: кнопка слева от поля ввода. Колонки: ${Object.values(COLUMNS).join(" → ")}.
Кнопки под карточкой переносят её. Когда карточка идёт вперёд, автор увидит новость в плеере.
💬 Ответить — напиши ответ, он тоже придёт автору в плеер. Можно и просто ответить на карточку.
/board — сколько в каждой колонке, /list — нерешённые списком.`;

async function webhook(request, env, origin, now) {
  if (!same(request.headers.get("x-telegram-bot-api-secret-token"), await webhookSecret(env.BOT_TOKEN))) return fail(404, "Не найдено");
  const update = await request.json().catch(() => null);
  const owner = await ownerId(env);
  const { callback_query: query, message } = update ?? {};
  try {
    if (query && query.from?.id === owner) await onButton(env, query, now, origin);
    else if (message?.chat?.type === "private" && message.from?.id === owner) await onMessage(env, message, now, origin);
  } catch (err) {
    console.log(safe(err));   // ответить ok всё равно: иначе Telegram будет слать то же самое снова
  }
  return new Response("ok");
}

async function onButton(env, query, now, origin) {
  const toast = (text) => tg(env, "answerCallbackQuery", { callback_query_id: query.id, ...(text ? { text } : {}) }, true);
  const [action, ...rest] = String(query.data ?? "").split(":");
  if (action === "m" && rest.length === 2) {
    const result = await ACTIONS.move(env, Number(rest[1]), rest[0], now, origin);
    return toast(result.error ?? `№${rest[1]}: ${COLUMNS[rest[0]]}`);
  }
  if (action === "r") {
    const ticket = await getTicket(env, Number(rest[0]));
    if (!ticket) return toast("Обращение не найдено");
    await toast();
    return tg(env, "sendMessage", {
      chat_id: query.from.id, text: `Ответ на обращение №${ticket.id}: напиши его ответом на это сообщение.`,
      reply_markup: { force_reply: true, input_field_placeholder: `Ответ на №${ticket.id}` },
    });
  }
  return toast("Кнопка устарела");
}

async function onMessage(env, message, now, origin) {
  const say = (text, extra = {}) => tg(env, "sendMessage", { chat_id: message.chat.id, text, ...extra });
  const text = typeof message.text === "string" ? message.text.trim() : "";
  if (text === "/board") {
    const tickets = await board(env, now);
    return say(ORDER.map((s) => `${COLUMNS[s]}: ${tickets.filter((t) => t.status === s).length}`).join("\n"),
      { reply_markup: { inline_keyboard: [[boardButton(origin)]] } });
  }
  if (text === "/list") {
    const open = (await board(env, now)).filter((t) => t.status !== "done").slice(0, 15);
    return say(open.length ? "Не решены:\n\n" + open.map((t) =>
      `№${t.id} ${KINDS[t.kind].split(" ")[0]} ${COLUMNS[t.status].split(" ")[0]} ${t.text.slice(0, 70)}${t.answers.length ? " (отвечено)" : ""}`,
    ).join("\n") : "Нерешённых обращений нет 🎉");
  }
  // Номер берём из первой строки нашего сообщения: в тексте автора тоже может быть «№».
  const replied = message.reply_to_message;
  const first = (replied?.text ?? replied?.caption ?? "").split("\n")[0];
  const number = replied?.from?.is_bot ? /№(\d+)/.exec(first)?.[1] : null;
  if (!number || !text || text.startsWith("/")) return say(HELP);
  const result = await ACTIONS.reply(env, Number(number), text, now, origin);
  return say(result.error ?? `Готово: автор обращения №${number} увидит ответ, когда откроет плеер.`);
}
