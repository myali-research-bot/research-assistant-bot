# -*- coding: utf-8 -*-
"""A brand-new customer's first message is usually the request itself. It must be kept and run, never swallowed by the
signup questions, and a repeated request typed at the name step must never be stored as the customer's name.

Both halves are driven through the real bot dispatch (bot.handle), the real customer file (crm) and the real batch
parser hook, with no network and no model. Run: python3 t_newcustomer.py
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "100000001"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, llm, multijob, commerce as C, commerce_ui as CU

llm.ask = lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("no ai in test"))   # no model call anywhere here

FAIL, N = [], [0]
def ok(c, name, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + name + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(name)


class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def get_checked(s, p): return (True, json.loads(s.f[p]) if p in s.f else None)
    def get_text(s, p): return s.f.get(p, "")
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix):
        out = []
        for k in sorted(s.f):
            if k.startswith(prefix + "/") and k.count("/") == prefix.count("/") + 1:
                try: out.append(json.loads(s.f[k]))
                except Exception: pass
        return out


F = Fake()
C.S = F; CU.store = F; bot.store = F; crm.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9
STARTED = []
bot._start_item = lambda cid, item: STARTED.append((cid, item))     # a started request is recorded, never run here

# the parser the bot uses to turn a message into requests: a spy, so the test can see whether the message ever got there
PARSED = []
def parse(text, *a, **k):
    PARSED.append(text)
    return [{"type": "research", "topic": "موضوع %d" % i, "language": "ar"} for i in range(3)]
multijob.parse = parse

OUT = []
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"):
        OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg

_MID = [700]
def say(uid, text):
    _MID[0] += 1
    bot.handle({"chat": {"id": uid}, "from": {"id": uid, "first_name": "x"}, "message_id": _MID[0], "text": text})
    time.sleep(0.05)

def texts(cid): return [t for c, t, _r in OUT if str(c) == str(cid)]
def jobs(cid): return len((((bot.state.get(cid) or {}).get("batch") or {}).get("jobs")) or [])
def asks_pages(cid): return any(("صفحات" in t or "كام صفحة" in t or "الناقص" in t) for t in texts(cid))

REQ = "عاوز اعمل 3 ابحاث"
OLD, NEW, NEW2 = 902, 901, 903

# ---------------------------------------------------------------- baseline: an onboarded customer sends the same request
rec = crm.ensure(OLD, {"from": {"id": OLD, "first_name": "x"}})
rec["onboarded"] = True; crm._save(rec)
OUT.clear(); PARSED.clear()
say(OLD, REQ)
ok(len(PARSED) == 1, "an onboarded customer's message reaches the request parser", PARSED)
ok(jobs(OLD) == 3, "and the request is kept as a batch of 3", jobs(OLD))
base = jobs(OLD)

# ---------------------------------------------------------------- 1. a brand-new customer's first message is the request
OUT.clear(); PARSED.clear()
say(NEW, REQ)
ok(len(PARSED) == 1, "a new customer's first message reaches the request parser", PARSED)
ok(jobs(NEW) == base, "the first request is kept, not swallowed by the signup", (jobs(NEW), base))
ok(asks_pages(NEW) or any("ابحاث" in t for t in texts(NEW)), "the customer hears about the request itself", texts(NEW))
ok(bool(crm.get(NEW)), "and a customer file exists for the chat from message one")

# ---------------------------------------------------------------- 2. the same request typed again at the name step
OUT.clear(); PARSED.clear()
say(NEW2, REQ)                                  # message one: the signup asks for the name
rec2 = crm.get(NEW2) or {}
ok((crm.PEND.get(NEW2) or {}).get("step") in (None, "name"), "the signup opened on its name step", crm.PEND.get(NEW2))
OUT.clear(); PARSED.clear()
say(NEW2, REQ)                                  # the customer repeats the request while the request is still open
rec2 = crm.get(NEW2) or {}
ok(rec2.get("name") != REQ, "a repeated request is not stored as the customer's name", rec2.get("name"))
ok(rec2.get("name") in ("", "x", None), "the name stays empty until the customer actually gives one", rec2.get("name"))
ok(bool(texts(NEW2)), "and the customer is not left silent", texts(NEW2))
ok(jobs(NEW2) == base, "the request is still kept while the signup is unfinished", (jobs(NEW2), base))

# the flow has ended (nothing in progress) and the name is still unanswered: the repeated request must run, not become a name
bot.state.pop(NEW2, None); bot.CURRENT.pop(NEW2, None)
OUT.clear(); PARSED.clear()
say(NEW2, REQ)
rec2 = crm.get(NEW2) or {}
ok(len(PARSED) == 1, "with the chat idle, the repeated request reaches the parser", PARSED)
ok(rec2.get("name") != REQ, "and it is still not the customer's name", rec2.get("name"))
ok(jobs(NEW2) == base, "and it is kept as a request again", (jobs(NEW2), base))

print("\n%s" % ("t_newcustomer: PASS" if not FAIL else "t_newcustomer: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
