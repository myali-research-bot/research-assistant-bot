# -*- coding: utf-8 -*-
"""لوحة الطلبات للميني آب: كتابة واحدة على تغيّر فعلي في KV، ورابط موقّع بصلاحية ساعة، ومابيتكسرش الطلب لو الكتابة فشلت."""
import os, sys, json, tempfile, time, re, hmac, hashlib

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["DEB_WIN"] = "0"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)), {"ok": True, "result": {"message_id": len(OUT)}})[1]
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False
C = 777
URL, SECRET, ACC, NS, CFTOK = "https://rab-mini.example.workers.dev", "s" * 40, "acc123", "ns123", "c" * 40

CFG = {"url": URL, "secret": SECRET, "cf_account": ACC, "cf_kv": NS, "cf_token": CFTOK}
writes, posts = [], []
def cfg_get(d):
    return lambda p, default=None: (d if p == "config/miniapp.json" else (default if default is not None else {}))
def setcfg(d):
    """Set the Mini App config and drop the two-minute cache, so a test sees the new value at once."""
    bot.store.get = cfg_get(d)
    bot._MINIAPP_CACHE[:] = [0.0, False, None]
setcfg(CFG)
bot.store.put = lambda p, d: (writes.append((p, d)), True)[1]

class R:
    ok = True; status_code = 200
bot.requests.post = lambda url, **kw: (posts.append((url, kw)), R())[1]

bot._order_note(C, "o1", "🌐 ترجمة", "running")
chk("a state change sends the board once", len(posts) == 1, posts)
url, kw = posts[-1]
chk("to the worker's snapshot path", url == URL + "/v1/snapshot", url)
chk("with the shared secret in the header", kw["headers"]["authorization"] == "Bearer " + SECRET, kw["headers"])
chk("and the customer's id in the body", kw["json"]["user_id"] == C, kw["json"])
row = kw["json"]["orders"][-1]
chk("the row carries only state, service, time and reason", set(row) == {"id", "service", "state", "updated", "why"}, row)
chk("nothing about the store is written for this", not writes, writes)

bot._order_note(C, "o1", "🌐 ترجمة", "running")
chk("the same state again sends nothing", len(posts) == 1, len(posts))
bot._order_note(C, "o1", "🌐 ترجمة", "failed", reason="المزوّد بطيء في الرد")
chk("a real transition sends again", len(posts) == 2, len(posts))
chk("with its reason", posts[-1][1]["json"]["orders"][-1]["why"].startswith("المزوّد"), posts[-1][1])
bot._order_note(C, "o1", "✍️ إعادة صياغة", "failed", reason="المزوّد بطيء في الرد")
chk("a changed service alone is a change too", len(posts) == 3, len(posts))

for i in range(15):
    bot._order_note(C, "k%d" % i, "خدمة", "done")
body = posts[-1][1]["json"]
chk("only the last ten orders are kept", len(body["orders"]) <= 10, len(body["orders"]))
chk("and the board stays under four kilobytes",
    len(json.dumps(body, ensure_ascii=False).encode("utf-8")) <= bot.SNAP_MAX_BYTES,
    len(json.dumps(body, ensure_ascii=False).encode("utf-8")))

bot.requests.post = lambda url, **kw: (_ for _ in ()).throw(IOError("worker down"))
OUT.clear()
try:
    bot._order_note(C, "o9", "🌐 ترجمة", "done")
    ok = True
except Exception:
    ok = False
chk("a worker that is down never breaks the order", ok, "raised")
chk("and the order card still reached the customer", any(k.get("text") for m, k in OUT), OUT)

class Boom:
    ok = False; status_code = 403
bot.requests.post = lambda url, **kw: (posts.append((url, kw)), Boom())[1]
OUT.clear()
try:
    bot._order_note(C, "o10", "🌐 ترجمة", "review")
    ok2 = True
except Exception:
    ok2 = False
chk("a refused snapshot (403) never breaks the order either", ok2, "raised")

setcfg(None)
posts.clear()
bot._order_note(C, "o11", "🌐 ترجمة", "running")
chk("with no Mini App set up nothing is sent", not posts, posts)

setcfg(CFG)
posts.clear()
bot._order_note(-1001234, "o13", "🌐 ترجمة", "running")
chk("a group chat gets no board of its own", not posts, posts)

# --- the signed link ---------------------------------------------------------------------------------------
def link_for(cid):
    return bot._miniapp_link(cid)

link = link_for(C)
chk("the link is the screen's url with one token", link.startswith(URL + "/?t="), link)
tok = link.split("?t=", 1)[1]
uid_s, exp_s, sig = tok.split(".")
chk("the token is <user_id>.<exp>.<sig>", uid_s == str(C) and exp_s.isdigit() and len(sig) == 64, tok[:20])
now = int(time.time())
chk("and it lasts an hour", now + 3500 < int(exp_s) < now + 3700, int(exp_s) - now)
want = hmac.new(SECRET.encode("utf-8"), ("%s.%s" % (uid_s, exp_s)).encode("utf-8"), hashlib.sha256).hexdigest()
chk("its signature is the shared secret over both parts", sig == want, sig[:8])
chk("another customer gets another token", link_for(888).split("?t=")[1] != tok, "")
chk("and it carries no other id or secret", SECRET not in link and "?" not in tok, "")

EMOJI = re.compile("[\\U0001F300-\\U0001FAFF\\u2600-\\u27BF\\u2B00-\\u2BFF\\u2190-\\u21FF]")
for k, lab in {k: v[0] for k, v in getattr(bot, "OTHER", {}).items()}.items():
    chk("service title %s opens with a real emoji" % k, bool(EMOJI.match(str(lab).strip())), lab)
for k, lab in getattr(bot, "TYPES", {}).items():
    chk("research type %s opens with a real emoji" % k, bool(EMOJI.match(str(lab).strip())), lab)

# --- the way into the full screen, from the orders screen only ---------------------------------------------
def kb_last(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            try: return json.loads(k["reply_markup"])["inline_keyboard"]
            except Exception: return []
    return []

def wa(cid):
    for r in kb_last(cid):
        for b in r:
            if isinstance(b, dict) and b.get("web_app"): return b
    return None

setcfg(CFG)
OUT.clear(); bot.orders_screen(C)
b = wa(C)
chk("with the Mini App set up, the orders screen offers the full screen", bool(b), kb_last(C))
chk("as a Mini App button with the signed link", str(b.get("web_app", {}).get("url", "")).startswith(URL + "/?t="), b)
chk("with its own emoji", str(b.get("text", "")).startswith("🖥"), b)

setcfg(None)
OUT.clear(); bot.orders_screen(C)
chk("with no Mini App set up, no such button appears", wa(C) is None, kb_last(C))
chk("and the orders screen keeps exactly its own buttons",
    all(isinstance(x, dict) and "callback_data" in x for r in kb_last(C) for x in r), kb_last(C))
chk("which on an empty board is the menu alone", [x["callback_data"] for r in kb_last(C) for x in r] == ["m:menu"],
    kb_last(C))
chk("and every row is a row of buttons, not a button passed as a row",
    all(isinstance(r, list) for r in kb_last(C)), kb_last(C))

# the screen itself: no upload, and no bot token anywhere near it. It ships with the worker branch, so on a tree
# that only carries the bot it is not here; say so out loud instead of passing quietly.
_screen = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "index.html")
if not os.path.exists(_screen):
    print("SKIP the screen checks: web/index.html ships with the worker branch")
    html = None
else:
    html = open(_screen, encoding="utf-8").read()
if html is not None: chk("the screen has no upload button", "ارفع ملف" not in html, "")
if html is not None: chk("and no upload path", "/upload" not in html, "")
if html is not None: chk("and no bot token or initData", "initData" not in html and "BOT_TOKEN" not in html, "")
if html is not None: chk("it sends the signed token and nothing else", 'x-token' in html and "?t=" not in html.split("const TOKEN")[0][-200:], "")
if html is not None: chk("and it clears the token out of the address bar", "replaceState" in html, "")
if html is not None: chk("an expired link gets its own message, not an empty screen",
    'r.status === 401' in html and "انتهت صلاحيته" in html and "افتح البوت" in html, "")
if html is not None: chk("and that message is not the offline card", html.index("انتهت صلاحيته") > html.index('id="offline"'), "")

# the security check, case by case: a missing or unusable secret must mean no token at all, never a token signed
# with an empty key
for label, bad in (("no file at all", None),
                   ("an empty secret", {"url": URL, "secret": ""}),
                   ("a secret of three letters", {"url": URL, "secret": "abc"}),
                   ("no url", {"secret": SECRET}),
                   ("a url that is not https", {"url": "http://rab-mini.example", "secret": SECRET}),
                   ("a url that is not a url", {"url": "rab-mini", "secret": SECRET})):
    setcfg(bad)
    posts.clear(); OUT.clear()
    bot._order_note(C, "z1", "🌐 ترجمة", "running")
    bot.orders_screen(C)
    chk("with %s: no link, no snapshot, no button" % label,
        bot._miniapp_link(C) is None and bot._miniapp_btn(C) is None and not posts and wa(C) is None,
        (bot._miniapp_link(C), len(posts), wa(C)))

# the config is read once per window, not once per order stage: that is the whole point of the cache
reads = []
def counting_get(d):
    inner = cfg_get(d)
    def g(p, default=None):
        reads.append(p)
        return inner(p, default)
    return g
bot.store.get = counting_get(CFG); bot._MINIAPP_CACHE[:] = [0.0, False, None]
reads.clear()
for _i in range(5): bot._miniapp_link(C)
chk("five links in one window cost one store read", len(reads) == 1, len(reads))
reads.clear()
bot._MINIAPP_CACHE[0] -= 121
bot._miniapp_link(C)
chk("and the next window reads again", len(reads) == 1, len(reads))

print("ALL PASS", n)
