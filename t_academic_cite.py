# -*- coding: utf-8 -*-
"""The citation path end to end, offline: what a user's lines become, and what they are told about them.

The first check in this file is the live defect: on the current head the bot hands plain strings to
run_cite, which expects dicts, so the whole "توثيق المراجع" feature fails with an AttributeError and the
user is told their file is unreadable. That check fails before the patch and passes after it.
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import io, contextlib
with contextlib.redirect_stdout(io.StringIO()):      # the shared fakes live in the other test file; keep its own run out of this output
    import t_academic_verify as TV
FakeNet, handle_ok, crossref_msg, oa_work = TV.FakeNet, TV.handle_ok, TV.crossref_msg, TV.oa_work
DOI, TITLE, AUTHORS = TV.DOI, TV.TITLE, TV.AUTHORS
import modD_cite_history_grammar as modD
from academic import engine as acad
from academic.refs import parse_line, parse_lines, normalise

FAIL = []
N = [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)


def net_good():
    return FakeNet([("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                    ("api.crossref.org/works/" + DOI, crossref_msg()), ("api.openalex.org/works/", oa_work())])


def net_mixed():
    return FakeNet([("api/handles/10.9999", {"responseCode": 100}),
                    ("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                    ("api.crossref.org/works/" + DOI, crossref_msg()), ("api.openalex.org/works/", oa_work())])


GOOD_LINE = "%s (2020). %s. Journal of Arabic Computing, 12(3), 45-67. https://doi.org/%s" % (", ".join(AUTHORS), TITLE, DOI)
FAKE_LINE = "Doe, J. (2020). Quantum effects in paper clips. Journal of Nothing, 1(1), 1-2. https://doi.org/10.9999/nope.2020.1"
JUNK_LINE = "???"


def docx_text(path):
    from docx import Document
    return "\n".join(p.text for p in Document(path).paragraphs)


wd = tempfile.mkdtemp()
res = modD.run_cite([GOOD_LINE], "apa", wd, net=net_good())
ok(isinstance(res, dict) and res.get("files"), "a plain string reference no longer crashes run_cite", res)
ok(os.path.exists(res["files"][0]["path"]), "the Word file is written", res.get("files"))
ok(TITLE[:30] in res["text"], "the formatted reference comes back in the message", res["text"][:200])
ok("APA 7" in res["text"], "the style name is in the heading", res["text"][:60])
ok(res.get("verify", {}).get("verified") == 1, "one verified reference is reported", res.get("verify"))

txt = docx_text(res["files"][0]["path"])
ok("المراجع" in txt and TITLE[:25] in txt, "the docx holds the reference list", txt[:200])
ok("فحص المراجع" not in txt, "a fully verified list gets no warning section in the docx", txt[-300:])

wd2 = tempfile.mkdtemp()
res2 = modD.run_cite([GOOD_LINE, FAKE_LINE], "apa", wd2, net=net_mixed())
c = res2.get("verify") or {}
ok(c.get("verified") == 1 and c.get("rejected") == 1, "the mixed list splits into verified and rejected", c)
ok("مرفوض" in res2["text"], "the rejected reference is said out loud", res2["text"][-400:])
ok("Doe" in res2["text"], "the rejected reference is named", res2["text"][-400:])
t2 = docx_text(res2["files"][0]["path"])
# a held-back reference is named in one place only: the section that says it was held back. Printing it
# again in the check section made one reference look like two different defects
ok(t2.count("Doe") == 1, "the rejected reference is named exactly once in the docx", t2.count("Doe"))
ok("فحص المراجع" not in t2, "a failure already named above is not repeated in the check section", t2[-400:])

res3 = modD.run_cite([GOOD_LINE, JUNK_LINE], "apa", tempfile.mkdtemp(), net=net_good())
c3 = res3.get("verify") or {}
ok(bool(c3), "counts exist", res3.get("verify"))
ok(c3.get("unparsed") == 1, "the unreadable line is counted", c3)
ok("مش قادر أقراه" in res3["text"], "the user is told which line could not be read", res3["text"][-300:])
ok(TITLE[:30] in res3["text"], "the readable reference is still formatted", res3["text"][:200])

res4 = modD.run_cite([JUNK_LINE], "apa", tempfile.mkdtemp(), net=net_good())
ok(res4["files"] == [], "no file is produced from a list that could not be read", res4.get("files"))
ok("مرجع" in res4["text"], "the user gets an instruction instead of a crash", res4["text"][:120])

ref_dict = {"title": TITLE, "authors": list(AUTHORS), "year": 2020, "doi": DOI, "venue": "Journal of Arabic Computing"}
res5 = modD.run_cite([ref_dict], "apa", tempfile.mkdtemp(), net=net_good())
ok(res5["files"] and TITLE[:30] in res5["text"], "a dict reference still formats", res5["text"][:160])
ok((res5.get("verify") or {}).get("verified") == 1, "a dict reference is verified too", res5.get("verify"))

res6 = modD.run_cite([GOOD_LINE], "ieee", tempfile.mkdtemp(), net=net_good())
ok("[1]" in res6["text"], "IEEE numbers the entry", res6["text"][:200])

many = [GOOD_LINE] * 40
res7 = modD.run_cite(many, "apa", tempfile.mkdtemp(), net=net_good())
ok(len(res7["text"]) <= 3500, "the message stays under the send limit", len(res7["text"]))
ok((res7.get("verify") or {}).get("not_checked", 0) >= 15, "a long list says how many were not checked", res7.get("verify"))

seen = []
modD.run_cite([GOOD_LINE], "apa", tempfile.mkdtemp(), progress=seen.append, net=net_good())
ok(any("بفحص" in m for m in seen), "the user sees the checking step", seen)

res8 = acad.check([GOOD_LINE, FAKE_LINE, JUNK_LINE], net=net_mixed())
ok(res8["counts"]["verified"] == 1 and res8["counts"]["rejected"] == 1 and res8["counts"]["unparsed"] == 1,
   "engine counts every bucket once", res8["counts"])
s = acad.summary_ar(res8)
ok("متحقق" in s and "مرفوض" in s, "the summary carries both numbers", s)
ok(all(line[:1] in "✅⚠️🚫❌❓⏳…" for line in acad.details_ar(res8)), "each detail line starts with its status", acad.details_ar(res8))

cases = [
    ("Smith, J. (2020). A study of things. Journal of Stuff, 1(2), 3-4.", {"year": 2020, "title": "A study of things", "venue": "Journal of Stuff"}),
    ("Kucsko, G., Maurer, P., & Yao, N. (2013). Nanometre-scale thermometry in a living cell. Nature, 500, 54-58.",
     {"year": 2013, "title": "Nanometre-scale thermometry in a living cell", "venue": "Nature", "authors": 3}),
    ('[1] A. B. Smith, C. Jones, and D. Lee, "Deep learning for X," IEEE Trans. Neural Netw., vol. 12, no. 3, pp. 45-67, 2020.',
     {"year": 2020, "title": "Deep learning for X", "authors": 3, "volume": "12", "pages": "45-67"}),
    ('Smith, John. "A Study of Things." Journal of Stuff, vol. 1, no. 2, 2020, pp. 3-4.',
     {"year": 2020, "title": "A Study of Things", "volume": "1"}),
    ("محمد، أحمد (2020). أثر التعليم الإلكتروني على التحصيل. مجلة التربية، 12(3)، 45-67.",
     {"year": 2020, "title": "أثر التعليم الإلكتروني على التحصيل", "venue": "مجلة التربية", "issue": "3"}),
]
for line, want in cases:
    r = parse_line(line)
    got = {k: (len(r["authors"]) if k == "authors" else r[k]) for k in want}
    ok(all(got[k] == want[k] for k in want), "parser: " + line[:42], (want, got, r["title"]))

ok(parse_line("10.1038/nature12373")["doi"] == "10.1038/nature12373", "a bare DOI is read as a DOI")
ok(parse_line("random words with no citation") is None, "a line with no reference in it is unparsed")
ok(parse_line("https://doi.org/10.1038/nature12373")["doi"] == "10.1038/nature12373", "a DOI link keeps the DOI and no trailing junk")
refs_, bad_ = parse_lines([GOOD_LINE, "", JUNK_LINE])
ok(len(refs_) == 1 and len(bad_) == 1, "empty lines are skipped and only real junk is flagged", (len(refs_), bad_))
r_ = normalise([GOOD_LINE, {"title": "T", "doi": "10.1/x"}])[0]
ok(len(r_) == 2, "strings and dicts can be mixed in one list", len(r_))

# ---------------------------------------------------------------- a verified reference with a difference is shown, not swallowed
class _Q:
    def __init__(self, status, flags, reasons=None):
        self.status, self.flags, self.reasons = status, list(flags), list(reasons or [])
        self.reference = {"authors": ["Hassan, M."], "year": 2020, "title": "T"}
        self.doi = "10.1234/x"
res9 = {"records": [_Q("verified", ["year_differs_major"], ["R10: the year differs by more than one"])],
        "unparsed": [], "counts": {"verified": 1, "single_source": 0, "unverified": 0, "rejected": 0,
                                   "retracted": 0, "flagged": 1, "not_checked": 0, "unparsed": 0},
        "skipped": [], "errors": [], "checked": 1}
lines9 = acad.details_ar(res9)
ok(lines9 and lines9[0].startswith("⚠️"), "a verified reference with a difference is not shown as a plain tick", lines9)
ok("السنة" in lines9[0], "the difference is named in Arabic", lines9[0])
ok("اختلاف" in acad.summary_ar(res9), "the summary counts the difference", acad.summary_ar(res9))

# ---------------------------------------------------------------- the file itself is checked before it is handed over
import ooxml_check
res10 = modD.run_cite([GOOD_LINE], "apa", tempfile.mkdtemp(), net=net_good())
ok(res10["files"] and ooxml_check.check_docx(res10["files"][0]["path"]) == [],
   "the reference file is structurally clean (checked, not assumed)", ooxml_check.check_docx(res10["files"][0]["path"]) if res10["files"] else res10)

_real_check = ooxml_check.check_docx
ooxml_check.check_docx = lambda path: ["word/document.xml: broken on purpose"]
res11 = modD.run_cite([GOOD_LINE], "apa", tempfile.mkdtemp(), net=net_good())
ok(res11["files"] == [], "a file that stays broken is not sent", res11.get("files"))
ok("مش هبعتلك ملف بايظ" in res11["text"], "and the user is told plainly", res11["text"][:80])

def _boom(path):
    raise RuntimeError("checker down")
ooxml_check.check_docx = _boom
res12 = modD.run_cite([GOOD_LINE], "apa", tempfile.mkdtemp(), net=net_good())
ok(bool(res12["files"]), "a checker that cannot run never holds the file back", res12.get("files"))
ooxml_check.check_docx = _real_check

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
for f in FAIL:
    print("  FAILED:", f)
# the CI runs this file under set -e: without this line the build stays green when a check fails
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
