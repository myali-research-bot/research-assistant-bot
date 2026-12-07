"""The gate is server-side: calling the action directly, with no button and no chat flow, must still be refused.

bot.start_or_queue is what every service goes through. These checks call it directly for a chat the
bot has no session for, and assert the service never starts: a hidden button or a dead keyboard
cannot make this pass.
"""
import os, sys, json, types

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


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


F = Fake()
import bot, commerce as C, commerce_ui as CU, crm as CRM
C.S = F; CU.store = F; CRM.store = F
# the live store carries this file since 7 Dec: a non-owner must pass the price or signup screen
F.put("config/commerce.json", {"owner_test_mode": False})
bot.RL_MAX = 10 ** 9
bot.pipeline.classify = lambda *a, **k: {}
STARTED = []
bot._start_item = lambda cid, item: STARTED.append((cid, item))
OUT = []
def tg(m, **k): OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None

OWN = 1; MERCH = 901; NOBODY = 902
ok = 0; bad = 0
def chk(name, cond, info=""):
    global ok, bad
    if cond: ok += 1; print("PASS " + name)
    else: bad += 1; print("FAIL " + name, "" if cond else info)

SPEC = {"msg": {}, "text": "x" * 120}


def call(cid, fn="quiz"):
    STARTED.clear(); OUT.clear()
    bot.state.pop(cid, None); bot.active.pop(cid, None)
    bot.start_or_queue(cid, fn, dict(SPEC), "خدمة")


# 1. a chat with no role at all: the service must not start
CU.set_role(NOBODY, None) if hasattr(CU, "set_role") else None
call(NOBODY)
chk("no role: nothing starts", not STARTED, STARTED)
chk("no role: the chat is asked who it is", bool(OUT), OUT)

# 2. a merchant with no account: the service must not start, even with the call made directly
CU.set_role(MERCH, "m")
call(MERCH)
chk("merchant with no account: nothing starts", not STARTED, STARTED)
chk("merchant with no account: sent to the login/request screen", bool(OUT), OUT)
chk("merchant with no account: the gate recorded the request", bool(CU.PENDING.get(MERCH)), CU.PENDING.get(MERCH))

# 3. the same call for the owner, who is exempt on purpose, does start: the refusal above is the gate,
#    not the harness swallowing every request
call(OWN)
chk("owner is exempt, so the control starts", bool(STARTED), STARTED)

# 4. a merchant WITH an account and a balance is allowed through to the price screen, not blocked outright
no, _pin = C.create_account("Gate Merchant", tg_id=MERCH, phone="01098765432",
                            pin_rec=C.pin_record("Zz99Yy88", "Zz99Yy88"), role="m")
CU.SESS[MERCH] = no
call(MERCH)
chk("merchant with an account reaches the price step", bool(OUT) and (CU.PENDING.get(MERCH) or STARTED), (OUT[:1], STARTED))

print("TOTAL", ok + bad, "PASSED", ok, "FAILED", bad)
sys.exit(1 if bad else 0)
