# -*- coding: utf-8 -*-
"""Load: 1000 customers at once, measured at the queue level. No network, no model, no Telegram, no real store.

What it measures (and what breaks first):
  1. accepting 1000 requests: how many are taken, how long, and how many private-store API calls each one costs
     (the store is a private GitHub repo: 5000 calls/hour per token, and the bot spends them per request);
  2. a chat that sends more than the per-chat cap: is the extra request kept or refused (lost);
  3. the heavy slot (one build at a time across all users): backlog and the wait for the last customer;
  4. the same load after the store starts refusing writes (403, quota spent): are the queues still complete?
"""
import os, sys, json, types, time, threading

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")

# ---------------------------------------------------------------- the store, with the private repo's real budget
QUOTA = 5000                       # GitHub: 5000 authenticated requests per hour
STORE = {"calls": 0, "put": 0, "get": 0, "refused": 0, "items": {}}
SLOCK = threading.Lock()


def _charge(kind):
    with SLOCK:
        STORE["calls"] += 1
        STORE[kind] += 1
        if STORE["calls"] > QUOTA:
            STORE["refused"] += 1
            return False
        return True


store_mod = types.ModuleType("store")
store_mod.ON = True


def _put(p, d):
    if not _charge("put"): return False
    STORE["items"][p] = json.loads(json.dumps(d)); return True


def _get(p, default=None):
    if not _charge("get"): return default
    return STORE["items"].get(p, default)


def _get_checked(p):
    if not _charge("get"): return False, None
    if p not in STORE["items"]: return True, None
    return True, STORE["items"][p]


store_mod.put = _put
store_mod.get = _get
store_mod.get_checked = _get_checked
store_mod.delete = lambda p: STORE["items"].pop(p, None)
store_mod.listdir = lambda prefix: [v for k, v in list(STORE["items"].items()) if k.startswith(prefix + "/")]
store_mod.list_jobs = lambda: []
store_mod.create = lambda p, d: True
store_mod.Cache = dict
sys.modules["store"] = store_mod

import bot

SENT = []
SENT_LOCK = threading.Lock()


def tg(method, **kw):
    if method in ("sendMessage", "editMessageText"):
        with SENT_LOCK: SENT.append(kw.get("text", ""))
    return {"ok": True, "result": {"message_id": len(SENT)}}


bot.tg = tg
bot.send_banner = lambda cid, caption="": False
bot.CU.gate = lambda *a, **k: False      # pricing is not what this suite measures

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


GATE = threading.Event()


def fake(cid, spec):
    if spec.get("heavy"): time.sleep(float(spec.get("work") or 0.05))
    else: GATE.wait(20)
    bot.active.pop(cid, None)
    bot._pump_queue(cid)


bot.BUILDERS["fake"] = fake

# ---------------------------------------------------------------- 1) 1000 customers, one request each
print("\n== 1) 1000 customers, one request each")
t0 = time.time()
before = dict(STORE)
for i in range(1000):
    bot.start_or_queue(10_000 + i, "fake", {"tag": "load"}, "طلب")
accept_s = time.time() - t0
used = STORE["calls"] - before["calls"]
print("   accepted in %.1fs, %.1f ms/request" % (accept_s, 1000 * accept_s / 1000))
print("   store calls: %d (%.1f per request); refused by the quota: %d" % (used, used / 1000.0, STORE["refused"] - before["refused"]))
print("   chats holding a request: %d" % (len(bot.active) + len(bot.QUEUE)))
check(len(bot.active) + len(bot.QUEUE) == 1000, "all 1000 requests are held (none dropped)")
check(not any("مش قادر أستقبل طلب جديد" in t for t in SENT), "no customer was told the bot cannot take the request")
print("   NOTE: %.1f store calls per request against a 5000/hour token budget = the budget is gone at request %d"
      % (used / 1000.0, int(5000 / max(0.01, used / 1000.0))))
GATE.set(); time.sleep(2.0); GATE.clear()
bot.active.clear(); bot.QUEUE.clear()

# ---------------------------------------------------------------- 2) a chat over the per-chat cap
print("\n== 2) one chat sends 20 requests (cap is %d)" % bot.QMAX)
before = dict(STORE); SENT.clear()
CID = 20_000
bot.active[CID] = {}          # a build is running in this chat
lost = 0
for i in range(20):
    bot.start_or_queue(CID, "fake", {"tag": "cap%d" % i}, "طلب %d" % i)
kept = len(bot.QUEUE.get(CID) or [])
refused = sum(1 for t in SENT if "مش قادر أستقبل طلب جديد" in t)
print("   kept %d of 20, refused with a message: %d" % (kept, refused))
check(kept == 20, "a busy chat keeps every request it was sent (none refused, none lost)")
bot.active.clear(); bot.QUEUE.clear()

# ---------------------------------------------------------------- 3) the heavy slot
print("\n== 3) 100 customers, one heavy build each (one build at a time)")
before = dict(STORE)
starts = {}
_orig = bot._exec_item


def _timed(cid, item):
    starts.setdefault(cid, time.time())
    return _orig(cid, item)


bot.HEAVY_FNS.add("fake")      # "fake" stands in for a research/master build: one heavy slot across all customers
bot._exec_item = _timed
t0 = time.time()
for i in range(100):
    bot.start_or_queue(30_000 + i, "fake", {"heavy": True, "work": 0.05}, "بناء")
end = t0
while (bot.active or bot.QUEUE) and time.time() - t0 < 60:
    time.sleep(0.02)
drain = time.time() - t0
wait_last = (max(starts.values()) - t0) if starts else 0
print("   drained in %.1fs, per build %.2fs, last customer waited %.1fs" % (drain, drain / 100.0, wait_last))
print("   at a real 15-minute build: 1000 customers = %.0f hours of backlog" % (1000 * 15 / 60.0))
check(len(starts) == 100, "every heavy request ran (none lost)")
check(wait_last >= 90 * 0.05 * 0.8, "the heavy slot really serialises: the last customer waited %.1fs" % wait_last)
bot._exec_item = _orig
bot.HEAVY_FNS.discard("fake")
bot.active.clear(); bot.QUEUE.clear()

# ---------------------------------------------------------------- 4) the store starts refusing writes
print("\n== 4) 200 new requests after the store quota is spent")
STORE["calls"] = QUOTA + 1     # every write from here is refused
before = dict(STORE)
for i in range(200):
    cid = 40_000 + i
    bot.active[cid] = {}                       # a build is already running in this chat, so the new request is queued
    bot.start_or_queue(cid, "fake", {"tag": "quota"}, "طلب")
held = sum(len(q) for q in bot.QUEUE.values())   # the requests waiting in a queue (the 200 chats marked busy are separate)
persisted = sum(1 for k in STORE["items"] if k.startswith("queue/"))
print("   held in memory: %d, queue files written: %d, store refusals: %d" % (held, persisted, STORE["refused"] - before["refused"]))
check(held == 200, "requests are still held when the store refuses every write")
check(len(bot._QPEND) > 0, "a refused queue write is retried in the background, not given up on (%d chats pending)" % len(bot._QPEND))
STORE["calls"] = 0            # the store answers again
time.sleep(7)
persisted = sum(1 for k in STORE["items"] if k.startswith("queue/"))
print("   queue files written after the store came back: %d" % persisted)
check(persisted > 0, "the queue is written once the store answers again (retried, not dropped)")

print("\nFAILURES:", len(FAILS))
print("ALL LOAD CHECKS PASSED" if not FAILS else "SOME LOAD CHECKS FAILED")
sys.exit(1 if FAILS else 0)
