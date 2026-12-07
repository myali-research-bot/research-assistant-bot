# -*- coding: utf-8 -*-
"""Where a long recording is cut into parts (no network, no ffmpeg, no keys).

The bug this covers: the cut search looked only +-90 seconds around the ideal boundary, and when it found no silence
there it cut at the ideal point anyway, in the middle of a word. Each part then goes to the speech model on its own,
so both sides hear half a word and the model writes a word nobody said. That is the invented-word complaint, and it
lands exactly on the boundaries. Here the cut has to sit inside a detected silence whenever the recording has one, and
a longer part is preferred over a cut through speech. A recording with no detected silence at all keeps the old cuts.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import tq

FAILS = []
CHECKS = [0]
def check(ok, msg, info=""):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg + (("  <- " + str(info)[:300]) if info and not ok else ""))
    if not ok: FAILS.append(msg)


def in_silence(cut, sil, tol=0.01):
    """True when the cut instant lies inside a detected silence (a cut there separates no word)."""
    return any(a - tol <= cut <= b + tol for a, b in sil)


def parts_of(cuts, total):
    """The part boundaries make_parts would build: (start, end) pairs from 0 to total."""
    b = [0.0] + list(cuts) + [float(total)]
    return [(b[i], b[i + 1]) for i in range(len(b) - 1)]


# 1) the defect itself: one silence, 400 seconds past the ideal boundary
sil = [(900.0, 906.0)]
cuts = tq.plan_cuts(sil, 1200.0, target=480, window=90)
check(len(cuts) == 1 and in_silence(cuts[0], sil),
      "a silence far from the ideal point is used instead of cutting through a word", cuts)
check(cuts and cuts[0] != 480.0, "the old mid-word cut at the ideal point is gone", cuts)

# 2) every cut sits inside a detected silence wherever the recording has one within reach
def reachable(sil, prev, ideal, total, target):
    """The silences a cut may use: inside the allowed part range, and no more than one target away from the ideal."""
    lo, hi = prev + tq.MIN_PART, total - tq.TAIL
    return [(a, b) for a, b in sil if lo <= (a + b) / 2.0 <= min(hi, ideal + target) and (a + b) / 2.0 >= ideal - target]


def forced_cuts(sil, total, target, window):
    """Cuts the planner had to force through speech, each with the silence field it had to choose from."""
    out, prev = [], 0.0
    for cut in tq.plan_cuts(sil, total, target=target, window=window):
        if not in_silence(cut, sil):
            out.append((cut, reachable(sil, prev, prev + target, total, target)))
        prev = cut
    return out


dense = {
    "silences every 40 seconds": ([(t, t + 1.5) for t in range(30, 3600, 40)], 3600.0),
    "a single short silence": ([(510.0, 510.6)], 900.0),
    "a three hour lecture with pauses": ([(t, t + 2.0) for t in range(120, 10800, 137)], 10800.0),
    "pauses only just outside the old window": ([(t, t + 1.0) for t in (620, 1100, 1580)], 2100.0),
}
for name, (s, tot) in dense.items():
    cs = tq.plan_cuts(s, tot, target=480, window=90)
    bad = [c for c in cs if not in_silence(c, s)]
    check(not bad, "every cut is inside a detected silence: " + name, (cs, bad))

# 3) a recording with almost no silence still gets parts: a cut through speech is allowed only when no silence was in
#    reach, which is the whole point of widening the search instead of giving up at the old +-90 seconds
sparse = {
    "one long silence late in the file": ([(1700.0, 1712.0)], 1800.0),
    "silences bunched near the start": ([(130.0, 133.0), (150.0, 154.0), (200.0, 204.0)], 2400.0),
}
for name, (s, tot) in sparse.items():
    cs = tq.plan_cuts(s, tot, target=480, window=90)
    forced = forced_cuts(s, tot, 480, 90)
    check(all(not cands for _c, cands in forced), "a cut through speech only when no silence was in reach: " + name, forced)
    check(len(forced) < len(cs), "at least one silence was still used: " + name, (cs, forced))

# 3b) a recording with no detected silence at all: the same cuts as before, and nothing crashes
cs = tq.plan_cuts([], 1200.0, target=480, window=90)
check(cs == [480.0, 960.0], "a recording with no silence at all still gets the ideal cuts", cs)
check(tq.plan_cuts(None, 300.0, target=480, window=90) == [], "a short recording is never cut", tq.plan_cuts(None, 300.0))
check(tq.plan_cuts([(5.0, 3.0)], 1200.0, target=480, window=90) == [480.0, 960.0],
      "a malformed silence (end before start) is ignored, not used as a cut", tq.plan_cuts([(5.0, 3.0)], 1200.0))

# 4) the parts the cuts produce cover the whole recording: no gap, no overlap, no lost tail
for name, (s, tot) in dict(dense, **sparse).items():
    cs = tq.plan_cuts(s, tot, target=480, window=90)
    ps = parts_of(cs, tot)
    ok_cover = ps[0][0] == 0.0 and ps[-1][1] == tot and all(abs(ps[i][1] - ps[i + 1][0]) < 1e-9 for i in range(len(ps) - 1))
    ok_order = all(a < b for a, b in ps) and all(cs[i] < cs[i + 1] for i in range(len(cs) - 1))
    check(ok_cover and ok_order, "the parts cover the recording end to end, in order: " + name, ps)

# 5) no part is uselessly short, and no part grows past what one speech call should carry
for name, (s, tot) in dict(dense, **sparse).items():
    ps = parts_of(tq.plan_cuts(s, tot, target=480, window=90), tot)
    short = [(a, b) for a, b in ps if (b - a) < tq.MIN_PART and b != tot]
    long_ = [(a, b) for a, b in ps if (b - a) > 2 * 480 + 90]
    check(not short, "no part is shorter than MIN_PART: " + name, short)
    check(not long_, "no part is longer than two targets: " + name, long_)

# 6) the tail is never a sliver
cs = tq.plan_cuts([(t, t + 1.0) for t in range(20, 1000, 25)], 1000.0, target=480, window=90)
check(all(1000.0 - c >= tq.TAIL for c in cs), "no cut leaves a tail shorter than TAIL seconds", cs)

# 7) no regression where the old code was right: a pause near the boundary is still the cut
s = [(t, t + 2.0) for t in range(30, 3600, 40)]
cs = tq.plan_cuts(s, 3600.0, target=480, window=90)
first = [c for c in cs if c > 0][0]
check(abs(first - 480.0) <= 90 and in_silence(first, s),
      "a pause near the ideal boundary is still the cut, as before", first)

# 8) the cut is never before the previous part had room to be useful
cs = tq.plan_cuts([(121.0, 128.0), (1300.0, 1310.0)], 2000.0, target=480, window=90)
check(all(c >= tq.MIN_PART for c in cs), "no cut falls inside the first MIN_PART seconds", cs)

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
