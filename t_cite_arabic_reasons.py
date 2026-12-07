# -*- coding: utf-8 -*-
"""What the delivered file says when a reference is held back: Arabic, and no symbol the font cannot draw.

The defect this file guards: the registry's English sentence was pasted into an Arabic line, where it runs
the wrong way and its end is cut off, and the mark in front of the line is drawn as an empty box by the
Arabic font in the file. Both checks below fail before the fix and pass after it.
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import io, contextlib
with contextlib.redirect_stdout(io.StringIO()):
    import t_academic_verify as TV
FakeNet, handle_ok, crossref_msg, oa_work = TV.FakeNet, TV.handle_ok, TV.crossref_msg, TV.oa_work
DOI, TITLE, AUTHORS = TV.DOI, TV.TITLE, TV.AUTHORS
import modD_cite_history_grammar as modD
from academic import engine as acad

FAIL = []
N = [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

ENGLISH = "DOI is not registered"
SYMBOLS = ("\u2705", "\u26a0", "\u274c", "\U0001f6ab", "\u2753", "\u23f3")

# ---- the reason helper on its own
reason_ar = getattr(acad, "reason_ar", None)
plain_ar = getattr(acad, "plain_ar", None)
ok(callable(reason_ar), "the engine can say a reason in Arabic", type(reason_ar))
ok(callable(plain_ar), "the engine can drop the mark in front of a line", type(plain_ar))
if callable(reason_ar):
    for code in ("R1", "R2", "R3", "R7", "R9", "R13"):
        line = reason_ar(code + ": some English sentence the registry wrote")
        ok(code in line and any("\u0600" <= ch <= "\u06ff" for ch in line), "%s is said in Arabic" % code, line)
        ok("English sentence" not in line, "%s does not carry the English sentence" % code, line)
    unknown = reason_ar("R99: something new")
    ok(any("\u0600" <= ch <= "\u06ff" for ch in unknown) and "something new" not in unknown,
       "a code with no Arabic wording says so instead of printing English", unknown)
    ok("من غير سبب مسجل" in reason_ar(""), "an empty reason is named as empty", reason_ar(""))
if callable(plain_ar):
    ok(plain_ar("\u274c Doe 2020 - title") == "Doe 2020 - title", "plain_ar drops the mark", plain_ar("\u274c Doe 2020 - title"))
    ok(plain_ar("\u2705 A") == "A" and plain_ar("B") == "B", "plain_ar leaves a plain line alone", plain_ar("B"))

# ---- the file itself, produced by the entry point the bot calls
def net_mixed():
    return FakeNet([("api/handles/10.9999", {"responseCode": 100}),
                    ("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                    ("api.crossref.org/works/" + DOI, crossref_msg()), ("api.openalex.org/works/", oa_work())])

GOOD_LINE = "%s (2020). %s. Journal of Arabic Computing, 12(3), 45-67. https://doi.org/%s" % (", ".join(AUTHORS), TITLE, DOI)
FAKE_LINE = "Doe, J. (2020). Quantum effects in paper clips. Journal of Nothing, 1(1), 1-2. https://doi.org/10.9999/nope.2020.1"

wd = tempfile.mkdtemp()
res = modD.run_cite([GOOD_LINE, FAKE_LINE], "apa", wd, net=net_mixed())
ok(bool(res.get("files")), "the file is produced for a mixed list", res.get("verify"))
from docx import Document
txt = "\n".join(p.text for p in Document(res["files"][0]["path"]).paragraphs)
ok("Doe" in txt, "the held-back reference is named in the file", txt[-300:])
ok(ENGLISH not in txt, "the file carries no English registry sentence", [l for l in txt.splitlines() if ENGLISH in l])
ok("مش مسجل على doi.org" in txt, "the reason is in Arabic in the file", [l for l in txt.splitlines() if "doi.org" in l][:3])
bad = [s for s in SYMBOLS if s in txt]
ok(not bad, "no symbol the Arabic font draws as a box is left in the file", bad)
ok("R1" in txt, "the code is kept so the owner can trace the reason", [l for l in txt.splitlines() if "R1" in l][:2])

# a reference that is in the list but carries a warning still gets the check section, and that section
# must not put a symbol in the file either
wd2 = tempfile.mkdtemp()
YEAR_LINE = GOOD_LINE.replace("(2020)", "(2018)", 1)
res2 = modD.run_cite([YEAR_LINE], "apa", wd2, net=net_mixed())
ok(bool(res2.get("files")), "the file is produced for a reference with a wrong year", res2.get("verify"))
txt2 = "\n".join(p.text for p in Document(res2["files"][0]["path"]).paragraphs)
ok("فحص المراجع" in txt2, "the check section appears for a reference that is in the list", txt2[-300:])
bad2 = [s for s in SYMBOLS if s in txt2]
ok(not bad2, "the check section carries no symbol the font draws as a box", bad2)

print("\nchecks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
