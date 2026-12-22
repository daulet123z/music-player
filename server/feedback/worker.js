/**
 * Посредник между плеером и Telegram-ботом (Cloudflare Worker).
 *
 * Плеер — открытый: ключ бота из APK достал бы кто угодно. Поэтому ключ лежит
 * только здесь, секретом Cloudflare (BOT_TOKEN), а плеер умеет одно: прислать
 * сообщение. Кому пересылать, бот узнаёт сам: владелец — первый, кто нажал
 * Start до первого сообщения; дальше адрес хранится в STORE и не меняется.
 * IP отправителя никуда не пишем и не пересылаем — только ограничиваем частоту.
 */
const LIMITS = { text: 2000, contact: 200, info: 1500 };
const PER_DAY = 200; // всего за сутки: столько настоящих жалоб не бывает, это уже спам

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return reply(405, "Только POST");
    const ip = request.headers.get("CF-Connecting-IP") || "?";
    if (!(await env.LIMITER.limit({ key: ip })).success) return reply(429, "Слишком часто. Подожди минуту");

    if (Number(request.headers.get("Content-Length") || 0) > 20000) return reply(413, "Слишком длинное сообщение");
    let data;
    try { data = await request.json(); } catch { return reply(400, "Не разобрал сообщение"); }
    const [text, contact, info] = ["text", "contact", "info"].map((k) => clean(data?.[k], LIMITS[k]));
    if (!text) return reply(400, "Напиши, что случилось");

    const day = "count:" + new Date().toISOString().slice(0, 10);
    const count = Number(await env.STORE.get(day)) || 0;
    if (count >= PER_DAY) return reply(429, "Сегодня сообщений слишком много. Попробуй завтра");

    try {
      const owner = await findOwner(env);
      if (!owner) return reply(503, "Бот ещё не настроен");
      // Без parse_mode: чужой текст — просто текст, без разметки и скрытых ссылок.
      await telegram(env, "sendMessage", {
        chat_id: owner,
        text: ["Проблема в плеере", text, contact && "Контакт: " + contact, info && "———\n" + info].filter(Boolean).join("\n\n"),
        link_preview_options: { is_disabled: true },
      });
    } catch (err) {
      console.log(String(err.message)); // в тексте ошибки ключа нет, см. telegram()
      return reply(502, "Не получилось отправить. Попробуй позже");
    }
    await env.STORE.put(day, String(count + 1), { expirationTtl: 2 * 86400 });
    return reply(200);
  },
};

function clean(value, limit) {
  return typeof value === "string" ? value.replace(/\r/g, "").trim().slice(0, limit) : "";
}

function reply(status, error) {
  return Response.json(error ? { ok: false, error } : { ok: true }, { status });
}

async function findOwner(env) {
  const saved = await env.STORE.get("owner");
  if (saved) return saved;
  const updates = await telegram(env, "getUpdates", { allowed_updates: ["message"] });
  const chat = updates.map((u) => u.message?.chat).find((c) => c?.type === "private");
  if (!chat) return null;
  await env.STORE.put("owner", String(chat.id));
  return String(chat.id);
}

async function telegram(env, method, body) {
  const answer = await fetch(`https://api.telegram.org/bot${env.BOT_TOKEN}/${method}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await answer.json().catch(() => ({}));
  if (!data.ok) throw new Error(`Telegram ${method}: ${answer.status} ${data.description || ""}`);
  return data.result;
}
