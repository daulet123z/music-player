// node --test server/feedback/worker.test.mjs — без сети: Telegram подменный, база — SQLite в памяти
import { beforeEach, test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker, { PER_DAY, webhookSecret } from "./worker.js";

const OWNER = 7, TOKEN = "1:SECRET";
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2]);
let env, store, calls, db, limited, telegram;

function d1(raw) {
  const st = (sql, args = []) => ({
    bind: (...a) => st(sql, a),
    first: async () => raw.prepare(sql).get(...args) ?? null,
    all: async () => ({ results: raw.prepare(sql).all(...args) }),
    run: async () => raw.prepare(sql).run(...args),
  });
  return { prepare: (sql) => st(sql) };
}

beforeEach(() => {
  store = new Map(); calls = []; limited = false; telegram = {};
  db = new DatabaseSync(":memory:");
  db.exec(readFileSync(new URL("./migrations/0001_tickets.sql", import.meta.url), "utf8"));
  const limiter = { limit: async () => ({ success: !limited }) };
  env = { BOT_TOKEN: TOKEN, LIMITER: limiter, STATUS_LIMITER: limiter, DB: d1(db),
    STORE: { get: async (k) => store.get(k) ?? null, put: async (k, v) => void store.set(k, v) } };
  let photo = 0;
  globalThis.fetch = async (url, init = {}) => {
    if (String(url).includes("/file/bot")) return new Response("bytes of " + String(url).split("/").pop());
    const method = String(url).split("/").pop();
    const body = init.body instanceof FormData ? Object.fromEntries(init.body.entries()) : JSON.parse(init.body);
    calls.push({ method, body });
    if (telegram[method] === false) return Response.json({ ok: false, description: "blocked" }, { status: 403 });
    const pic = () => ({ photo: [{ file_id: "small" }, { file_id: `p${++photo}` }] });
    return Response.json({ ok: true, result: {
      getUpdates: [{ message: { chat: { id: OWNER, type: "private" } } }],
      sendPhoto: method === "sendPhoto" ? pic() : null, sendMediaGroup: method === "sendMediaGroup" ? JSON.parse(body.media).map(pic) : null,
      sendDocument: { document: { file_id: "log" } }, getFile: { file_path: `x/${body.file_id}.jpg` },
    }[method] ?? { message_id: 100 + calls.length } });
  };
});

const req = (path, init = {}) => worker.fetch(new Request(`https://bot.example${path}`, init), env);
const post = (path, body, headers = {}) => req(path, { method: "POST", headers, body: typeof body === "string" ? body : JSON.stringify(body) });
const sent = (method) => calls.filter((c) => c.method === method).map((c) => c.body);
const row = (id) => db.prepare("SELECT * FROM tickets WHERE id = ?").get(id);
function ticket(fields = {}, photos = [], log = "") {
  const f = new FormData();
  for (const [k, v] of Object.entries({ kind: "broken", text: "Не играет", ...fields, ...(log ? { log } : {}) })) f.append(k, v);
  photos.forEach((p, i) => f.append("photo", new Blob([p]), `${i}.jpg`));
  return req("/", { method: "POST", body: f }).then(async (r) => ({ status: r.status, ...await r.json() }));
}
function sign(userId, { token = TOKEN, age = 60 } = {}) {
  const p = new URLSearchParams({ user: JSON.stringify({ id: userId }), auth_date: String(Math.floor(Date.now() / 1000) - age) });
  const check = [...p.entries()].map(([k, v]) => `${k}=${v}`).sort().join("\n");
  p.set("hash", createHmac("sha256", createHmac("sha256", "WebAppData").update(token).digest()).update(check).digest("hex"));
  return { authorization: `tma ${p}` };
}
const hook = async (update) => post("/webhook", update, { "x-telegram-bot-api-secret-token": await webhookSecret(TOKEN) });
const press = (data, from = OWNER) => hook({ callback_query: { id: "q", data, from: { id: from } } });
const write = (text, reply, from = OWNER) => hook({ message: { message_id: 1, text, from: { id: from }, chat: { id: from, type: "private" }, reply_to_message: reply } });

test("обращение с фото и журналом: карточка с кнопками, файлы, настройка бота один раз", async () => {
  const r = await ticket({ contact: "@friend", info: "0.12.78" }, [JPEG, JPEG], "строка журнала");
  assert.equal(r.status, 200);
  assert.match(r.key, /^[0-9a-f]{32}$/);
  const [card] = sent("sendMessage");
  assert.equal(card.chat_id, OWNER);
  assert.equal(card.text, "🛠 Что-то сломалось · №1\n\nНе играет\n\nКонтакт: @friend\nФото: 2\n\n0.12.78\n\n📥 Новые");
  assert.equal(card.parse_mode, undefined);
  assert.deepEqual(card.reply_markup.inline_keyboard[0].map((b) => b.callback_data), ["m:progress:1", "m:review:1", "m:done:1"]);
  assert.deepEqual(JSON.parse(row(1).files), [{ type: "photo", id: "p1" }, { type: "photo", id: "p2" }, { type: "log", id: "log" }]);
  assert.ok(!JSON.stringify(row(1)).includes(r.key));                // сам ключ не храним
  assert.equal(store.get("owner"), String(OWNER));
  await ticket({}, [JPEG]);
  assert.equal(sent("setWebhook").length, 1);
  assert.equal(sent("sendPhoto").length, 1);
});

test("плеер 0.12.77 (JSON без вида) по-прежнему работает", async () => {
  const r = await post("/", { text: " Не играет ", contact: "", info: "0.12.77" });
  assert.equal(r.status, 200);
  assert.equal(row(1).kind, "broken");
});

test("плохие и слишком частые обращения — отказ, боту ничего", async () => {
  assert.equal((await ticket({ text: "  " })).status, 400);
  assert.equal((await ticket({ kind: "constructor" })).status, 400);
  assert.equal((await ticket({}, [new TextEncoder().encode("<svg>")])).status, 400);
  assert.equal((await ticket({}, Array(6).fill(JPEG))).status, 400);
  assert.equal((await post("/", "не json")).status, 400);
  assert.equal((await post("/", "null")).status, 400);
  assert.equal((await req("/")).status, 405);
  limited = true;
  assert.equal((await ticket()).status, 429);
  limited = false;
  const now = Math.floor(Date.now() / 1000);
  for (let i = 0; i < PER_DAY; i++) db.prepare("INSERT INTO tickets (key_hash, kind, text, created_at, updated_at) VALUES ('', 'idea', 'x', ?, ?)").run(now, now);
  assert.equal((await ticket()).status, 429);
  assert.equal(sent("sendMessage").length, 0);
});

test("Telegram не принял карточку: обращение не остаётся, ключ бота не утекает", async () => {
  telegram.sendMessage = false;
  const r = await ticket();
  assert.equal(r.status, 502);
  assert.ok(!JSON.stringify(r).includes("SECRET"));
  assert.equal(row(1), undefined);
});

test("не ушло только фото — обращение всё равно принято", async () => {
  telegram.sendPhoto = false;
  assert.equal((await ticket({}, [JPEG])).status, 200);
});

test("кнопка переносит карточку, ответ на карточку доходит автору", async () => {
  const { id, key } = await ticket({ text: "Песня №99 молчит" });
  await press("m:progress:1");
  assert.equal(row(1).status, "progress");
  assert.match(sent("editMessageText")[0].text, /🔧 В работе$/);
  await press("r:1");
  assert.equal(sent("sendMessage").at(-1).reply_markup.force_reply, true);
  await write("Починил, обнови", { from: { is_bot: true }, text: "🛠 Что-то сломалось · №1\n\nПесня №99 молчит" });
  const s = await (await post("/status", { tickets: [{ id, key }] })).json();
  assert.equal(s.tickets[0].status, "progress");
  assert.deepEqual(s.tickets[0].answers.map((a) => a.text), ["Починил, обнови"]);
});

test("состояние видно только по своему ключу, заметка не видна никому", async () => {
  const { id, key } = await ticket();
  await post("/api/note", { id, value: "тайная заметка" }, sign(OWNER));
  assert.equal(row(1).note, "тайная заметка");
  assert.ok(!(await (await post("/status", { tickets: [{ id, key }] })).text()).includes("тайная"));
  for (const bad of [{ id, key: "0".repeat(32) }, { id }, { id: "1", key }, null, { id: 5, key }]) {
    assert.deepEqual((await (await post("/status", { tickets: [bad] })).json()).tickets, []);
  }
});

test("бота слушается только владелец, webhook — только Telegram", async () => {
  await ticket();
  await press("m:done:1", 666);
  await write("/list", undefined, 666);
  assert.equal((await post("/webhook", { callback_query: { data: "m:done:1", from: { id: OWNER } } })).status, 404);
  assert.equal(row(1).status, "new");
  assert.equal(sent("sendMessage").length, 1);
  await write("/list");
  assert.match(sent("sendMessage").at(-1).text, /№1 🛠 📥 Не играет/);
  await write("/board");
  assert.match(sent("sendMessage").at(-1).text, /📥 Новые: 1/);
});

test("доска: владелец видит, двигает, отвечает; чужая и старая подпись — отказ", async () => {
  await ticket({}, [JPEG], "журнал");
  const get = (path, headers) => req(path, { headers });
  for (const h of [{}, sign(666), sign(OWNER, { token: "2:OTHER" }), sign(OWNER, { age: 90000 })]) assert.equal((await get("/api/board", h)).status, 403);
  const b = await (await get("/api/board", sign(OWNER))).json();
  assert.equal(b.tickets[0].photos, 1);
  assert.equal(b.tickets[0].log, true);
  assert.ok(!JSON.stringify(b).includes("key_hash"));
  assert.equal(await (await get("/api/file?id=1&n=0", sign(OWNER))).text(), "bytes of p1.jpg");
  assert.equal((await get("/api/file?id=1&n=9", sign(OWNER))).status, 404);
  assert.equal((await post("/api/move", { id: 1, value: "done" }, sign(OWNER))).status, 200);
  assert.equal((await post("/api/move", { id: 1, value: "нет" }, sign(OWNER))).status, 400);
  assert.equal((await post("/api/reply", { id: 1, value: "Готово" }, sign(OWNER))).status, 200);
  assert.equal((await post("/api/constructor", { id: 1 }, sign(OWNER))).status, 404);
  assert.equal(row(1).status, "done");
});
