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
import teststore
teststore.install(F)   # crm/commerce/multijob hold their own store reference: without this every customer-file write fails with "id allocation failed" and the suite never exercises that path
bot.store = F
import crm
ok(crm.store is F and C.S is F and bot.store is F, "every module writes to the fake store: a customer-file write cannot fail silently")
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
    for _t in list(getattr(bot, "_PUMP_TIMERS", {}).values()):   # a timer left by the previous section must not pump this one
        try: _t.cancel()
        except Exception: pass
    getattr(bot, "_PUMP_TIMERS", {}).clear()
    try: bot.ORDER_OF.clear()
    except Exception: pass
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

# 4. a flood of requests is never refused: each one is kept and told so, and each one runs in the end
#    bot.py:778 - QMAX is how much of a chat's backlog is shown as one block, not a refusal point: "a request is never
#    refused at it (see start_or_queue)". The old check here proved the opposite (a cap at QMAX plus a "queue is full"
#    notice), which is the policy 0002 removed on purpose.
reset()
FLOOD = 15
for i in range(FLOOD): heavy(A, "x%d" % i)
running = [it["label"] for c, it in STARTED]
q = list(bot.QUEUE.get(A, []) or [])
_now = time.time()
deferred = [it for it in q if float(it.get("defer_until") or 0) > _now]   # kept, waiting for capacity to come back
waiting = [it for it in q if not (float(it.get("defer_until") or 0) > _now)]
ok(len(running) == 1, "the first request of a flood starts at once", running)
ok(len(running) + len(waiting) + len(deferred) == FLOOD,
   "no request is refused: %d running + %d waiting + %d deferred = %d sent" % (len(running), len(waiting), len(deferred), FLOOD),
   (len(running), len(waiting), len(deferred)))
kept = set(running) | {it["label"] for it in q}
ok(kept == {"x%d" % i for i in range(FLOOD)}, "all %d requests are still accounted for, none lost silently" % FLOOD, sorted(kept))
ok(not any(("الطابور وصل" in t or "مش قادر أستقبل طلب جديد" in t) for t in texts(A)),
   "the customer is never told the queue is full", texts(A)[-1:])
ok(sum(1 for t in texts(A) if "تم الاستلام" in t) == len(q), "every kept request got its own «تم الاستلام» card",
   [t[:40] for t in texts(A)])
light(Cn, "C-light")
ok(any(c == Cn for c, it in STARTED), "a third customer is unaffected by that flood")
# the ones past the old limit are not just held: they run later, in the order they arrived, on their own chat
seen = [running[0]] if running else []
cur = A
for _ in range(FLOOD + 2):
    STARTED.clear(); finish(cur)
    st = [(c, it) for c, it in STARTED if it["fn"] == HEAVY]
    if not st: break
    seen.append(st[0][1]["label"]); cur = st[0][0]
ok(seen == ["x%d" % i for i in range(FLOOD)], "every request in the flood runs in the end, in arrival order", seen)
ok(not bot.QUEUE.get(A), "and the queue is empty when the flood is done", bot.QUEUE.get(A))

# 5. a batch of requests from one message: they queue, run one at a time, and block nobody else
reset()
for i in range(3): heavy(A, "batch%d" % i)
light(B, "B-light")
ok(any(c == B for c, it in STARTED), "a batch from one customer does not stop another customer's request")
ok(bot.HEAVY_ACT[0] == 1, "the batch runs one heavy build at a time", bot.HEAVY_ACT[0])
ok(len(bot.QUEUE.get(A, [])) == 2, "the rest of the batch waits in order", bot.QUEUE.get(A, []))

# 6. a request that finds no capacity waits on a bounded schedule, however deep the backlog behind it
#    DEFER_FIRST/DEFER_CAP/DEFER_MAX/DEFER_STOP_TRIES in bot.py: the wait doubles from 30 minutes but never passes 12
#    hours, the customer is told in plain words at the last try, the chat keeps one timer and one stored record - and at
#    the stop the request is CLOSED with a plain answer instead of being kept forever.
reset()
item = {"fn": HEAVY, "spec": {"_paid": None}, "label": "d0"}   # nothing paid yet: release_holds must stay quiet
bot._defer_item(A, dict(item))
waits, tries = [], []
for _ in range(bot.DEFER_STOP_TRIES - 2):
    q = bot.QUEUE.get(A) or []
    it = q.pop(0)                                    # taken out to run, then put back because there was no capacity
    if not q: bot.QUEUE.pop(A, None)
    bot._defer_item(A, it)
    head = (bot.QUEUE.get(A) or [{}])[0]
    waits.append(round(float(head.get("defer_until") or 0) - time.time(), 1))
    tries.append(int(head.get("tries") or 0))
    if len(bot.QUEUE.get(A) or []) != 1: break
ok(len(bot.QUEUE.get(A) or []) == 1, "a deferred request is put back once, never copied", len(bot.QUEUE.get(A) or []))
ok(all(bot.DEFER_FIRST - 2 <= w <= bot.DEFER_CAP + 2 for w in waits), "every wait is between DEFER_FIRST and DEFER_CAP", waits)
ok(max(waits) <= bot.DEFER_CAP + 2 and waits[-1] <= bot.DEFER_CAP + 2, "the wait stops growing at the 12-hour cap", waits[-3:])
ok(tries == sorted(tries) and tries[-1] == bot.DEFER_STOP_TRIES - 1, "the try count keeps counting up to the stop", tries)
ok(any("اتأخر أكتر من المتوقع" in t for t in texts(A)), "at DEFER_MAX the customer is told the truth in plain words, once", texts(A)[-2:])
ok(len(bot._PUMP_TIMERS) == 1, "the chat keeps one wake-up timer, not one per request", list(bot._PUMP_TIMERS))
q = bot.QUEUE.get(A) or []
it = q.pop(0)
if not q: bot.QUEUE.pop(A, None)
bot._defer_item(A, it)                               # the try that reaches the stop
ok(not bot.QUEUE.get(A), "at the stop the request is closed, not kept forever", bot.QUEUE.get(A))
ok(any("مش هينفع" in t for t in texts(A)), "and the customer is told plainly that it will not run", texts(A)[-2:])
reset()
for i in range(200): heavy(A, "m%d" % i)             # a deep backlog: nothing refused, and nothing per-request kept
keys = [k for k in F.f if k.startswith("queue/")]
ok(len(bot.QUEUE.get(A, []) or []) == 199, "a 200-request backlog is kept whole", len(bot.QUEUE.get(A, []) or []))
ok(len(keys) == 1, "and it is one stored record for the chat, not one per request", keys)
ok(len(bot._PUMP_TIMERS) <= 1, "and at most one timer for the chat", list(bot._PUMP_TIMERS))

print("\n%s" % ("t_batchfair: PASS" if not FAIL else "t_batchfair: FAIL " + ", ".join(FAIL))
      + ("  ·  known gaps: " + str(len(GAPS)) if GAPS else ""))
sys.exit(1 if FAIL else 0)
