# -*- coding: utf-8 -*-
"""The signup phone step, through the real bot dispatch: a contact share that arrives while the chat is on the
account signup's phone step belongs to that step, and the customer file must not touch it.

Both signup paths are driven end to end through bot.handle (never by calling commerce_ui.on_phone directly):
the student signup (username -> Telegram contact -> password twice -> account) and the merchant account request
(pack -> name -> Telegram contact -> password twice -> payment step). A share that arrives outside any signup step
must still be read by the customer file exactly as before.

No network, no model, no real store. Run: python3 t_phone_step.py
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "100000001"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, llm, commerce as C, commerce_ui as CU
llm.ask = lambda *a, **k: ""      # no model call anywhere in this test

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
bot._start_item = lambda cid, item: None          # a started request is recorded, never actually run here

OUT = []
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"):
        OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
    if m == "deleteMessage":
        OUT.append((k.get("chat_id"), "[deleted]", None))
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg


def say(uid, text, mid=None, **extra):
    m = {"chat": {"id": uid}, "from": {"id": uid, "first_name": "x"}, "message_id": mid or int(time.time() * 1000) % 10 ** 8, "text": text}
    m.update(extra)
    bot.handle(m)


def contact(uid, phone, mid=None):
    bot.handle({"chat": {"id": uid}, "from": {"id": uid, "first_name": "x"},
                "message_id": mid or int(time.time() * 1000) % 10 ** 8,
                "contact": {"user_id": uid, "phone_number": phone}})


_MID = [500]
def tap(uid, data):
    _MID[0] += 1
    bot.on_callback({"id": "x", "message": {"chat": {"id": uid}, "message_id": _MID[0]}, "from": {"id": uid}, "data": data})


def clear(): OUT.clear()
def texts(cid): return [t for c, t, _r in OUT if str(c) == str(cid) and t != "[deleted]"]
def last(cid): t = texts(cid); return t[-1] if t else ""
def deleted(cid): return any(str(c) == str(cid) and t == "[deleted]" for c, t, _r in OUT)
def btns(cid):
    for c, _t, r in reversed(OUT):
        if str(c) == str(cid) and r:
            try: kb = json.loads(r)
            except Exception: continue
            return [b.get("callback_data") for row in (kb.get("inline_keyboard") or []) for b in row if b.get("callback_data")]
    return []
def state(cid): return (bot.state.get(cid) or {}).get("await") or ""


S = 701     # student signup
M = 702     # merchant account request
X = 703     # a share outside any signup step

# =============================== 1. the student signup reaches its phone step
clear(); tap(S, "cm:home")
ok("cm:role:s" in btns(S), "the account entry offers the student signup", btns(S))
tap(S, "cm:role:s"); tap(S, "cm:sreg")
ok(state(S) == "cm:sname", "the student signup opens on the name step", state(S))
say(S, "salma.mahmoud")
ok(state(S).startswith("cm:phone:"), "a good name moves the signup to the phone step", state(S))
ok(any("request_contact" in (r or "") for c, _t, r in OUT if str(c) == str(S)), "the step uses Telegram's own share-contact button")
ok(isinstance(crm.get(S), dict), "the customer file already holds a record for this chat (the condition that broke the step)")

# =============================== 2. the share goes to the signup, not the customer file
clear(); contact(S, "+201012345678")
ok(state(S).startswith("cm:pw1:"), "the contact share moves the signup on to the password step", state(S))
ok(not any("موثّق من تيليجرام" in t for t in texts(S)), "the customer file did not answer the share", texts(S))
ok((crm.get(S) or {}).get("phone") in ("", None), "the customer file did not take the number", (crm.get(S) or {}).get("phone"))
P = state(S).split(":", 2)[2]
clear(); say(S, "pw-salma-2026"); say(S, "pw-salma-2026")
acc = C.account_of_tg(S)
ok(isinstance(acc, dict), "the student account is created", acc)
ok((acc or {}).get("phone") == "01012345678", "the signup kept the number it read", (acc or {}).get("phone"))
ok((acc or {}).get("role") == "s", "the account is a student account", (acc or {}).get("role"))

# =============================== 3. the merchant account request reaches its phone step
clear(); tap(M, "cm:home")
ok("cm:role:m" in btns(M), "the account entry offers the merchant request", btns(M))
tap(M, "cm:role:m")
ok("cm:req" in btns(M), "the merchant entry carries the request button", btns(M))
tap(M, "cm:req")
packs = [b for b in btns(M) if b.startswith("cm:rq:")]
ok(bool(packs), "the request asks which pack", btns(M))
tap(M, packs[0])
ok(state(M).startswith("cm:name:"), "choosing a pack asks for the account name", state(M))
say(M, "مكتب النور")
ok(state(M).startswith("cm:phone:"), "a good name moves the request to the phone step", state(M))

# =============================== 4. the share goes to the request, not the customer file
clear(); contact(M, "+201112223344")
ok(state(M).startswith("cm:pw1:"), "the contact share moves the request on to the password step", state(M))
ok(not any("موثّق من تيليجرام" in t for t in texts(M)), "the customer file did not answer the share", texts(M))
ok((crm.get(M) or {}).get("phone") in ("", None), "the customer file did not take the number", (crm.get(M) or {}).get("phone"))
clear(); say(M, "pw-nour-2026"); say(M, "pw-nour-2026")
ok(state(M).startswith("cm:shot:"), "the request finishes on the payment step", state(M))
req = [json.loads(v) for k, v in F.f.items() if k.startswith("pay/") and json.loads(v).get("cid") == M and json.loads(v).get("kind") == "merch"]
ok(bool(req) and req[0].get("phone") == "01112223344", "the merchant request kept the number it read", req and req[0].get("phone"))
ok(bool(req) and req[0].get("status") == "await_shot", "the request is waiting for the transfer screenshot", req and req[0].get("status"))

# =============================== 5. a share outside any signup step still belongs to the customer file
clear(); say(X, "/start")
say(X, "هدى كامل")
clear(); contact(X, "+201555666777")
r = crm.get(X) or {}
ok(r.get("phone") == "01555666777", "outside the signup the customer file still reads the number", r.get("phone"))
ok(r.get("phone_verified") is True, "and still counts a Telegram share as verified", r.get("phone_verified"))
ok(deleted(X), "and still removes the contact message itself")
ok(any("crm:mk:y" in (row or "") for c, _t, row in OUT if str(c) == str(X)), "and still asks the marketing choice next",
   [row for c, _t, row in OUT if str(c) == str(X)][-2:])
ok(state(X) == "", "and leaves no commerce step behind", state(X))

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
