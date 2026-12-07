# -*- coding: utf-8 -*-
"""academic/stats.py: a statistic is printed only when it was computed, and a test that did not run says why.

The expected values below are worked out by hand or against printed tables, not read back from the module: a
number typed from the code it is meant to check would prove nothing. The refusals are the other half of the file -
a test with no data, a chi-square whose expected counts are too small, and prose that carries a p-value no
computation produced.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import dist, stats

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
ok(stats.check_text("كان الفرق بين المجموعتين دالاً إحصائياً عند 0.05.", res)["ok"] is True,
   "a sentence with no invented number and a real significant result passes",
   stats.check_text("كان الفرق بين المجموعتين دالاً إحصائياً عند 0.05.", res))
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

year_ok = stats.check_text("اتفق مع ما ذكره حسن (2020) عن الفرق.", res)
ok(year_ok["ok"] is True, "a citation year is not read as a statistic", year_ok)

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

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
