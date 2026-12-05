"""The price screen's wording must match the price table: which band the quoted price covers, and what the tail does.
No price is asserted to change here; the numbers are read from the table and the text must follow them."""
import os, sys, json, tempfile, types
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "5550669288"; os.environ["NO_SELF_UPDATE"] = "1"
os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import store
store.ON = True
_db = {}
store.get = lambda p, d=None: _db.get(p, d); store.put = lambda p, v: (_db.__setitem__(p, v), True)[1]
store.delete = lambda p: _db.pop(p, None)
store.listdir = lambda pre, **k: [v for k2, v in list(_db.items()) if k2.startswith(pre)]
import bot, commerce as C, commerce_ui as CU
ASKED = []
bot.ask = lambda cid, t, rows, **k: (ASKED.append(t), True)[1]
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
CID = 910001
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else " :: " + str(extra)))
    if not c: FAILS.append(n)
def screen(fn, spec):
    ASKED.clear(); CU._pend_put(CID, {"fn": fn, "spec": spec, "label": "x", "tok": "t1"}); CU.price_screen(CID)
    return ASKED[-1] if ASKED else ""
P = C.cfg()["prices"]
for svc, fn in (("translate", "translate"), ("summarize", "summarize"), ("rewrite", "rewrite")):
    first = P[svc][0][0]; last = P[svc][-1][0]; price = C.student_price(svc, 1)
    txt = screen(fn, {"msg": "", "_pend": True})
    chk(f"{svc}: the quote is the first band's price", price == P[svc][0][1], (price, P[svc][0][1]))
    chk(f"{svc}: the screen says the price covers up to {first} pages", f"لحد {bot._ar(first)} صفحات" in txt, txt[-120:])
    chk(f"{svc}: the old 'first 5 pages' claim is gone", "أول 5" not in txt, txt[-120:])
    chk(f"{svc}: the screen explains the tail after {last} pages", (f"بعد {bot._ar(last)} صفحة" in txt) and (f"{bot._ar(C.TAIL_EGP)} جنيه" in txt), txt[-120:])
    chk(f"{svc}: the price itself is unchanged", price == P[svc][0][1], price)
# a service that is not tailed must not claim a tail
txt = screen("cv", {"msg": ""})
chk("cv: no tail sentence on a flat service", "بيتزود" not in txt, txt[-120:])
# and a measured file keeps its own honest line
txt = screen("translate", {"msg": "", "_units": 30, "_unit": "صفحة"})
chk("a measured file says the price is on its real size", "حجمه الفعلي" in txt and "الملف: 30 صفحة" in txt, txt[-160:])
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
