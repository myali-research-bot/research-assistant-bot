# -*- coding: utf-8 -*-
"""Four small consistencies that were wrong at once, each one visible to a user or to the owner's numbers.

1. accepted_precision counted only "verified" references, while the printed list has also carried
   single_source ones since they were let back in. A fabricated reference that slipped through as
   single_source therefore never dented the number.
2. the held-back heading said "not checked against the source", which is false for a rejected reference
   and for one the engine had no room to check.
3. the single-source section kept the "•" that plain_ar removed from the other sections.
4. offline.yml named t_academic_stats, a file that is not in the tree, so CI skipped it on every run. The suite
   now exists (academic/stats.py), and the check below holds the pair together in the other direction: a name in
   the workflow with no file is still an error, and the suite that used to be skipped is now named and in the tree.
"""
import io, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modD_cite_history_grammar as modD
import academic.engine as acad
from academic import metrics
from academic.models import QualityRecord

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

HERE = os.path.dirname(os.path.abspath(__file__))

# ---- 1. the precision number covers the list that ships
rows = [("real", "verified", False), ("real", "single_source", False), ("fabricated", "single_source", False)]
m = metrics.evaluate(rows)
ok(m["raw"]["printed"] == 3, "every reference in the printed list is counted", m["raw"])
ok(m["accepted_precision"] == 66.7, "a fabricated reference that entered as single_source lowers precision",
   m["accepted_precision"])
m2 = metrics.evaluate([("real", "verified", False), ("real", "single_source", False)])
ok(m2["accepted_precision"] == 100.0 and m2["raw"]["printed"] == 2,
   "two real references, one of them single-source, are both printed and both count", m2)

# ---- 2 and 3. the file's own words
GOOD = {"title": "Verified spaced retrieval practice", "authors": ["Hassan, M."], "year": 2020,
        "doi": "10.1/good", "venue": "Journal of Learning"}
ONE = {"title": "Single source vocabulary study", "authors": ["Ali, S."], "year": 2021, "doi": None,
       "venue": "Journal of Language Teaching"}
SKIP = {"title": "Skipped beyond the limit paper", "authors": ["Later, D."], "year": 2016, "doi": "10.1/skip",
        "venue": "Journal of Limits"}

def fake_check(items, net=None, progress=None, **kw):
    return {"records": [QualityRecord(reference=GOOD, status="verified", doi="10.1/good"),
                        QualityRecord(reference=ONE, status="single_source", doi=None,
                                      reasons=["R2: only one registry answered"])],
            "unparsed": [], "skipped": [SKIP], "errors": [], "checked": 2,
            "counts": {"verified": 1, "single_source": 1, "unverified": 0, "rejected": 0, "retracted": 0,
                       "flagged": 0, "not_checked": 1, "unparsed": 0}}

acad.check = fake_check
out = modD.run_cite([GOOD, ONE, SKIP], style="apa", workdir=tempfile.mkdtemp())
import docx
paras = [p.text for p in docx.Document(out["files"][0]["path"]).paragraphs]
joined = "\n".join(paras)
ok(any("السبب مكتوب جنب كل واحد" in t for t in paras), "the held-back heading says the reason is written beside it",
   [t for t in paras if "مراجع مش داخلة" in t])
ok("ما اتحققتش من المصدر" not in joined, "it no longer claims every held-back reference was not checked",
   [t for t in paras if "مراجع مش داخلة" in t])
ok("•" not in joined, "no section keeps the bullet the others dropped", [t for t in paras if "•" in t])
ok(any("مصدر واحد" in t for t in paras), "the single-source section is still there", paras)

# ---- 4. every suite named in CI exists in the tree
wf = io.open(os.path.join(HERE, ".github/workflows/offline.yml"), encoding="utf-8").read()
block = wf[wf.index("for t in"):wf.index("; do")]
names = [t for t in re.split(r"[\s\\]+", block) if t.startswith("t_")]
ok(len(names) >= 15, "the workflow names the suites", len(names))
missing = [t for t in names if not os.path.exists(os.path.join(HERE, t + ".py"))]
ok(not missing, "every suite the workflow names is in the tree", missing)
ok("t_academic_stats" in names and os.path.exists(os.path.join(HERE, "t_academic_stats.py")),
   "the suite that used to be named with no file is now in the tree and named", names)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
