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
# the record carries the abstract it was published with and its Arabic translation beside it: a sentence in either
# language is checked against the abstract in that language, and a record with only the other language refuses the
# claim instead of checking it against a word list
AR1 = ("تناولت الدراسة أثر التدخل على التحصيل اللغوي: زاد التحصيل بنسبة 45% بعد أربعة أسابيع في 3 مدارس، "
       "وغطت الدراسة 3 مدارس. ارتفع المتوسط من 12.5 إلى 18.0 نقطة.")
S = [
    {"id": "S1", "doi": "10.1/a", "title": "Vocabulary retention", "authors": ["Hassan, Ali"], "year": 2020,
     "status": "verified", "text": ABSTRACT, "text_ar": AR1},
    {"id": "S2", "doi": "10.1/b", "title": "Pupils in two districts", "authors": ["Okafor, Chidi"], "year": 2019,
     "status": "verified", "text": "A total of 250 pupils in two districts took part.",
     "text_ar": "شارك في الدراسة المسحية 250 تلميذا في منطقتين."},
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

r = bind.bind_sentence("Hassan (2020) reported a 45% rise in 3 schools.", S)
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

# ---------------------------------------------------------------- a section that leaks an engine number is flagged
SPLIT = "أظهرت النتائج فروقاً دالة عند 4.00. وذكر (Hassan, 2020) أن التحصيل زاد 45% في 3 مدارس."
sec_split = bind.bind_text(SPLIT, S, "ar", engine_numbers={4.0})
ok(sec_split["contaminated"] is True,
   "a section that puts an engine number in the writer's own prose is recorded as contaminated", sec_split["counts"])
ok(sec_split["counts"][bind.ENGINE_NUMBER] == 1, "the sentence carrying that number is refused", sec_split["counts"])
statuses = [(r["text"], r["status"]) for r in sec_split["sentences"]]
ok(any(st == bind.SUPPORTED for _t, st in statuses),
   "and the citation beside it is judged on its own words, not refused for its neighbour", statuses)
ok(sec_split["counts"][bind.SUPPORTED] == 1, "so one sentence survives and one is refused", sec_split["counts"])
clean_sec = bind.bind_text("زاد التحصيل 45% بعد التدخل (Hassan, 2020).", S, "ar", engine_numbers={4.0})
ok(clean_sec["contaminated"] is False and clean_sec["counts"][bind.SUPPORTED] == 1,
   "a section that keeps the engine's numbers out of its prose is not flagged", clean_sec["counts"])
ok(bind.bind_text(SPLIT, S, "ar")["contaminated"] is False,
   "with no engine values declared, no section is flagged")

# ---------------------------------------------------------------- policy: only two statuses reach a document
for bad in (bind.UNSUPPORTED, bind.UNCITED, bind.UNKNOWN_SOURCE):
    ok(not bind.deliverable({"status": bad}), "the policy refuses %s" % bad)
for good in (bind.SUPPORTED, bind.UNCHECKED):
    ok(bind.deliverable({"status": good}), "the policy allows %s" % good)
ok(set(bind.STATUSES) == {bind.SUPPORTED, bind.UNCHECKED, bind.UNSUPPORTED, bind.UNCITED, bind.UNKNOWN_SOURCE,
                          bind.ENGINE_NUMBER},
   "the status set is closed: nothing else can be produced or allowed", bind.STATUSES)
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

# ---------------------------------------------------------------- a cited sentence describes the cited study only
agree = bind.bind_sentence("\u0648\u062a\u062a\u0641\u0642 \u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0645\u0639 \u0645\u0627 \u0648\u062c\u062f\u0647 (Hassan, 2020).", S)
ok(agree["status"] == bind.UNSUPPORTED and any(f.startswith("compares:") for f in agree["flags"]),
   "a cited sentence saying the study agrees with this research is refused", agree)
ok(not bind.deliverable(agree), "and cannot be printed")
for en_sentence in ("Our result agrees with what Hassan (2020) found.",
                    "In line with Hassan (2020), the experimental group improved."):
    rec = bind.bind_sentence(en_sentence, S, lang="en")
    ok(rec["status"] == bind.UNSUPPORTED, "refused in English: %s" % en_sentence[:46], rec)
ok(bind.bind_sentence("\u0648\u062c\u062f (Hassan, 2020) \u0623\u0646 \u0627\u0644\u062a\u062d\u0635\u064a\u0644 \u0632\u0627\u062f 45% \u0641\u064a 3 \u0645\u062f\u0627\u0631\u0633.", S)["status"] == bind.SUPPORTED,
   "while a sentence about the study's own finding is still supported")


# ---------------------------------------------------------------- the engine's number and the source's number
same = bind.bind_sentence("Hassan (2020) studied 3 schools over four weeks.", S, {3.0, 4.0, 45.0})
ok(same["status"] == bind.SUPPORTED,
   "a number the cited abstract reports is the source's, even when it equals one the engine computed", same)
own_only = bind.bind_sentence("Hassan (2020) reported the result at 9.50.", S, {9.5, 3.0})
ok(own_only["status"] == bind.ENGINE_NUMBER,
   "while an engine value the abstract never reports is still the engine's", own_only)
uncited_engine = bind.bind_sentence("كانت النتيجة 4.00.", S, {4.0})
ok(uncited_engine["status"] == bind.ENGINE_NUMBER, "and an uncited one is refused as before", uncited_engine)


print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
