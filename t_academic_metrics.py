# -*- coding: utf-8 -*-
"""The metric arithmetic, on canned rows: a perfect run, a false accept, a false reject, an empty corpus."""
import sys, os, io, contextlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
with contextlib.redirect_stdout(io.StringIO()):
    import t_academic_verify as TV
from academic import metrics

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

perfect = [("real", "verified", False), ("real", "verified", False), ("real", "single_source", False),
           ("fabricated", "rejected", False), ("mutated", "rejected", False), ("retracted", "retracted", False)]
m = metrics.evaluate(perfect)
ok(m["bad_kept_out"] == 100.0, "a perfect run keeps every bad reference out", m["bad_kept_out"])
ok(m["false_reject"] == 0.0, "a perfect run rejects no real reference", m["false_reject"])
ok(m["coverage"] == 100.0, "coverage counts single_source as confirmed", m["coverage"])
ok(m["accepted_precision"] == 100.0, "every entry in the printed list counts as accepted", m["accepted_precision"])
ok(m["raw"]["printed"] == 3, "single_source is counted as printed, because it enters the list", m["raw"])

leaky = perfect + [("fabricated", "verified", False)]
m = metrics.evaluate(leaky)
ok(m["bad_kept_out"] == 75.0, "a fabricated reference that slips through shows up as 75%", m["bad_kept_out"])
ok(m["accepted_precision"] == 75.0, "and it drags accepted precision down with it", m["accepted_precision"])

flagged = perfect + [("mutated", "verified", True)]
m = metrics.evaluate(flagged)
ok(m["bad_kept_out"] == 100.0, "a bad reference accepted only with a visible flag counts as caught", m["bad_kept_out"])
ok(m["accepted_precision"] == 75.0, "but it still counts against accepted precision", m["accepted_precision"])

strict = perfect + [("real", "rejected", False)]
m = metrics.evaluate(strict)
ok(m["false_reject"] == 25.0, "one real reference rejected out of four is 25%", m["false_reject"])
ok(m["coverage"] == 75.0, "and coverage falls with it", m["coverage"])

m = metrics.evaluate([])
ok(all(m[k] is None for k in ("bad_kept_out", "false_reject", "coverage", "accepted_precision")),
   "an empty corpus gives no numbers instead of zeros", m)
txt = metrics.format_ar(metrics.evaluate(perfect))
ok("100.0%" in txt and "منع المراجع الغلط" in txt, "the Arabic summary carries the numbers", txt)

m = metrics.evaluate([("real", "unparsed", False)])
ok(m["false_reject"] == 0.0 and m["coverage"] == 0.0, "an unreadable line is not counted as rejected", m)

# a corpus entry that cannot be read must not be silently dropped from the metrics
class FakeEngine:
    pass
corpus = [{"id": "x", "kind": "real", "line": "???"}, {"id": "y", "kind": "fabricated", "line": "10.9999/nope.1"}]
res = metrics.run(corpus, net=TV.FakeNet([("api/handles/", {"responseCode": 100})]))
ok(len(res["rows"]) == 2, "every corpus entry produces a row", res["rows"])
ok(res["rows"][0][1] == "unparsed", "an unreadable entry is recorded as unparsed", res["rows"][0])
ok(res["rows"][1][1] == "rejected", "a fabricated DOI is rejected", res["rows"][1])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
