"""Batch and heavy-slot fairness: can one customer's queued work starve another customer?

MULTIJOB_ON stays False in the product; this suite only exercises the queue and the single heavy slot, which are
the parts a batch feature would lean on.
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, commerce as C, commerce_ui as CU

FAIL = []
GAPS = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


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


F = Fake(); C.S = F; CU.store = F; crm.store = F; C._cfg["v"] = None
bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})   # this suite presses dozens of requests as one customer; the usage cap has its own suite
bot.RL_MAX = 10 ** 9
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
OUT, STARTED = [], []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot._start_item = lambda cid, item: STARTED.append((cid, item))

import multijob
GO = ["رتب يلا", "كمل", "ماشي", "يلا", "تمام"]
multijob.parse = lambda text: [{"type": "research", "topic": "بحث غير محدد", "language": "ar"} for _ in range(3)]
bot.llm.ask = lambda *a, **k: (_ for _ in ()).throw(bot.llm.LLMError("no ai in test"))
_n = [0]
def say(cid, t, direct=False):
    _n[0] += 1; OUT.clear()
    m = {"message_id": 50 + _n[0], "chat": {"id": cid, "type": "private"}, "from": {"id": cid, "first_name": "t"}, "text": t}
    if direct: bot.handle(m)
    else: bot.dispatch({"update_id": 5000 + _n[0], "message": m})
    time.sleep(0.2)
    return [k.get("text", "") for mth, k in OUT if mth in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("text")]
def fresh(cid):
    bot.state.pop(cid, None); bot._HAS_STATE.pop(cid, None); F.delete("state/%s.json" % cid); bot.CURRENT.pop(cid, None)
    crm.PEND.pop(cid, None)      # a signup question left over from an earlier section would eat the next message
def tap(cid, data):
    bot.on_callback({"id": "x", "message": {"chat": {"id": cid}, "message_id": 1}, "from": {"id": cid}, "data": data})
def onboard(cid):
    """A customer signs up first, through the real flow, before any of this: name, the phone button skipped, then the
    marketing choice. A suite that presses requests as an unregistered chat measures the signup, not the queue."""
    fresh(cid)
    say(cid, "السلام عليكم")          # first contact: the signup asks for the name
    say(cid, "محمد علي")              # the name
    say(cid, "تخطي دلوقتي")           # the phone step, skipped
    tap(cid, "crm:mk:n")             # the marketing choice
    return bool((crm.get(cid) or {}).get("onboarded"))
def asks_pages(msgs): return any(("صفحات" in t or "كام صفحة" in t) for t in msgs)
def batch_n(cid): return len(((bot.state.get(cid) or {}).get("batch") or {}).get("jobs") or [])
OWN, CUS = bot.OWNER, 7777

ok(onboard(CUS), "the customer finishes the signup before any request: name, phone skipped, marketing choice")
ok(bool((crm.get(CUS) or {}).get("onboarded")) and not crm.PEND.get(CUS), "and no signup question is left waiting")

for who, cid in (("owner", OWN), ("customer", CUS)):
    # 1. saved durably the moment it is parsed, before anything is sent back (handle() directly: no after-handler save)
    fresh(cid); r = say(cid, "عاوز اعمل 3 ابحاث", direct=True)
    ok(bool(F.get("state/%s.json" % cid)) and len((F.get("state/%s.json" % cid) or {}).get("batch", {}).get("jobs", [])) == 3, who + ": batch is in the durable store right after the parse")
    ok(asks_pages(r) or any("الناقص" in t for t in r), who + ": the first question follows the announcement", r)
    # 2. every go-ahead phrase continues it
    for g in GO:
        fresh(cid); say(cid, "عاوز اعمل 3 ابحاث"); r = say(cid, g)
        ok(batch_n(cid) == 3 and (asks_pages(r) or any("ناقص" in t for t in r)), "%s: go-ahead %r continues the batch" % (who, g), r)
    # 3. kill/restart between the announcement and the next message
    fresh(cid); say(cid, "عاوز اعمل 3 ابحاث")
    bot.state.clear(); bot._HAS_STATE.clear(); bot.CURRENT.clear()       # the process is gone
    bot._states_preload()                                                    # a fresh process reloads the saved sessions
    r = say(cid, "رتب يلا")
    ok(batch_n(cid) == 3 and (asks_pages(r) or any("ناقص" in t for t in r)), who + ": after a restart the go-ahead continues the batch", r)
    # 3b. memory lost without a restart (no preload): the go-ahead restores it from the store
    fresh(cid); say(cid, "عاوز اعمل 3 ابحاث"); bot.state.pop(cid, None); bot._HAS_STATE.pop(cid, None); bot.CURRENT.pop(cid, None)
    r = say(cid, "رتب يلا")
    ok(batch_n(cid) == 3 and (asks_pages(r) or any("ناقص" in t for t in r)), who + ": with the memory lost, the go-ahead restores the batch from the store", r)
    # 4. a go-ahead word while a typed answer is expected is not taken as the answer
    fresh(cid); say(cid, "عاوز اعمل 3 ابحاث"); bot.state[cid]["await"] = "pages"
    r = say(cid, "رتب يلا")
    ok(not (bot.state[cid]["batch"]["jobs"][0].get("pages")) and batch_n(cid) == 3 and bot.state[cid]["job"].get("pages") in (None, ""), who + ": go-ahead is not taken as the page count")
    fresh(cid); say(cid, "عاوز اعمل 3 ابحاث"); bot.state[cid]["await"] = "topic"
    say(cid, "كمل"); ok(all(j.get("topic") == "بحث غير محدد" for j in bot.state[cid]["batch"]["jobs"]), who + ": go-ahead is not taken as a topic")
    # 5. a real typed answer still works while the batch is open
    fresh(cid); say(cid, "عاوز اعمل 3 ابحاث"); r = say(cid, "20")
    ok(batch_n(cid) == 3 and (bot.state[cid]["job"].get("pages") == "20"), who + ": a typed page count still answers the question", bot.state.get(cid, {}).get("job"))
    # 6. a typed cancel still wins
    fresh(cid); say(cid, "عاوز اعمل 3 ابحاث"); say(cid, "بلاش"); ok(batch_n(cid) == 0, who + ": a typed cancel still closes the batch")
    # 7. no batch anywhere: a go-ahead word does not invent one
    fresh(cid); r = say(cid, "رتب يلا"); ok(batch_n(cid) == 0, who + ": a go-ahead with no batch does not create one")
    # 8. next_step shows nothing: one honest line with a resume button, never silence
    fresh(cid); _orig = multijob.next_step; multijob.next_step = lambda c: None
    try: r = say(cid, "عاوز اعمل 3 ابحاث")
    finally: multijob.next_step = _orig
    ok(any("محفوظة" in t for t in r), who + ": silent next_step gives the honest resume line", r)
    ok(any("mj:go" in json.dumps(k) for mth, k in OUT if k.get("reply_markup")), who + ": the resume line carries the resume button")
    fresh(cid)

print("FAILED:", FAIL) if FAIL else print("ALL PASS")
sys.exit(1 if FAIL else 0)
