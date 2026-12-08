# -*- coding: utf-8 -*-
"""t_defer_cap: a request kept for lack of capacity is not kept forever.

Two cases, both driven through the real queue in bot.py with a mocked store/Telegram:

1) capacity never comes back -> after a bounded number of tries the request is CLOSED with a plain answer, the queue is
   empty, and nothing runs again. "محفوظ للأبد" was worse than "مش هينفع": the customer waited on a promise nobody kept.
2) no provider is allowed for this kind of content at all (llm.NoRouteError) -> it is closed at once with the wording
   for that kind, and it is never queued, never retried, and never promised to be kept.
"""
import os, sys, json, types, time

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
bot.CU.before = lambda cid, paid: True
bot.CU.finish = lambda *a, **k: None
bot.DEFER_FIRST = 1          # a second instead of thirty minutes, so the suite is quick
bot.DEFER_CAP = 1
bot.DEFER_STOP_TRIES = 3     # three tries, then the request is closed

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


def wait_for(pred, timeout=6.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred(): return True
        time.sleep(0.02)
    return pred()


RUNS = []
HOLDS = []


def never(cid, spec):
    """Capacity never comes back: exactly what a spent daily quota with no fallback left looks like."""
    RUNS.append(spec.get("tag"))
    bot.active.pop(cid, None)
    raise llm.CapacityError("quota spent")


bot.BUILDERS["never"] = never

CID = 777001
bot.start_or_queue(CID, "never", {"tag": "cap"}, "طلب")
check(wait_for(lambda: len(RUNS) >= 3), "the request was tried the bounded number of times (%r)" % (RUNS,))
check(wait_for(lambda: any("مش هينفع" in t for t in SENT)), "the customer is told plainly that it will not run")
check(wait_for(lambda: not bot.QUEUE.get(CID)), "the request is closed, not kept")
_n = len(RUNS)
time.sleep(2.5)
check(len(RUNS) == _n, "nothing runs again after it is closed (%d -> %d)" % (_n, len(RUNS)))
check(("queue/%s.json" % CID) not in STORED, "the persisted queue is gone")
check(SENT and "مش هينفع" in SENT[-1], "the last thing said is the plain 'it will not run' answer, not the 'kept' promise")
_kept = sum(1 for t in SENT if "محفوظ ومش هيتلغى" in t)
check(_kept == 1, "the 'kept' promise is said once, not on every retry (%d of %d messages)" % (_kept, len(SENT)))

# 2) a kind with no allowed provider at all: closed at once, with the wording for that kind
SENT.clear(); RUNS.clear()


def noroute(cid, spec):
    RUNS.append(spec.get("tag"))
    bot.active.pop(cid, None)
    raise llm.NoRouteError("no provider may serve file content (image)", "image")


bot.BUILDERS["noroute"] = noroute
CID2 = 777002
bot.start_or_queue(CID2, "noroute", {"tag": "img"}, "صورة")
check(wait_for(lambda: any("الصور مش مدعومة" in t for t in SENT)), "an image with no provider gets the plain 'not supported now' answer")
check(wait_for(lambda: not bot.QUEUE.get(CID2)), "and it is not kept in the queue")
check(len(RUNS) == 1, "it is not retried (%r)" % (RUNS,))
check(not any("محفوظ" in t for t in SENT), "nothing promises it is kept")
check("محفوظ" not in bot._noroute_text("image") and "الصور مش مدعومة" in bot._noroute_text("image"),
      "the wording of a permanent no-route answer never says 'kept'")

# 3) a request waiting behind a closed one must still run, and its hold must not be left open.
#    The stop branch used to return before _pump_queue, so the chat stalled: the request behind it never ran, and a hold
#    taken for it stayed open with no work and nothing said to the customer (the watchdog only watches running requests).
SENT.clear(); RUNS.clear(); HOLDS.clear()
bot.watchdog.release_holds = lambda C, paid: HOLDS.append(paid)
bot.DEFER_STOP_TRIES = 2
CID3 = 777003


def ok_builder(cid, spec):
    RUNS.append(spec.get("tag"))
    bot.active.pop(cid, None)


bot.BUILDERS["okb"] = ok_builder
bot.start_or_queue(CID3, "never", {"tag": "cap2", "_paid": ("points", "acct", 5, "h2")}, "طلب أول")
check(wait_for(lambda: bool(bot.QUEUE.get(CID3))), "the first request is queued while it waits for capacity")
bot.start_or_queue(CID3, "okb", {"tag": "second"}, "طلب تاني")
check(wait_for(lambda: "second" in RUNS), "the request behind a closed one runs instead of stalling (%r)" % (RUNS,))
check(wait_for(lambda: not bot.QUEUE.get(CID3)), "and the chat ends empty")
check(HOLDS and HOLDS[0] == ("points", "acct", 5, "h2"),
      "the closed request's hold was given back, not left open: %r" % (HOLDS,))
check(CID3 not in bot.active, "nothing is left holding the chat")
bot.DEFER_STOP_TRIES = 3

# 4) a permanent no-route inside run_feature says the kind is not supported, never "it was delayed, try again"
SENT.clear()
bot.rate_ask = lambda *a, **k: None
bot.hist_begin = lambda cid: None
bot.hist_commit = lambda *a, **k: None
bot.ask = lambda *a, **k: None


def boom(prog):
    raise llm.NoRouteError("no provider may serve file content (image)", "image")


bot.run_feature(777004, "ترجمة", boom, "translate")
check(any("الصور مش مدعومة" in t for t in SENT), "run_feature says the kind is not supported")
check(not any("التجهيز اتأخر" in t for t in SENT), "and never 'it was delayed, try again'")

print("\nFAILURES:", len(FAILS))
print("ALL DEFER CAP CHECKS PASSED" if not FAILS else "SOME DEFER CAP CHECKS FAILED")
sys.exit(1 if FAILS else 0)
