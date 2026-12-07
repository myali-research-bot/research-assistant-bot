# -*- coding: utf-8 -*-
"""Tests for integrity.py (n-gram originality, citation <-> reference consistency, support check) with a mocked model."""
import os, sys, json
os.environ.setdefault("GEMINI_API_KEY", "g")
import llm, integrity as I
FAILS = []
def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)

ABS = "Students who received spaced retrieval practice retained significantly more vocabulary after four weeks than students who reviewed the same material in a single block."
REFS = [
    {"authors": [("A", "Smith")], "year": 2020, "title": "Spaced retrieval and vocabulary", "abstract": ABS},
    {"authors": [("B", "Jones"), ("C", "Lee")], "year": 2019, "title": "Feedback in classrooms", "abstract": "Teacher feedback timing affects motivation in secondary schools."},
    {"authors": [("D", "Brown")], "year": 2021, "title": "No abstract study", "abstract": ""},
]

# overlap
copy = "Students who received spaced retrieval practice retained significantly more vocabulary after four weeks than others."
f, run, shared = I.overlap(copy, [ABS])
check(f > 0.5 and run >= 8, f"copied sentence detected (frac={f:.2f}, run={run})")
orig = "The study found that practising recall at intervals helped learners remember word lists for longer."
f2, run2, _ = I.overlap(orig, [ABS])
check(f2 == 0 and run2 < 8, "original paraphrase scores zero overlap")
ar = "أظهرت النتائج أن الاسترجاع المتباعد يحسن الاحتفاظ بالمفردات"
check(I.overlap(ar, [ABS])[0] == 0, "Arabic text vs English abstract: zero (measure is lexical, stated in report)")
check(I.overlap("", [ABS]) == (0.0, 0, ""), "empty text safe")

# citations
t = "Spacing helps (Smith, 2020). Feedback timing matters (Jones & Lee, 2019; Smith, 2020). Nobody said this (Ghost, 2018). Brown (2021) agrees."
cl, st = I.check_citations(t, REFS)
check(st["found"] == 5 and st["matched"] == 4 and st["removed"] == 1, f"counts: {st['found']} found, {st['matched']} matched, {st['removed']} removed")
check("Ghost" not in cl and "Smith, 2020" in cl, "dangling citation stripped, valid ones kept")
check(st["used"] == {0, 1, 2}, "used indices cover all three refs")
cl2, st2 = I.check_citations("نص عربي (سميث، 2020).", REFS)
check(st2["matched"] == 1, "Arabic-script surname falls back to unique year match")
cl3, st3 = I.check_citations("نص عربي (سميث، 2017).", REFS)
check(st3["removed"] == 1, "Arabic citation with no matching year removed")
check(I.used_indices("(Smith, 2020)", REFS) == {0}, "used_indices helper")

# enforce: copying paragraph gets rewritten, original left alone
CALLS = []
def fake_ask(prompt, system=None, json_mode=False, media=None, temperature=0.6, timeout=60, **kw):
    CALLS.append(prompt)
    if json_mode:
        return {"results": [{"id": 0, "supported": False}, {"id": 1, "supported": True}]}
    return "Practising recall at spaced intervals let learners keep more words in memory for a longer period (Smith, 2020)."
llm.ask = fake_ask
stats = {}
txt = copy + " (Smith, 2020).\n\n" + orig
out = I.enforce_text(txt, REFS, "en", stats)
check(stats["rewritten"] == 1 and stats["paras"] == 2, "only the copying paragraph rewritten")
check(I.overlap(out, [ABS])[1] < I.MAX_RUN, "rewritten text no longer shares a long run")
check("Practising recall" in out and orig in out, "original paragraph untouched")

# a rewrite that is still copied keeps the better version and flags it
def bad_ask(prompt, **kw): return copy
llm.ask = bad_ask
st4 = {}
I.enforce_text(copy + " (Smith, 2020).", REFS, "en", st4)
check(st4.get("still_high", 0) == 1, "unfixable paragraph is reported as still high, not hidden")

# support check removes unsupported cited claim (with a number: whole sentence dropped), keeps supported
llm.ask = fake_ask
st5 = {}
text = "Spacing raised scores by 40% (Smith, 2020). Timing of feedback affects motivation (Jones & Lee, 2019). Plain sentence."
o = I.support_check(text, REFS, st5)
check("40%" not in o and "Timing of feedback" in o and "Plain sentence" in o, "unsupported numeric claim dropped, supported kept")
check(st5["support_removed"] == 1 and st5["support_ok"] == 1, "support stats counted")

# a claim that writes its number in words goes through the same gate
REFS_W = [{"authors": [("A", "Smith")], "year": 2020, "title": "Programme reach",
           "abstract": "The programme ran in 3 schools and raised retention by 45%."}]
def yes_ask(prompt, system=None, json_mode=False, media=None, temperature=0.6, timeout=60, **kw):
    if json_mode:
        return {"results": [{"id": 0, "supported": True}]}
    return "Supported."
llm.ask = yes_ask
st7 = {}
o7 = I.support_check("The programme ran in three schools (Smith, 2020).", REFS_W, st7)
check("three schools" in o7, "a word-number the source reports keeps its sentence")
llm.ask = fake_ask
st8 = {}
o8 = I.support_check("The programme ran in five schools (Smith, 2020).", REFS_W, st8)
check("five schools" not in o8 and st8.get("support_number_removed") == 1,
      f"a word-number the source never reports drops the sentence ({st8})")

# a general cited sentence keeps its citation when the model calls it unsupported: it asserts no number
llm.ask = fake_ask
st10 = {}
o10 = I.support_check("The topic deserves more attention than it gets (Smith, 2020).", REFS, st10)
check("The topic deserves more attention" in o10 and st10.get("support_removed") == 0,
      f"a general cited sentence keeps its citation on the model's word ({st10})")
# but a cited sentence that asserts a number the source does report still goes when the model rejects it
st11 = {}
o11 = I.support_check("Spacing helped learners keep words after four weeks (Smith, 2020).", REFS, st11)
check("four weeks" not in o11 and st11.get("support_removed") == 1,
      f"a cited sentence that asserts a number goes when the model rejects it ({st11})")

# support check never raises when the model is down
def down(*a, **k): raise llm.LLMError("down")
llm.ask = down
st6 = {}
o = I.support_check("Claim (Smith, 2020).", REFS, st6)
check(o == "Claim (Smith, 2020)." and st6["support_unchecked"] == 1, "model down: text unchanged, reported as unchecked")

# final report
rep = I.final_report([copy + " (Smith, 2020).", orig + " (Brown, 2021) (Ghost, 2018)."], REFS, REFS)
check(rep["paras_over"] == 1 and rep["cites_unmatched"] == 1 and rep["refs_uncited"] == 1 and rep["abstracts_available"] == 2, f"final_report numbers: {rep}")
print("FAILURES:", len(FAILS)); print("ALL INTEGRITY CHECKS PASSED" if not FAILS else "SOME FAILED")
sys.exit(1 if FAILS else 0)
