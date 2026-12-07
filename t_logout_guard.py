# -*- coding: utf-8 -*-
"""Logging out of an account that has no PIN must not lock the person out of his own balance.

An account is opened automatically on first contact, with no PIN. Logging out detaches the chat from it, and
with no PIN the only way back in is the owner's reset. So the logout stops once, says why, and offers the one
step that makes it safe: choose a PIN. The same guard sits on the menu button, not only on the typed words.
"""
import os, sys, json, time
os.environ.setdefault("TELEGRAM_TOKEN", "1:x"); os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commerce as C, commerce_ui as CU, bot

bot.RL_MAX = 10 ** 9

class Fake:
    ON = True
    def __init__(s): s.f = {}; s.fail_listdir = set()
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix, strict=False):
        if prefix in s.fail_listdir:
            if strict: raise RuntimeError("store list failed %s" % prefix)
            return []
        return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]
    def get_checked(s, p):
        if p in s.f: return True, json.loads(s.f[p])
        return True, None

F = Fake(); C.S = F; CU.store = F
import store as _st
for _n in ("get", "put", "create", "delete", "listdir", "get_checked"):
    setattr(_st, _n, getattr(F, _n))
C._cfg["v"] = None; C._cfg["ts"] = 0

OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None; bot._state_load = lambda c: None
bot.pipeline.classify = lambda *a, **k: {}
STARTED = []; bot._start_item = lambda cid, item: STARTED.append((cid, item))
ALERTS = []; CU.alert = lambda m, **k: ALERTS.append(m)
# the owner's CRM onboarding is a separate flow; it is stubbed so the commerce path is what runs
bot.CRM.on_text = lambda *a, **k: False
bot.CRM.maybe_onboard = lambda *a, **k: False
bot.CRM.touch = lambda *a, **k: None

def texts(cid=None):
    return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and (cid is None or str(k.get("chat_id")) == str(cid))]
def last(cid=None):
    t = texts(cid); return t[-1] if t else ""
def buttons(cid=None):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and (cid is None or str(k.get("chat_id")) == str(cid)):
            rm = k.get("reply_markup") or {}
            if isinstance(rm, str):
                try: rm = json.loads(rm)
                except Exception: rm = {}
            out = []
            for row in (rm.get("inline_keyboard") or []):
                for b in (row if isinstance(row, list) else [row]):
                    if isinstance(b, dict): out.append(b.get("callback_data"))
            return out
    return []
def clear(): OUT.clear(); STARTED.clear()
MID = [500]
def H(cid, text, **extra):
    MID[0] += 1
    m = {"chat": {"id": cid}, "from": {"id": cid}, "text": text, "message_id": MID[0]}
    m.update(extra)
    clear(); bot.handle(m)
    return last(cid)
def CB(cid, data):
    clear()
    MID[0] += 1                      # a fresh message each time: the same button on the same message is debounced
    bot.on_callback({"id": None, "from": {"id": cid}, "message": {"chat": {"id": cid}, "message_id": MID[0]}, "data": data})
    return last(cid)

ok = 0; bad = 0
def chk(name, cond, info=""):
    global ok, bad
    if cond: ok += 1; print("PASS " + name)
    else: bad += 1; print("FAIL " + name, str(info)[:300])

# ---- 1. an account opened automatically, no PIN, and the words ask to log out
CID = 801
no, _pin = C.create_account("طالب تلقائي", tg_id=CID, role="s", auto=True)
CU.set_role(CID, "s"); CU.SESS.pop(CID, None)
rec = C.get_account(no) or {}
chk("the account really is automatic and has no PIN", bool(rec.get("auto")) and not rec.get("h"), rec.get("auto"))
r = H(CID, "تسجيل خروج")
chk("a typed logout stops on an account with no PIN", "ملوش رقم سري" in r, r)
chk("it says he will not get back in", "مش هتعرف تدخل" in r, r)
chk("it offers the PIN step", "cm:setpin" in buttons(CID), buttons(CID))
chk("the chat is still linked to the account", CU.acct_of(CID) == no and f"links/{CID}.json" in F.f, CU.acct_of(CID))
chk("nothing was logged out", (json.loads(F.f[f"roles/{CID}.json"]) or {}).get("role") == "s", F.f.get(f"roles/{CID}.json"))

# ---- 2. the menu button cannot skip the guard
r = CB(CID, "cm:logout")
chk("the menu logout button is guarded too", "ملوش رقم سري" in r, r)
chk("still linked after the button", CU.acct_of(CID) == no and f"links/{CID}.json" in F.f, CU.acct_of(CID))

# ---- 3. the offered step sets a PIN and keeps him logged in
r = CB(CID, "cm:setpin")
chk("the PIN step asks for it", "رقم سري" in r, r)
r = H(CID, "AB12CD34")
chk("it asks for the PIN twice", "تاني" in r, r)
r = H(CID, "AB12CD34")
chk("the PIN is stored", bool((C.get_account(no) or {}).get("h")), (C.get_account(no) or {}).get("h"))
chk("he is still logged in after setting it", CU.acct_of(CID) == no, CU.acct_of(CID))
chk("and the plain PIN is not written anywhere", "AB12CD34" not in json.dumps(F.f), "found in the store")

# ---- 4. with a PIN, the logout goes through
r = CB(CID, "cm:logout")
chk("after setting a PIN the logout works", CU.acct_of(CID) is None and CU.acct_state(CID) == ("unlinked", None),
    (CU.acct_of(CID), CU.acct_state(CID)))
chk("and the chat has no wallet at all after the logout", CU.wallet(CID) is None, CU.wallet(CID))

# ---- 5. an account that already has a PIN keeps the normal confirm screen
CID2 = 802
C.create_account("طالب برقم سري", tg_id=CID2, role="s")
CU.set_role(CID2, "s"); CU.SESS.pop(CID2, None)
r = H(CID2, "تسجيل خروج")
chk("an account with a PIN gets the normal confirm", "متأكد" in r and "ملوش رقم سري" not in r, r)
chk("the confirm offers the logout button", "cm:logout" in buttons(CID2), buttons(CID2))
chk("nothing was logged out by the words alone", CU.acct_of(CID2) is not None, CU.acct_of(CID2))

# ---- 6. an unlinked chat is told both ways out, and that an old balance comes back
CID3 = 803
F.put(f"links/{CID3}.json", {"no": "1234", "ts": time.time()})
CU.set_role(CID3, "s"); CU.SESS.pop(CID3, None)
CU.PENDING[CID3] = {"fn": "quiz", "spec": {"msg": {}, "text": "x" * 100}, "label": "أسئلة"}
clear(); CU.price_screen(CID3)
t = last(CID3)
chk("the unlinked screen refuses the paid request", "ادخل بحسابك" in t and "ادفع" not in t, t)
chk("it says he can open a new account", "تسجيل حساب طالب" in t, t)
chk("it says an old balance comes back if he contacts us", "رصيد قديم" in t and "كلّمنا" in t, t)
CU.PENDING.clear()

print("TOTAL", ok + bad, "PASSED", ok, "FAILED", bad)
sys.exit(1 if bad else 0)
