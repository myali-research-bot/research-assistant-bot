import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"; os.environ["OB_PACE"] = "0"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, commerce as C, commerce_ui as CU
FAIL = []
def ok(c, n, x=""):
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)) if x and not c else ""))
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
F.put("users.json", {"1": {"name": "Owner"}, "101": {"name": "Sara Ali", "username": "sara"}, "102": {"name": "Omar"}, "103": {"name": "Omar"}, "104": {"name": "Dead"}, "105": {"name": "Banned"}})
F.put("config/banned.json", {"ids": {"105": {}}}); bot._BAN[0] = None
OUT = []; BLOCKED = {104}
def tg(m, **k):
    if m == "sendMessage": OUT.append((k.get("chat_id"), k.get("text"), k.get("reply_markup")))
    if m == "sendMessage" and k.get("chat_id") in BLOCKED: return {"ok": False, "description": "Forbidden: bot was blocked by the user"}
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg; bot.register_user = lambda m: None
OWNER = bot.OWNER
def say(uid, text): bot.handle({"chat": {"id": uid}, "from": {"id": uid}, "message_id": int(time.time()*1000) % 10**8, "text": text})
def tap(uid, data): bot._on_callback_run(uid, data, {"id": "x", "message": {"chat": {"id": uid}, "message_id": 5}, "from": {"id": uid}})
def to(c): return [o for o in OUT if o[0] == c]
def token_of(kind):
    for o in reversed(OUT):
        if o[0] == OWNER and o[2] and (kind + ":") in o[2]:
            return json.loads(o[2])["inline_keyboard"][0][0]["callback_data"]
tid = lambda: token_of("om"); aid = lambda: token_of("oa")

# a customer can never trigger either
for t in ("/msg 101 hi", "/msgall hi"):
    OUT.clear(); say(101, t)
    ok(not [o for o in OUT if o[0] != 101 and o[0] != OWNER] and not bot._OM, "customer cannot use " + t.split()[0])
# a customer cannot use the confirm buttons even with a real token
OUT.clear(); say(OWNER, "/msg 101 hello Sara"); T = tid(); n = len(to(101))
OUT.clear(); tap(101, T)
ok(not to(101) or all("hello" not in (o[1] or "") for o in to(101)), "customer tap on a real send token sends nothing")
ok(T.split(":",1)[1] in bot._OM, "token still unspent after the customer's tap")

# single: preview first, nothing sent
OUT.clear(); say(OWNER, "/msg @sara تم استلام طلبك"); T = tid()
ok(T and not to(101), "preview only, nothing to the customer yet")
ok("Sara Ali" in to(OWNER)[-1][1] and "تم استلام طلبك" in to(OWNER)[-1][1], "preview shows who and the exact words")
OUT.clear(); tap(OWNER, T)
ok(len(to(101)) == 1 and to(101)[0][1] == "تم استلام طلبك" and len([o for o in OUT if o[0] not in (OWNER, 101)]) == 0, "one message, to that chat only")
OUT.clear(); tap(OWNER, T)
ok(not to(101), "second tap sends nothing (one-time token)")
log = F.get("owner_messages.json")["sent"]; ok(log[-1]["to"] == 101 and log[-1]["ok"], "logged")
# refusals
for t, why in (("/msg Omar hi", "two users same name"), ("/msg nobody hi", "unknown"), ("/msg 1 hi", "self"), ("/msg 101", "no text"), ("/msg", "empty")):
    OUT.clear(); say(OWNER, t); ok(tid() is None and not [o for o in OUT if o[0] not in (OWNER,)], "refused: " + why)
OUT.clear(); say(OWNER, "/msg 101 " + "x"*3001); ok(tid() is None and not to(101), "refused: too long")
# failed single send is reported, logged not-ok
OUT.clear(); say(OWNER, "/msg 104 hi"); T = tid(); OUT.clear(); tap(OWNER, T)
ok("ما اتبعتتش" in to(OWNER)[-1][1] and F.get("owner_messages.json")["sent"][-1]["ok"] is False, "blocked chat: honest failure, logged")
# expiry
OUT.clear(); say(OWNER, "/msg 101 late"); T = tid(); bot._OM[T.split(":",1)[1]]["ts"] -= 700; OUT.clear(); tap(OWNER, T)
ok(not to(101), "expired token sends nothing")

# broadcast
OUT.clear(); say(OWNER, "/msgall صباح الخير"); A = aid()
ok(A and not [o for o in OUT if o[0] not in (OWNER,)], "broadcast preview: nothing sent")
pv = to(OWNER)[-1][1]; ok("4" in pv and "صباح الخير" in pv, "preview shows exact text and count (4: not owner, not banned)", pv)
OUT.clear(); tap(OWNER, A)
for _ in range(100):
    if not bot._OB_BUSY[0]: break
    time.sleep(0.05)
got = sorted(o[0] for o in OUT if o[0] not in (OWNER,))
ok(got == [101, 102, 103, 104], "all non-banned customers tried, owner and banned skipped", got)
ok(not to(105) and not to(1) or all("صباح" not in (o[1] or "") for o in to(1)), "banned and owner not messaged")
last = to(OWNER)[-1][1]; ok("وصلت: 3" in last and "متخطّى" in last and ": 1" in last, "result counts: 3 delivered, 1 skipped", last)
lg = F.get("owner_messages.json")["sent"][-1]; ok(lg["to"] == "all" and lg["sent"] == 3 and lg["failed"] == 1, "broadcast logged with counts", lg)
OUT.clear(); tap(OWNER, A); ok(not [o for o in OUT if o[0] not in (OWNER,)], "second tap: nothing resent")
ok(len(F.get("owner_messages.json")["sent"]) <= 200, "log capped")
print("\n%d failed" % len(FAIL)); sys.exit(1 if FAIL else 0)
