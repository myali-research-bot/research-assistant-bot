# -*- coding: utf-8 -*-
"""t_defer: a request that finds no capacity is kept and comes back, it does not fail and it is never dropped.

Drives the real queue in bot.py with a mocked store/Telegram and a builder that raises llm.CapacityError the first time.
Checks: the request goes back to the front of the queue with a future defer_until, the customer is told it is kept (and
not asked to send anything again), the order is not marked failed, the payment hold is released, a request sent later
waits behind it, and the job really runs when its time comes.
"""
import os, sys, json, types, time, threading

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")

SENT = []


def tg(method, **kw):
    if method in ("sendMessage", "editMessageText"):
        SENT.append(kw.get("text", ""))
    return {"ok": True, "result": {"message_id": len(SENT)}}


STORED = {}
store_mod = types.ModuleType("store")
store_mod.ON = True
store_mod.put = lambda p, d: STORED.__setitem__(p, json.loads(json.dumps(d))) or True
store_mod.delete = lambda p: STORED.pop(p, None)
store_mod.get = lambda p, default=None: STORED.get(p, default)
store_mod.get_checked = lambda p: (True, STORED.get(p))
store_mod.listdir = lambda prefix: [v for k, v in list(STORED.items()) if k.startswith(prefix + "/")]
store_mod.list_jobs = lambda: []
store_mod.create = lambda p, d: True
store_mod.Cache = dict
sys.modules["store"] = store_mod

import bot, llm

bot.tg = tg
bot.send_banner = lambda cid, caption="": False
bot.CU.gate = lambda *a, **k: False
bot.CU.before = lambda cid, paid: True      # the hold is taken; this suite checks that it is released again
bot.CU.finish = lambda *a, **k: None
bot.DEFER_FIRST = 1          # one second instead of thirty minutes, so the suite is quick
bot.DEFER_CAP = 2

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


def texts(): return [t for _m, t, _k in []] if False else list(SENT)


def wait_for(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred(): return True
        time.sleep(0.02)
    return pred()


CID = 777000
RUNS = []
HOLD_RELEASED = []


def flaky(cid, spec):
    """No capacity the first time, fine the second: exactly what a spent daily quota looks like."""
    RUNS.append(spec.get("tag"))
    if len([r for r in RUNS if r == spec.get("tag")]) == 1:
        bot.active.pop(cid, None)
        raise llm.CapacityError("quota spent")
    bot.active.pop(cid, None)
    bot._pump_queue(cid)


bot.BUILDERS["flaky"] = flaky
bot.watchdog.release_holds = lambda C, paid: HOLD_RELEASED.append(paid)

# 1) the request is put back, not failed
SENT.clear()
bot.start_or_queue(CID, "flaky", {"tag": "one", "_paid": ("points", "acct", 5, "hold-1")}, "طلب")
check(wait_for(lambda: len(RUNS) == 1), "the request ran once and hit no capacity")
check(wait_for(lambda: bool(bot.QUEUE.get(CID))), "the request is back in the chat's queue")
it = (bot.QUEUE.get(CID) or [{}])[0]
check(it.get("tries") == 1 and float(it.get("defer_until") or 0) > time.time(), "it waits for a future time (tries=%r)" % it.get("tries"))
check(wait_for(lambda: any("محفوظ" in t and "مش هيتلغى" in t for t in SENT)), "the customer is told the request is kept")
check(not any("ماتسجلش" in t or "ابعت" in t for t in SENT), "the customer is never asked to send it again")
check(not any("failed" in t.lower() for t in SENT), "no failure is announced")
check(HOLD_RELEASED == [("points", "acct", 5, "hold-1")], "the payment hold of the request is released")
check(("queue/%s.json" % CID) in STORED, "the waiting request is persisted, so a restart keeps it")

# 2) a request sent while it waits goes behind it
bot.start_or_queue(CID, "flaky", {"tag": "two"}, "طلب تاني")
q = bot.QUEUE.get(CID) or []
check(len(q) == 2 and (q[0].get("spec") or {}).get("tag") == "one", "the newer request waits behind the deferred one")

# 3) when its time comes it really runs, in order
check(wait_for(lambda: RUNS == ["one", "one", "two"], 12), "the deferred request ran again by itself, then the one behind it (%r)" % (RUNS,))
check(wait_for(lambda: not bot.QUEUE.get(CID) and CID not in bot.active, 8), "the chat is empty and idle at the end")
check(("queue/%s.json" % CID) not in STORED, "the persisted queue is removed once it is empty")

print("\nFAILURES:", len(FAILS))
print("ALL DEFER CHECKS PASSED" if not FAILS else "SOME DEFER CHECKS FAILED")
sys.exit(1 if FAILS else 0)
