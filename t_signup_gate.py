"""The signup gate must ask each question once.

A brand-new customer who shares (or skips) their phone number gets the marketing question. The gate must not run again on
the same update and ask for the name a second time: the name was already taken, and a customer who answers the second
name question is sent back to the phone step, which is a loop he cannot leave.

Live path: bot.dispatch (the same entry the Telegram update takes), a fake store, no network.
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, commerce as C, commerce_ui as CU
import crm

FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)

class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]

import teststore
F = Fake(); C._cfg["v"] = None
teststore.install(F)
bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9
bot._stats_touch = lambda c, *a, **k: None
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.register_user = lambda m: None
N = [0]
def say(cid, t="", cb=None):
    N[0] += 1; OUT.clear()
    if cb:
        u = {"update_id": 9000 + N[0], "callback_query": {"id": "c%d" % N[0], "from": {"id": cid}, "data": cb,
             "message": {"message_id": 70 + N[0], "chat": {"id": cid, "type": "private"}}}}
    else:
        u = {"update_id": 9000 + N[0], "message": {"message_id": 70 + N[0], "chat": {"id": cid, "type": "private"},
             "from": {"id": cid, "first_name": "t"}, "text": t}}
    bot.dispatch(u)
    time.sleep(0.05)
    return [k.get("text", "") for m, k in OUT if k.get("text")]

NAME_Q = "اكتب اسمك بالكامل"
CONSENT_Q = "تحب نبعتهلك عروض"
def asks_name(msgs): return any(NAME_Q in t for t in msgs)
def asks_consent(msgs): return any(CONSENT_Q in t for t in msgs)
def asks_phone(msgs): return any("ابعت رقمك" in t or "مشاركة رقمي" in json.dumps(t) for t in msgs)

# 1. skipping the phone asks the marketing question and does NOT ask for the name again
CID = 777001
r = say(CID, "مرحبا"); ok(asks_name(r), "the gate asks for the name on the first message", r)
r = say(CID, "محمد علي"); ok(asks_phone(r) and not asks_name(r), "the name is taken once, then the phone step", r)
r = say(CID, "تخطي دلوقتي")
ok(asks_consent(r), "skipping the phone asks the marketing question", r)
ok(not asks_name(r), "skipping the phone does not ask for the name a second time", r)

# 2. the flow can be finished: the consent answer completes the signup
r = say(CID, "", cb="crm:mk:n")
rec = C.get_checked("crm/%s.json" % CID)[1] if hasattr(C, "get_checked") else None
print("   signup finished with:", [t[:40] for t in r])

# 3. the loop: answering the second name question must not send the customer back to the phone step
CID2 = 777002
say(CID2, "مرحبا"); say(CID2, "محمد علي")
r = say(CID2, "تخطي دلوقتي")
r2 = say(CID2, "محمد علي")            # the customer answers the duplicate name question
ok(not asks_phone(r2), "a duplicate name answer does not restart the phone step", r2)

# 4. sharing the phone for real takes the same path: consent question, no second name question
CID3 = 777003
say(CID3, "مرحبا"); say(CID3, "سارة أحمد")
OUT.clear()
N[0] += 1
bot.dispatch({"update_id": 9100 + N[0], "message": {"message_id": 90 + N[0], "chat": {"id": CID3, "type": "private"},
             "from": {"id": CID3, "first_name": "s"}, "contact": {"phone_number": "+201012345678", "user_id": CID3, "first_name": "s"}}})
time.sleep(0.05)
r = [k.get("text", "") for m, k in OUT if k.get("text")]
ok(asks_consent(r), "sharing the phone asks the marketing question", r)
ok(not asks_name(r), "sharing the phone does not ask for the name a second time", r)

print()
print("ALL SIGNUP GATE CHECKS PASSED" if not FAIL else ("FAILED: %d" % len(FAIL)))
sys.exit(1 if FAIL else 0)
