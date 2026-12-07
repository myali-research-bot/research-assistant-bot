# -*- coding: utf-8 -*-
"""A request the watchdog stopped delivers nothing and charges nothing, and it never touches the request that replaced it."""
import os, sys, json, threading, time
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
OUT = []; FILES = []
bot.tg = lambda m, **k: (OUT.append((m, k.get("text", ""))), {"ok": True, "result": {"message_id": 1}})[1]
bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None; bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot.sendfile = lambda cid, p, cap="": (FILES.append(p), True)[1]
bot.hist_commit = lambda *a, **k: None
bot.rate_ask = lambda *a, **k: None
bot.ask = lambda *a, **k: None
n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)
CID = 555; ACCT = "s555"
C.append(ACCT, "topup", 100, key="t0", pack="G", exp=None, egp=100)
paid = ["s", ACCT, 20, "j555"]
CU.before(CID, paid)
OUT.clear(); FILES.clear()
def job(prog):
    # the watchdog fires while the module is still working: the module finishes anyway
    bot._wd_release_chat(CID)
    prog("خلصت")
    return {"files": [{"path": "/tmp/result.docx", "caption": "Word"}], "text": "الملف جاهز", "notes": ""}
res = bot.run_feature(CID, "تلخيص", job, "summarize")
chk("a stopped request delivers no file", not FILES, FILES)
chk("a stopped request says nothing after the stop", not any("جاهز" in t or "الملف جاهز" in t or "تم التنفيذ" in t for _m, t in OUT), OUT)
chk("a stopped request is not a delivered result", res is None and CU.OUTCOME.get(CID) is False, (res, CU.OUTCOME.get(CID)))
CU.finish(CID, paid, res is not None)
chk("a stopped request is not charged", C.balance(ACCT) == 100, C.balance(ACCT))
# the request that replaced it is untouched
chk("the chat is not left marked busy by the stopped thread", CID not in bot.active, bot.active.get(CID))
CU.before(CID, ["s", ACCT, 20, "j555-b"]); OUT.clear(); FILES.clear()
res2 = bot.run_feature(CID, "تلخيص", lambda prog: {"files": [{"path": "/tmp/ok.docx", "caption": "Word"}], "text": "تم", "notes": ""}, "summarize")
chk("a request started after the stop still delivers", bool(FILES) and res2 is not None, (FILES, res2))
CU.finish(CID, ["s", ACCT, 20, "j555-b"], True)
chk("...and is charged normally", C.balance(ACCT) == 80, C.balance(ACCT))
print("ALL WATCHDOG DELIVERY CHECKS PASSED")
