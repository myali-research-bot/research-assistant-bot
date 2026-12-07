# -*- coding: utf-8 -*-
"""One run that puts every category a reference can land in, all at once, through the real entry point.

The review asked for the categories the checks never covered: a check that raised, a reference that rests
on one source, and a reference the engine had no room to check. Each one was covered on its own later; this
file runs them together, because that is where counting goes wrong: a reference named twice, or a reference
that is in neither the list nor the held-back section, is invisible in a one-category test.

It reads the .docx the bot actually ships, with python-docx, and the message the user gets back.
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modD_cite_history_grammar as modD
import academic.engine as acad
from academic.models import QualityRecord

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:400]) if x and not c else ""))
    if not c: FAIL.append(n)

V = {"title": "Verified spaced retrieval practice", "authors": ["Hassan, M."], "year": 2020,
     "doi": "10.1/good", "venue": "Journal of Learning"}
S = {"title": "Single source vocabulary study", "authors": ["Ali, S."], "year": 2021,
     "doi": None, "venue": "Journal of Language Teaching"}
R = {"title": "Quantum teaching of racing pigeons", "authors": ["Nobody, A."], "year": 2019,
     "doi": "10.1/notregistered", "venue": "Journal of Nothing"}
T = {"title": "Retracted memory paper", "authors": ["Ghost, B."], "year": 2018,
     "doi": "10.1/retracted", "venue": "Journal of Memory"}
E = {"title": "Errored publication year study", "authors": ["Error, C."], "year": 2017,
     "doi": "10.1/error", "venue": "Journal of Errors"}
K = {"title": "Skipped beyond the limit paper", "authors": ["Later, D."], "year": 2016,
     "doi": "10.1/skipped", "venue": "Journal of Limits"}
REFS = [V, S, R, T, E, K]

HEADING = "مراجع مش داخلة القائمة"
SYMBOLS = ("\u2705", "\u26a0", "\u274c", "\U0001f6ab", "\u2753", "\u23f3")


def fake_check(items, net=None, progress=None, **kw):
    return {"records": [QualityRecord(reference=V, status="verified", doi="10.1/good"),
                        QualityRecord(reference=S, status="single_source", doi=None,
                                      reasons=["R2: only one registry answered for this title"]),
                        QualityRecord(reference=R, status="rejected", doi="10.1/notregistered",
                                      reasons=["R1: DOI is not registered at doi.org"]),
                        QualityRecord(reference=T, status="retracted", doi="10.1/retracted",
                                      reasons=["R7: the work is retracted, withdrawn or removed"])],
            "unparsed": [], "skipped": [K],
            "errors": [(5, "ValueError: bad publication year")], "checked": 4,
            "counts": {"verified": 1, "single_source": 1, "unverified": 0, "rejected": 1, "retracted": 1,
                       "flagged": 0, "not_checked": 1, "unparsed": 0}}


def docx_paras(path):
    import docx
    return [p.text for p in docx.Document(path).paragraphs]


acad.check = fake_check
work = tempfile.mkdtemp()
out = modD.run_cite(REFS, style="apa", workdir=work)
files = out.get("files") or []
ok(bool(files) and os.path.exists(files[0]["path"]), "run_cite delivered a file", out.get("verify"))
paras = docx_paras(files[0]["path"]) if files else []
joined = "\n".join(paras)
v = out.get("verify") or {}
text = out.get("text") or ""

# ---- the counts say exactly what happened, for every category at once
ok(v.get("in_list") == 2, "two references entered the list", v)
ok(v.get("single_source_in_list") == 1, "one of them rests on a single source", v)
ok(v.get("excluded_from_list") == 4, "four were held back: rejected, retracted, raised, not checked", v)
ok(v.get("verified") == 1 and v.get("rejected") == 1 and v.get("retracted") == 1 and v.get("single_source") == 1,
   "the engine's own counts are carried through", v)

# ---- where each reference landed
try:
    idx = next(i for i, t in enumerate(paras) if HEADING in t)
except StopIteration:
    idx = -1
ok(idx >= 0, "the document has the held-back section", paras[:8])
in_list_part = "\n".join(paras[:idx]) if idx > 0 else ""
after = "\n".join(paras[idx:]) if idx >= 0 else ""
ok(V["title"] in in_list_part, "the verified reference is in the list", in_list_part[:300])
ok(S["title"] in in_list_part, "the single-source reference is in the list, not held back", in_list_part[:300])
ok(any("مصدر واحد" in t for t in paras[:idx] if idx > 0), "the weaker evidence is said in the document", paras[:idx])
for ref, name in ((R, "rejected"), (T, "retracted"), (E, "whose check raised"), (K, "the engine had no room to check")):
    ok(ref["title"] in after, "the reference %s is named in the held-back section" % name, after[:400])
    ok(ref["title"] not in in_list_part, "the reference %s is not in the list itself" % name, in_list_part[:400])

# ---- nobody is named twice by mistake, and nothing is dropped in silence
for ref in (R, T, E, K):
    ok(joined.count(ref["title"]) == 1, "each held-back reference appears exactly once: %s" % ref["title"][:28],
       joined.count(ref["title"]))
ok(joined.count(S["title"]) == 2,
   "the single-source reference is named in the list and again in its own section, and nowhere else",
   joined.count(S["title"]))
ok(S["title"] not in after, "the single-source reference is not reported as held back", after[:300])
ok("مصدر واحد بس" not in joined, "the check section does not repeat the single-source reason", joined[-400:])
ok(sum(1 for t in paras if "مصدر واحد" in t) == 1, "the weaker evidence is said in one place only",
   [t for t in paras if "مصدر واحد" in t])
ok("مقدرتش أفحصه" in after, "the reference whose check raised says so", after[:400])
ok("ماتفحصش" in after, "the reference that was never checked says so", after[:400])
ok("مسحوب" in after, "the retracted reference carries the Arabic word for retracted", after[:400])
ok("DOI is not registered" not in joined, "no English registry sentence is pasted into the file", joined[:400])
bad_syms = [s for s in SYMBOLS if s in joined]
ok(not bad_syms, "no symbol the Arabic font draws as a box is in the file", bad_syms)

# ---- the message the student gets says the same thing
ok("4" in text, "the reply says how many references were held back", text[-500:])
ok("مش داخل" in text, "the reply tells the student the list is missing references", text[-500:])
ok("ماتفحصوش" in text, "the reply says some references were not checked at all", text[-500:])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
