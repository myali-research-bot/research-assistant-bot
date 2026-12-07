# -*- coding: utf-8 -*-
"""A gift code typed while the signup is still asking its questions belongs to the code, never to a signup field.

Two chats go through the real bot dispatch (bot.handle), the real customer file (crm) and the real redemption
(promo): one presses «عندي كود» while it is on the name step, the other while it is on the phone step. In both the
code must be redeemed, the balance must go up by its value, and the signup must still be waiting for its own
answers afterwards - the code is never stored as the customer's name and the phone step keeps working.

No network, no model, no real store. Run: python3 testdata/t_code_signup.py
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot, crm, commerce as C, commerce_ui as CU

FAIL, N = [], [0]
def ok(c, name, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + name + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(name)


class Fake:
    """The private store: create() never overwrites, so a unique id really is unique."""
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def get_checked(s, p): return (True, json.loads(s.f[p]) if p in s.f else None)
    def get_text(s, p): return s.f.get(p, "")
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix):
        out = []
        for k in sorted(s.f):
            if k.startswith(prefix + "/") and k.count("/") == prefix.count("/") + 1:
                try: out.append(json.loads(s.f[k]))
                except Exception: pass
        return out


F = Fake()
C.S = F; CU.store = F; bot.store = F; crm.store = F
C._cfg["v"] = None
bot.RL_MAX = 10 ** 9
bot._start_item = lambda cid, item: None          # a started request is recorded, never actually run here

OUT = []
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"):
        OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
    if m == "deleteMessage":
        OUT.append((k.get("chat_id"), "[deleted]", None))
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg

_MID = [700]
def say(uid, text, mid=None, **extra):
    _MID[0] += 1
    m = {"chat": {"id": uid}, "from": {"id": uid, "first_name": "x"}, "message_id": mid or _MID[0], "text": text}
    m.update(extra)
    bot.handle(m)

def contact(uid, phone):
    _MID[0] += 1
    bot.handle({"chat": {"id": uid}, "from": {"id": uid, "first_name": "x"}, "message_id": _MID[0],
                "contact": {"user_id": uid, "phone_number": phone}})

def tap(uid, data):
    _MID[0] += 1
    bot.on_callback({"id": "x", "message": {"chat": {"id": uid}, "message_id": _MID[0]}, "from": {"id": uid}, "data": data})

def clear(): OUT.clear()
def texts(cid): return [t for c, t, _r in OUT if str(c) == str(cid) and t != "[deleted]"]
def last(cid): t = texts(cid); return t[-1] if t else ""
def rows(cid): return [r for c, _t, r in OUT if str(c) == str(cid) and r]
def state(cid): return (bot.state.get(cid) or {}).get("await") or ""
def step(cid): return (crm.PEND.get(cid) or {}).get("step") or ""
def rec(cid): return crm.get(cid) or {}


OWN, A, B, W, D = 1, 555001, 555002, 555003, 555004
for c in (A, B, W, D): CU.set_role(c, "s")        # each has a student wallet, so the code screen opens for it

# =============================== the owner makes one code
clear(); say(OWN, "/newcode WELCOME 50 5 10")
ok("WELCOME" in last(OWN), "the owner creates the code", last(OWN))

# =============================== 1. the code is pressed while the signup is on the name step
clear(); say(A, "hi")
ok(step(A) == "name", "a brand-new chat is asked for its name first", (step(A), last(A)))
clear(); tap(A, "cm:code")
ok(state(A) == "cm:code", "«عندي كود» opens the code screen while the name is still being asked", state(A))
clear(); say(A, "welcome")
ok(C.balance("s%d" % A) == 50, "the code typed at the name step is redeemed: balance up by 50", (C.balance("s%d" % A), last(A)))
ok("50" in last(A), "and he is told the balance he has now", last(A))
ok(step(A) == "name", "the name step is still waiting: the signup was not thrown away", step(A))
ok(rec(A).get("name") != "welcome", "the code was never stored as the customer's name", rec(A).get("name"))
clear(); say(A, "سلمى محمود")
ok(rec(A).get("name") == "سلمى محمود", "the name he types next is the one that is saved", rec(A).get("name"))
ok(step(A) == "phone", "and the signup moves on to the phone step", step(A))

# =============================== 2. the code is pressed while the signup is on the phone step
clear(); say(B, "hi"); say(B, "منى حسن")
ok(step(B) == "phone", "a second chat reaches its phone step", (step(B), last(B)))
clear(); tap(B, "cm:code")
ok(state(B) == "cm:code", "«عندي كود» opens the code screen on the phone step too", state(B))
clear(); say(B, "welcome")
ok(C.balance("s%d" % B) == 50, "the code typed at the phone step is redeemed: balance up by 50", (C.balance("s%d" % B), last(B)))
ok("50" in last(B), "and he is told the balance he has now", last(B))
ok(step(B) == "phone", "the phone step is still waiting", step(B))
ok(rec(B).get("name") == "منى حسن", "the code did not touch the name he already gave", rec(B).get("name"))
clear(); contact(B, "+201012345678")
ok(rec(B).get("phone") == "01012345678", "the phone step still reads the contact share after the code", rec(B).get("phone"))
ok(any("crm:mk:y" in (r or "") for r in rows(B)), "and the signup goes on to the marketing question", rows(B)[-2:])

# =============================== 3. a wrong code on the phone step is answered as a wrong code
clear(); say(W, "hi"); say(W, "هدى سمير"); tap(W, "cm:code"); clear(); say(W, "NOPE12")
ok(C.balance("s%d" % W) == 0, "a wrong code typed at the phone step credits nothing", C.balance("s%d" % W))
ok("مش صحيح" in last(W), "and it is answered as a wrong code, not as the phone line", last(W))
ok(step(W) == "phone", "and the phone step survives it", step(W))

# =============================== 4. a customer who finished the signup redeems exactly as before
say(D, "hi"); say(D, "كريم فؤاد"); contact(D, "+201555666777"); tap(D, "crm:mk:y")
ok(rec(D).get("onboarded") is True, "a customer who answers the signup questions is onboarded", rec(D).get("onboarded"))
clear(); tap(D, "cm:code"); clear(); say(D, "welcome")
ok(C.balance("s%d" % D) == 50, "a registered customer redeems a code as before", (C.balance("s%d" % D), last(D)))
ok(step(D) == "", "and nothing is left waiting for him afterwards", step(D))

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
