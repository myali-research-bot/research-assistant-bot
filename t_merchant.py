"""The merchant creation path from the owner's approval screen, fake data only: no real account, no real money.
Nothing here changes a price, a balance rule or a permission; it proves what the code already does."""
import os, sys, json, tempfile, types, time, secrets
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "5550669288"; os.environ["NO_SELF_UPDATE"] = "1"
os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
_llm = types.ModuleType("llm"); _llm.LLMError = Exception; _llm.ask = lambda *a, **k: "{}"; _llm.health = lambda: {}
_pl = types.ModuleType("pipeline"); _pl.SYS_AR = "s"; _pl.llm = _llm; _pl.classify = lambda t, m=None: {"text": t}
sys.modules["llm"] = _llm; sys.modules["pipeline"] = _pl
import store; store.ON = True
import bot, commerce as C, commerce_ui as CU
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)), {"ok": True, "result": {"message_id": len(OUT)}})[1]
bot.ask = lambda cid, t, rows, **k: (OUT.append(("ask", {"text": t})), True)[1]
bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
OWNER = bot.OWNER; M = 950001; STRANGER = 950002
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else " :: " + str(extra)))
    if not c: FAILS.append(n)
def said(): return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText", "ask")]
def accts(): return [a for a in store.listdir("accounts") if isinstance(a, dict)]
PIN = "48213657"; SALT = secrets.token_hex(16)
def req(P, name="محمد التاجر", status="review", cid=None):
    r = {"id": P, "cid": cid or M, "kind": "merch", "pack": "A", "name": name, "phone": None,
         "egp": C.cfg()["packs"]["A"]["egp"], "status": status, "ts": time.time(),
         "pin": {"salt": SALT, "h": C._hash(PIN, SALT)}}
    store.put(f"pay/{P}.json", r); return r
def rec(P): return store.get(f"pay/{P}.json", None)
req("PSTR"); OUT.clear()
CU.on_cb(STRANGER, "cmo:ok:PSTR")
chk("a stranger's approval does nothing", (rec("PSTR") or {}).get("status") == "review" and not accts(), ((rec("PSTR") or {}).get("status"), len(accts())))
req("PREJ"); OUT.clear(); CU._owner_decide(OWNER, "no", "PREJ")
chk("a rejection opens no account", not accts(), accts())
chk("a rejection marks the record rejected", (rec("PREJ") or {}).get("status") == "rejected", (rec("PREJ") or {}).get("status"))
req("POK"); OUT.clear(); CU._owner_decide(OWNER, "ok", "POK")
A = rec("POK") or {}; no = A.get("acct"); acct = C.get_account(no) if no else {}
chk("approval creates exactly one account", len(accts()) == 1 and bool(no), (len(accts()), no))
chk("the account is a merchant account", acct.get("role") == "m", acct.get("role"))
chk("it is bound to the merchant's chat", acct.get("tg") == M, acct.get("tg"))
chk("it carries the points of the pack he paid for", C.balance(no) == C.cfg()["packs"]["A"]["points"], C.balance(no))
chk("the record is approved with its account", A.get("status") == "approved" and A.get("acct") == no, (A.get("status"), A.get("acct")))
chk("the chat is now a merchant", CU.get_role(M) == "m", CU.get_role(M))
chk("he is told his account name and balance", any("تم تفعيل حسابك" in t and "رصيدك" in t for t in said()), said()[-2:])
chk("his own PIN logs him in", C.login("محمد التاجر", PIN, M)[0] == "ok", C.login("محمد التاجر", PIN, M))
before = C.balance(no); OUT.clear(); CU._owner_decide(OWNER, "ok", "POK")
chk("a second approval of the same request does nothing", len(accts()) == 1 and C.balance(no) == before, (len(accts()), C.balance(no), before))
# a different person asking for a name someone else already has: that must never reuse the first man's account
req("PNAME", name="محمد التاجر", cid=950003); OUT.clear(); CU._owner_decide(OWNER, "ok", "PNAME")
chk("a taken name opens no account", len(accts()) == 1, len(accts()))
chk("he is asked for another name", (rec("PNAME") or {}).get("status") == "needs_name" and any("اسم تاني" in t for t in said()), (rec("PNAME") or {}).get("status"))
CU._pend_put(M, {"fn": "job", "spec": {"job": {"type": "research", "topic": "x", "pages": 10}}, "label": "بحث", "tok": "t9"})
OUT.clear(); CU.price_screen(M)
pts = C.points_for("research", 10, True)
chk("a merchant sees points, not a price", any("التكلفة" in t and "نقطة" in t for t in said()), said()[-1:])
chk("the charge is 60% of the student price", pts == round(C.student_price("research", 10) * C.cfg()["merchant_factor"]), (pts, C.student_price("research", 10)))
chk("the merchant price table is untouched", (C.student_price("research", 10), C.student_price("cv", 1)) == (30, 60), (C.student_price("research", 10), C.student_price("cv", 1)))
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
