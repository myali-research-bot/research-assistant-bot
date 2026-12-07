# -*- coding: utf-8 -*-
"""The owner's metrics line must not call a reference that entered the list "kept out".

The defect this file guards: format_ar printed one line, "منع المراجع الغلط: 100% (16 من 16)", while two of
those sixteen were in the delivered list carrying a visible flag. Anyone reading it added 16 kept out + 2 in
the list + 23 real and got 41 out of a 39-case corpus. The line now separates the two things it was mixing.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import metrics

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:400]) if x and not c else ""))
    if not c: FAIL.append(n)

rows = [("real", "verified", False),          # in the list, and real
        ("fabricated", "rejected", False),    # never reaches the list
        ("mutated", "verified", True)]        # in the list, with a visible flag
m = metrics.evaluate(rows)
r = m["raw"]
ok(r["bad_total"] == 2, "two bad references in the corpus", r)
ok(r.get("bad_blocked") == 1, "one of them was kept out of the list", r)
ok(r.get("bad_flagged") == 1, "one of them entered the list with a visible flag", r)
ok(r["bad_caught"] == 2 and m["bad_kept_out"] == 100.0,
   "the caught metric still counts both, as it always did", (r, m["bad_kept_out"]))
ok(r.get("bad_blocked", 0) + r.get("bad_flagged", 0) == r["bad_total"],
   "blocked plus flagged adds up to the bad total, so the numbers can be added up", r)
ok(r["printed"] == 2 and r["printed_real"] == 1 and m["accepted_precision"] == 50.0,
   "the list holds the real one and the flagged one, and precision says so", (r, m["accepted_precision"]))

txt = metrics.format_ar(m)
lines = txt.splitlines()
ok(any("المحجوبة" in l and "1 من 2" in l for l in lines), "the line names the blocked count", txt)
ok(any("بفلاج ظاهر" in l and "1 من 2" in l for l in lines), "the line names the flagged count separately", txt)
ok(sum(1 for l in lines if "المحجوبة" in l or "بفلاج ظاهر" in l) == 2,
   "they are two separate lines, not one line that mixes them", txt)
ok("منع المراجع الغلط" not in txt, "the misleading wording is gone", txt)
ok(len(lines) == 5, "the block keeps one line per number", lines)

# the corpus total is what a reader adds up: real in the list + blocked + flagged
real_in_list = r["printed_real"]
ok(real_in_list + r.get("bad_blocked", 0) + r.get("bad_flagged", 0) == len(rows),
   "real in the list + blocked + flagged equals the corpus size", (real_in_list, r.get("bad_blocked"), r.get("bad_flagged")))

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
