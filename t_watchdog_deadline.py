# -*- coding: utf-8 -*-
"""The no-hang guard must never cut a request before the module running it gives up by itself."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("NO_SELF_UPDATE", "1")
import watchdog, modB_convert, modD_cite_history_grammar as modD
n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

for fn, deadline in (("summarize", modB_convert.DEADLINE_SECONDS), ("cite", modD.DEADLINE_SECONDS), ("grammar", modD.DEADLINE_SECONDS)):
    chk("%s: the guard outlives the module deadline (%ss)" % (fn, deadline), watchdog.limit_for(fn) > deadline, watchdog.limit_for(fn))
chk("the guard keeps its own limit where the module has no deadline", watchdog.limit_for("transcribe") == 1800, watchdog.limit_for("transcribe"))
chk("an unmapped feature keeps the default", watchdog.limit_for("defdeck") == watchdog.LIMITS["default"], watchdog.limit_for("defdeck"))

class C:
    def __init__(s): s.released = []
    def entries(s, a): return [{"id": "e-hold-hid", "type": "hold"}]
    def release(s, a, k, why=""): s.released.append((a, k, why))
    def _safe(s, x): return x
msgs = []; c = C(); T = 1000.0
e = watchdog.begin(9, "summarize", paid=("acct1", "s", 12, "hid"), now=T)
watchdog.tick(lambda cid, t: msgs.append(t), c, lambda cid: None, now=T + modB_convert.DEADLINE_SECONDS + 10)
chk("a summarize still inside its module deadline is not killed", not e["dead"], (e["dead"], msgs))
chk("...and the customer is not told it was stopped", not any("فوقفته" in m for m in msgs), msgs)
chk("...and the hold is left alone", not c.released, c.released)
lim = watchdog.limit_for("summarize")
watchdog.tick(lambda cid, t: msgs.append(t), c, lambda cid: None, now=T + lim + 1)
chk("past the guard limit the request is killed", e["dead"])
chk("...the hold is released", bool(c.released) and c.released[0][1] == "hid", c.released)
chk("...and the customer is told nothing was charged", bool(msgs) and "اتخصمت" in msgs[-1], msgs)
print("ALL WATCHDOG DEADLINE CHECKS PASSED")
