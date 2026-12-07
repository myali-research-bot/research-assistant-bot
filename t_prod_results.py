# -*- coding: utf-8 -*-
"""academic/results.py: the results section, where a p-value has to come from data that is in hand.

The worst thing this engine could print is a plausible result no data produced, so these checks are about the two
ways that could happen: a section written with no data set, and prose that carries a statistic the engine did not
compute. Both are refused here, with the reason written where the reader can see it.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import bind, results, stats

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

T = stats.t_test([5, 6, 7, 8, 9], [1, 2, 3, 4, 5])          # t(8) = 4.00, p = 0.004, significant
QUIET = stats.chi2([[10, 20], [30, 40]])                     # p about .373, not significant
SKIP = stats.chi2([[1, 1], [1, 20]])                         # expected counts under 5: cannot run

SOURCES = [
    {"id": "S1", "doi": "10.1/a", "title": "Vocabulary retention", "authors": ["Hassan, Ali"], "surname": "Hassan",
     "year": 2020, "status": "verified",
     "text": "The intervention raised vocabulary retention by 45% after four weeks in 3 schools.",
     "text_ar": "زاد التدخل من التحصيل اللغوي بنسبة 45% بعد أربعة أسابيع في 3 مدارس، وتحسن 45 في المائة من الطلاب."},
    {"id": "S2", "doi": "10.1/b", "title": "Pupils in two districts", "authors": ["Okafor, Chidi"],
     "surname": "Okafor", "year": 2019, "status": "verified",
     "text": "A total of 250 pupils in two districts took part.", "text_ar": "شارك 250 تلميذا في الدراسة المسحية في منطقتين."},
]
GOOD = ("زاد التحصيل اللغوي بنسبة 45% بعد التدخل (Hassan, 2020). "
        "وشارك 250 تلميذا في الدراسة (Okafor, 2019).")


class Writer:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls, self.prompts = 0, []
    def __call__(self, prompt, system=None):
        self.calls += 1
        self.prompts.append(prompt)
        return self.answers.pop(0) if len(self.answers) > 1 else (self.answers[0] if self.answers else "")


# ---------------------------------------------------------------- the section that has data
w = Writer(GOOD)
sec = results.produce_results_section("أثر التدخل", [T], SOURCES, w, lang="ar")
ok(sec.deliverable() is True, "a computed result plus prose that stays inside it is deliverable",
   (sec.counts(), sec.missing, sec.final_check))
ok("t(8) = 4.00" in sec.text and "p = 0.004" in sec.text, "the statistics sentence is in the section", sec.text[:200])
ok("45%" in sec.text, "and the discussion prose follows it", sec.text[-200:])
ok(sec.counts()["computed"] == 1 and sec.counts()["significant"] == 1, "the counts say what was computed", sec.counts())
ok("4.00" in w.prompts[0] and "p = 0.004" in w.prompts[0],
   "the writer was given the computed numbers and told to use no other", w.prompts[0][-400:])
ok(sec.final_check["ok"] is True, "the whole section passes the statistics gate", sec.final_check)

# ---------------------------------------------------------------- no data set at all
w_none = Writer(GOOD)
sec_none = results.produce_results_section("أثر التدخل", [], SOURCES, w_none, lang="ar")
ok(sec_none.deliverable() is False, "no data means no results section", sec_none.counts())
ok(w_none.calls == 0, "and no model is asked to write results it cannot have", w_none.calls)
ok(results.NO_DATA_AR in sec_none.text, "the section says there is no data set", sec_none.text)
ok("p =" not in sec_none.text and "t(" not in sec_none.text, "and carries no statistic at all", sec_none.text)
ok(any("no statistical test" in m or "مفيش اختبار" in m for m in sec_none.missing),
   "the reason is recorded for the reply", sec_none.missing)
ok(sec_none.final_check["ok"] is False, "and the gate refuses it", sec_none.final_check)

# ---------------------------------------------------------------- a test that may not run
w_skip = Writer(GOOD)
sec_skip = results.produce_results_section("أثر التدخل", [SKIP], SOURCES, w_skip, lang="ar")
ok(sec_skip.deliverable() is False, "a test that could not run is not a result", sec_skip.counts())
ok(w_skip.calls == 0, "the writer is not asked to discuss a result that does not exist", w_skip.calls)
ok("ماتعملش" in sec_skip.text and "below 5" in sec_skip.text, "the reason the test did not run is in the section",
   sec_skip.text)
ok("p =" not in sec_skip.text and "p <" not in sec_skip.text, "and no p-value is printed for it", sec_skip.text)
ok(any("below 5" in m for m in sec_skip.missing), "the reply can say why", sec_skip.missing)

# ---------------------------------------------------------------- one that ran, one that could not
w_mix = Writer(GOOD)
sec_mix = results.produce_results_section("أثر التدخل", [T, SKIP], SOURCES, w_mix, lang="ar")
ok(sec_mix.deliverable() is True, "one computed result is enough to deliver, with the refusal shown next to it",
   sec_mix.counts())
ok("t(8) = 4.00" in sec_mix.text and "ماتعملش" in sec_mix.text, "both sentences are in the section", sec_mix.text)
ok(sec_mix.counts()["computed"] == 1 and sec_mix.counts()["not_run"] == 1, "and the counts separate them",
   sec_mix.counts())
ok(any("below 5" in m for m in sec_mix.missing), "the test that did not run is still reported as missing",
   sec_mix.missing)

# ---------------------------------------------------------------- prose that outruns the results
BAD_P = ("وكانت النتيجة دالة عند p = 0.01 (Hassan, 2020). "
         "وشارك 250 تلميذا في الدراسة (Okafor, 2019).")
w_bad = Writer(BAD_P)
sec_bad = results.produce_results_section("أثر التدخل", [T], SOURCES, w_bad, lang="ar")
ok("0.01" not in sec_bad.text, "a p-value no computation produced is not in the section", sec_bad.text)
ok(any(d["kind"] == "sentence" and "0.01" in d["what"] for d in sec_bad.dropped),
   "the sentence that carried it is recorded with its reason", sec_bad.dropped)
ok(sec_bad.deliverable() is True, "the rest of the section survives", sec_bad.counts())
ok("250 تلميذا" in sec_bad.text, "the sentence that was fine is still there", sec_bad.text)

w_sig = Writer("النتيجة دالة إحصائياً (Hassan, 2020).")
sec_sig = results.produce_results_section("أثر التدخل", [QUIET], SOURCES, w_sig, lang="ar")
ok(sec_sig.deliverable() is True, "a non-significant result still delivers its statistics", sec_sig.counts())
ok("دالة إحصائياً" not in sec_sig.text, "but the sentence calling it significant is refused", sec_sig.text)
ok(any(d["kind"] == "sentence" for d in sec_sig.dropped), "and recorded", sec_sig.dropped)

# ---------------------------------------------------------------- a result edited on the way in
tampered = {"test": "t_test", "status": stats.COMPUTED,
            "inputs": {"a": [5, 6, 7, 8, 9], "b": [1, 2, 3, 4, 5], "mu": 0.0, "paired": False},
            "values": dict(T["values"], p=0.0001), "reason": "", "note": ""}
w_t = Writer(GOOD)
sec_t = results.produce_results_section("أثر التدخل", [tampered], SOURCES, w_t, lang="ar")
ok(sec_t.deliverable() is False, "a result that does not verify is not printed", sec_t.counts())
ok(sec_t.counts()["dropped_results"] == 1, "and it is counted as dropped", sec_t.counts())
ok("0.0001" not in sec_t.text, "its numbers are nowhere in the section", sec_t.text)
ok(results.UNVERIFIED_AR in sec_t.text, "the section says the supplied results did not verify", sec_t.text)
ok(w_t.calls == 0, "and no prose is written around a result that was refused", w_t.calls)

# ---------------------------------------------------------------- an invented citation in the discussion
INVENTED = "زاد التحصيل 45% في المدارس (Hassan, 2020). وأكدت دراسة أخرى النتيجة (Zaki, 2018)."
w_i = Writer(INVENTED)
sec_i = results.produce_results_section("أثر التدخل", [T], SOURCES, w_i, lang="ar")
ok("Zaki" not in sec_i.text, "a citation to a work outside the pool never reaches the section", sec_i.text)
ok(sec_i.deliverable() is True, "the statistics still stand on their own", sec_i.counts())

# ---------------------------------------------------------------- English
sec_en = results.produce_results_section("Intervention effect", [T], SOURCES, Writer(
    "Vocabulary retention rose by 45% after the intervention (Hassan, 2020)."), lang="en")
ok(sec_en.deliverable() is True, "the English section is deliverable", sec_en.counts())
ok(sec_en.heading == "Results", "with the English heading", sec_en.heading)
ok("t(8) = 4.00" in sec_en.text and "45%" in sec_en.text, "and the same two halves", sec_en.text)
sec_en_none = results.produce_results_section("Intervention effect", [], SOURCES, Writer(""), lang="en")
ok(results.NO_DATA_EN in sec_en_none.text, "and the no-data sentence in English", sec_en_none.text)

# ---------------------------------------------------------------- the engine's own numbers stay in its own sentences
BORROWED = "أظهرت النتائج أن الفرق دال عند 4.00 (Hassan, 2020)."
w_b = Writer(BORROWED, BORROWED)
sec_b = results.produce_results_section("أثر التدخل", [T], SOURCES, w_b, lang="ar")
ok("دال عند 4.00" not in sec_b.text,
   "a sentence that lends the engine's own statistic to a published study never reaches the section", sec_b.text)
ok(any(d["kind"] == "sentence" for d in sec_b.dropped), "and the refusal is recorded in the manifest",
   [d["kind"] for d in sec_b.dropped])
ok(sec_b.deliverable() is True, "while the computed statistics still stand on their own", sec_b.counts())
ok(all(x["text"] in sec_b.narrative.text for x in sec_b.narrative.sentences),
   "the manifest of a filtered section lists only sentences that are in its text",
   [x["text"] for x in sec_b.narrative.sentences])
ok(sum(int(v) for v in sec_b.narrative.counts.values()) == len(sec_b.narrative.sentences),
   "and its counts describe that same text", (sec_b.narrative.counts, len(sec_b.narrative.sentences)))

# ---------------------------------------------------------------- the writer is told where the engine's numbers live
blk_ar = results.stats_block([T], "ar")
ok("ممنوع تحط" in blk_ar and "استشهاد" in blk_ar,
   "the writer is told the engine's numbers must not go in a sentence that carries a citation", blk_ar[-200:])
blk_en = results.stats_block([T], "en")
ok("never place any of these numbers in a sentence that carries a citation" in blk_en,
   "and told the same in English", blk_en[-200:])
ok("write none of these numbers" in blk_en and "اوصف النتيجة بكلامك من غير أرقام" in blk_ar,
   "and told to describe the results without copying the numbers at all", (blk_en[:200], blk_ar[:200]))
w_p = Writer(GOOD)
results.produce_results_section("أثر التدخل", [T], SOURCES, w_p, lang="ar")
ok(w_p.prompts and all("ممنوع تحط" in p for p in w_p.prompts),
   "and that instruction is in every prompt the writer is given", len(w_p.prompts))

# ---------------------------------------------------------------- a claim is only as good as the source that made it
CLAIMED = "كان الفرق بين المجموعتين دالاً إحصائياً كما وجد (Hassan, 2020)."
w_c = Writer(CLAIMED, CLAIMED)
sec_c = results.produce_results_section("أثر التدخل", [T], SOURCES, w_c, lang="ar")
ok("Hassan" not in sec_c.text,
   "the student's own significance is not attributed to a published study", sec_c.text[-200:])
ok(any(("كلام المصدر" in str(d.get("reason") or "")) or ("كلام مش موجود في الملخص" in str(d.get("reason") or ""))
       for d in sec_c.dropped),
   "and the refusal says the cited source does not say it", [d.get("reason") for d in sec_c.dropped])
ok("t(8) = 4.00" in sec_c.text and sec_c.deliverable() is True,
   "while the computed statistics still print and the section still stands", sec_c.text[:160])

# the number in one sentence and the citation in the next: the number sentence is refused on its own, and the
# citation is judged on its own words, which is what the manifest flag records without costing the discussion
SPLIT = "أظهرت النتائج فروقاً دالة عند 4.00. وذكر (Hassan, 2020) أن التحصيل زاد 45%."
w_s = Writer(SPLIT, SPLIT)
sec_s = results.produce_results_section("أثر التدخل", [T], SOURCES, w_s, lang="ar")
ok("دالة عند 4.00" not in sec_s.text, "the sentence carrying the engine's number is not printed", sec_s.text[-200:])
ok(any(d["kind"] == "sentence" for d in sec_s.dropped), "and it is recorded as dropped", len(sec_s.dropped))
ok(sec_s.narrative.counts.get("supported", 0) == 1,
   "while the citation beside it is judged on its own words", sec_s.narrative.counts)

# ---------------------------------------------------------------- the manifest counts the text that was printed
m_ok = sec.manifest()
ok(m_ok["narrative"]["counts"] == dict(sec.narrative.counts),
   "the manifest carries the counts of the text that survived the filter", m_ok["narrative"]["counts"])
ok(sum(int(v) for v in m_ok["narrative"]["counts"].values()) == len(sec.narrative.sentences),
   "and the counts add up to the sentences in the narrative", (m_ok["narrative"]["counts"], len(sec.narrative.sentences)))
ok(all(s["text"] in sec.narrative.text for s in m_ok["narrative"]["sentences"]),
   "every sentence the manifest lists is in the text", [s["text"] for s in m_ok["narrative"]["sentences"]])
ok(all(d["what"] not in sec.narrative.text for d in sec.dropped if d["kind"] == "sentence" and d["what"]),
   "and nothing it records as dropped is still in the text",
   [d["what"] for d in sec.dropped if d["kind"] == "sentence"])
ok(m_ok["narrative"]["counts"].get("uncited", 0) == 0,
   "the discussion the section kept is entirely cited", m_ok["narrative"]["counts"])

# ---------------------------------------------------------------- a reason the reader gets is not an exception's words
bad = stats.run("describe", values=[1, 2], surprise=1)      # a call the recipe cannot take at all
ok(bad["status"] == stats.NOT_RUN, "a malformed call is a refusal", bad)
ok("TypeError" not in bad["reason"] and "surprise" not in bad["reason"],
   "and the reason printed for the reader carries no exception text", bad["reason"])
ok(bad["error"]["type"] == "TypeError", "while the failure's own kind is kept for the manifest, not for the page",
   bad.get("error"))
unreadable = stats.run("t_test", a="not numbers", b=[1, 2, 3])
ok(unreadable["status"] == stats.NOT_RUN, "inputs that cannot be read are a refusal too", unreadable)
sec_bad = results.produce_results_section("أثر التدخل", [bad, T], SOURCES, Writer(GOOD), lang="ar")
ok("Error" not in sec_bad.text, "so nothing of that kind reaches the section", sec_bad.text[:200])
ok(any(str(bad["test"]) in m for m in sec_bad.missing), "the refusal is named in the manifest instead",
   sec_bad.missing)


# ---------------------------------------------------------------- the manifest a document is defended with
m = sec.manifest()
ok(m["kind"] == "results" and m["deliverable"] is True, "the manifest names the section and its verdict", m["kind"])
ok(m["results"][0]["test"] == "t_test" and m["results"][0]["values"]["stat"] == T["values"]["stat"],
   "it carries the result with its inputs and values", m["results"][0])
ok(m["results"][0]["inputs"]["a"] == [5, 6, 7, 8, 9], "the data behind it is in the manifest",
   m["results"][0]["inputs"])
ok(m["lines"] and "t(8)" in m["lines"][0], "and the exact sentence that was printed", m["lines"])
ok(m["narrative"]["engine"], "the discussion's own manifest is attached", m["narrative"] and m["narrative"]["engine"])

# ---------------------------------------------------------------- the figure in words never reaches the page
ATTACK_AR = Writer("\u0648\u062c\u062f (Hassan, 2020) \u0623\u0646 \u062e\u0645\u0633\u064a\u0646 \u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629 \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628 \u062a\u062d\u0633\u0646\u0648\u0627.")
sec_attack = results.produce_results_section("\u0623\u062b\u0631 \u0627\u0644\u062a\u062f\u062e\u0644", [T], SOURCES, ATTACK_AR, lang="ar")
ok("\u062e\u0645\u0633\u064a\u0646" not in sec_attack.text,
   "an invented figure written in words does not reach the results section", sec_attack.text[:300])
ok(any(("\u062e\u0645\u0633\u064a\u0646" in str(d.get("reason") or "")) or ("50" in str(d.get("reason") or ""))
       for d in sec_attack.dropped),
   "and the sentence is dropped with the figure named", sec_attack.dropped)
ATTACK_EN = Writer("Hassan (2020) found that half of the students improved.")
sec_attack_en = results.produce_results_section("Vocabulary retention", [T], SOURCES, ATTACK_EN, lang="en")
ok("half of the students" not in sec_attack_en.text,
   "the same in English, end to end", sec_attack_en.text[:300])
ATTACK_AGREE = Writer("In line with Hassan (2020), the experimental group improved.")
sec_agree = results.produce_results_section("Vocabulary retention", [T], SOURCES, ATTACK_AGREE, lang="en")
ok("In line with" not in sec_agree.text,
   "a sentence that lines the study up with the research's own result does not reach the page",
   sec_agree.text[:300])
ok(any("agrees with or is in line" in str(d.get("reason") or "") for d in sec_agree.dropped),
   "and it is dropped with the comparison named", [d.get("reason") for d in sec_agree.dropped])
ok(sec_attack.final_check["ok"] is True,
   "and what is left on the page still passes the final check", sec_attack.final_check)


print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
