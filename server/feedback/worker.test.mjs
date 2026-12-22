// node --test server/feedback/  — без сети: Telegram и хранилище подменные
import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.js";

function setup({ updates = [{ message: { chat: { id: 7, type: "private" } } }], allowed = true, ok = true } = {}) {
  const store = new Map(), sent = [];
  const env = {
    BOT_TOKEN: "SECRET",
    LIMITER: { limit: async () => ({ success: allowed }) },
    STORE: { get: async (k) => store.get(k) ?? null, put: async (k, v) => void store.set(k, v) },
  };
  globalThis.fetch = async (url, init) => {
    const method = url.split("/").pop();
    if (method === "getUpdates") return Response.json({ ok: true, result: updates });
    sent.push(JSON.parse(init.body));
    return Response.json(ok ? { ok: true, result: {} } : { ok: false, description: "blocked" }, { status: ok ? 200 : 403 });
  };
  const post = (body) => worker.fetch(new Request("https://x/", { method: "POST", body: typeof body === "string" ? body : JSON.stringify(body) }), env);
  return { store, sent, env, post };
}

test("сообщение доходит владельцу, адрес запоминается", async () => {
  const s = setup();
  const answer = await s.post({ text: " Не играет ", contact: "@friend", info: "0.12.77" });
  assert.equal(answer.status, 200);
  assert.equal(s.sent[0].chat_id, "7");
  assert.equal(s.sent[0].text, "Проблема в плеере\n\nНе играет\n\nКонтакт: @friend\n\n———\n0.12.77");
  assert.equal(s.sent[0].parse_mode, undefined);
  assert.equal(s.store.get("owner"), "7");
});

test("после настройки чужой Start владельца не меняет", async () => {
  const s = setup({ updates: [{ message: { chat: { id: 666, type: "private" } } }] });
  s.store.set("owner", "7");
  await s.post({ text: "a" });
  assert.equal(s.sent[0].chat_id, "7");
});

test("пустое, битое, слишком частое, не POST — отказ, боту ничего", async () => {
  let s = setup();
  assert.equal((await s.post({ text: "  " })).status, 400);
  assert.equal((await s.post("не json")).status, 400);
  assert.equal((await s.post("null")).status, 400);
  assert.equal((await worker.fetch(new Request("https://x/"), s.env)).status, 405);
  assert.equal(s.sent.length, 0);
  s = setup({ allowed: false });
  assert.equal((await s.post({ text: "a" })).status, 429);
  s = setup();
  s.store.set("count:" + new Date().toISOString().slice(0, 10), "200");
  assert.equal((await s.post({ text: "a" })).status, 429);
});

test("длинный текст обрезается, сбой Telegram не выдаёт ключ", async () => {
  let s = setup();
  await s.post({ text: "я".repeat(5000) });
  assert.ok(s.sent[0].text.length < 2100);
  s = setup({ ok: false });
  const answer = await s.post({ text: "a" });
  assert.equal(answer.status, 502);
  assert.ok(!(await answer.text()).includes("SECRET"));
  s = setup({ updates: [] });
  assert.equal((await s.post({ text: "a" })).status, 503);
});
