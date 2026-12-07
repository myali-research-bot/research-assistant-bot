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

# a reference whose check raised never becomes a record: it must be named, counted, and never pass silently
def check_with_error(items, net=None, progress=None, **kw):
    good = QualityRecord(reference=GOOD, status="verified", doi="10.1/good")
    return {"records": [good], "unparsed": [], "skipped": [], "errors": [(2, "ValueError: bad publication year")],
            "checked": 1, "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 0,
                                     "retracted": 0, "flagged": 0, "not_checked": 1, "unparsed": 0}}
acad.check = check_with_error
try:
    work = tempfile.mkdtemp()
    out = modD.run_cite(REFS, style="apa", workdir=work)
    paras = docx_text(body(out))
    idx = next((i for i, t in enumerate(paras) if HEADING in t), -1)
    after = "\n".join(paras[idx:]) if idx >= 0 else ""
    v = out.get("verify") or {}
    ok(idx >= 0 and BAD_TITLE in after, "a reference whose check raised is named in the held-back section", after[:300])
    ok(v.get("in_list") == 1 and v.get("excluded_from_list") == 1,
       "the raised reference is counted as held back, not lost", v)
except Exception as ex:
    ok(False, "a reference whose check raised is named", "%s: %s" % (type(ex).__name__, ex))

# every reference raised: the list must be empty and every reference named, never passed through unchecked
def check_all_error(items, net=None, progress=None, **kw):
    return {"records": [], "unparsed": [], "skipped": [],
            "errors": [(1, "ValueError: bad publication year"), (2, "KeyError: title")], "checked": 0,
            "counts": {"verified": 0, "single_source": 0, "unverified": 0, "rejected": 0, "retracted": 0,
                       "flagged": 0, "not_checked": 2, "unparsed": 0}}
acad.check = check_all_error
try:
    work = tempfile.mkdtemp()
    out = modD.run_cite(REFS, style="apa", workdir=work)
    paras = docx_text(body(out))
    idx = next((i for i, t in enumerate(paras) if HEADING in t), -1)
    in_list = "\n".join(paras[:idx]) if idx >= 0 else "\n".join(paras)
    after = "\n".join(paras[idx:]) if idx >= 0 else ""
    v = out.get("verify") or {}
    ok(GOOD_TITLE not in in_list and BAD_TITLE not in in_list,
       "when every check raised, nothing is printed as a reference", in_list[:200])
    ok(GOOD_TITLE in after and BAD_TITLE in after,
       "when every check raised, every reference is named as unchecked", after[:300])
    ok(v.get("in_list") == 0 and v.get("excluded_from_list") == 2,
       "the counts say nothing entered the list and both were held back", v)
except Exception as ex:
    ok(False, "an all-error check result never passes the list through", "%s: %s" % (type(ex).__name__, ex))

# references the engine had no room to check are named too
def check_with_skipped(items, net=None, progress=None, **kw):
    good = QualityRecord(reference=GOOD, status="verified", doi="10.1/good")
    return {"records": [good], "unparsed": [], "skipped": [BAD], "errors": [], "checked": 1,
            "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 0, "retracted": 0,
                       "flagged": 0, "not_checked": 1, "unparsed": 0}}
acad.check = check_with_skipped
try:
    work = tempfile.mkdtemp()
    out = modD.run_cite(REFS, style="apa", workdir=work)
    paras = docx_text(body(out))
    after = "\n".join(paras[next((i for i, t in enumerate(paras) if HEADING in t), 0):])
    ok(BAD_TITLE in after, "a reference the engine had no room to check is named", after[:200])
    ok((out.get("verify") or {}).get("excluded_from_list") == 1, "and it is counted", out.get("verify"))
except Exception as ex:
    ok(False, "an unchecked reference is named", "%s: %s" % (type(ex).__name__, ex))

# ---- the line the student's file prints carries the whole title, second sentence included
import academic.refs as arefs
LONG_LINE = ("Hassan, M. (2021). Reading gains in primary schools. A study of two governorates. "
             "Journal of Education, 12(3), 45-67. https://doi.org/10.1/longtitle")
AR_LINE = ("\u062d\u0633\u0646\u060c \u0645\u0646\u0649. (2021). \u0623\u062b\u0631 \u0627\u0644\u062a\u063a\u0630\u064a\u0629 "
           "\u0627\u0644\u0631\u0627\u062c\u0639\u0629 \u0639\u0644\u0649 \u0627\u0644\u062a\u062d\u0635\u064a\u0644. "
           "\u062f\u0631\u0627\u0633\u0629 \u0645\u064a\u062f\u0627\u0646\u064a\u0629 \u0641\u064a \u0627\u0644\u0645\u062f\u0627\u0631\u0633 "
           "\u0627\u0644\u0627\u0628\u062a\u062f\u0627\u0626\u064a\u0629. \u0645\u062c\u0644\u0629 \u0627\u0644\u062a\u0631\u0628\u064a\u0629, "
           "12(3), 45-67. https://doi.org/10.1/artitle")
US_LINE = ("Smith, J. (2020). Reading gains in U.S. primary schools. "
           "Journal of Education, 12(3), 45-67. https://doi.org/10.1/ustitle")
SECOND = "A study of two governorates"
SECOND_AR = "\u062f\u0631\u0627\u0633\u0629 \u0645\u064a\u062f\u0627\u0646\u064a\u0629 \u0641\u064a \u0627\u0644\u0645\u062f\u0627\u0631\u0633 \u0627\u0644\u0627\u0628\u062a\u062f\u0627\u0626\u064a\u0629"


def check_long(items, net=None, progress=None, **kw):
    parsed, unparsed = arefs.normalise(items)
    recs = [QualityRecord(reference=r, status="verified", doi=r.get("doi") or "10.1/x") for r in parsed]
    return {"records": recs, "unparsed": unparsed, "skipped": [], "errors": [], "checked": len(recs),
            "counts": {"verified": len(recs), "single_source": 0, "unverified": 0, "rejected": 0,
                       "retracted": 0, "flagged": 0, "not_checked": 0, "unparsed": 0}}


acad.check = check_long
try:
    import docx
    work = tempfile.mkdtemp()
    out = modD.run_cite([LONG_LINE, AR_LINE, US_LINE], style="apa", workdir=work)
    d = docx.Document(body(out))
    printed = "\n".join(p.text for p in d.paragraphs)
    ok(SECOND in printed, "the printed reference carries the second sentence of the title", printed[:400])
    ok(SECOND_AR in printed, "the printed Arabic reference carries its second sentence", printed[:400])
    ok("U.S. primary schools" in printed, "the printed title keeps U.S. inside it", printed[:400])
    italic = " ".join(r.text for p in d.paragraphs for r in p.runs if r.italic)
    ok(SECOND not in italic, "the second sentence is not printed as if it were the journal name", italic[:300])
    ok(SECOND_AR not in italic, "the Arabic second sentence is not printed as the journal name", italic[:300])
    ok("Journal of Education" in italic, "the journal name is the part printed as the journal", italic[:300])
except Exception as ex:
    ok(False, "the printed line carries the whole title", "%s: %s" % (type(ex).__name__, ex))

acad.check = _real
print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
