# -*- coding: utf-8 -*-
"""academic/claims.py: the number gate, including the three defects the review reproduced."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import claims

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

ABSTRACT = ("The intervention raised vocabulary retention by 45% after four weeks in 3 schools "
            "that took part. Mean scores rose from 12.5 to 18.0 points.")

# ---------------------------------------------------------------- the reviewer's reproduction, case by case
s1 = "زاد التحصيل بنسبة 45% في 3 مدارس (Hassan, 2020)"
okc, miss, yrs = claims.claim_gate(s1, ABSTRACT)
ok(okc is True, "a correct sentence keeps its citation even with a year in it", (miss, yrs))
ok(claims.claim_numbers(s1) == ["45", "3"], "only the claim's own numbers are read", claims.claim_numbers(s1))
ok("2020" not in claims.claim_numbers(s1), "the citation year is not a claim number", claims.claim_numbers(s1))

s2 = "زاد التحصيل بنسبة 45% في المدارس (Hassan, 2020, p. 37)"
ok(claims.claim_gate(s2, ABSTRACT)[0] is True, "a page number in the citation cannot delete the sentence",
   claims.claim_gate(s2, ABSTRACT))
ok("37" not in claims.claim_numbers(s2), "the page number is not a claim number", claims.claim_numbers(s2))

# substring matching: 45% must not be satisfied by 1945 or by 450
ok(claims.claim_gate("زاد بنسبة 45% (Hassan, 2020)", "The cohort of 1945 was followed for 40 years.")[0] is False,
   "45% is not satisfied by 1945", claims.claim_gate("زاد بنسبة 45% (Hassan, 2020)", "The cohort of 1945 was followed."))
ok(claims.claim_gate("زاد بنسبة 45% (Hassan, 2020)", "A total of 450 students answered.")[0] is False,
   "45% is not satisfied by 450")
ok(claims.claim_gate("زاد بنسبة 65% (Hassan, 2020)", "In 1965 the school opened.")[0] is False,
   "65% is not satisfied by 1965")
ok(claims.claim_gate("زاد بنسبة 65% (Hassan, 2020)", "The sample was 650 pupils.")[0] is False,
   "65% is not satisfied by 650")
ok(claims.claim_gate("زاد بنسبة 45% (Hassan, 2020)", ABSTRACT)[0] is True, "45% is satisfied by a source that says 45%")

# ---------------------------------------------------------------- citation forms
for cite in ("(Hassan, 2020)", "(Hassan & Ali, 2019, p. 37)", "(Hassan et al., 2020, pp. 12-19)",
             "[3]", "[3, 5]", "(2020)"):
    s = "ارتفع التحصيل 45%% %s" % cite
    ok(claims.claim_numbers(s) == ["45"], "the citation form %s leaves only the claim number" % cite,
       claims.claim_numbers(s))
ok(claims.claim_numbers("كما قال حسن (2020) إن النتيجة 45%") == ["45"], "a narrative citation's year is not a claim number",
   claims.claim_numbers("كما قال حسن (2020) إن النتيجة 45%"))

# ---------------------------------------------------------------- years, digits, formats, links
ok(claims.claim_gate("في عام 2019 زاد التحصيل 45% (Hassan, 2020)", ABSTRACT)[0] is True,
   "a bare year inside the claim is context, not a missing number")
ok(claims.claim_gate("زاد التحصيل ٤٥٪ (Hassan, 2020)", ABSTRACT)[0] is True,
   "Arabic-Indic digits match the same number")
ok(claims.claim_gate("زاد التحصيل 45.0% (Hassan, 2020)", ABSTRACT)[0] is True, "45.0 matches 45")
ok(claims.claim_gate("ارتفع المتوسط من 12٫5 نقطة (Hassan, 2020)", ABSTRACT)[0] is True,
   "a decimal comma matches a decimal point")
ok(claims.claim_gate("بلغت العينة 1,250 طالبا (Hassan, 2020)", "The sample was 1250 students.")[0] is True,
   "a thousands separator matches the plain number")
ok(claims.claim_numbers("انظر https://example.org/2020/45% (Hassan, 2020)") == [],
   "numbers inside a link are not claims", claims.claim_numbers("انظر https://example.org/2020/45% (Hassan, 2020)"))
ok(claims.claim_numbers("doi: 10.1234/abc.2020.45") == [], "numbers inside a DOI are not claims",
   claims.claim_numbers("doi: 10.1234/abc.2020.45"))

# ---------------------------------------------------------------- no source at all is never a quiet pass
ok(claims.claim_gate("زاد التحصيل 45% (Hassan, 2020)", "")[0] is False,
   "with no source, a sentence that asserts a number is not supported")
ok(claims.claim_gate("زاد التحصيل في المدارس (Hassan, 2020)", "")[0] is True,
   "with no source, a sentence that asserts no number passes untouched")
ok(claims.claim_gate("زاد التحصيل 45% (Hassan, 2020)", "   ")[0] is False, "whitespace is not a source")

# ---------------------------------------------------------------- a real miss is still a miss
bad = "زاد التحصيل بنسبة 78% في 3 مدارس (Hassan, 2020)"
okb, missb, _y = claims.claim_gate(bad, ABSTRACT)
ok(okb is False and missb == ["78"], "a number the source never reports is caught, and named", missb)
ok(claims.claim_gate("زاد التحصيل بنسبة 45% في 9 مدارس (Hassan, 2020)", ABSTRACT)[1] == ["9"],
   "the school count is checked too")


# ---------------------------------------------------------------- numbers written as words (v4)
ok(claims.claim_numbers("غطت الدراسة ثلاث مدارس (Hassan, 2020)") == ["3"],
   "an Arabic word-number is a claim number", claims.claim_numbers("غطت الدراسة ثلاث مدارس (Hassan, 2020)"))
ok(claims.claim_numbers("The study covered three schools (Hassan, 2020)") == ["3"],
   "an English word-number is a claim number", claims.claim_numbers("The study covered three schools (Hassan, 2020)"))
ok(claims.claim_numbers("one of the studies (Hassan, 2020)") == [],
   "one of is not a claim about a number", claims.claim_numbers("one of the studies (Hassan, 2020)"))
ok(claims.claim_numbers("واحد من الطلاب (Hassan, 2020)") == [],
   "واحد من is not a claim about a number", claims.claim_numbers("واحد من الطلاب (Hassan, 2020)"))
ok(claims.claim_numbers("3 مدارس في three weeks (Hassan, 2020)") == ["3", "3"],
   "digits and words keep their order", claims.claim_numbers("3 مدارس في three weeks (Hassan, 2020)"))
ok(claims.claim_gate("غطت الدراسة ثلاث مدارس (Hassan, 2020)", "The study covered 3 schools.")[0] is True,
   "a word-number matches the source's digit")
ok(claims.claim_gate("غطت الدراسة 3 مدارس (Hassan, 2020)", "The study covered three schools.")[0] is True,
   "the source may write the number in words")
ok(claims.claim_gate("استمر التدخل أربعة أسابيع (Hassan, 2020)", "The intervention lasted 4 weeks.")[0] is True,
   "أربعة أسابيع matches 4 weeks")
ok(claims.claim_gate("بلغت العينة خمسة وعشرون طالبا (Hassan, 2020)", "The sample was 25 students.")[0] is True,
   "a compound Arabic number is read as one number")
ok(claims.claim_gate("The sample was twenty-five pupils (Hassan, 2020)", "The sample was 25 pupils.")[0] is True,
   "a hyphenated English number is read as one number")
miss_w = claims.claim_gate("غطت الدراسة خمس مدارس (Hassan, 2020)", "The study covered 3 schools.")[1]
ok(miss_w == ["5"], "a word-number the source never reports is caught and named", miss_w)
ok(claims.claim_gate("The study covered three schools (Hassan, 2020)", "")[0] is False,
   "with no source, a word-number still blocks the sentence")
ok(claims.claim_gate("The study covered three schools (Hassan, 2020)", "It covered two schools.")[0] is False,
   "three is not satisfied by two")

# ---------------------------------------------------------------- numbers written as words
for text, want in (("\u062e\u0645\u0633\u064a\u0646 \u0641\u064a \u0627\u0644\u0645\u0627\u0626\u0629", [50.0]),
                   ("\u0628\u0639\u0634\u0631\u064a\u0646 \u0637\u0627\u0644\u0628\u0627", [20.0]),
                   ("\u0648\u062b\u0644\u0627\u062b\u064a\u0646", [30.0]),
                   ("half of the students", [0.5]), ("\u0646\u0635\u0641 \u0627\u0644\u0637\u0644\u0627\u0628", [0.5]),
                   ("a hundred students", [100.0]), ("three million", [3000000.0]), ("a dozen", [12.0]),
                   ("1.2 million", [1200000.0]), ("\u062e\u0645\u0633\u0629 \u0648\u0639\u0634\u0631\u0648\u0646 \u0637\u0627\u0644\u0628\u0627", [25.0])):
    ok(claims.word_numbers_in(text) == want, "'%s' is %s" % (text, want), claims.word_numbers_in(text))
ok(abs(claims.word_numbers_in("two thirds")[0] - 2.0 / 3) < 1e-9,
   "'two thirds' is two thirds, not two", claims.word_numbers_in("two thirds"))
ok(claims.word_numbers_in("one of the studies") == [] and claims.word_numbers_in("\u0623\u062d\u062f \u0627\u0644\u062f\u0631\u0627\u0633\u0627\u062a") == [],
   "'one of the studies' claims no number, in either language")


# ---------------------------------------------------------------- the Arabic numerals written as one word
for text, want in (("\u062b\u0645\u0627\u0646\u0645\u0627\u0626\u0629 \u0637\u0627\u0644\u0628", 800.0),
                   ("\u062e\u0645\u0633\u0645\u0627\u0626\u0629", 500.0),
                   ("\u062b\u0644\u0627\u062b\u0645\u0627\u0626\u0629", 300.0),
                   ("\u0623\u0631\u0628\u0639\u0645\u0627\u0626\u0629", 400.0),
                   ("\u062a\u0633\u0639\u0645\u0627\u0626\u0629", 900.0),
                   ("\u0646\u0635\u0641\u064a\u0646", 0.5),
                   ("\u062b\u0644\u062b\u064a \u0627\u0644\u0637\u0644\u0627\u0628", 2.0 / 3),
                   ("\u062b\u0644\u0627\u062b\u0629 \u0623\u0631\u0628\u0627\u0639 \u0627\u0644\u0637\u0644\u0627\u0628", 0.75)):
    got = claims.word_numbers_in(text)
    ok(len(got) == 1 and abs(got[0] - want) < 1e-9, "'%s' is %s" % (text, want), got)
ok(claims.word_numbers_in("\u062b\u0644\u0627\u062b\u0629 \u0623\u0631\u0628\u0627\u0639") == [0.75],
   "three quarters is three quarters, not three", claims.word_numbers_in("\u062b\u0644\u0627\u062b\u0629 \u0623\u0631\u0628\u0627\u0639"))


print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
