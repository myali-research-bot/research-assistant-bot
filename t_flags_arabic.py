# -*- coding: utf-8 -*-
"""Complete FLAG_AR: every flag the engine sets has an Arabic wording, and no flag name reaches a user.

The defect: four flags the engine actually sets (year_differs, correction_or_concern, script_differs,
title_prefix) had no entry, so the Arabic line carried the raw English name, and four keys nothing ever set
sat in the table and hid the gap. The last check here reads the table through details_ar, the function that
builds the line the student sees.
"""
import io, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import engine as acad
from academic.models import QualityRecord

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

HERE = os.path.dirname(os.path.abspath(__file__))
SET = set()
for name in sorted(os.listdir(os.path.join(HERE, "academic"))):
    if not name.endswith(".py"):
        continue
    src = io.open(os.path.join(HERE, "academic", name), encoding="utf-8").read()
    SET.update(re.findall(r'\.flag\(\s*"([a-z_]+)"', src))

ok(len(SET) >= 7, "the engine sets the flags this file knows about", sorted(SET))
for flag in sorted(SET):
    ok(flag in acad.FLAG_AR, "every flag the engine sets has an Arabic wording: %s" % flag, sorted(acad.FLAG_AR))
for flag in sorted(acad.FLAG_AR):
    ok(flag in SET, "every wording belongs to a flag the engine sets (no dead key): %s" % flag, sorted(SET))
for flag, text in sorted(acad.FLAG_AR.items()):
    # "DOI" is the one Latin term the wording keeps, because that is what the student's own field says
    ok(any("\u0600" <= ch <= "\u06ff" for ch in text) and not re.search(r"[A-Za-z]{2,}", text.replace("DOI", "")),
       "the wording is Arabic with no English word in it: %s" % flag, text)

# ---- and the line the student reads carries the Arabic wording, never the flag name
REF = {"title": "Spaced retrieval and vocabulary practice", "authors": ["Hassan, M."], "year": 2020,
       "doi": "10.1/good", "venue": "Journal of Learning"}
for flag in sorted(SET):
    q = QualityRecord(reference=REF, status="verified", doi="10.1/good", flags=[flag])
    res = {"records": [q], "unparsed": [], "skipped": [], "errors": [],
           "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 0, "retracted": 0,
                      "flagged": 1, "not_checked": 0, "unparsed": 0}}
    lines = acad.details_ar(res)
    line = next((l for l in lines if "Hassan" in l), "")
    ok(bool(line), "the flagged reference has a line: %s" % flag, lines)
    ok(flag not in line, "the flag's own name is not printed to the student: %s" % flag, line)
    ok(acad.FLAG_AR[flag][:12] in line, "the Arabic wording is in the line: %s" % flag, line)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
