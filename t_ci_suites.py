# -*- coding: utf-8 -*-
"""The CI step fails when a suite named in the workflow is not in the tree, instead of skipping it.

The hole this closes: offline.yml named suites that did not exist (t_academic_stats, t_claims_support) and the
step printed "skip ..." and went green, so a run that checked less than it claimed still looked like a pass.
The old code had the same shape when a NameError reached a shipped module.

This file takes the loop body out of the workflow itself and runs it, so it tests the real step, not a copy:
a suite that exists must run, and a suite that does not exist must fail the step with its name in the error.
"""
import io, os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
WF = os.path.join(HERE, ".github/workflows/offline.yml")

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:400]) if x and not c else ""))
    if not c: FAIL.append(n)

text = io.open(WF, encoding="utf-8").read()
lines = text.splitlines()
start = next(i for i, l in enumerate(lines) if "for t in" in l)
end = next(i for i in range(start + 1, len(lines)) if lines[i].strip() == "done")
# the for-header runs over several lines and ends with "; do": the body starts on the line after it
header_end = next(i for i in range(start, end) if "; do" in lines[i])
head = " ".join(l.strip().rstrip("\\").strip() for l in lines[start:header_end + 1])
names = re.findall(r"t_[a-z0-9_]+", head)
body_lines = lines[header_end + 1:end]
indent = min(len(l) - len(l.lstrip()) for l in body_lines if l.strip())
body = "\n".join(l[indent:] if l.strip() else "" for l in body_lines)

ok("continue" not in body, "the step no longer skips a missing suite", [l for l in body.splitlines() if "continue" in l])
ok("::error::" in body, "a missing suite is reported as an error", body)
ok(len(names) >= 15, "the workflow names its suites", len(names))
missing_in_tree = [t for t in names if not os.path.exists(os.path.join(HERE, t + ".py"))]
ok(not missing_in_tree, "every suite named in the workflow is in the tree", missing_in_tree)


def run_loop(suites, workdir):
    script = "set -e\nfor t in %s; do\n%s\ndone\n" % (" ".join(suites), body)
    return subprocess.run(["bash", "-c", script], cwd=workdir, capture_output=True, text=True)


with tempfile.TemporaryDirectory() as d:
    io.open(os.path.join(d, "t_here.py"), "w", encoding="utf-8").write("print('ran ok')\n")
    good = run_loop(["t_here"], d)
    ok(good.returncode == 0 and "ran ok" in good.stdout,
       "a suite that exists is executed by the real step", (good.returncode, good.stdout[-200:], good.stderr[-200:]))
    ok("::error::" not in good.stdout, "and nothing is reported as an error", good.stdout[-200:])

    both = run_loop(["t_here", "t_missing"], d)
    ok(both.returncode != 0, "a suite that does not exist fails the step", (both.returncode, both.stdout[-200:]))
    ok("::error::" in both.stdout and "t_missing" in both.stdout,
       "and the error names the file that is missing", both.stdout[-300:])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
