import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "100000001"; os.environ["OB_PACE"] = "0"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, llm, commerce as C, commerce_ui as CU
FAIL = []
def ok(c, n, x=""):
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)
class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d): s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return []
F = Fake(); C.S = F; CU.store = F; bot.store = F
F.put("users.json", {"100000001": {"name": "Owner"}, "101": {"name": "Sara Ali", "username": "sara"}, "102": {"name": "Omar"}})
F.put("config/banned.json", {"ids": {}}); bot._BAN[0] = None
CU._all_accounts = lambda: [{"key": "s101", "no": None, "role": "s", "name": "Sara Ali", "tg": 101, "username": "sara", "status": "active", "reg": None}]
CU._cust_stats = lambda key: {"topups": 2, "egp": 150, "jobs": 4}
CU.revenue = lambda now=None: {k: {"net": 150, "gross": 150, "refunds": 0, "n": 2} for k in ("today", "d30", "all")}
llm.ask = lambda *a, **k: ""
OUT = []
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"): OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg; bot.register_user = lambda m: None
OWNER = bot.OWNER
def say(uid, text): bot.handle({"chat": {"id": uid}, "from": {"id": uid}, "message_id": int(time.time() * 1000) % 10**8, "text": text})
def tap(uid, data): bot._on_callback_run(uid, data, {"id": "x", "message": {"chat": {"id": uid}, "message_id": 5}, "from": {"id": uid}})
def to(c): return [o for o in OUT if o[0] == c]
def last(c): return to(c)[-1][1] if to(c) else ""
def rows(c):
    """The buttons of the newest screen of that chat, as [(label, data)]."""
    for o in reversed(OUT):
        if o[0] == c and o[2]:
            return [(b["text"], b.get("callback_data")) for row in json.loads(o[2])["inline_keyboard"] for b in row]
    return []
def btn(kind):
    for o in reversed(OUT):
        if o[0] == OWNER and o[2] and (kind + ":") in o[2]:
            return json.loads(o[2])["inline_keyboard"][0][0]["callback_data"]
OM = (getattr(bot, "OWNER_KB", None) or [[]])[0]
if not OM:
    print("FAIL  the owner buttons do not exist on this build"); sys.exit(1)

# 1. the keyboard itself
owner_kb = json.loads(bot.kb_main(OWNER)); cust_kb = json.loads(bot.kb_main(101))
otexts = [b["text"] for row in owner_kb["keyboard"] for b in row]
ctexts = [b["text"] for row in cust_kb["keyboard"] for b in row]
ok(all(t in otexts for t in OM), "owner keyboard carries the three owner buttons", otexts)
ok(not any(t in ctexts for t in OM), "customer keyboard carries none of them", ctexts)
ok(all(t in ctexts for row in bot.KB_ROWS for t in row), "customer keyboard keeps every button it had")

# 2. a customer never gets the owner row, even on first attach
OUT.clear(); bot._kb_ensure(101)
ok(not any(t in (to(101)[-1][2] or "") for t in OM), "the keyboard message sent to a customer has no owner row")

# 3. the owner gets his keyboard once with the new row, then never again
F.put("kb/%d.json" % OWNER, {"v": 1}); bot.KB_SET.pop(OWNER, None)
OUT.clear(); bot._kb_ensure(OWNER)
ok(len(to(OWNER)) == 1 and all(t in (to(OWNER)[0][2] or "") for t in OM), "owner keyboard re-sent once with the new row")
OUT.clear(); bot._kb_ensure(OWNER); ok(not to(OWNER), "not sent a second time")
F.put("kb/101.json", {"v": 1}); bot.KB_SET.pop(101, None)
OUT.clear(); bot._kb_ensure(101); ok(not to(101), "a customer's existing keyboard is not re-sent")

# 4. a customer cannot press or type any of them
for t in OM:
    OUT.clear(); ok(bot.kb_press(101, t) is False, "customer press refused: " + t)
OUT.clear(); say(101, OM[1])
ok(not [o for o in OUT if o[0] == 101 and (o[1] or "").startswith("📊 التحليل")], "customer typing the analytics text opens no owner screen")
for cb in ("omsg:all", "omsg:next", "omsg:clear", "omsg:t:101", "omsg:p:1"):
    OUT.clear(); tap(101, cb)
    ok(not to(101) or "اضغط على الاسم" not in last(101), "customer callback refused: " + cb)
    ok((bot.state.get(101) or {}).get("await") != "omtext", "customer callback set no state: " + cb)

# 5. the owner's three buttons
OUT.clear(); r = bot.kb_press(OWNER, OM[1])
a = last(OWNER)
ok(r is True and "📊 التحليل" in a, "analytics button opens the screen", a)
ok("المستخدمين: ٣" in a and "الكل ١٥٠" in a and "شغل منفذ: ٤" in a, "analytics shows users, revenue and jobs", a.replace("\n", " | "))
ok("الراوتر" in a, "analytics shows router counts", a)
ok("Sara" not in a and "@sara" not in a, "analytics carries no names", a)
OUT.clear(); r = bot.kb_press(OWNER, OM[2])
ok(r is True and "إضافة نقاط" in last(OWNER), "points button opens the existing grant panel", last(OWNER))
OUT.clear(); r = bot.kb_press(OWNER, OM[0])
lbl = [b for b, _ in rows(OWNER)]
ok(r is True and "اضغط على الاسم" in last(OWNER) and any("Sara Ali" in b for b in lbl), "message button opens the picker with names", lbl)

print("\n%d failed" % len(FAIL))
sys.exit(1 if FAIL else 0)
