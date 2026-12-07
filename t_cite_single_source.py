# -*- coding: utf-8 -*-
"""A reference with one agreeing source is real work: it stays in the list, with the weaker evidence named.

The engine refuses to print it as verified (accept_for_output), which is right; refusing to print it at all
emptied the list for Arabic references that have no DOI, which is not right. This test reads the .docx that
ships and holds both halves of that line.
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modD_cite_history_grammar as modD
import academic.engine as acad
from academic.models import QualityRecord

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

GOOD_TITLE = "Spaced retrieval and vocabulary practice"
ONE_TITLE = "أثر التعلم النشط على التحصيل الدراسي"
GOOD = {"title": GOOD_TITLE, "authors": [("Mona", "Hassan")], "year": 2020, "doi": "10.1/good", "venue": "Journal of Learning"}
ONE = {"title": ONE_TITLE, "authors": [("Ahmed", "Sayed")], "year": 2021, "venue": "مجلة العلوم التربوية"}
REFS = ["Hassan, M. (2020). %s. Journal of Learning, 12, 45-67." % GOOD_TITLE,
        "Sayed, A. (2021). %s. مجلة العلوم التربوية، 5، 1-20." % ONE_TITLE]
HEADING = "مراجع مش داخلة القائمة"

def check(items, net=None, progress=None, **kw):
    good = QualityRecord(reference=GOOD, status="verified", doi="10.1/good")
    one = QualityRecord(reference=ONE, status="single_source")
    return {"records": [good, one], "unparsed": [], "skipped": [], "errors": [], "checked": 2,
            "counts": {"verified": 1, "single_source": 1, "unverified": 0, "rejected": 0, "retracted": 0,
                       "flagged": 0, "not_checked": 0, "unparsed": 0}}

def docx_text(path):
    import docx
    return [p.text for p in docx.Document(path).paragraphs]

_real = acad.check
acad.check = check
try:
    out = modD.run_cite(REFS, style="apa", workdir=tempfile.mkdtemp())
    path = (out.get("files") or [{}])[0].get("path")
    paras = docx_text(path) if path else []
    idx = next((i for i, t in enumerate(paras) if HEADING in t), -1)
    before = "\n".join(paras[:idx]) if idx >= 0 else "\n".join(paras)
    v = out.get("verify") or {}
    ok(ONE_TITLE in before, "the single-source reference is in the reference list", before[:300])
    ok(any("مصدر واحد" in t for t in paras), "the weaker evidence is named in the document", paras[:10])
    ok(v.get("single_source_in_list") == 1, "the counts say one reference rests on one source", v)
    ok(v.get("excluded_from_list") == 0, "it is not reported as held back", v)
    ok(v.get("in_list") == 2, "both references are in the list", v)
    # the reference is named in the list and in its own short section, and nowhere else: the check
    # section used to repeat the same reason under the same reference a third time
    joined = "\n".join(paras)
    ok("مصدر واحد بس" not in joined, "the check section does not repeat the single-source reason", joined[-300:])
    ok(sum(1 for t in paras if "مصدر واحد" in t) == 1,
       "the weaker evidence is said in one place only", [t for t in paras if "مصدر واحد" in t])
except Exception as ex:
    ok(False, "a single-source reference prints with a warning", "%s: %s" % (type(ex).__name__, ex))
finally:
    acad.check = _real

# a rejected reference is still held back, so the change did not loosen the gate
def check_rejected(items, net=None, progress=None, **kw):
    good = QualityRecord(reference=GOOD, status="verified", doi="10.1/good")
    bad = QualityRecord(reference=ONE, status="rejected", reasons=["R1: DOI is not registered"])
    return {"records": [good, bad], "unparsed": [], "skipped": [], "errors": [], "checked": 2,
            "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 1, "retracted": 0,
                       "flagged": 0, "not_checked": 0, "unparsed": 0}}
acad.check = check_rejected
try:
    out = modD.run_cite(REFS, style="apa", workdir=tempfile.mkdtemp())
    paras = docx_text((out.get("files") or [{}])[0].get("path"))
    idx = next((i for i, t in enumerate(paras) if HEADING in t), -1)
    before = "\n".join(paras[:idx]) if idx >= 0 else "\n".join(paras)
    ok(ONE_TITLE not in before, "a rejected reference is still held out of the list", before[:200])
    ok((out.get("verify") or {}).get("excluded_from_list") == 1, "and still counted as held back", out.get("verify"))
except Exception as ex:
    ok(False, "a rejected reference is still held back", "%s: %s" % (type(ex).__name__, ex))
finally:
    acad.check = _real

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
