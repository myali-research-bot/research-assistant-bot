# -*- coding: utf-8 -*-
"""academic/bind.py: every sentence tied to a verified source, or refused with the reason.

The gate this file holds is the one the whole engine rests on. Each check below is a way the text could lie:
a sentence with no citation, a citation to a work that is not in the verified pool (the shape of an invented
reference), a number the cited source never reports, a source that was never fetched being reported as support.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

ABSTRACT = ("The intervention raised vocabulary retention by 45% after four weeks in 3 schools. "
            "Mean scores rose from 12.5 to 18.0 points.")
S = [
    {"id": "S1", "doi": "10.1/a", "title": "Vocabulary retention", "authors": ["Hassan, Ali"], "year": 2020,
     "status": "verified", "text": ABSTRACT},
    {"id": "S2", "doi": "10.1/b", "title": "Pupils in two districts", "authors": ["Okafor, Chidi"], "year": 2019,
     "status": "verified", "text": "A total of 250 pupils in two districts took part."},
    {"id": "S3", "doi": "10.1/c", "title": "No abstract held", "authors": ["Haddad, Rana"], "year": 2021,
     "status": "verified", "text": ""},
]

# ---------------------------------------------------------------- the supported case
r = bind.bind_sentence("زاد التحصيل بنسبة 45% في 3 مدارس (Hassan, 2020).", S)
ok(r["status"] == bind.SUPPORTED, "a sentence whose numbers are in its source is supported", r)
ok(r["sources"] == ["S1"], "and it names the source it was bound to", r["sources"])
ok(bind.deliverable(r), "a supported sentence may be printed")

r = bind.bind_sentence("ارتفع المتوسط من 12.5 إلى 18.0 نقطة (Hassan, 2020).", S)
ok(r["status"] == bind.SUPPORTED, "decimals are read as the source writes them", r)

r = bind.bind_sentence("زاد التحصيل ٤٥٪ في 3 مدارس (Hassan, 2020).", S)
ok(r["status"] == bind.SUPPORTED, "Arabic-Indic digits match the source's digits", r)

r = bind.bind_sentence("غطت الدراسة 3 مدارس (Hassan, 2020).", S)
ok(r["status"] == bind.SUPPORTED, "a digit in the claim matches a digit in the source", r)

r = bind.bind_sentence("Hassan (2020) reported a 45% gain in 3 schools.", S)
ok(r["status"] == bind.SUPPORTED, "a narrative citation binds the same way as a parenthetical one", r)

r = bind.bind_sentence("زاد التحصيل 45% في المدارس (Hassan, 2020; Okafor, 2019).", S)
ok(r["status"] == bind.SUPPORTED, "a multi-citation sentence whose citations are all verified is bound to them", r)
ok(r["sources"] == ["S1", "S2"], "and it names every source it cites", r["sources"])

r = bind.bind_sentence("45% في 3 مدارس (Hassan, 2020; Zaki, 2018).", S)
ok(r["status"] == bind.UNKNOWN_SOURCE,
   "one invented citation beside a verified one is enough to refuse the whole sentence", r)
ok("Zaki, 2018" in r["why"], "and the citation that matched no verified source is named", r["why"])
ok(not bind.deliverable(r), "so a sentence carrying an invented citation is never printed", r)

r = bind.bind_sentence("45% في 3 مدارس (Hassan, 2020; Zaki, 2018)", S)
ok(r["status"] == bind.UNKNOWN_SOURCE, "the same holds without a full stop after the citation", r)

r = bind.bind_sentence("زاد التحصيل 45% (Zaki, 2018; Hassan, 2020).", S)
ok(r["status"] == bind.UNKNOWN_SOURCE, "and whatever order the citations come in", r)

r = bind.bind_sentence("زاد التحصيل 45% (Hassan, 2020; Zaki, 2018; Mansour, 2017).", S)
ok(r["status"] == bind.UNKNOWN_SOURCE and "Mansour, 2017" in r["why"] and "Zaki, 2018" in r["why"],
   "every unmatched citation in the sentence is reported, not just the first", r["why"])

# ---------------------------------------------------------------- the refusals
r = bind.bind_sentence("زاد التحصيل بنسبة 78% في 3 مدارس (Hassan, 2020).", S)
ok(r["status"] == bind.UNSUPPORTED, "a number the source never reports is refused", r)
ok(r["missing"] == ["78"], "and the number is named", r["missing"])
ok(not bind.deliverable(r), "an unsupported sentence may not be printed")

r = bind.bind_sentence("زاد التحصيل بنسبة 45% في 9 مدارس (Okafor, 2019).", S)
ok(r["status"] == bind.UNSUPPORTED, "45% is not supported by a source that reports 250 pupils", r)

r = bind.bind_sentence("زاد التحصيل في المدارس بعد التدخل.", S)
ok(r["status"] == bind.UNCITED, "a sentence with no citation is refused", r)
ok(not bind.deliverable(r), "an uncited sentence may not be printed")

r = bind.bind_sentence("زاد التحصيل 45% في 3 مدارس (Zaki, 2018).", S)
ok(r["status"] == bind.UNKNOWN_SOURCE, "a citation to a work outside the verified pool is refused", r)
ok("Zaki" in r["why"], "and the citation that failed is named in the reason", r["why"])

r = bind.bind_sentence("زاد التحصيل 45% في 3 مدارس (Hassan, 2015).", S)
ok(r["status"] == bind.UNKNOWN_SOURCE, "a year far from the verified record does not bind", r)

# ---------------------------------------------------------------- a source with no abstract is never support
r = bind.bind_sentence("شارك 250 تلميذا في الدراسة (Haddad, 2021).", S)
ok(r["status"] == bind.UNSUPPORTED, "a number against a source with no abstract cannot pass", r)
ok("250" in r["missing"], "and the unchecked number is named", r["missing"])
ok(not bind.deliverable(r), "an uncheckable number may not be printed")

r = bind.bind_sentence("تناولت الدراسة موضوع التحصيل اللغوي (Haddad, 2021).", S)
ok(r["status"] == bind.UNCHECKED, "a claim with no number against an unfetched source is bound but unchecked", r)
ok(bind.deliverable(r), "and it may be printed, because it asserts nothing the engine cannot see")
ok("مفيش ملخص" in r["why"], "the reason says the abstract was missing", r["why"])

# ---------------------------------------------------------------- a year one off is a flagged match, not a rejection
r = bind.bind_sentence("تناولت الدراسة التحصيل اللغوي (Hassan, 2021).", S)
ok(r["status"] in (bind.SUPPORTED, bind.UNCHECKED), "a citation a year off still binds to the verified record", r)
ok(any(f.startswith("year_off") for f in r["flags"]), "and the year difference is flagged", r["flags"])

# ---------------------------------------------------------------- the engine's own numbers are not source claims
r = bind.bind_sentence("كان الفرق دالاً عند 0.05 (Hassan, 2020).", S)
ok(r["status"] == bind.UNSUPPORTED, "a number the source does not report blocks the sentence", r)
r = bind.bind_sentence("كان الفرق دالاً عند 0.05 (Hassan, 2020).", S, engine_numbers={0.05})
ok(r["status"] == bind.ENGINE_NUMBER,
   "the level the engine computed itself does not become a claim about the source", r)
r = bind.bind_sentence("كان الفرق دالاً عند 0.05 في 77 مدرسة (Hassan, 2020).", S, engine_numbers={0.05})
ok(r["status"] == bind.ENGINE_NUMBER, "and a source number beside it does not rescue the sentence", r)
ok(bind.engine_numbers_in("p = 0.05 and 45%", {0.05}) == ["0.05"],
   "the engine's own computed value is found in the sentence and nothing else is", bind.engine_numbers_in("p = 0.05 and 45%", {0.05}))
ok(bind.engine_numbers_in("غطت 1945 طالب", {45}) == [],
   "a value is matched whole, not as a substring of a larger number", bind.engine_numbers_in("غطت 1945 طالب", {45}))
ok(bind.engine_numbers_in("المتوسط 4.00 نقطة", {4.0}) == ["4.00"],
   "and 4.00 in the prose is the 4.0 the engine computed", bind.engine_numbers_in("المتوسط 4.00 نقطة", {4.0}))
ok(bind.engine_numbers_in("p = 0.05", set()) == [], "with no computed values, nothing is claimed for the engine")

# the student's own statistics may not be attributed to a published study, whatever the source says
E = {2.10, 0.004}
r = bind.bind_sentence("Hassan (2020) found t(18) = 2.10, p = 0.004.", S, E)
ok(r["status"] == bind.ENGINE_NUMBER, "a sentence carrying an engine-computed statistic may not cite a source", r)
ok(not bind.deliverable(r), "so it is never printed as a finding of that source", r)
ok("2.10" in r["why"], "and the computed value it carried is named", r["why"])

r = bind.bind_sentence("زاد التحصيل 45% في 3 مدارس، p = 0.004 (Hassan, 2020).", S, E)
ok(r["status"] == bind.ENGINE_NUMBER,
   "a source number and an engine number in one cited sentence is still refused", r)

r = bind.bind_sentence("زاد التحصيل 45% في 3 مدارس (Hassan, 2020).", S, E)
ok(r["status"] == bind.SUPPORTED, "a cited sentence with no engine number in it binds as before", r)

r = bind.bind_sentence("t(18) = 2.10, p = 0.004.", S, E)
ok(r["status"] == bind.ENGINE_NUMBER, "the engine's own sentence, with no citation, is marked as the engine's", r)

r = bind.bind_sentence("Hassan (2020) found t(18) = 2.10, p = 0.004.", S)
ok(r["status"] != bind.ENGINE_NUMBER, "with no engine values declared, no sentence is marked as carrying one", r)

# ---------------------------------------------------------------- a section that splits the number from the citation
SPLIT = "أظهرت النتائج فروقاً دالة عند 0.05. وتتفق النتيجة مع ما وجده (Hassan, 2020)."
sec_split = bind.bind_text(SPLIT, S, "ar", engine_numbers={0.05})
ok(sec_split["contaminated"] is True,
   "a section that puts the engine's number in its own prose is marked contaminated", sec_split["counts"])
cites = [r for r in sec_split["sentences"] if r["citations"]]
ok(cites and cites[0]["status"] == bind.CONTAMINATED,
   "and its citation is refused even though that sentence carries no number of its own", cites and cites[0])
ok(cites and not bind.deliverable(cites[0]), "so the split cannot reach the page")
ok(cites and cites[0]["text"] not in sec_split["text"],
   "and the sentence is not in the text that may be printed", sec_split["text"])
ok(sec_split["counts"][bind.CONTAMINATED] == 1, "the refusal is counted", sec_split["counts"])
ok("أرقام المحرك" in (cites[0]["why"] if cites else ""), "and the reason says what went wrong", cites and cites[0]["why"])

SPLIT2 = "وتتفق النتيجة مع ما وجده (Hassan, 2020). والفرق دال عند 0.05."
sec_split2 = bind.bind_text(SPLIT2, S, "ar", engine_numbers={0.05})
ok(sec_split2["counts"][bind.CONTAMINATED] == 1, "the order of the two sentences does not matter",
   sec_split2["counts"])
clean_sec = bind.bind_text("زاد التحصيل 45% في 3 مدارس (Hassan, 2020).", S, "ar", engine_numbers={0.05})
ok(clean_sec["contaminated"] is False and clean_sec["counts"][bind.SUPPORTED] == 1,
   "a section that keeps the engine's numbers out of its prose is untouched", clean_sec["counts"])
ok(bind.bind_text(SPLIT, S, "ar")["contaminated"] is False,
   "with no engine values declared, no section is contaminated")


# ---------------------------------------------------------------- policy: only two statuses reach a document
for bad in (bind.UNSUPPORTED, bind.UNCITED, bind.UNKNOWN_SOURCE):
    ok(not bind.deliverable({"status": bad}), "the policy refuses %s" % bad)
for good in (bind.SUPPORTED, bind.UNCHECKED):
    ok(bind.deliverable({"status": good}), "the policy allows %s" % good)
ok(set(bind.STATUSES) == {bind.SUPPORTED, bind.UNCHECKED, bind.UNSUPPORTED, bind.UNCITED, bind.UNKNOWN_SOURCE,
                          bind.ENGINE_NUMBER, bind.CONTAMINATED},
   "the status set is closed: nothing else can be produced or allowed", bind.STATUSES)
ok(not bind.deliverable({"status": bind.CONTAMINATED}), "and a contaminated citation is never printed as support")
ok(not bind.deliverable({"status": bind.ENGINE_NUMBER}), "and an engine number is never printed as a source claim")

# ---------------------------------------------------------------- sentence splitting keeps a citation whole
sents = bind.split_sentences("The study by Hassan et al. (2020) reported 45% gains (Hassan, 2020). "
                             "It covered 3 schools (Hassan, 2020).")
ok(len(sents) == 2, "'et al.' does not end a sentence", sents)
ok(sents[0].endswith("(Hassan, 2020)."), "the citation stays inside its sentence", sents[0])
sents_ar = bind.split_sentences("زاد التحصيل 45% (Hassan, 2020). هل ثبت ذلك؟ نعم (Hassan, 2020).")
ok(len(sents_ar) == 3, "the Arabic question mark ends a sentence", sents_ar)

# ---------------------------------------------------------------- a whole section
TEXT = ("زاد التحصيل بنسبة 45% في 3 مدارس (Hassan, 2020). "
        "زاد التحصيل بنسبة 78% في المدارس (Hassan, 2020). "
        "تناولت الدراسة التحصيل اللغوي (Haddad, 2021). "
        "زاد التحصيل في المدارس بعد التدخل.")
res = bind.bind_text(TEXT, S)
ok(res["counts"][bind.SUPPORTED] == 1, "the supported sentence is counted", res["counts"])
ok(res["counts"][bind.UNSUPPORTED] == 1, "the unsupported sentence is counted", res["counts"])
ok(res["counts"][bind.UNCHECKED] == 1, "the unchecked sentence is counted", res["counts"])
ok(res["counts"][bind.UNCITED] == 1, "the uncited sentence is counted", res["counts"])
ok(res["ok"] is False, "a section with a refused sentence is not ok", res["counts"])
ok("78" not in res["text"], "the refused number never reaches the printed text", res["text"])
ok("زاد التحصيل بنسبة 45%" in res["text"], "the supported sentence does reach it", res["text"])
ok(len(res["blocked"]) == 2, "both refused sentences are kept, with their reasons", [b["status"] for b in res["blocked"]])
ok(all(b["why"] for b in res["blocked"]), "every refused sentence carries a reason")

clean = bind.bind_text("زاد التحصيل بنسبة 45% في 3 مدارس (Hassan, 2020).", S)
ok(clean["ok"] is True and clean["text"].startswith("زاد التحصيل"), "a clean section is ok", clean["counts"])
ok(bind.bind_text("", S)["ok"] is False, "an empty section is not ok")
ok(bind.bind_text("زاد التحصيل (Hassan, 2020).", [])["counts"][bind.UNKNOWN_SOURCE] == 1,
   "with no verified sources at all, every citation is unknown")

n_ar = bind.note(res["counts"], "ar")
ok("مفيش ملخص" in n_ar, "the Arabic note says how many could not be checked", n_ar)
n_en = bind.note(res["counts"], "en")
ok("could not be checked" in n_en, "the English note says it too", n_en)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
