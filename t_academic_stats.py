# -*- coding: utf-8 -*-
"""academic/stats.py: a statistic is printed only when it was computed, and a test that did not run says why.

The expected values below are worked out by hand or against printed tables, not read back from the module: a
number typed from the code it is meant to check would prove nothing. The refusals are the other half of the file -
a test with no data, a chi-square whose expected counts are too small, and prose that carries a p-value no
computation produced.
"""
import math, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import dist, results, stats

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

# ---------------------------------------------------------------- the arithmetic, against hand-worked values
d = stats.describe([2, 4, 4, 4, 5, 5, 7, 9])
ok(d["status"] == stats.COMPUTED, "a description runs on eight values", d)
ok(abs(d["values"]["mean"] - 5.0) < 1e-9, "the mean is 5", d["values"])
ok(abs(d["values"]["sd"] - 2.13809) < 1e-4, "the standard deviation is 2.1381", d["values"]["sd"])
ok(abs(d["values"]["median"] - 4.5) < 1e-9, "the median is 4.5", d["values"]["median"])
ok(d["values"]["min"] == 2 and d["values"]["max"] == 9, "the range is 2 to 9", d["values"])

t = stats.t_test([5, 6, 7, 8, 9], [1, 2, 3, 4, 5])
ok(t["status"] == stats.COMPUTED, "an independent t test runs", t)
ok(abs(t["values"]["stat"] - 4.0) < 1e-9, "t is 4.00 by hand (difference 4, standard error 1)", t["values"]["stat"])
ok(t["values"]["df"] == 8, "df is 8", t["values"]["df"])
ok(t["values"]["p"] < 0.01, "and p is below .01 (the table gives 2.306 at .05 for df 8)", t["values"]["p"])
ok(abs(t["values"]["effect"] - 4.0 / 1.58113883) < 1e-4, "Cohen's d is the difference over the pooled sd",
   t["values"]["effect"])
ok(t["values"]["significant"] is True, "and the result is significant at .05", t["values"]["significant"])
ok(t["values"]["alpha"] == stats.ALPHA, "the level it was judged at is carried with it", t["values"]["alpha"])

pairs = stats.t_test([10, 12, 14, 16], [8, 11, 12, 15], paired=True)
ok(pairs["status"] == stats.COMPUTED and pairs["values"]["df"] == 3, "a paired test uses n-1 df", pairs["values"])
ok(abs(pairs["values"]["mean_diff"] - 1.5) < 1e-9, "the mean difference is 1.5 by hand", pairs["values"]["mean_diff"])

one = stats.t_test([10, 12, 14, 16], mu=10)
ok(one["status"] == stats.COMPUTED and one["values"]["df"] == 3, "a one-sample test runs against a value", one["values"])
ok(abs(one["values"]["mean"] - 13.0) < 1e-9, "and reports the mean it used", one["values"]["mean"])

a = stats.anova([[1, 2, 3], [4, 5, 6], [7, 8, 9]])
ok(a["status"] == stats.COMPUTED, "a one-way ANOVA runs", a)
ok(abs(a["values"]["stat"] - 27.0) < 1e-9, "F is 27.0 by hand (54/2 over 6/6)", a["values"]["stat"])
ok(a["values"]["df"] == 2 and a["values"]["df2"] == 6, "with df 2 and 6", a["values"])
ok(a["values"]["p"] < 0.01, "and p below .01", a["values"]["p"])

c = stats.chi2([[10, 20], [30, 40]])
ok(c["status"] == stats.COMPUTED, "a chi-square runs on a 2x2 table", c)
ok(abs(c["values"]["stat"] - 0.7937) < 1e-3, "chi2 is 0.794 by hand", c["values"]["stat"])
ok(c["values"]["df"] == 1 and 0.37 < c["values"]["p"] < 0.38, "df 1, p about .373", c["values"])
ok(abs(c["values"]["effect"] - (0.7937 / 100) ** 0.5) < 1e-3, "Cramer's V follows from chi2, n and the smaller df",
   c["values"]["effect"])

r = stats.correlation([1, 2, 3, 4, 5], [2, 4, 5, 4, 5])
ok(r["status"] == stats.COMPUTED, "a correlation runs", r)
ok(abs(r["values"]["r"] - 0.7746) < 1e-3, "r is 0.7746 by hand", r["values"]["r"])
ok(abs(r["values"]["stat"] - 2.1213) < 1e-3, "t is 2.121", r["values"]["stat"])
ok(0.12 < r["values"]["p"] < 0.13, "and p about .124", r["values"]["p"])

# ---------------------------------------------------------------- the refusals: no data, no result
n1 = stats.t_test([5], [1, 2, 3])
ok(n1["status"] == stats.NOT_RUN, "a group of one value cannot be tested", n1)
ok("at least two" in n1["reason"], "and the reason says what is missing", n1["reason"])
ok("p" not in n1["values"], "a test that did not run carries no p-value", n1["values"])

flat = stats.t_test([5, 5, 5], [5, 5, 5])
ok(flat["status"] == stats.NOT_RUN and "varies" in flat["reason"],
   "two flat groups have no standard error, so no t", flat)

small = stats.chi2([[1, 1], [1, 20]])
ok(small["status"] == stats.NOT_RUN, "a chi-square with expected counts under 5 does not run", small)
ok("below 5" in small["reason"] and "row 1" in small["reason"], "and the reason names the cell", small["reason"])

one_group = stats.anova([[1, 2, 3]])
ok(one_group["status"] == stats.NOT_RUN, "an ANOVA with one group does not run", one_group)

short = stats.correlation([1, 2], [3, 4])
ok(short["status"] == stats.NOT_RUN and "three" in short["reason"], "a correlation on two pairs does not run", short)

none = stats.t_test([], [])
ok(none["status"] == stats.NOT_RUN, "no data means no test", none)
unknown = stats.run("regression", x=[1, 2])
ok(unknown["status"] == stats.NOT_RUN and "no such test" in unknown["reason"],
   "a test the engine does not have is refused, not approximated", unknown)

# ---------------------------------------------------------------- a result is recomputed before it is printed
ok(stats.verify(t) is True, "a computed result verifies against its own inputs")
ok(stats.verify(n1) is True, "a not-run verifies as a not-run")
tampered = {"test": "t_test", "status": stats.COMPUTED,
            "inputs": {"a": [5, 6, 7, 8, 9], "b": [1, 2, 3, 4, 5], "mu": 0.0, "paired": False},
            "values": dict(t["values"], p=0.0001), "reason": "", "note": ""}
ok(stats.verify(tampered) is False, "a p-value edited on the way to the page fails verification")
upgraded = dict(n1, status=stats.COMPUTED, values=dict(t["values"]))
ok(stats.verify(upgraded) is False, "a test that did not run cannot be upgraded to a result")

# ---------------------------------------------------------------- the sentence, and the numbers in it
para = stats.paragraph(t, "ar")
ok("t(8)" in para and "4.00" in para and "p = 0.004" in para, "the sentence carries the statistic, df and p", para)
ok("2.53" in para and "8" in para, "and the effect size and the cases it used", para)
skip_para = stats.paragraph(n1, "ar")
ok("ماتعملش" in skip_para, "a test that did not run says so", skip_para)
ok("p =" not in skip_para and "p <" not in skip_para, "and carries no p-value at all", skip_para)
ok("p =" in stats.paragraph(t, "en") and "t(8) = 4.00" in stats.paragraph(t, "en"), "the English sentence is built too",
   stats.paragraph(t, "en"))

# ---------------------------------------------------------------- prose against the results
res = [t, a]
ok(stats.check_text("كان الفرق بين المجموعتين دالاً إحصائياً.", res)["ok"] is True,
   "a sentence with no invented number and a real significant result passes",
   stats.check_text("كان الفرق بين المجموعتين دالاً إحصائياً.", res))
ok(stats.check_text("النتيجة دالة عند 0.05.", res)["ok"] is False,
   "but the declared level is not a licence for that digit in the prose",
   stats.check_text("النتيجة دالة عند 0.05.", res))
bad = stats.check_text("كان الفرق دالاً عند p = 0.01 وفي عينة من 400 طالب.", res)
ok(bad["ok"] is False, "a p-value and a sample size no computation produced are refused", bad)
ok("0.01" in bad["unexplained"] and "400" in bad["unexplained"], "and both are named", bad["unexplained"])

quiet = [c]                                     # chi2 above is not significant
sig_text = stats.check_text("النتيجة دالة إحصائياً.", quiet)
ok(sig_text["ok"] is False and sig_text["significance_claim"] is True,
   "significance cannot be claimed when nothing came out significant", sig_text)
ok(stats.check_text("النتيجة مش دالة إحصائياً.", quiet)["ok"] is True,
   "the opposite statement is allowed when the result supports it")

only_skipped = stats.check_text("النتيجة دالة إحصائياً عند 0.05.", [n1])
ok(only_skipped["ok"] is False, "a test that was not run cannot be called significant", only_skipped)

CITED = [{"id": "S1", "doi": "10.1/a", "surname": "Hassan", "authors": ["Hassan, Ali"], "year": 2020,
          "text": "The intervention raised retention by 45% in 3 schools.",
          "text_ar": "قاست الدراسة التحصيل في 3 مدارس على مدى أربعة أسابيع."}]
year_ok = stats.check_text("درس (Hassan, 2020) التحصيل في المدارس.", res, sources=CITED)
ok(year_ok["ok"] is True, "a citation year is not read as a statistic", year_ok)
ok(stats.check_text("اتفق مع ما ذكره (Hassan, 2020) عن الفرق.", res)["ok"] is False,
   "and a citation with no source list to resolve it against is refused, not waved through")

# ---------------------------------------------------------------- a study's reported values, gated on its abstract
SRC = {"id": "S1", "doi": "10.1/a",
       "text": "The study reports means of 12.5 and 18.0, standard deviations of 3.2 and 4.1, and samples of 25 and 25."}
re_ = stats.from_source(SRC, 12.5, 3.2, 25, 18.0, 4.1, 25)
ok(re_["status"] == stats.COMPUTED, "an effect size is recomputed from the values a study reports", re_)
ok(abs(re_["values"]["effect"] - (12.5 - 18.0) / (((24 * 3.2 ** 2 + 24 * 4.1 ** 2) / 48) ** 0.5)) < 1e-6,
   "d follows from the reported means and standard deviations", re_["values"]["effect"])
ok(re_["values"]["ci_low"] < re_["values"]["effect"] < re_["values"]["ci_high"], "with a confidence interval",
   re_["values"])
ok("recomputed" in re_["note"] and re_["source"]["doi"] == "10.1/a", "and it says where the values came from",
   (re_["note"], re_["source"]))

absent = stats.from_source(SRC, 40.0, 3.2, 25, 18.0, 4.1, 25)
ok(absent["status"] == stats.NOT_RUN, "a value the abstract does not report is refused", absent)
ok("40" in absent["reason"], "and the missing value is named", absent["reason"])
noabs = stats.from_source({"id": "S2", "doi": "10.1/b", "text": ""}, 12.5, 3.2, 25, 18.0, 4.1, 25)
ok(noabs["status"] == stats.NOT_RUN and "no abstract" in noabs["reason"],
   "with no abstract there is nothing to check the values against", noabs)

# ---------------------------------------------------------------- the line the reply carries
line = stats.summary([t, n1], "ar")
ok("1 اختبار اتعمل" in line and "ماتعملوش" in line, "the summary counts what ran and what did not", line)
ok("at least two" in stats.summary([t, n1], "en"), "and says why in English", stats.summary([t, n1], "en"))

# ---------------------------------------------------------------- a single value has no standard deviation
one = stats.describe([7])
ok(one["status"] == stats.NOT_RUN, "a single value is refused instead of given a standard deviation of zero", one)
ok("two values" in one["reason"], "and the reason says how many it needs", one["reason"])
ok("0.00" not in stats.paragraph(one, "en"), "so the sentence never prints an SD of 0.00", stats.paragraph(one, "en"))
nan_run = stats.describe([float("nan"), 1])
ok(nan_run["status"] == stats.NOT_RUN, "a NaN in the values is refused, not carried into a result", nan_run)
ok("finite" in nan_run["reason"], "and the reason names what is wrong with them", nan_run["reason"])
good = stats.describe([1, 2, 3])
ok(stats.verify(good), "an honest describe record still verifies")
for field in ("mean", "sd"):
    tampered = dict(good, values=dict(good["values"]))
    tampered["values"][field] = float("nan")
    ok(not stats.verify(tampered), "a %s replaced by NaN fails verification" % field, tampered["values"])

# ---------------------------------------------------------------- the interval of a reported effect
ci = stats.reported_effect(12, 1, 20, 10, 1, 20)
ok(ci["status"] == stats.COMPUTED, "an effect of two pooled standard deviations is computed", ci)
v = ci["values"]
ok(abs(v["effect"] - 2.0) < 1e-9, "d = 2.00 for a two-point gap on a pooled SD of 1", v["effect"])
se = math.sqrt(1 / 20.0 + 1 / 20.0 + 4.0 / (2 * 40))
ok(abs(v["ci_low"] - (2 - 1.96 * se)) < 1e-4 and abs(v["ci_high"] - (2 + 1.96 * se)) < 1e-4,
   "the interval carries the d^2/(2(n1+n2)) term", (v["ci_low"], v["ci_high"], 2 - 1.96 * se))
ok(abs(v["ci_low"] - 1.2409) < 1e-3 and abs(v["ci_high"] - 2.7591) < 1e-3,
   "which is [1.241, 2.759] for d = 2 on 20 cases a side", (v["ci_low"], v["ci_high"]))
ok(abs(v["ci_high"] - v["ci_low"]) > 1.4, "and is wider than the interval without that term would be",
   v["ci_high"] - v["ci_low"])
neg_sd = stats.reported_effect(12, -1, 20, 10, 1, 20)
ok(neg_sd["status"] == stats.NOT_RUN and "negative" in neg_sd["reason"],
   "a negative standard deviation is refused", neg_sd)
frac_n = stats.reported_effect(12, 1, 20.5, 10, 1, 20)
ok(frac_n["status"] == stats.NOT_RUN and "whole number" in frac_n["reason"],
   "a fractional sample size is refused", frac_n)

# ---------------------------------------------------------------- the label belongs to the check, not to the record
direct = stats.reported_effect(12, 1, 20, 10, 1, 20)
p_en = stats.paragraph(direct, "en")
ok("not checked against any source" in p_en,
   "a record built by calling reported_effect() directly does not claim a source check", p_en)
ok("recomputed from the reported values" not in p_en, "and never prints the recomputed-from-the-source label")
ok("provenance" not in direct, "because no provenance check ran on it")
p_ar = stats.paragraph(direct, "ar")
ok("معاد حسابه من القيم المعلنة" not in p_ar, "the Arabic label is withheld the same way", p_ar)
ok("معاد حسابه من القيم المعلنة" in stats.paragraph(re_, "ar"),
   "and printed for the record that did pass the check", stats.paragraph(re_, "ar"))
ok(stats.verify(re_), "the checked record verifies")
forged = dict(re_, source_text=SRC["text"].replace("12.5", "9.9"))
ok(not stats.verify(forged), "a record whose provenance no longer follows from its source text fails verification",
   forged.get("source_text"))
claim_only = dict(direct, provenance="source_checked")
ok(not stats.verify(claim_only), "a claim of provenance with no source text to re-check fails", claim_only.get("provenance"))

dirty = dict(one, reason="first line\nsecond line <b>bold</b> " + "x" * 400)
p_dirty = stats.paragraph(dirty, "en")
ok("\n" not in p_dirty and "<b>" not in p_dirty,
   "a reason with a newline or markup cannot break the sentence it lands in", p_dirty[:160])
ok(len(p_dirty) < 320, "and a runaway reason is cut to a readable length", len(p_dirty))
edited = dict(one, reason="the test was fine")
ok(not stats.verify(edited), "a refusal whose reason was rewritten no longer verifies", edited["reason"])

# ---------------------------------------------------------------- a reported value has to be reported as that value
participants = {"id": "S3", "doi": "10.1/c", "text": "A total of 40 participants took part in the study."}
wrong_pos = stats.from_source(participants, 40.0, 1.0, 20, 10.0, 1.0, 20)
ok(wrong_pos["status"] == stats.NOT_RUN,
   "a count of participants is not a mean, even though the number appears in the abstract", wrong_pos)
ok("a mean of 40" in wrong_pos["reason"], "and the reason says which quantity was not reported as such",
   wrong_pos["reason"])
shifted = stats.from_source(SRC, 3.2, 12.5, 25, 4.1, 18.0, 25)
ok(shifted["status"] == stats.NOT_RUN, "the mean and the standard deviation cannot be swapped", shifted)
ok("standard deviation of 12.5" in shifted["reason"], "and the swap is named", shifted["reason"])

# ---------------------------------------------------------------- negation and direction, read as words
nonsig = stats.t_test([1, 2, 3, 4, 5], [1.1, 2.1, 3.1, 4.1, 5.1])
ok(not (nonsig.get("values") or {}).get("significant"), "the fixture result is not significant")
in_word = stats.check_text("الفرق بين المشاركين دالة إحصائياً.", [nonsig])
ok(in_word["significance_claim"] is True,
   "'مش' inside المشاركين is not read as a negation of the claim", in_word)
ok(in_word["ok"] is False, "so a significance claim with no significant result is refused", in_word)
illa = stats.check_text("كل المجموعات تحسنت، إلا أن الفرق دالة إحصائياً.", [nonsig])
ok(illa["significance_claim"] is True, "'لا' inside إلا is not a negation either", illa)
ok(illa["ok"] is False, "and that claim is refused as well", illa)
not_sig_en = stats.check_text("The difference was not statistically significant.", [nonsig])
ok(not_sig_en["ok"] is True and not_sig_en["significance_claim"] is False,
   "'not statistically significant' is read as the negation it is", not_sig_en)
neg_ar = stats.check_text("النتيجة مش دالة إحصائياً.", [nonsig])
ok(neg_ar["ok"] is True, "and so is the Arabic negation", neg_ar)
down = stats.t_test([1, 2, 3, 4, 5], [5, 6, 7, 8, 9])
ok(down["values"]["stat"] < 0, "the second fixture's statistic points down")
up_claim = stats.check_text("المجموعة اللي متوسطها 3.00 أعلى من التانية.", [down])
ok(up_claim["direction_claim"] == "up" and up_claim["ok"] is False,
   "a claim that one group is higher is refused when the mean it names is the lower one", up_claim)
ok(stats.check_text("المجموعة اللي متوسطها 7.00 أعلى من التانية.", [t])["ok"] is True,
   "and allowed when that mean is the higher one")
ok(stats.check_text("المجموعة اللي متوسطها 3.00 أقل من التانية.", [down])["ok"] is True,
   "the matching direction in the other sense passes")
ok(stats.check_text("The group with a mean of 3.00 scored higher than the other.", [down], "en")["ok"] is False,
   "and the English direction claim is checked the same way",
   stats.check_text("The group with a mean of 3.00 scored higher than the other.", [down], "en"))
ok(stats.check_text("المجموعة التجريبية أعلى من الضابطة.", [down])["ok"] is True,
   "a direction claim that names no mean is not checked against a comparison it does not identify")
ok(stats.check_text("التصميم أعلى في المجموعة التالتة.", [a])["ok"] is True,
   "and an F statistic, which is always positive, is never read as a direction")

# ---------------------------------------------------------------- numbers, read as numbers
ok(stats._canon("1,000") == 1000.0, "1,000 is a thousand, not one", stats._canon("1,000"))
ok(stats._canon("2,500") == 2500.0, "and 2,500 is two and a half thousand", stats._canon("2,500"))
ok(stats._canon("12,5") == 12.5, "while a comma inside a short number is still a decimal point", stats._canon("12,5"))
ok(stats._canon("\u0661\u066c\u0660\u0660\u0660") == 1000.0, "and an Arabic thousands separator reads the same way",
   stats._canon("\u0661\u066c\u0660\u0660\u0660"))
thousand = stats.reported_effect(12, 1, 1000, 10, 1, 1000)
big = stats.check_text("شارك 1,000 طالب في الدراسة.", [thousand])
ok(big["ok"] is True, "a sample of 1,000 is recognised as the 1000 the engine computed", big)

# ---------------------------------------------------------------- designs that cannot be tested as described
empty_group = stats.anova([[1, 2, 3], [], [4, 5, 6]])
ok(empty_group["status"] == stats.NOT_RUN, "an empty group is a refusal, not a smaller k", empty_group)
ok("group 2 is empty" in empty_group["reason"], "and the group is named", empty_group["reason"])
many = stats.anova([[1, 2]] * 60)
ok(many["status"] == stats.NOT_RUN and "more than 50" in many["reason"],
   "a design of 60 groups is refused before it runs", many)
neg_cell = stats.chi2([[-1, 2], [3, 4]])
ok(neg_cell["status"] == stats.NOT_RUN and "negative" in neg_cell["reason"], "a negative count is refused", neg_cell)
frac_cell = stats.chi2([[1.5, 2], [3, 4]])
ok(frac_cell["status"] == stats.NOT_RUN and "whole number" in frac_cell["reason"],
   "a fractional count is refused", frac_cell)
huge = stats.chi2([[1] * 80 for _ in range(80)])
ok(huge["status"] == stats.NOT_RUN and "cells" in huge["reason"], "a table too large to test is refused", huge)

# ---------------------------------------------------------------- engine numbers live in engine sentences only
ok(stats.check_text(stats.paragraph(t, "ar"), [t])["ok"] is True,
   "the engine's own result sentence passes the gate it is checked by", stats.check_text(stats.paragraph(t, "ar"), [t]))
hassan = {"id": "S1", "doi": "10.1/a", "surname": "Hassan", "authors": ["Hassan, Ali"], "year": 2020,
          "text": "The intervention raised vocabulary retention by 45% in 3 schools."}
with_cite = "Hassan (2020) reported " + stats.paragraph(t, "en").split(": ", 1)[1]
gate = stats.check_text(with_cite, [t], sources=[hassan])
ok(gate["ok"] is False, "the student's own statistics may not be attributed to a published study", gate)
ok(gate["unattributed"], "and the numbers the cited source does not report are named", gate["unattributed"])
df_only = stats.check_text("الفرق دال عند 8 درجات حرية.", [t])
ok(df_only["ok"] is False and "8" in df_only["unexplained"],
   "a degree of freedom is not a licence for that number in the prose", df_only)
ci95 = stats.reported_effect(12, 1, 20, 10, 1, 20)
ci_gate = stats.check_text("الفترة عند مستوى ثقة 95% ضيقة.", [ci95])
ok(ci_gate["ok"] is False and "95" in ci_gate["unexplained"],
   "the 95 of a confidence level is not a computed value", ci_gate)


# ---------------------------------------------------------------- a claim is only as good as the source that made it
HASSAN_NOSIG = {"id": "S1", "doi": "10.1/a", "surname": "Hassan", "authors": ["Hassan, Ali"], "year": 2020,
                "text": "The intervention was tried in 3 schools over four weeks.",
                "text_ar": "جرت تجربة التدخل في 3 مدارس على مدى أربعة أسابيع."}
OKAFOR_SIG = {"id": "S2", "doi": "10.1/b", "surname": "Okafor", "authors": ["Okafor, Chidi"], "year": 2019,
              "text": "A significant difference was found between the groups; the experimental group scored higher.",
              "text_ar": "وُجد فرقاً دالاً إحصائياً بين المجموعتين، وسجلت المجموعة التجريبية أعلى."}
cited_sig = stats.check_text("وجد (Hassan, 2020) فرقاً دالاً إحصائياً.", [t], sources=[HASSAN_NOSIG])
ok(cited_sig["ok"] is False, "a significance the cited abstract never reports is refused", cited_sig)
ok(cited_sig["unevidenced"], "and the claim word is named", cited_sig["unevidenced"])
ok(stats.check_text("Hassan (2020) reported a significant difference between the groups.", [t], "en",
                    sources=[HASSAN_NOSIG])["ok"] is False,
   "the same in English", stats.check_text("Hassan (2020) reported a significant difference between the groups.",
                                           [t], "en", sources=[HASSAN_NOSIG]))
cited_dir = stats.check_text("والفرق في نفس اتجاه ما وجده (Hassan, 2020).", [t], sources=[HASSAN_NOSIG])
ok(cited_dir["ok"] is False, "a sentence saying the result is in the study's direction is refused", cited_dir)
ok(cited_dir["compared"], "and the phrase that did it is named", cited_dir["compared"])
bare = stats.check_text("(Hassan, 2020).", [t], sources=[HASSAN_NOSIG])
ok(bare["ok"] is False and bare["fragments"], "a citation on its own is not a sentence", bare)
ok(stats.check_text("وجد (Okafor, 2019) فرقاً دالاً إحصائياً.", [t], sources=[OKAFOR_SIG])["ok"] is True,
   "the honest case passes: the abstract does report the significance",
   stats.check_text("وجد (Okafor, 2019) فرقاً دالاً إحصائياً.", [t], sources=[OKAFOR_SIG]))
ok(stats.check_text("وجد (Okafor, 2019) أن المجموعة التجريبية أعلى.", [t], sources=[OKAFOR_SIG])["ok"] is True,
   "and so does a direction the abstract does report")
ok(stats.check_text("وجد (Hassan, 2020) أن المجموعة التجريبية أعلى.", [t], sources=[HASSAN_NOSIG])["ok"] is False,
   "while a direction it does not report is refused")

# ---------------------------------------------------------------- the Arabic forms a student actually writes
for form in ("دالا", "الدال", "والدالة", "بدلالة", "معنويا"):
    got = stats.check_text("الفرق بين المجموعتين %s." % form, [nonsig])
    ok(got["significance_claim"] is True, "'%s' is read as a significance claim" % form, got)
    ok(got["ok"] is False, "and refused when nothing came out significant", got)
for form in ("ولم", "ولا", "فلا", "ومش"):
    got = stats.check_text("النتيجة %s دالة إحصائياً." % form, [nonsig])
    ok(got["significance_claim"] is False, "'%s' is read as a negation" % form, got)
    ok(got["ok"] is True, "so the honest null result passes", got)
cross = stats.check_text("there was no baseline difference, and the post-test gap was significant.", [nonsig], "en")
ok(cross["significance_claim"] is True and cross["ok"] is False,
   "an English negation in an earlier clause does not cancel a claim in a later one", cross)

# ---------------------------------------------------------------- numbers that cannot be read fail closed
unread_num = stats.check_text("العينة كانت 1,2,3 طالب.", [t])
ok(unread_num["ok"] is False and "1,2,3" in unread_num["unexplained"],
   "an unparsable number is refused rather than skipped", unread_num)
cited_unread = stats.check_text("\u0642\u0627\u0644 (Hassan, 2020) \u0625\u0646 1,2,3 \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628 \u0627\u0646\u0633\u062d\u0628\u0648\u0627.", [t],
                             sources=[HASSAN_NOSIG])
ok(cited_unread["ok"] is False and "1,2,3" in cited_unread["unattributed"],
   "an unparsable number in a cited sentence is refused too, not quietly skipped", cited_unread)
ok(0.05 not in stats.allowed_numbers([t]) and 0.0 not in stats.allowed_numbers([stats.t_test([1, 2, 3], mu=0.0)]),
   "the declared level and the null value are not licensed in uncited prose",
   sorted(stats.allowed_numbers([t])))

# ---------------------------------------------------------------- a from_source refusal can be printed
for name, refusal in (("absent", absent), ("noabs", noabs), ("wrong_pos", wrong_pos), ("shifted", shifted)):
    ok(stats.verify(refusal) is True, "the %s refusal still verifies" % name, refusal.get("reason"))
    ok(stats.paragraph(refusal, "en").count("not run") == 1, "and prints as a refusal, not as a result", refusal)
sec_ref = results.produce_results_section("topic", [absent, t], [], None, lang="en")
ok("does not report these values as such" in sec_ref.text,
   "a from_source refusal reaches the results section with its own reason", sec_ref.text[:300])
ok(not [d for d in sec_ref.dropped if d.get("kind") == "result"],
   "and is not dropped as unverified", sec_ref.dropped)


# ---------------------------------------------------------------- the third review: what a writer could still print
HASSAN45 = {"id": "S3", "doi": "10.1/c", "surname": "Hassan", "authors": ["Hassan, Ali"], "year": 2020,
            "text": "The intervention raised retention by 45% after four weeks.",
            "text_ar": "زاد التحصيل بنسبة 45% بعد أربعة أسابيع، وتحسن 45 في المائة من الطلاب."}
for attack in ("\u0648\u062c\u062f (Hassan, 2020) \u0623\u0646 \u062e\u0645\u0633\u064a\u0646 \u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629 \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628 \u062a\u062d\u0633\u0646\u0648\u0627.",
               "Hassan (2020) found that half of the students improved.",
               "Hassan (2020) found that thirty percent of students improved.",
               "Our result agrees with what Hassan (2020) found.",
               "In line with Hassan (2020), the experimental group improved."):
    got = stats.check_text(attack, [t], sources=[HASSAN45])
    ok(got["ok"] is False, "refused: %s" % attack[:58], got)
words_attack = stats.check_text("\u0648\u062c\u062f (Hassan, 2020) \u0623\u0646 \u062e\u0645\u0633\u064a\u0646 \u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629 \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628 \u062a\u062d\u0633\u0646\u0648\u0627.",
                             [t], sources=[HASSAN45])
ok(any("\u062e\u0645\u0633\u064a\u0646" in x for x in words_attack["unattributed"]),
   "and the invented figure written in words is named", words_attack["unattributed"])
ok(stats.check_text("\u0648\u062c\u062f (Hassan, 2020) \u0623\u0646 45% \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628 \u062a\u062d\u0633\u0646\u0648\u0627.", [t],
                    sources=[HASSAN45])["ok"] is True,
   "while the figure the abstract reports passes in digits")
ok(stats.check_text("\u0648\u062c\u062f (Hassan, 2020) \u0623\u0646 \u062e\u0645\u0633\u0629 \u0648\u0623\u0631\u0628\u0639\u064a\u0646 \u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629 \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628 \u062a\u062d\u0633\u0646\u0648\u0627.",
                    [t], sources=[HASSAN45])["ok"] is True,
   "and in words, because the words are the same number")
uncited_words = stats.check_text("\u062a\u062d\u0633\u0646 \u062e\u0645\u0633\u0648\u0646 \u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629 \u0645\u0646 \u0627\u0644\u0637\u0644\u0627\u0628.", [t])
ok(uncited_words["ok"] is False and any("\u062e\u0645\u0633\u0648\u0646" in x for x in uncited_words["unexplained"]),
   "an uncited figure in words is refused too", uncited_words)
ok(stats.check_text("Thirty percent of the students improved.", [t], "en")["ok"] is False,
   "and the same in English")
ok(stats.check_text("This result agrees with the previous work.", [t])["ok"] is True,
   "the same words without a citation are not an agreement claim about a study")

# ---------------------------------------------------------------- the marks a reader does not read as letters
diacritic = stats.check_text("\u0648\u062c\u062f (Hassan, 2020) \u0641\u0631\u0642\u0627\u064b \u062f\u064e\u0627\u0644\u064e\u0651\u0629 \u0625\u062d\u0635\u0627\u0626\u064a\u0627\u064b.",
                             [t], sources=[HASSAN_NOSIG])
ok(diacritic["significance_claim"] is True and diacritic["ok"] is False,
   "a claim word carrying its harakat is the same word", diacritic)
tatweel = stats.check_text("\u0648\u062c\u062f (Hassan, 2020) \u0641\u0631\u0642\u0627\u064b \u062f\u0627\u0644\u0640\u0640\u0629 \u0625\u062d\u0635\u0627\u0626\u064a\u0627\u064b.",
                           [t], sources=[HASSAN_NOSIG])
ok(tatweel["significance_claim"] is True and tatweel["ok"] is False,
   "and with a tatweel stretched through it", tatweel)
both_tests = stats.check_text("\u0643\u0644\u0627 \u0627\u0644\u0627\u062e\u062a\u0628\u0627\u0631\u064a\u0646 \u0643\u0627\u0646\u0627 \u062f\u0627\u0644\u064a\u0646.", [nonsig])
ok(both_tests["significance_claim"] is True and both_tests["ok"] is False,
   "\u0643\u0644\u0627 is both, and stripping its kaf does not make the sentence negative", both_tests)
falam = stats.check_text("\u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0641\u0644\u0645 \u062a\u0643\u0646 \u062f\u0627\u0644\u0629 \u0625\u062d\u0635\u0627\u0626\u064a\u0627\u064b.", [nonsig])
ok(falam["significance_claim"] is False and falam["ok"] is True, "and \u0641\u0644\u0645 still is a negation", falam)

# ---------------------------------------------------------------- the direction words a student writes
for w in ("increase", "increased", "rose", "improved", "gained", "outperform", "superior", "exceeds", "highest"):
    ok(bool(stats._asserted("the experimental group %s" % w, "en", "up")), "'%s' says a direction, up" % w)
for w in ("decrease", "decreased", "fell", "lower", "fewer"):
    ok(bool(stats._asserted("the experimental group %s" % w, "en", "down")), "'%s' says a direction, down" % w)
for w in ("\u0632\u064a\u0627\u062f\u0629", "\u0632\u0627\u062f\u062a", "\u0627\u0631\u062a\u0641\u0639", "\u062a\u062d\u0633\u0646"):
    ok(bool(stats._asserted("\u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 \u0627\u0644\u062a\u062c\u0631\u064a\u0628\u064a\u0629 %s" % w, "ar", "up")),
       "'%s' says a direction, up, in Arabic" % w)
for w in ("\u0627\u0646\u062e\u0641\u0636", "\u0627\u0646\u062e\u0641\u0636\u062a", "\u064a\u0646\u062e\u0641\u0636", "\u0623\u0642\u0644"):
    ok(bool(stats._asserted("\u0627\u0644\u0645\u062c\u0645\u0648\u0639\u0629 \u0627\u0644\u062a\u062c\u0631\u064a\u0628\u064a\u0629 %s" % w, "ar", "down")),
       "'%s' says a direction, down, in Arabic" % w)
ok(stats._claims_direction("the experimental group scored more than the control", "en") == "up",
   "'more than' is a direction, though it is two words")
ok(stats._claims_direction("the experimental group scored less than the control", "en") == "down",
   "and so is 'less than'")
ok(stats._claims_direction("more than 40 students took part", "en") is None,
   "while 'more than' in front of a count counts people and claims no direction")
not_only = stats.check_text("the post-test gap was not only significantly higher but also larger", [nonsig], "en")
ok(not_only["significance_claim"] is True, "'not only' negates nothing", not_only)

# ---------------------------------------------------------------- a direction word has to be about the right thing
RET = {"id": "S4", "doi": "10.1/d", "surname": "Hassan", "authors": ["Hassan, Ali"], "year": 2020,
       "text": "Retention was higher in the intervention group than in the control group."}
ok(stats.check_text("Retention was higher in the intervention group (Hassan, 2020).", [t], "en",
                    sources=[RET])["ok"] is True,
   "a direction the abstract says about the thing the sentence names is licensed")
other_var = stats.check_text("Attendance was higher (Hassan, 2020).", [t], "en", sources=[RET])
ok(other_var["ok"] is False and other_var["unevidenced"],
   "a direction about something the abstract never mentions is refused", other_var)
LOW = {"id": "S5", "doi": "10.1/e", "surname": "Okafor", "authors": ["Okafor, Chidi"], "year": 2019,
       "text": "The control group scored lower than the experimental group."}
contra = stats.check_text("The control group scored higher (Okafor, 2019).", [t], "en", sources=[LOW])
ok(contra["ok"] is False and contra["contradicted"],
   "and an abstract that reports the opposite direction refuses the claim", contra)
ok(stats.check_text("The control group scored lower (Okafor, 2019).", [t], "en", sources=[LOW])["ok"] is True,
   "while the direction it does report passes")
GAP_DOWN = {"id": "S6", "doi": "10.1/f", "surname": "Salem", "authors": ["Salem, Nour"], "year": 2018,
            "text": "The gap between the groups was smaller after the intervention."}
gap_up = stats.check_text("The gap was larger after the intervention (Salem, 2018).", [t], "en", sources=[GAP_DOWN])
ok(gap_up["ok"] is False and gap_up["contradicted"],
   "an abstract that reports the opposite direction refuses the claim even when it names no group", gap_up)


print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
