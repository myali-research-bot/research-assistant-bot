/**
 * Mini App API for the research bot. The rules, in order:
 *
 *   1. No bot token lives here, and no token to any repository. The bot opens the screen with
 *      ?t=<user_id>.<exp>.<hmac>, signed with the shared secret and good for one hour. The customer's id comes out of
 *      that signature and from nowhere else: no id in the body, none in the path, none to fall back on.
 *   2. A missing, wrong or expired signature is refused before anything is read.
 *   3. The routes are written down here and there are no others: GET /v1/health (public, the build fingerprint),
 *      GET /v1/orders (one customer's own board), and POST /v1/snapshot, which only the bot can reach: a shared
 *      secret in constant time, one closed key shape (orders:<id inside the snapshot>), a 24 KB body cap.
 *   4. Nothing a customer sends chooses a key. The one key read is orders:<id from the verified signature>.
 *   5. Storage is KV and only KV.
 */
const enc = new TextEncoder();

function json(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

async function hmacBytes(keyBytes, msgBytes) {
  const key = await crypto.subtle.importKey("raw", keyBytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await crypto.subtle.sign("HMAC", key, msgBytes));
}
const toHex = (b) => [...b].map((x) => x.toString(16).padStart(2, "0")).join("");

/** Constant-time comparison: the answer must not depend on where the two strings first differ. */
export function secretOk(given, expected) {
  const a = String(given || ""), b = String(expected || "");
  if (!b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < b.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

/** The link the bot opens: "<user_id>.<exp>.<hmac over the two>". Nothing else in it, nothing to parse loosely. */
export async function signToken(uid, exp, secret) {
  const uidS = String(Number(uid));
  if (!/^\d{1,20}$/.test(uidS)) throw new Error("a user id must be a number");
  const msg = `${uidS}.${Number(exp)}`;
  return `${msg}.${toHex(await hmacBytes(enc.encode(String(secret)), enc.encode(msg)))}`;
}

/** The verified user id, or null. No secret, no token, a bad shape, a wrong signature or a past expiry all give null. */
export async function verifyToken(token, secret, nowSec = Math.floor(Date.now() / 1000)) {
  if (!token || !secret) return null;
  const parts = String(token).split(".");
  if (parts.length !== 3) return null;
  const [uidS, expS, sig] = parts;
  if (!/^\d{1,20}$/.test(uidS) || !/^\d{1,12}$/.test(expS) || !/^[0-9a-f]{64}$/.test(sig)) return null;
  if (Number(expS) <= nowSec) return null;
  // the same canonical form the signer used, so "042" and "42" can never be two different customers
  const canon = String(Number(uidS));
  const want = toHex(await hmacBytes(enc.encode(String(secret)), enc.encode(`${canon}.${expS}`)));
  if (!secretOk(sig, want)) return null;
  return Number(canon);
}

const RESP_MAX = 24000, BODY_MAX = 24000, SNAP_MAX = 4000, KEEP = 10;

// Per-user guard on the one route a customer can reach. An isolate keeps its own counter, so the real ceiling is a
// little higher when traffic spreads across isolates; it still stops one looping screen from draining the account.
const RL = new Map();
function tooFast(uid, limit) {
  const now = Date.now(), win = 60000, k = String(uid);
  const hits = (RL.get(k) || []).filter((t) => now - t < win);
  hits.push(now);
  RL.set(k, hits);
  if (RL.size > 5000) for (const [kk, v] of RL) if (!v.length || now - v[v.length - 1] > win) RL.delete(kk);
  return hits.length > limit;
}
const SLOW = "بعّدت شوية عن الشاشة. استنى دقيقة وجرّب تاني.";

function cleanOrders(rows) {
  const out = [];
  for (const r of Array.isArray(rows) ? rows : []) {
    if (!r || typeof r !== "object") continue;
    out.push({ id: String(r.id || "").slice(0, 40), service: String(r.service || "").slice(0, 80),
               state: String(r.state || "").slice(0, 20), updated: String(r.updated || "").slice(0, 20),
               why: String(r.why || "").slice(0, 160) });
  }
  return out.slice(-KEEP);
}

/** The bot's own push. Secret first, then the size, then the one key shape this Worker is allowed to write. */
async function snapshot(request, env) {
  const given = (request.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!secretOk(given, env.SHARED_SECRET)) return json({ error: "forbidden" }, 403);
  const raw = await request.text();
  if (raw.length > BODY_MAX) return json({ error: "too_large", message: "اللقطة أكبر من الحد." }, 413);
  let body;
  try { body = JSON.parse(raw); } catch { return json({ error: "bad" }, 400); }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "bad" }, 400);
  const extra = Object.keys(body).filter((k) => k !== "user_id" && k !== "orders");
  if (extra.length) return json({ error: "bad_key", message: "مفتاح غير مسموح." }, 400);
  const uid = String(body.user_id == null ? "" : body.user_id).replace(/[^\w-]+/g, "").slice(0, 40);
  if (!/^[0-9]{1,40}$/.test(uid)) return json({ error: "bad", message: "اللقطة لازم تحمل رقم العميل." }, 400);
  if (tooFast("snap:" + uid, 30)) return json({ error: "rate", message: SLOW }, 429);
  const rows = cleanOrders(body.orders);
  let txt = JSON.stringify({ orders: rows });
  while (rows.length && txt.length > SNAP_MAX) { rows.shift(); txt = JSON.stringify({ orders: rows }); }
  await env.ORDERS.put(`orders:${uid}`, txt);
  return json({ ok: true, count: rows.length });
}

async function api(request, env, url) {
  const path = url.pathname;

  // public: what the reviewer reads to know which code is live
  if (path === "/v1/health") return json({ v: env.API_VERSION || "dev" });

  // the bot's own push: not reachable by a customer, and the only way a board is ever written
  if (path === "/v1/snapshot" && request.method === "POST") return snapshot(request, env);

  // the only route a customer reaches, and the id comes from the signature alone
  if (path === "/v1/orders" && request.method === "GET") {
    const uid = await verifyToken(request.headers.get("x-token") || "", env.SHARED_SECRET);
    if (uid === null) return json({ error: "auth", message: "الرابط ده انتهت صلاحيته. افتح الشاشة من البوت تاني." }, 401);
    if (tooFast(uid, 30)) return json({ error: "rate", message: SLOW }, 429);
    const raw = await env.ORDERS.get(`orders:${uid}`);
    if (raw && raw.length > RESP_MAX) return json({ user_id: uid, orders: [] });   // never hand out a huge body
    let data = { orders: [] };
    try { data = raw ? JSON.parse(raw) : data; } catch { data = { orders: [] }; }
    return json({ user_id: uid, orders: Array.isArray(data.orders) ? data.orders : [] });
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
    const res = await env.ASSETS.fetch(request);
    // The page carries the fingerprint it was built with, so a cached old screen can say so instead of quietly lying.
    // The stamp is written into the html here, by hand: this only runs because wrangler.toml asks for the worker to
    // run first on "/", otherwise the assets layer answers and no stamp is ever added.
    const ct = res.headers.get("content-type") || "";
    if (!ct.includes("text/html")) return res;
    const v = String(env.API_VERSION || "dev").replace(/[^A-Za-z0-9._-]/g, "");
    const html = await res.text();
    const stamped = html.includes("</head>")
      ? html.replace("</head>", `<meta name="app-version" content="${v}"></head>`)
      : html;
    const headers = new Headers(res.headers);
    headers.delete("content-length");
    headers.set("cache-control", "no-store");
    return new Response(stamped, { status: res.status, headers });
  },
};
