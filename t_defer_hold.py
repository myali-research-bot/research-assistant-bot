# -*- coding: utf-8 -*-
"""A request kept for lack of capacity must run on its retry: the hold released on deferral cannot block it."""
import os, sys, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"; os.environ["OWNER_FREE"] = "0"
import bot, commerce as C, commerce_ui as CU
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
    def get_checked(s, p): return (True, json.loads(s.f[p])) if p in s.f else (True, None)
F = Fake(); C.S = F; CU.store = F; C._cfg["v"] = None
import store as _st
for _n in ("create", "get", "get_checked", "put", "delete", "listdir"): setattr(_st, _n, getattr(F, _n))
_st.ON = True
OUT = []
bot.tg = lambda m, **k: (OUT.append(k.get("text", "")), {"ok": True, "result": {"message_id": 1}})[1]
bot._stats_touch = lambda c, *a, **k: None
bot._order_note = lambda *a, **k: None
n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)
CID = 777; ACCT = "s777"
C.append(ACCT, "topup", 100, key="t0", pack="G", exp=None, egp=100)
hid = "j999-777"
paid = ["s", ACCT, 20, hid]
chk("the hold is taken when the request starts", CU.before(CID, paid) and C.balance(ACCT) == 80, C.balance(ACCT))
item = {"fn": "summarize", "spec": {"msg": {}, "_paid": list(paid)}, "label": "تلخيص", "qid": "q1", "ts": 1}
bot.QUEUE[CID] = []
OUT.clear()
bot._defer_item(CID, item, "no capacity")
chk("the hold is given back while the request waits", C.balance(ACCT) == 100, C.balance(ACCT))
chk("the request is kept at the front of the queue", bool(bot.QUEUE.get(CID)) and bot.QUEUE[CID][0]["fn"] == "summarize", bot.QUEUE.get(CID))
kept = bot.QUEUE[CID][0]
chk("the kept request carries a hold key of its own", kept["spec"]["_paid"][3] != hid, kept["spec"]["_paid"])
OUT.clear()
ok = CU.before(CID, kept["spec"]["_paid"])
chk("the retry holds again instead of being refused", ok is True, OUT)
chk("the customer is not told the balance is short", not any("مش كفاية" in t for t in OUT), OUT)
chk("the retry holds the same price", C.balance(ACCT) == 80, C.balance(ACCT))
CU.finish(CID, kept["spec"]["_paid"], True)
chk("delivery settles the retry's own hold", C.balance(ACCT) == 80 and C.compute(C.entries(ACCT))["held"] == 0, C.compute(C.entries(ACCT)))
print("ALL DEFER HOLD CHECKS PASSED")
