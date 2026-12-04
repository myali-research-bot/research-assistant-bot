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
def btn(kind):
    for o in reversed(OUT):
        if o[0] == OWNER and o[2] and (kind + ":") in o[2]:
            return json.loads(o[2])["inline_keyboard"][0][0]["callback_data"]
if not hasattr(bot, "OWNER_KB"):
    print("FAIL  the owner buttons do not exist on this build")
    sys.exit(1)
OM = bot.OWNER_KB[0]

# 1. the keyboard itself
owner_kb = json.loads(bot.kb_main(OWNER)); cust_kb = json.loads(bot.kb_main(101))
otexts = [b["text"] for row in owner_kb["keyboard"] for b in row]
ctexts = [b["text"] for row in cust_kb["keyboard"] for b in row]
ok(all(t in otexts for t in OM), "owner keyboard carries the three owner buttons", otexts)
ok(not any(t in ctexts for t in OM), "customer keyboard carries none of them", ctexts)
ok(all(t in ctexts for row in bot.KB_ROWS for t in row), "customer keyboard keeps every button it had")

# 2. a customer never gets the owner row, even on first attach
OUT.clear(); bot._kb_ensure(101)
ok(not any(t in (to(101)[-1][2] or "") for t in OM), "the keyboard message sent to a customer has no owner row", to(101)[-1][2])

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
for cb in ("omsg:all", "omsg:one"):
    OUT.clear(); tap(101, cb)
    ok(not to(101) or "رسالة لمين" not in last(101), "customer callback refused: " + cb)
    ok((bot.state.get(101) or {}).get("await") not in ("omwho", "omtext:all"), "customer callback set no owner state: " + cb)

# 5. the owner's three buttons
OUT.clear(); r = bot.kb_press(OWNER, OM[1])
a = last(OWNER)
ok(r is True and "📊 التحليل" in a, "analytics button opens the screen", a)
ok("المستخدمين: ٣" in a and "الإيرادات: ١٥٠" in a and "شغل منفذ: ٤" in a, "analytics shows users, revenue and jobs", a)
ok("الراوتر" in a, "analytics shows router counts", a)
ok("Sara" not in a and "@sara" not in a, "analytics carries no names", a)
OUT.clear(); r = bot.kb_press(OWNER, OM[2])
ok(r is True and "إضافة نقاط" in last(OWNER), "points button opens the existing grant panel", last(OWNER))
OUT.clear(); r = bot.kb_press(OWNER, OM[0])
ok(r is True and "رسالة لمين" in last(OWNER), "message button opens the message menu", last(OWNER))

# 6. message to all through the button, with the preview and the confirm
OUT.clear(); tap(OWNER, "omsg:all")
ok("اكتب نص الرسالة" in last(OWNER), "all: it asks for the text", last(OWNER))
OUT.clear(); say(OWNER, "صباح الخير")
pv = last(OWNER); A = btn("oa")
ok(A and "عدد المستلمين" in pv and "صباح الخير" in pv and not [o for o in OUT if o[0] not in (OWNER,)], "all: preview shows count and text, nothing sent yet", pv)
OUT.clear(); tap(OWNER, A)
for _ in range(100):
    if not bot._OB_BUSY[0]: break
    time.sleep(0.05)
ok(sorted(o[0] for o in OUT if o[0] != OWNER) == [101, 102], "all: both customers got it", [o[0] for o in OUT])

# 7. message to one customer through the button
OUT.clear(); tap(OWNER, "omsg:one"); ok("رقم المستخدم" in last(OWNER), "one: it asks who", last(OWNER))
OUT.clear(); say(OWNER, "sara"); ok("اكتب نص الرسالة" in last(OWNER) and "Sara Ali" in last(OWNER), "one: resolved the name and asks for the text", last(OWNER))
OUT.clear(); say(OWNER, "طلبك خلص"); T = btn("om")
ok(T and "Sara Ali" in last(OWNER) and not to(101), "one: preview shows who and the text, nothing sent yet", last(OWNER))
OUT.clear(); tap(OWNER, T)
ok(len(to(101)) == 1 and to(101)[0][1] == "طلبك خلص" and not to(102), "one: exactly one message, to that customer only")
OUT.clear(); tap(OWNER, T); ok(not to(101), "one: second tap sends nothing")

# 8. a bad pick never sends anything
OUT.clear(); tap(OWNER, "omsg:one"); OUT.clear(); say(OWNER, "nobody")
ok("ملقيتش" in last(OWNER) and not btn("om") and not to(101), "one: unknown name refused, no preview", last(OWNER))
OUT.clear(); say(OWNER, str(OWNER)); ok("حسابك" in last(OWNER) and not btn("om"), "one: the owner himself refused", last(OWNER))
bot.state.pop(OWNER, None)

print("\n%d failed" % len(FAIL))
sys.exit(1 if FAIL else 0)
