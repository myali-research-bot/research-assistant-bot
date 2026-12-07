# -*- coding: utf-8 -*-
"""The number gate: a claim cannot borrow a number the cited source does not contain."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import claims

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

ok(claims.normalize_digits("٤٥") == "45", "Arabic-Indic digits read as numbers", claims.normalize_digits("٤٥"))
ok(claims.normalize_digits("۱۲۳") == "123", "Persian digits too", claims.normalize_digits("۱۲۳"))
ok(claims.numbers_in("زادت بنسبة ٤٥٪ في 2019") == ["45", "2019"], "a mixed line yields both numbers", claims.numbers_in("زادت بنسبة ٤٥٪ في 2019"))
ok(claims.numbers_in("1,250 participants") == ["1250"], "a thousands separator is not a decimal", claims.numbers_in("1,250 participants"))
ok(claims.numbers_in("12,5 percent") == ["12.5"], "a decimal comma is a decimal", claims.numbers_in("12,5 percent"))
ok(claims.numbers_in("p = 0.03") == ["0.03"], "a decimal point survives", claims.numbers_in("p = 0.03"))

abs_txt = "The study found that 45 percent of pupils improved after 12 weeks, with a mean gain of 3.2 points."
ok(claims.claim_gate("زاد التحصيل بنسبة ٤٥٪ خلال ١٢ أسبوعاً", abs_txt)[0] is True,
   "the same numbers written in Arabic-Indic digits are found in an English abstract",
   claims.claim_gate("زاد التحصيل بنسبة ٤٥٪ خلال ١٢ أسبوعاً", abs_txt))
ok(claims.claim_gate("زاد التحصيل بنسبة 65% خلال 12 أسبوعاً", abs_txt)[0] is False,
   "a percentage the abstract never states fails the gate",
   claims.claim_gate("زاد التحصيل بنسبة 65% خلال 12 أسبوعاً", abs_txt))
missing, years = claims.missing_numbers("في دراسة 2019 على 1,250 طالباً", abs_txt)
ok(missing == ["1250"] and years == ["2019"], "the invented count is missing, the year is context", (missing, years))
ok(claims.claim_gate("في دراسة 2019 زاد التحصيل", abs_txt)[0] is True, "a bare year alone does not drop a sentence")
ok(claims.claim_gate("لا يوجد أي رقم في هذه الجملة", abs_txt)[0] is True, "a sentence with no number passes")
ok(claims.claim_gate("mean gain of 3.2 points", abs_txt)[0] is True, "a decimal that is present passes")
ok(claims.claim_gate("mean gain of 4.7 points", abs_txt)[0] is False, "a decimal that is absent fails")
ok(claims.claim_gate("45%", "")[0] is False, "with no source text at all, a number can never be supported")
ok(claims.claim_gate("no numbers here", "")[0] is True, "with no source text, a numberless claim is untouched")
ok(claims.claim_gate("زاد بنسبة 45٪", "زاد بنسبة ٤٥٪")[0] is True, "digits are compared, not scripts")

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
