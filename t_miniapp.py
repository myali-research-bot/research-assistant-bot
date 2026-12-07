# -*- coding: utf-8 -*-
"""لقطة حالة الطلبات للميني آب: كتابة واحدة، صغيرة، ومابتكسرش الطلب لو فشلت.

What this suite protects: the snapshot the Mini App reads carries a state, a service, a time and a reason and nothing
else; it is keyed by the customer; it is written only when a state really changes; and a store that refuses the write
never stops the customer's order.
"""
import os, sys, json, tempfile, time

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

writes = []
bot.store.put = lambda p, d: (writes.append((p, json.loads(json.dumps(d)))), True)[1]
bot.store.get = lambda p, default=None: ({} if not writes else writes[-1][1]) if p == "orders/%s.json" % C else (default if default is not None else {})

bot._order_note(C, "o1", "🌐 ترجمة", "running")
chk("a state change writes a snapshot", len(writes) == 1, writes)
p, d = writes[-1]
chk("the snapshot is keyed by the customer", p == "orders/%s.json" % C, p)
row = d["orders"][-1]
chk("it carries only state, service, time and reason", set(row) == {"id", "service", "state", "updated", "why"}, row)
chk("the state is the real one", row["state"] == "running", row)
chk("it carries no file content and no customer text", "text" not in json.dumps(d) and "body" not in json.dumps(d), d)

bot._order_note(C, "o1", "🌐 ترجمة", "running")
chk("the same state again writes nothing", len(writes) == 1, len(writes))

bot._order_note(C, "o1", "🌐 ترجمة", "failed", reason="المزوّد بطيء في الرد")
chk("a real transition writes again", len(writes) == 2, len(writes))
chk("with its reason", writes[-1][1]["orders"][-1]["why"].startswith("المزوّد"), writes[-1][1])

for i in range(15):
    bot._order_note(C, "k%d" % i, "خدمة", "done")
chk("only the last ten orders are kept", len(writes[-1][1]["orders"]) <= 10, len(writes[-1][1]["orders"]))
chk("and the snapshot stays small", len(json.dumps(writes[-1][1], ensure_ascii=False).encode()) <= bot.SNAP_MAX_BYTES,
    len(json.dumps(writes[-1][1], ensure_ascii=False).encode()))

bot.store.put = lambda p, d: (_ for _ in ()).throw(IOError("store down"))
OUT.clear()
try:
    bot._order_note(C, "o9", "🌐 ترجمة", "done")
    ok = True
except Exception:
    ok = False
chk("a store that refuses the write never breaks the order", ok, "raised")
chk("and the order card still reached the customer", any(k.get("text") for m, k in OUT), OUT)

# the service titles the screen shows must open with a real emoji, not a stray character
import re
# pictographs, dingbats and the arrow blocks are the ranges the bot's own labels use
EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2190-\u21FF]")
titles = {k: v[0] for k, v in getattr(bot, "OTHER", {}).items()}
for k, lab in titles.items():
    chk("service title %s opens with a real emoji" % k, bool(EMOJI.match(str(lab).strip())), lab)
for k, lab in getattr(bot, "TYPES", {}).items():
    chk("research type %s opens with a real emoji" % k, bool(EMOJI.match(str(lab).strip())), lab)

print("ALL PASS", n)
