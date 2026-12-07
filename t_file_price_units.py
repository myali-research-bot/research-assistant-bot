# -*- coding: utf-8 -*-
"""A file that is summarized or rewritten is priced on its real size, not on one page."""
import os, sys, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["OWNER_FREE"] = "0"
import bot, commerce as C, commerce_ui as CU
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
    def get_checked(s, p): return (True, json.loads(s.f[p])) if p in s.f else (True, None)
F = Fake(); C.S = F; CU.store = F; C._cfg["v"] = None
import store as _store
for _n in ("create", "get", "get_checked", "put", "delete", "listdir"): setattr(_store, _n, getattr(F, _n))
_store.ON = True
n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)
OUT = []; STARTED = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg; bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None; bot._state_load = lambda c: None
bot._start_item = lambda cid, item: STARTED.append((cid, item))
def last(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid): return k.get("text", "")
    return ""
SID = 777
F.put("config/commerce.json", {"owner_test_mode": False}); C._cfg["v"] = None
CU.set_role(SID, "s")
path = os.path.join(tempfile.mkdtemp(), "long.txt")
open(path, "w", encoding="utf-8").write("سطر تجريبي في ملف طويل فيه كلام كتير. " * 4000)
import filetr
_kind, N = filetr.count_units(path)
chk("the fixture is longer than the first price tier", N > 15, N)
bot.get_file = lambda msg: (path, "text/plain")
def price_for(fn):
    spec = {"msg": {"document": {"file_id": "F1", "file_name": "long.txt", "mime_type": "text/plain"}}, "length": "medium", "mode": "paraphrase"}
    OUT.clear(); STARTED.clear()
    bot.start_or_queue(SID, fn, spec, "طلب")
    return spec, last(SID)
spec, t = price_for("summarize")
chk("summarize counts the file before the price", spec.get("_units") == N, spec)
chk("summarize is held at the price screen", not STARTED, STARTED)
chk("summarize shows the price for the real size", bot._ar(C.student_price("summarize", N)) in t, t)
chk("summarize does not show the one-page price", ("السعر: " + bot._ar(C.student_price("summarize", 1)) + " جنيه") not in t, t)
chk("no invented 'first 5 pages' line in the price message", "أول 5" not in t, t)
spec2, t2 = price_for("rewrite")
chk("rewrite counts the file before the price", spec2.get("_units") == N, spec2)
chk("rewrite shows the price for the real size", bot._ar(C.student_price("rewrite", N)) in t2, t2)
spec3, t3 = price_for("translate")
chk("translate still counts the file (no change)", spec3.get("_units") == N, spec3)
chk("translate shows the price for the real size (no change)", bot._ar(C.student_price("translate", N)) in t3, t3)
print("ALL FILE PRICE CHECKS PASSED")
