# -*- coding: utf-8 -*-
"""A check that decides money must fail closed: no store, an unreadable config, or a raising active_for
never turns into a free run, and the customer is told in one plain line instead of being charged or ignored.
"""
import os, sys, json, time
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commerce as C, commerce_ui as CU, bot
bot.RL_MAX = 10 ** 9

class Fake:
    ON = True
    def __init__(s): s.f = {}; s.fail_listdir = set()   # a folder whose listing fails, the way a GitHub error does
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
_ORIG_GC = _st.get_checked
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

# ---- 2. a service with no price entry is refused politely, never run free (and that check runs before the store check)
F.ON = False; C.S.ON = False
clear(); CU.gate(STU, "no_such_service", {"msg": {}, "text": "z"}, "خدمة")
chk("no price entry: the request is not started", not STARTED, STARTED)
chk("no price entry: the customer is told the price is not set", len(texts(STU)) == 1 and "مش متحدد" in texts(STU)[0], texts(STU))
chk("no price entry: nothing written for money", not [k for k in store_files() if k.startswith(("pay/", "orders/", "ledger/"))], store_files())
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

# ---- 7. the store answers "on" but every read fails: doubt, never a free run and never a charge
ALERTS = []
_orig_alert = CU.alert
CU.alert = lambda m, **k: ALERTS.append(m)
class FailFake(Fake):
    ON = True
    def get(s, p, default=None): raise RuntimeError("read failed")
    def put(s, p, d): raise RuntimeError("write failed")
    def create(s, p, d): raise RuntimeError("write failed")
    def get_checked(s, p): return (False, None)
G = FailFake(); G.f = dict(F.f)
C.S = G; CU.store = G
_st.get_checked = G.get_checked; _st.get = G.get
C._cfg["v"] = None; C._cfg["ts"] = 0
money_before = [k for k in store_files() if k.startswith(("pay/", "orders/", "ledger/"))]
clear(); ALERTS.clear()
bot.start_or_queue(STU, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
chk("reads fail while the store looks on: the paid request is not started", not STARTED, STARTED)
chk("reads fail while the store looks on: the customer is told, in one plain line", len(texts(STU)) == 1 and "مش" in texts(STU)[0], texts(STU))
chk("reads fail while the store looks on: nothing written for money", [k for k in store_files() if k.startswith(("pay/", "orders/", "ledger/"))] == money_before, store_files())
chk("reads fail while the store looks on: the owner is alerted", len(ALERTS) == 1, ALERTS)

# ---- 8. a customer who has a balance, and the wallet cannot be read: refuse, never show "pay"
PENDING_BAK = dict(CU.PENDING)
CU.PENDING[STU] = {"fn": "quiz", "spec": {"msg": {}, "text": "x" * 100}, "label": "أسئلة"}
clear(); ALERTS.clear()
CU.price_screen(STU)
t = texts(STU)
chk("unreadable wallet: the price screen refuses", len(t) == 1 and "مش شغال" in t[0], t)
chk("unreadable wallet: no balance and no pay button is shown", not any(w in (t[0] if t else "") for w in ("ادفع", "رصيدك", "السعر:")), t)
clear(); CU.show_balance(STU)
chk("unreadable wallet: the balance screen refuses too", len(texts(STU)) == 1 and "مش شغال" in texts(STU)[0], texts(STU))
clear(); ALERTS.clear()
CU.go(STU)
chk("unreadable wallet: the charge path refuses", not STARTED and "مش شغال" in (texts(STU)[0] if texts(STU) else ""), (STARTED, texts(STU)))
chk("unreadable wallet: no order and no ledger entry", [k for k in store_files() if k.startswith(("orders/", "ledger/"))] == [k for k in money_before if k.startswith(("orders/", "ledger/"))], store_files())
CU.PENDING.clear(); CU.PENDING.update(PENDING_BAK)

# ---- 9. the owner is not flooded: one alert per reason per 10 minutes
CU.alert = _orig_alert
ALERTS.clear(); CU.alert = lambda m, **k: ALERTS.append(m)
CU._REFUSE_ALERT.clear()
CU._gate_refuse(STU, "same_reason"); CU._gate_refuse(STU, "same_reason"); CU._gate_refuse(STU, "same_reason")
chk("the same refusal reason alerts the owner once in ten minutes", len(ALERTS) == 1, ALERTS)
CU._gate_refuse(STU, "other_reason")
chk("a different refusal reason alerts again", len(ALERTS) == 2, ALERTS)
CU.alert = _orig_alert; CU._REFUSE_ALERT.clear()
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = _ORIG_GC
C._cfg["v"] = None; C._cfg["ts"] = 0

# ---- 11. a chat that has had an account never falls back to the old per-chat wallet
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = F.get_checked
C._cfg["v"] = None; C._cfg["ts"] = 0
MARK, NEWBIE, LINKED = 950, 951, 952
F.put(f"links/{MARK}.json", {"no": "1234", "ts": time.time()})
CU.set_role(MARK, "s"); CU.set_role(NEWBIE, "s")
st, w = CU.acct_state(MARK)
chk("a marked chat is not treated as 'no account'", st == "unlinked" and w is None, (st, w))
chk("a marked chat gets no wallet at all", CU.wallet(MARK) is None, CU.wallet(MARK))
chk("a chat that never had an account keeps its old wallet", CU.wallet(NEWBIE) == f"s{NEWBIE}", CU.wallet(NEWBIE))
money_now = [k for k in store_files() if k.startswith(("orders/", "ledger/", "pay/"))]
CU.PENDING[MARK] = {"fn": "quiz", "spec": {"msg": {}, "text": "x" * 100}, "label": "أسئلة"}
clear(); CU.price_screen(MARK)
t = texts(MARK)
chk("marked chat: the price screen refuses instead of asking for money", len(t) == 1 and "ادخل بحسابك" in t[0] and "ادفع" not in t[0], t)
clear(); CU.go(MARK)
chk("marked chat: the charge path never touches the old wallet", not STARTED and "ادخل بحسابك" in (texts(MARK)[0] if texts(MARK) else ""), (STARTED, texts(MARK)))
chk("marked chat: no order, no pay record, no ledger entry", [k for k in store_files() if k.startswith(("orders/", "ledger/", "pay/"))] == money_now, store_files())
CU.PENDING.clear(); CU.PENDING.update(PENDING_BAK)

# the marker is written at link time, so a link whose own write fails still leaves the chat marked
class LinkFailFake(Fake):
    def put(s, p, d):
        if p.startswith("accounts/"): return False      # the account link write fails, everything else works
        return Fake.put(s, p, d)
L = LinkFailFake(); L.f = dict(F.f)
C.S = L; CU.store = L; _st.get = L.get; _st.get_checked = L.get_checked
C._cfg["v"] = None; C._cfg["ts"] = 0
salt = "ab" * 16
Fake.put(L, "accounts/1234.json", {"no": "1234", "name": "تاجر تجريبي", "key": "تاجر تجريبي", "salt": salt,
                                    "h": C._hash("24681357", salt), "tg": None, "status": "active", "fails": 0,
                                    "lock_until": 0, "created": time.time(), "role": "m"})
L.put(f"names/{C._name_key(C.norm_name('تاجر تجريبي'))}.json", {"no": "1234", "name": "تاجر تجريبي"})
raised = False
try:
    C.login("تاجر تجريبي", "24681357", LINKED)
except Exception:
    raised = True
chk("a link whose write fails is reported as a failure", raised)
chk("the chat is marked even though the link write failed", f"links/{LINKED}.json" in L.f, sorted(L.f))
chk("and it is never charged on an old wallet", CU.wallet(LINKED) is None, CU.wallet(LINKED))
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = _ORIG_GC

# ---- 12. approving a payment never burns the claim when the wallet cannot be read
class ReadFailFake(Fake):
    def get_checked(s, p): return (False, None)
PAYC, PAY = 970, "p-burn-970"
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = F.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
C._cfg["v"] = None; C._cfg["ts"] = 0
CU.set_role(PAYC, "s")
F.put(f"pay/{PAY}.json", {"id": PAY, "cid": PAYC, "kind": "job", "fn": "quiz", "spec": {"msg": {}, "text": "x"},
                          "label": "أسئلة", "egp": 100, "status": "review", "ts": time.time()})
R = ReadFailFake(); R.f = dict(F.f)
C.S = R; CU.store = R; _st.get = R.get; _st.get_checked = R.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
clear(); ALERTS.clear()
CU._owner_decide(PAYC, "yes", PAY)
chk("approve with an unreadable wallet: nothing is credited", C.balance(f"s{PAYC}") == 0, C.balance(f"s{PAYC}"))
chk("approve with an unreadable wallet: the claim is not burned", f"started/{PAY}.json" not in R.f, sorted(R.f))
chk("approve with an unreadable wallet: the owner is told the payment is still pending",
    any("لسه مستني" in t for t in texts(OWN)), texts(OWN))
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = F.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
clear()
CU._owner_decide(PAYC, "yes", PAY)
chk("the retry credits the payment exactly once", C.balance(f"s{PAYC}") == 100, C.balance(f"s{PAYC}"))
chk("the retry claims the job once", f"started/{PAY}.json" in F.f, sorted(F.f))
clear(); CU._owner_decide(PAYC, "yes", PAY)
chk("a third approval is refused as already handled", C.balance(f"s{PAYC}") == 100 and any("اتعالج" in t for t in texts(OWN)), (C.balance(f"s{PAYC}"), texts(OWN)))

# ---- 13. a failed create leaves no link marker
class CreateFailFake(Fake):
    fail = True
    def create(s, p, d):
        if p.startswith("accounts/") and s.fail: return False
        return Fake.create(s, p, d)
CF = CreateFailFake(); CF.f = dict(F.f)
C.S = CF; CU.store = CF; _st.get = CF.get; _st.get_checked = CF.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
C._cfg["v"] = None; C._cfg["ts"] = 0
raised = False
try: C.create_account("حساب فاشل", tg_id=980, role="m")
except Exception: raised = True
chk("a create that fails is reported as a failure", raised)
chk("a failed create leaves no link marker", "links/980.json" not in CF.f, sorted(CF.f))
CF.fail = False
_no, _pin = C.create_account("حساب ناجح", tg_id=981, role="m")
chk("a successful create writes the marker", "links/981.json" in CF.f, sorted(CF.f))
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = F.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)

# ---- 14. the canary cache remembers a success and never a failure
class CountFake(Fake):
    def __init__(s): Fake.__init__(s); s.n = 0
    def get_checked(s, p):
        s.n += 1; return Fake.get_checked(s, p)
K = CountFake(); K.f = dict(F.f)
C.S = K; CU.store = K; _st.get = K.get; _st.get_checked = K.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
C._cfg["v"] = None; C._cfg["ts"] = 0
st1, _ = CU.acct_state(990); n1 = K.n
st2, _ = CU.acct_state(990); n2 = K.n
chk("a successful canary read is cached for 60s", st1 == "ok" and st2 == "ok" and n2 == n1 + 1, (st1, st2, n1, n2))
class CountFail(CountFake):
    def get_checked(s, p):
        s.n += 1; return (False, None)
K2 = CountFail(); K2.f = K.f
C.S = K2; CU.store = K2; _st.get_checked = K2.get_checked
st3, _ = CU.acct_state(990)
chk("success then failure within 60s: the failure still surfaces (the marker read is never cached when absent)", st3 == "error", st3)
C.S = K; CU.store = K; _st.get_checked = K.get_checked
(CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None); CU.acct_state(990)
CU._READ_OK["crm/index.json"] = (CU._READ_OK["crm/index.json"][0], time.time() - 61)
C.S = K2; CU.store = K2; _st.get_checked = K2.get_checked
st4, _ = CU.acct_state(990)
chk("success then failure after 60s: the cache is gone and the failure surfaces", st4 == "error", st4)
C.S = R; CU.store = R; _st.get_checked = R.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
st5, _ = CU.acct_state(990)
chk("a failure is never cached", st5 == "error" and "crm/index.json" not in CU._READ_OK, (st5, CU._READ_OK))
C.S = F; CU.store = F; _st.get_checked = F.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
st6, _ = CU.acct_state(990)
chk("failure then success: the next decision reads again and works", st6 == "ok", st6)

# ---- 15. the merchant statement and the recharge path use the same state-aware lookup
C.S = R; CU.store = R; _st.get = R.get; _st.get_checked = R.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
CU.set_role(991, "m")
clear(); CU.statement(991)
t = texts(991)
chk("merchant statement: a failed read refuses instead of the login screen",
    len(t) == 1 and "مش شغال" in t[0] and "دخول" not in t[0], t)
clear(); CU.on_cb(991, "recharge")
chk("recharge: a failed read refuses", len(texts(991)) == 1 and "مش شغال" in texts(991)[0], texts(991))
pay_before = [k for k in store_files() if k.startswith("pay/")]
clear(); CU.on_cb(991, "rc:S")
chk("recharge pack: a failed read creates no payment record",
    [k for k in store_files() if k.startswith("pay/")] == pay_before and len(texts(991)) == 1 and "مش شغال" in texts(991)[0], (store_files(), texts(991)))
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = F.get_checked; (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)

# ---- 16. a customer who has an account and a balance but NO link marker: a failed accounts listing must refuse,
#         never fall back to the old empty per-chat wallet and ask him to pay again.
OLD = 995
F.fail_listdir = set(); (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
C.S = F; CU.store = F; _st.get = F.get; _st.get_checked = F.get_checked
CU.set_role(OLD, "s"); CU.SESS.pop(OLD, None)
old_no, _ = C.create_account("طالب قديم", tg_id=OLD, role="s")
F.f.pop(f"links/{OLD}.json", None)                     # a customer from before the marker existed: no marker at all
C.append(old_no, "topup", 500, key="seed", pack="S", exp=None, ref="seed", egp=0)
CU.SESS.pop(OLD, None); (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
chk("the customer has a real balance and no marker", C.balance(old_no) == 500 and f"links/{OLD}.json" not in F.f,
    (C.balance(old_no), sorted(F.f)))
chk("a healthy store finds his account", CU.acct_state(OLD) == ("ok", old_no), CU.acct_state(OLD))
CU.SESS.pop(OLD, None)                                 # a fresh process: the first money decision of the run
CU._READ_OK["crm/index.json"] = ({}, time.time())      # the canary already succeeded and is cached: it cannot save us
F.fail_listdir = {"accounts"}                           # only the accounts listing fails
st, got = CU.acct_state(OLD)
chk("a failed accounts listing is an error, not 'this chat has no account'", (st, got) == ("error", None), (st, got))
chk("the wallet is None, never the old per-chat wallet", CU.wallet(OLD) is None, CU.wallet(OLD))
clear(); CU.gate(OLD, "quiz", {"msg": {}, "text": "x" * 100}, "أسئلة")
t = texts(OLD)
chk("no pay screen and no free run: the request is refused", not STARTED and len(t) == 1 and "ادفع" not in t[0] and "السعر" not in t[0],
    (STARTED, t))
chk("nothing was charged to the old per-chat wallet", not [k for k in store_files() if k.startswith(f"ledger/s{OLD}")], store_files())
F.fail_listdir = set()
chk("the same customer is found again once the store is healthy", CU.acct_state(OLD) == ("ok", old_no), CU.acct_state(OLD))
CU.SESS[OLD] = old_no; F.fail_listdir = {"accounts"}   # already known in this process: his own record still reads, so he is still found
chk("a known account is still found when only the listing fails", CU.acct_state(OLD) == ("ok", old_no), CU.acct_state(OLD))
F.fail_listdir = set()

# ---- 17. the credit is written BEFORE the claim: a store that fails cannot leave a burned claim behind
#      (a) the whole store is down for checked reads and for writes: no claim, no credit, the owner is told
class DownFake(Fake):
    def get_checked(s, p): return (False, None)
    def create(s, p, d): raise RuntimeError("store write failed")
    def delete(s, p): raise RuntimeError("store write failed")
#      (b) the wallet reads fine but every write fails, and delete fails with it: the case a delete-based
#          repair cannot survive, because the claim it would remove cannot be removed
class LedgerAndDeleteFail(Fake):
    def create(s, p, d):
        if p.startswith("ledger/"): raise RuntimeError("store write failed")
        return Fake.create(s, p, d)
    def delete(s, p): raise RuntimeError("store write failed")

def _use(fake):
    C.S = fake; CU.store = fake
    for _n in ("get", "put", "create", "delete", "get_checked"): setattr(_st, _n, getattr(fake, _n))
    (CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)

def _pay_rec(cid, P):
    F.put(f"pay/{P}.json", {"id": P, "cid": cid, "kind": "job", "fn": "quiz", "spec": {"msg": {}, "text": "x"},
                            "label": "أسئلة", "egp": 100, "status": "review", "ts": time.time()})

# (a) full outage
DFC, DFP = 973, "p-down-973"
C.S = F; CU.store = F
for _n in ("get", "put", "create", "delete", "get_checked"): setattr(_st, _n, getattr(F, _n))
C._cfg["v"] = None; C._cfg["ts"] = 0
CU.set_role(DFC, "s"); _pay_rec(DFC, DFP)
DF = DownFake(); DF.f = dict(F.f); _use(DF)
clear(); ALERTS.clear()
CU._owner_decide(DFC, "yes", DFP)
chk("full outage: no claim is written", f"started/{DFP}.json" not in DF.f, sorted(DF.f))
chk("full outage: nothing is credited", not [k for k in DF.f if k.startswith(f"ledger/s{DFC}")], sorted(DF.f))
chk("full outage: the owner is told the payment is still pending", any("لسه مستني" in t for t in texts(OWN)), texts(OWN))

# (b) the wallet is readable, the ledger write fails and so does delete
LFC, LFP = 974, "p-append-974"
C.S = F; CU.store = F
for _n in ("get", "put", "create", "delete", "get_checked"): setattr(_st, _n, getattr(F, _n))
CU.set_role(LFC, "s"); _pay_rec(LFC, LFP)
LF = LedgerAndDeleteFail(); LF.f = dict(F.f); _use(LF)
clear(); ALERTS.clear()
CU._owner_decide(LFC, "yes", LFP)
chk("append fails and delete fails too: no claim is left behind", f"started/{LFP}.json" not in LF.f, sorted(LF.f))
chk("append fails: nothing is credited", not [k for k in LF.f if k.startswith(f"ledger/s{LFC}")], sorted(LF.f))
chk("append fails: the owner is told the payment is still pending", any("لسه مستني" in t for t in texts(OWN)), texts(OWN))
chk("append fails: the customer is not told the work started", not any("بدأت شغلك" in t for t in texts(LFC)), texts(LFC))

# the store comes back and the owner presses approve again: one credit, one claim, one start
C.S = F; CU.store = F
for _n in ("get", "put", "create", "delete", "get_checked"): setattr(_st, _n, getattr(F, _n))
F.f = dict(LF.f); _use(F)
clear(); ALERTS.clear()
CU._owner_decide(LFC, "yes", LFP)
chk("retry after a failed append: the balance is credited exactly once", C.balance(f"s{LFC}") == 100, C.balance(f"s{LFC}"))
chk("retry after a failed append: exactly one ledger entry", len([k for k in F.f if k.startswith(f"ledger/s{LFC}/")]) == 1, sorted(F.f))
chk("retry after a failed append: the claim is written once", f"started/{LFP}.json" in F.f, sorted(F.f))
chk("retry after a failed append: the work starts once", [c for c, _i in STARTED] == [LFC], STARTED)

# (c) the credit is already in and the claim is already there: nothing is credited twice and nothing starts again
CFC, CFP = 975, "p-claim-975"
C.S = F; CU.store = F
for _n in ("get", "put", "create", "delete", "get_checked"): setattr(_st, _n, getattr(F, _n))
CU.set_role(CFC, "s"); _pay_rec(CFC, CFP)
C.append(f"s{CFC}", "topup", 100, key=f"pay-{CFP}", pack="S", exp=None, ref=CFP, egp=100)   # the credit is already in
F.put(f"started/{CFP}.json", {"P": CFP, "cid": CFC, "ts": time.time()})                    # and the job already ran
(CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)
clear(); ALERTS.clear()
CU._owner_decide(CFC, "yes", CFP)
chk("claim already there: the balance is not credited twice", C.balance(f"s{CFC}") == 100, C.balance(f"s{CFC}"))
chk("claim already there: still exactly one ledger entry", len([k for k in F.f if k.startswith(f"ledger/s{CFC}/")]) == 1, sorted(F.f))
chk("claim already there: the work does not start again", not STARTED, STARTED)
chk("claim already there: the owner is told it had already started", any("بدأ قبل كده" in t for t in texts(OWN)), texts(OWN))

C.S = F; CU.store = F
for _n in ("get", "put", "create", "delete", "get_checked"): setattr(_st, _n, getattr(F, _n))
(CU._READ_OK.clear() if hasattr(CU, '_READ_OK') else None)

print("TOTAL", ok + bad, "PASSED", ok, "FAILED", bad)
sys.exit(1 if bad else 0)
