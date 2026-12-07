# -*- coding: utf-8 -*-
"""A check that decides money must fail closed: no store, an unreadable config, or a raising active_for
never turns into a free run, and the customer is told in one plain line instead of being charged or ignored.
"""
import os, sys, json
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commerce as C, commerce_ui as CU, bot
bot.RL_MAX = 10 ** 9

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
F = Fake(); C.S = F; CU.store = F
import store as _st
for _n in ("get", "put", "create", "delete", "listdir"):
    setattr(_st, _n, getattr(F, _n))
C._cfg["v"] = None; C._cfg["ts"] = 0
F.put("config/commerce.json", {"owner_test_mode": False})
C._cfg["v"] = None; C._cfg["ts"] = 0
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None; bot._state_load = lambda c: None
bot.pipeline.classify = lambda *a, **k: {}
STARTED = []; bot._start_item = lambda cid, item: STARTED.append((cid, item))
def texts(cid=None): return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and (cid is None or str(k.get("chat_id")) == str(cid))]
def clear(): OUT.clear(); STARTED.clear()
OWN = 1; STU = 900
ok = 0; bad = 0
def chk(name, cond, info=""):
    global ok, bad
    if cond: ok += 1; print("PASS " + name)
    else: bad += 1; print("FAIL " + name, str(info)[:300])
def store_files(): return sorted(F.f.keys())

# ---- 1. store off: a paid service must not run free
CU.set_role(STU, "s")
F.ON = False; C.S.ON = False
clear(); bot.start_or_queue(STU, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
chk("store off: paid request is not started", not STARTED, STARTED)
chk("store off: the customer is told, in one plain line", len(texts(STU)) == 1 and "مش" in texts(STU)[0], texts(STU))
chk("store off: no pay record, no order, no ledger entry", not [k for k in store_files() if k.startswith(("pay/", "orders/", "ledger/"))], store_files())

# ---- 2. store off: a service with no price stays free (no money involved)
FREESVC = next((x for x in ("transcribe", "convert", "similarity") if not (C.cfg()["prices"] or {}).get(x)), None)
if FREESVC:
    clear(); CU.gate(STU, FREESVC, {"msg": {}, "text": "z"}, "خدمة")
    chk("store off: a service with no price is not refused by the store check", not texts(STU), texts(STU))
F.ON = True; C.S.ON = True

# ---- 3. the config read raises: doubt, never a free run
clear(); _orig_cfg = C.cfg
C.cfg = lambda: (_ for _ in ()).throw(RuntimeError("store down"))
try:
    bot.start_or_queue(STU, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
finally:
    C.cfg = _orig_cfg
chk("config raises: paid request is not started", not STARTED, STARTED)
chk("config raises: the customer is told", len(texts(STU)) == 1 and "مش" in texts(STU)[0], texts(STU))
chk("config raises: nothing written for money", not [k for k in store_files() if k.startswith(("pay/", "orders/"))], store_files())

# ---- 4. active_for raises: doubt, never a free run
clear(); _orig_as = CU.active_state
CU.active_state = lambda cid: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    bot.start_or_queue(STU, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
finally:
    CU.active_state = _orig_as
chk("the active check raises: paid request is not started", not STARTED, STARTED)
chk("the active check raises: the customer is told", len(texts(STU)) == 1 and "مش" in texts(STU)[0], texts(STU))
clear(); _orig_af = CU.active_for
CU.active_for = lambda cid: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    bot.start_or_queue(STU, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
finally:
    CU.active_for = _orig_af
chk("a raising active_for never yields a free run", not STARTED, STARTED)

# ---- 5. the authorized owner exception still holds
clear(); bot.start_or_queue(OWN, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
chk("the owner still runs without a charge screen", len(STARTED) == 1 and not texts(OWN), (STARTED, texts(OWN)))

# ---- 6. store down on the account screen: the person is told, not shown as a new user
clear(); F.ON = False; C.S.ON = False
CU.home(STU)
t = texts(STU)
chk("store down: the account screen says the account cannot be read", len(t) == 1 and "حسابك" in t[0] and "دخول" not in t[0], t)
F.ON = True; C.S.ON = True

print("TOTAL", ok + bad, "PASSED", ok, "FAILED", bad)
sys.exit(1 if bad else 0)
