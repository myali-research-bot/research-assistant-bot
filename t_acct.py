"""Accounts and permissions, read-only: who gets an account, what a customer can reach, what only the owner can,
and whether one chat can see another's money. No fix lives in this file; it reports pass/fail per case."""
import os, sys, json, tempfile, time, secrets, types
# no AI and no network in this suite: the model is stubbed out before bot imports it
_llm = types.ModuleType("llm")
class LLMError(Exception): pass
_llm.LLMError = LLMError
_llm.ask = lambda *a, **k: "{}"
_llm.health = lambda: {}
_pl = types.ModuleType("pipeline"); _pl.SYS_AR = "s"; _pl.llm = _llm
_pl.classify = lambda t, m=None: {"text": t}
_pl.build = lambda *a, **k: {}
sys.modules["llm"] = _llm; sys.modules["pipeline"] = _pl
D = tempfile.mkdtemp()
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "5550669288"; os.environ["STORE_LOCAL_DIR"] = D
os.environ["NO_SELF_UPDATE"] = "1"
import store
store.ON = True
import bot, commerce as C, commerce_ui as CU
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)), {"ok": True, "result": {"message_id": len(OUT)}})[1]
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None
bot._state_load = lambda c: None
OWNER = bot.OWNER
A, Bc = 700001, 700002
FAILS = []
def chk(n, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + n + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(n)
def texts(): return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText")]
def accts(): return store.listdir("accounts")

# ---- 1. first contact opens exactly one silent student account for that chat
no1 = CU.ensure_account(A)
rec = C.get_account(no1) if no1 else {}
chk("first contact opens one account", bool(no1) and len(accts()) == 1, (no1, accts()))
chk("it is a student account", rec.get("role") == "s", rec.get("role"))
chk("it is bound to the chat", rec.get("tg") == A, rec.get("tg"))
chk("it carries no PIN", rec.get("auto") is True and not rec.get("h"), (rec.get("auto"), bool(rec.get("h"))))
chk("its balance is zero", C.balance(no1) == 0, C.balance(no1))
no1b = CU.ensure_account(A)
chk("a second message opens nothing new", no1b is None and len(accts()) == 1, (no1b, len(accts())))
# ---- 2. an auto account cannot be logged into (no PIN exists)
chk("no-PIN account refuses every login", C.login(no1, "1234", A)[0] == "bad", C.login(no1, "1234", A))
_S = secrets.token_hex(16)
# ---- 3. the named registration fills the same account, never a second one
C.attach_identity(no1, "سارة حسن علي", None, {"salt": _S, "h": C._hash("43215678", _S)})
chk("named registration does not open a second account", len(accts()) == 1, accts())
chk("the same account now logs in with the PIN", C.login("سارة حسن علي", "43215678", A)[0] == "ok", C.login("سارة حسن علي", "43215678", A))
# ---- 4. the owner's keyboard and commands are not reachable for a customer
kbs = bot._kb_rows(A); kbo = bot._kb_rows(OWNER)
flat = lambda k: [x for row in k for x in row]
chk("owner buttons never appear in a customer keyboard", not any(x in flat(kbs) for x in flat(bot.OWNER_KB)), flat(kbs))
chk("owner buttons do appear for the owner", any(x in flat(kbo) for x in flat(bot.OWNER_KB)), flat(kbo))
before = list(accts()); OUT.clear()
r = bot.kb_press(A, bot.OWNER_KB[0][2])   # "🎁 تزويد نقاط" typed by a customer
chk("a typed owner command does nothing for a customer", r is False and not texts() and accts() == before, (r, texts()))
# ---- 5. one chat cannot see or spend another chat's money
wA = CU.wallet(A); C.topup(wA, "B", "ref-acct-1")
wB = CU.wallet(Bc)
chk("each chat has its own wallet", wA != wB, (wA, wB))
chk("chat A's top-up is invisible in chat B", C.balance(wB) == 0 and C.balance(wA) > 0, (C.balance(wA), C.balance(wB)))
# logging in from another chat with the right PIN is the normal "another device" flow, not a leak: the PIN is the
# credential. What must never work is the same name without it.
chk("chat B cannot enter chat A's account without the PIN", C.login("سارة حسن علي", "99998888", Bc)[0] == "bad", C.login("سارة حسن علي", "99998888", Bc))
C.TGTRY.clear()   # each section is a different person at a different time, not one chat hammering the form
# ---- 6. a stranger guessing PINs cannot lock the owner out of his own account
for _ in range(4):
    C.login(no1, "0000", Bc)
chk("a stranger's wrong PINs do not freeze the account", (C.get_account(no1) or {}).get("status") == "active", (C.get_account(no1) or {}).get("status"))
C.TGTRY.clear()
chk("the owner's own chat still logs in", C.login("سارة حسن علي", "43215678", A)[0] == "ok", C.login("سارة حسن علي", "43215678", A))
# ---- 7. malformed identities are ignored, not acted on
OUT.clear()
for bad in ({}, {"message": {"chat": {"id": A}}, "data": "o:cv"}, {"message": {"chat": {"id": A}, "message_id": 1}, "data": None},
            {"message": {"chat": {"id": A}, "message_id": 1}, "from": {"id": A}, "data": 123}):
    try: bot.on_callback(bad)
    except Exception as ex: chk("malformed callback is ignored (no message_id in the payload)", False, repr(ex)); break
else:
    chk("malformed callbacks are ignored", True)
try:
    bot.handle({"chat": {"id": A}, "from": {"id": A}})
    bot.handle({"chat": {"id": A}, "from": {"id": A}, "text": ""})
    chk("a message with no text does not crash", True)
except Exception as ex:
    chk("a message with no text does not crash", False, repr(ex))
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
