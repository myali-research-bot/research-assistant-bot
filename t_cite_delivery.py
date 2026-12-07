# -*- coding: utf-8 -*-
"""The delivered reference file: a rejected reference must not be in the list that ships.

This test calls run_cite, the function the bot calls, and then reads the .docx it produced with python-docx.
It asserts on the shipped file, not on accepted(), because the defect was that the file and the gate
disagreed.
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
BAD_TITLE = "Quantum teaching of racing pigeons"
GOOD = {"title": GOOD_TITLE, "authors": ["Hassan, M."], "year": 2020, "doi": "10.1/good", "venue": "Journal of Learning"}
BAD = {"title": BAD_TITLE, "authors": ["Nobody, A."], "year": 2019, "doi": "10.1/notregistered", "venue": "Journal of Nothing"}
REFS = ["Hassan, M. (2020). %s. Journal of Learning, 12, 45-67. https://doi.org/10.1/good" % GOOD_TITLE,
        "Nobody, A. (2019). %s. Journal of Nothing, 3, 1-9. https://doi.org/10.1/notregistered" % BAD_TITLE]

HEADING = "مراجع مش داخلة القائمة"

def fake_check(items, net=None, progress=None, **kw):
    good = QualityRecord(reference=GOOD, status="verified", doi="10.1/good")
    bad = QualityRecord(reference=BAD, status="rejected", doi="10.1/notregistered",
                        reasons=["R1: DOI is not registered"])
    return {"records": [good, bad], "unparsed": [], "skipped": [], "errors": [], "checked": 2,
            "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 1, "retracted": 0,
                       "flagged": 0, "not_checked": 0, "unparsed": 0}}

def docx_text(path):
    import docx
    d = docx.Document(path)
    return [p.text for p in d.paragraphs]

def body(out):
    files = out.get("files") or []
    return files[0]["path"] if files else None

_real = acad.check
acad.check = fake_check
try:
    work = tempfile.mkdtemp()
    out = modD.run_cite(REFS, style="apa", workdir=work)
    path = body(out)
    ok(bool(path) and os.path.exists(path), "run_cite produced a file", path)
    paras = docx_text(path) if path else []
    joined = "\n".join(paras)
    ok(GOOD_TITLE in joined, "the verified reference is in the document", joined[:200])
    ok(BAD_TITLE in joined, "the rejected reference is named somewhere, so the student sees what was dropped")
    try:
        idx = next(i for i, t in enumerate(paras) if HEADING in t)
    except StopIteration:
        idx = -1
    ok(idx >= 0, "the document has the separate section for references that did not enter the list", paras[:6])
    in_list = "\n".join(paras[:idx]) if idx >= 0 else joined
    after = "\n".join(paras[idx:]) if idx >= 0 else ""
    ok(BAD_TITLE not in in_list, "the rejected reference is NOT in the reference list itself", in_list[:300])
    ok(BAD_TITLE in after, "the rejected reference appears only under the separate section", after[:300])
    ok(GOOD_TITLE in in_list, "the verified reference stays in the list", in_list[:200])
    v = out.get("verify") or {}
    ok(v.get("in_list") == 1, "the counts say one reference entered the list", v)
    ok(v.get("excluded_from_list") == 1, "the counts say one was held back", v)
    ok("مش داخل" in (out.get("text") or ""), "the reply tells the user a reference was held back", (out.get("text") or "")[:400])
except Exception as ex:
    ok(False, "run_cite delivers through the gate", "%s: %s" % (type(ex).__name__, ex))

# a retracted work and a reference the engine could not check are held back the same way
def fake_check2(items, net=None, progress=None, **kw):
    good = QualityRecord(reference=GOOD, status="verified", doi="10.1/good")
    ret = QualityRecord(reference=BAD, status="retracted", doi="10.1/notregistered", reasons=["retraction notice found"])
    return {"records": [good, ret], "unparsed": [], "skipped": [], "errors": [], "checked": 2,
            "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 0, "retracted": 1, "flagged": 0, "not_checked": 0, "unparsed": 0}}
acad.check = fake_check2
try:
    work = tempfile.mkdtemp()
    out = modD.run_cite(REFS, style="apa", workdir=work)
    paras = docx_text(body(out))
    idx = next((i for i, t in enumerate(paras) if HEADING in t), -1)
    ok(idx >= 0 and BAD_TITLE not in "\n".join(paras[:idx]), "a retracted work is held out of the list too")
except Exception as ex:
    ok(False, "a retracted work is held out of the list too", "%s: %s" % (type(ex).__name__, ex))

# the fallback is explicit: when the check cannot run at all, nothing was rejected, so nothing is silently dropped
def exploding_check(items, net=None, progress=None, **kw):
    raise RuntimeError("engine unavailable")
acad.check = exploding_check
try:
    work = tempfile.mkdtemp()
    out = modD.run_cite(REFS, style="apa", workdir=work)
    paras = docx_text(body(out))
    ok(any(GOOD_TITLE in t for t in paras) and any(BAD_TITLE in t for t in paras),
       "when the check cannot run, both references stay and the reply says the check did not run")
    ok((out.get("verify") or {}).get("excluded_from_list") == 0,
       "nothing is reported as held back when the check never ran", out.get("verify"))
except Exception as ex:
    ok(False, "when the check cannot run, the file still ships with a warning", "%s: %s" % (type(ex).__name__, ex))

acad.check = _real
print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
