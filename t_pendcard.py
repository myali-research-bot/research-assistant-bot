"""The price card must survive a restart, and a stale card button must never run the wrong request.
Run: python3 t_pendcard.py"""
import os, sys, time, tempfile, types
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import store, commerce as C, commerce_ui as CU
db = {}
store.ON = True
store.get = lambda p, default=None: db.get(p, default)
store.put = lambda p, d: db.__setitem__(p, d) or True
store.delete = lambda p: db.pop(p, None)
asked = []; said = []; menus = []; went = []
B = types.SimpleNamespace()
B.ask = lambda cid, text, rows, push=True, nav=True, fresh=False: asked.append((cid, text, rows))
B.menu = lambda cid: menus.append(cid)
B.state = {}; B.EDIT = {}; B.KB_SET = {}
B._ar = lambda v: str(v)
CU.B = B
CU.say = lambda cid, t, *a, **k: said.append(t)
CU.get_role = lambda cid: "s"
CU.wallet = lambda cid: "w1"
CU.tier_text = lambda svc, u: "10"
CU.service_of = lambda fn, spec: "translate"
CU.units_of = lambda fn, spec: 5
CU.go = lambda cid: went.append(cid)
CU._close_price = lambda cid, p: None
CU._start = lambda cid, p, argv: went.append(cid)
C.student_price = lambda svc, u: 100
C.balance = lambda acct: 0
CID = 555
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)
key = f"pending/{CID}.json"

# 1. a request waiting for price confirmation is saved durably, with a token
CU._pend_put(CID, {"fn": "translate", "spec": {"text": "x"}, "label": "ترجمة"})
chk("pending request saved to the store", isinstance(db.get(key), dict) and db[key]["fn"] == "translate")
tok = db[key]["tok"]
chk("it carries a token", bool(tok))

# 2. after a restart (memory empty) the same card comes back with the same token
CU.PENDING.clear(); asked.clear()
CU.price_screen(CID)
chk("after a restart the price card is drawn again", len(asked) == 1, asked)
flat = [d for r in asked[0][2] for _t, d in r]
chk("its go button carries the request token", ("cm:go:" + tok) in flat, flat)
chk("its cancel button carries the same token", ("cm:no:" + tok) in flat, flat)

# 3. a button from another request never runs this one
said.clear(); went.clear()
CU.on_cb(CID, "go:deadbeef")
chk("a stale card button runs nothing", not went)
chk("and says so plainly", said and "مش بتاع الطلب الحالي" in said[0], said)
chk("the real request is untouched", db.get(key, {}).get("tok") == tok)

# 4. the right button runs it exactly once and drops both copies
said.clear(); went.clear()
CU.on_cb(CID, "go:" + tok)
chk("the right button starts the request once", went == [CID], went)
# the cancel button drops both copies itself; go() drops them on every confirmed path (covered by t_qa_money)
CU._pend_put(CID, {"fn": "translate", "spec": {"text": "x"}, "label": "ترجمة"})
CU.on_cb(CID, "no:" + db[key]["tok"])
chk("cancel drops the pending request everywhere", key not in db and CID not in CU.PENDING)

# 5. a card whose request is gone charges nothing and says so
said.clear(); menus.clear()
CU.on_cb(999, "go")
chk("no request -> no charge, honest line", said and "الكرت ده قديم" in said[0], said)
chk("no request -> the menu", 999 in menus)

# 6. an expired card is not brought back
db[key] = {"fn": "translate", "spec": {}, "label": "x", "ts": time.time() - 7 * 3600, "tok": "t1"}
CU.PENDING.clear(); asked.clear()
CU.price_screen(CID)
chk("an expired card is not redrawn", not asked)
chk("and it is cleaned from the store", key not in db)
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
