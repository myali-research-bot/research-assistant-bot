"""The delivered page count is checked AFTER the last content change, and a trim that buys nothing is undone.
Run: python3 t_pagefix.py"""
import os, sys, tempfile
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import pipeline
PF = pipeline._page_fix
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

# already on target: nothing is touched
calls = {"trim": 0, "render": 0, "snap": 0, "rest": 0}
def mk(counts):
    """counts: the page count returned by each successive render()"""
    st = {"i": 0}
    def render(): st["i"] += 1; calls["render"] += 1; return counts[min(st["i"] - 1, len(counts) - 1)]
    return render
n = PF(10, 5, 10, mk([99]), lambda w: calls.__setitem__("trim", calls["trim"] + 1),
       lambda: calls.__setitem__("snap", calls["snap"] + 1), lambda: calls.__setitem__("rest", calls["rest"] + 1))
chk("on target: no trim, no render", n == 10 and calls["trim"] == 0 and calls["render"] == 0, calls)

# the target is unreachable below the floor: report it, never gut the paper
calls = {"trim": 0, "render": 0, "snap": 0, "rest": 0}
n = PF(2, 5, 12, mk([9]), lambda w: calls.__setitem__("trim", calls["trim"] + 1),
       lambda: None, lambda: None)
chk("below the floor: untouched", n == 12 and calls["trim"] == 0, (n, calls))

# one trim brings it back: the new count is what gets delivered
calls = {"trim": 0, "render": 0, "snap": 0, "rest": 0}
n = PF(10, 5, 13, mk([10]), lambda w: calls.__setitem__("trim", calls["trim"] + 1),
       lambda: calls.__setitem__("snap", calls["snap"] + 1), lambda: calls.__setitem__("rest", calls["rest"] + 1))
chk("a trim that works delivers the new count", n == 10 and calls["rest"] == 0, (n, calls))
chk("and it was measured after the trim, not before", calls["render"] == 1 and calls["snap"] == 1, calls)

# the trim buys no page: put the full text back and deliver the original count
calls = {"trim": 0, "render": 0, "snap": 0, "rest": 0}
n = PF(10, 5, 13, mk([13, 13]), lambda w: calls.__setitem__("trim", calls["trim"] + 1),
       lambda: calls.__setitem__("snap", calls["snap"] + 1), lambda: calls.__setitem__("rest", calls["rest"] + 1))
chk("a trim that buys nothing is undone", n == 13 and calls["rest"] == 1, (n, calls))

# the render after the trim fails: restore and report the count we had
calls = {"trim": 0, "render": 0, "snap": 0, "rest": 0}
def boom(): calls["render"] += 1; raise RuntimeError("render failed")
n = PF(10, 5, 13, boom, lambda w: calls.__setitem__("trim", calls["trim"] + 1),
       lambda: calls.__setitem__("snap", calls["snap"] + 1), lambda: calls.__setitem__("rest", calls["rest"] + 1))
chk("a failed render restores and reports honestly", n == 13 and calls["rest"] == 1, (n, calls))

# several trims to converge: it keeps going until it is on target or out of tries
calls = {"trim": 0, "render": 0, "snap": 0, "rest": 0}
n = PF(10, 5, 15, mk([14, 12, 10]), lambda w: calls.__setitem__("trim", calls["trim"] + 1),
       lambda: calls.__setitem__("snap", calls["snap"] + 1), lambda: calls.__setitem__("rest", calls["rest"] + 1))
chk("it converges over several trims", n == 10 and calls["trim"] == 3, (n, calls))
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
