"""Batch and heavy-slot fairness: can one customer's queued work starve another customer?

MULTIJOB_ON stays False in the product; this suite only exercises the queue and the single heavy slot, which are
the parts a batch feature would lean on.
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, commerce as C, commerce_ui as CU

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


F = Fake(); C.S = F; CU.store = F; C._cfg["v"] = None
bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})   # this suite presses dozens of requests as one customer; the usage cap has its own suite
bot.RL_MAX = 10 ** 9
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None
bot._state_load = lambda c: None
OUT, STARTED = [], []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot._start_item = lambda cid, item: STARTED.append((cid, item))
HEAVY = sorted(bot.HEAVY_FNS)[0]
A, B, Cn = 7001, 7002, 7003


def texts(cid):
    return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid)]


def reset():
    bot.active.clear(); bot.QUEUE.clear(); bot.ASTART.clear(); bot.HEAVY_ACT[0] = 0
    try: bot._HEAVY_LAST.clear()
    except Exception: pass
    OUT.clear(); STARTED.clear()


def heavy(cid, label): bot.start_or_queue(cid, HEAVY, {"_paid": True}, label)
def light(cid, label): bot.start_or_queue(cid, "quiz", {"_paid": True}, label)
def finish(cid):
    """What the product does when a job ends: free the chat, free the heavy slot, let everyone try again."""
    bot.active.pop(cid, None)
    bot.HEAVY_ACT[0] = max(0, bot.HEAVY_ACT[0] - 1)
    bot._pump_all()


# 1. one customer's heavy backlog does not block another customer's ordinary request
reset()
heavy(A, "A1")                       # A is now busy with a heavy build
for i in range(2, 6): heavy(A, "A%d" % i)   # and has four more waiting
light(B, "B-light")
ok(any(c == B and it["label"] == "B-light" for c, it in STARTED), "a light request from another customer starts while a heavy backlog waits",
   STARTED)

# 2. only one heavy build runs at a time, across customers
ok(bot.HEAVY_ACT[0] == 1, "one heavy build is running", bot.HEAVY_ACT[0])
heavy(B, "B-heavy")
ok(bot.HEAVY_ACT[0] == 1, "a second heavy build does not start beside the first", bot.HEAVY_ACT[0])

# 3. the order heavy builds start in, once the running one ends
reset()
heavy(A, "A1")
for i in range(2, 6): heavy(A, "A%d" % i)
heavy(B, "B-heavy")
order = []
running = A
for _ in range(6):
    STARTED.clear()
    finish(running)
    started = [it["label"] for c, it in STARTED if it["fn"] == HEAVY]
    if not started: break
    order.append(started[0]); running = [c for c, it in STARTED if it["fn"] == HEAVY][0]
print("     heavy order:", ["A1"] + order)
ok(order[:1] == ["B-heavy"], "another customer's heavy build is not made to wait for a whole backlog", order)
ok(order == ["B-heavy", "A2", "A3", "A4", "A5"], "turns then alternate back to the waiting customer", order)

# 3b. three customers: every waiting customer gets a turn before the backlog owner gets a second one
reset()
heavy(A, "A1")
for i in range(2, 5): heavy(A, "A%d" % i)
heavy(B, "B1"); heavy(Cn, "C1")
order2 = ["A1"]; running = A
for _ in range(6):
    STARTED.clear(); finish(running)
    st = [(c, it) for c, it in STARTED if it["fn"] == HEAVY]
    if not st: break
    order2.append(st[0][1]["label"]); running = st[0][0]
print("     three-customer order:", order2)
ok(order2[:3] == ["A1", "B1", "C1"], "with three customers every turn comes before the backlog continues", order2)

# 4. the queue limit holds per customer, with heavy work only
reset()
heavy(A, "A1")
for i in range(bot.QMAX + 5): heavy(A, "x%d" % i)
ok(len(bot.QUEUE.get(A, [])) == bot.QMAX, "a flood of heavy requests is capped at the queue limit", len(bot.QUEUE.get(A, [])))
ok(any(("الطابور وصل" in t or "مش قادر أستقبل طلب جديد" in t) for t in texts(A)), "and the customer is told the queue is full, in the words the bot uses now", texts(A)[-1:])
light(Cn, "C-light")
ok(any(c == Cn for c, it in STARTED), "a third customer is unaffected by that flood")

# 5. a batch of requests from one message: they queue, run one at a time, and block nobody else
reset()
for i in range(3): heavy(A, "batch%d" % i)
light(B, "B-light")
ok(any(c == B for c, it in STARTED), "a batch from one customer does not stop another customer's request")
ok(bot.HEAVY_ACT[0] == 1, "the batch runs one heavy build at a time", bot.HEAVY_ACT[0])
ok(len(bot.QUEUE.get(A, [])) == 2, "the rest of the batch waits in order", bot.QUEUE.get(A, []))

print("\n%s" % ("t_batchfair: PASS" if not FAIL else "t_batchfair: FAIL " + ", ".join(FAIL))
      + ("  ·  known gaps: " + str(len(GAPS)) if GAPS else ""))
sys.exit(1 if FAIL else 0)
