/**
 * Mini App API for the research bot. Two rules decide everything here:
 *   1. Nothing the screen says about itself is trusted. The customer's identity comes only from a Telegram
 *      initData string verified here, on the server, with the bot token (HMAC-SHA256), and it must be fresh.
 *   2. Every read and write is keyed by the user id inside that verified initData. No id ever travels in the URL,
 *      so no request can name somebody else's data.
 */
const enc = new TextEncoder();

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...extra },
  });
}

async function hmac(keyBytes, msgBytes) {
  const key = await crypto.subtle.importKey("raw", keyBytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, msgBytes));
}
const toHex = (b) => [...b].map((x) => x.toString(16).padStart(2, "0")).join("");

/** Telegram WebApp initData -> the verified user, or null. Spec: secret = HMAC("WebAppData", bot_token). */
export async function verifyInitData(initData, botToken, nowSec = Math.floor(Date.now() / 1000), maxAgeSec = 86400) {
  if (!initData || !botToken) return null;
  const params = new URLSearchParams(initData);
  const hash = params.get("hash");
  if (!hash) return null;
  params.delete("hash");
  const dcs = [...params.entries()].map(([k, v]) => `${k}=${v}`).sort().join("\n");
  const secret = await hmac(enc.encode("WebAppData"), enc.encode(botToken));
  const want = toHex(await hmac(secret, enc.encode(dcs)));
  if (want.length !== hash.length) return null;
  let diff = 0;                                  // constant-time compare, no early exit
  for (let i = 0; i < want.length; i++) diff |= want.charCodeAt(i) ^ hash.charCodeAt(i);
  if (diff !== 0) return null;
  const authDate = Number(params.get("auth_date") || 0);
  if (!authDate || Math.abs(nowSec - authDate) > maxAgeSec) return null;
  let user;
  try { user = JSON.parse(params.get("user") || "null"); } catch { return null; }
  if (!user || typeof user.id !== "number") return null;
  return user;
}

async function ghGet(env, path) {
  const repo = env.STORE_REPO, branch = env.STORE_BRANCH || "main";
  const r = await fetch(`https://api.github.com/repos/${repo}/contents/${path}?ref=${encodeURIComponent(branch)}`, {
    headers: { authorization: `Bearer ${env.STORE_TOKEN}`, accept: "application/vnd.github+json", "user-agent": "rab-mini" },
  });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`store read ${r.status}`);
  const j = await r.json();
  const bin = Uint8Array.from(atob((j.content || "").replace(/\n/g, "")), (c) => c.charCodeAt(0));
  return { text: new TextDecoder().decode(bin), sha: j.sha };
}

/** Store raw bytes: the caller already holds base64, so it goes in as-is. Re-encoding a base64 string would save the
 *  text of the file instead of the file itself. */
async function ghPutB64(env, path, b64, message) {
  const repo = env.STORE_REPO, branch = env.STORE_BRANCH || "main";
  const existing = await ghGet(env, path);
  const body = { message, content: b64, branch };
  if (existing) body.sha = existing.sha;
  const r = await fetch(`https://api.github.com/repos/${repo}/contents/${path}`, {
    method: "PUT",
    headers: { authorization: `Bearer ${env.STORE_TOKEN}`, accept: "application/vnd.github+json",
               "content-type": "application/json", "user-agent": "rab-mini" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`store write ${r.status}`);
  return true;
}

async function ghPut(env, path, text, message) {
  const repo = env.STORE_REPO, branch = env.STORE_BRANCH || "main";
  const existing = await ghGet(env, path);
  const body = { message, content: btoa(unescape(encodeURIComponent(text))), branch };
  if (existing) body.sha = existing.sha;
  const r = await fetch(`https://api.github.com/repos/${repo}/contents/${path}`, {
    method: "PUT",
    headers: { authorization: `Bearer ${env.STORE_TOKEN}`, accept: "application/vnd.github+json",
               "content-type": "application/json", "user-agent": "rab-mini" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(`store write ${r.status}`);
  return true;
}

const ALLOWED = [".pdf", ".docx", ".doc", ".pptx", ".txt", ".jpg", ".jpeg", ".png"];
const MAX_BYTES = () => 20 * 1024 * 1024;

/** A refusal the customer can read, in his own words, before anything is uploaded. */
function uploadRefusal(name, size) {
  const lower = String(name || "").toLowerCase();
  const ext = lower.slice(lower.lastIndexOf("."));
  if (!name) return "محتاج تختار ملف الأول.";
  if (!ALLOWED.includes(ext)) return "الصيغة دي مش مدعومة. الصيغ المسموحة: PDF, Word, PowerPoint, صور, نص.";
  if (!size || size <= 0) return "الملف فاضي أو مش مقروء.";
  if (size > MAX_BYTES()) return "الملف أكبر من ٢٠ ميجا. قسّمه أو ابعته في البوت.";
  return null;
}

async function api(request, env, url) {
  const path = url.pathname;
  if (path === "/v1/health") return json({ v: env.API_VERSION || "1" });

  const user = await verifyInitData(request.headers.get("x-init-data") || "", env.BOT_TOKEN);
  if (!user) return json({ error: "auth", message: "الجلسة مش متأكدة. افتح الشاشة من جوه البوت تاني." }, 401);

  if (path === "/v1/orders" && request.method === "GET") {
    const f = await ghGet(env, `orders/${user.id}.json`);
    const data = f ? JSON.parse(f.text) : { orders: [] };
    return json({ user_id: user.id, orders: Array.isArray(data.orders) ? data.orders : [] });
  }

  if (path === "/v1/upload" && request.method === "POST") {
    const body = await request.json().catch(() => null);
    if (!body) return json({ error: "bad", message: "الطلب مش مفهوم." }, 400);
    // A file with no order is a file nobody is waiting for: it must name an order this customer actually has.
    const snap = await ghGet(env, `orders/${user.id}.json`);
    const mine = snap ? (JSON.parse(snap.text).orders || []) : [];
    if (!body.order_id || !mine.some((o) => String(o.id) === String(body.order_id)))
      return json({ error: "no_order", message: "الملف لازم يكون مربوط بطلب من طلباتك." }, 400);
    const refusal = uploadRefusal(body.name, body.size);
    if (refusal) return json({ error: "refused", message: refusal }, 400);
    const safe = String(body.name).replace(/[^\w.\u0600-\u06FF-]+/g, "_").slice(-80);
    const key = `uploads/${user.id}/${body.order_id}/${Date.now()}-${safe}`;
    await ghPutB64(env, key, String(body.data_b64 || ""), `upload from mini app: ${safe}`);
    return json({ ok: true, path: key, message: "الملف وصل. هتلاقيه في البوت على طول." });
  }

  return json({ error: "not_found" }, 404);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/v1/")) {
      try {
        return await api(request, env, url);
      } catch (e) {
        return json({ error: "unavailable", message: "مش قادر أوصل دلوقتي. جرّب من البوت." }, 503);
      }
    }
    return env.ASSETS.fetch(request);          // the static screen, at /v1/index.html style paths
  },
};
