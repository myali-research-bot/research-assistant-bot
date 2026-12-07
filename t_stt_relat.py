# -*- coding: utf-8 -*-
"""The guard on the second pass that turns English terms written in Arabic letters into Latin words (no network, no keys).

The bug this covers: the guard accepted a rewrite as long as it changed no more than 10% of the words, so on a 300-word
part thirty words could be reworded and the result was still shipped as the transcript. The cap is absolute now, and a
rewrite may never add an Arabic word the transcript did not have.

The text every case runs on is the generated fixture in the tree (testdata/shot.txt, 104 words). The terms it converts
are taken from that fixture itself, so the suite does not depend on any recorded material.
"""
import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import tq

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []
CHECKS = [0]
def check(ok, msg, info=""):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg + (("  <- " + str(info)[:300]) if info and not ok else ""))
    if not ok: FAILS.append(msg)


TXT = io.open(os.path.join(HERE, "testdata", "shot.txt"), encoding="utf-8").read().strip()

# What a correct second pass produces: the Arabic word that names the thing becomes the Latin word for it, and nothing
# else in the text changes.
LEGIT = {"المصادر": "sources", "الملخص": "abstract", "الفصول": "chapters", "الترتيب": "ordering"}


def converted(t):
    """Whole words only, so a term that sits inside a longer word is not rewritten by accident."""
    out = []
    for tok in t.split():
        core = tok.strip(tq._PUNCT)
        out.append(tok.replace(core, LEGIT[core]) if core in LEGIT else tok)
    return " ".join(out)


GOOD = converted(TXT)

# 0) the fixture is what it claims to be, and every term the guard must accept is really in it
check(len(TXT.split()) == 104, "the generated fixture is loaded from the tree", len(TXT.split()))
check(all(TXT.count(k) >= 1 for k in LEGIT), "every term the guard must accept is in that fixture",
      [k for k in LEGIT if TXT.count(k) < 1])

# 1) the legitimate rewrite still passes: this is the case the whole second pass exists for
ok, ratio, repl = tq.relat_guard(TXT, GOOD)
check(ok, "a correct English-term conversion passes the guard", (ok, ratio, repl))
check(repl >= 4, "and it is counted as real replacements, not as a violation", repl)
check(ratio == 0.0, "with no violation at all", ratio)

# 2) punctuation drift is not a change of the words: a model that adds a few commas is still accepted
drifted = GOOD.replace("الطالب", "الطالب،", 1).replace("سؤال", "سؤال،", 1).replace("الدراسة", "الدراسة،", 1)
ok2, ratio2, repl2 = tq.relat_guard(TXT, drifted)
check(ok2 and ratio2 == 0.0, "adding commas around the words is not counted as a violation", (ok2, ratio2, repl2))

# 3) the defect itself: the same legitimate conversion plus three reworded words must be refused
reworded = GOOD.replace("الطالب", "الدارس", 1).replace("سؤال", "استفسار", 1).replace("الدراسة", "البحث", 1)
ok3, ratio3, repl3 = tq.relat_guard(TXT, reworded)
check(not ok3, "a rewrite that rewords three words is refused", (ok3, ratio3, repl3))
check(ratio3 <= 0.10 and repl3 > 0,
      "the old 10% rule would have accepted that same reword: the absolute cap is what refuses it", (ratio3, repl3))

# 4) one inserted Arabic word is enough, even when the violation count alone would pass
inserted = GOOD.replace("مش من عنوان كبير", "مش من أي عنوان كبير", 1)
ok4, ratio4, repl4 = tq.relat_guard(TXT, inserted)
check(inserted != GOOD, "the insertion case really changed the text", inserted == GOOD)
check(not ok4, "one inserted Arabic word is refused even though it is a single violation", (ok4, ratio4, repl4))
check(ratio4 <= 2 / 104.0 + 0.001, "and it was caught by the added-word rule, not by the count", ratio4)

# 5) a repeated Arabic word is a rewrite too
dup = GOOD.replace("الطالب", "الطالب الطالب", 1)
ok5, _r5, _p5 = tq.relat_guard(TXT, dup)
check(dup != GOOD and not ok5, "a duplicated Arabic word is refused", ok5)

# 6) the count still has a small slack, and it is bounded: two dropped words pass, three do not
two = GOOD.replace("لو السؤال اتحدد", "اتحدد", 1)
three = GOOD.replace("لو السؤال اتحدد بدقة", "بدقة", 1)
ok_two, _rt, _pt = tq.relat_guard(TXT, two)
ok_three, ratio_three, _p3 = tq.relat_guard(TXT, three)
check(two != GOOD and three != GOOD, "both drop cases really changed the text", (two == GOOD, three == GOOD))
check(ok_two, "two dropped words are still accepted (the documented slack)", ok_two)
check(not ok_three, "three dropped words are refused", (ok_three, ratio_three))
check(tq.VIOL_MAX == 2, "the slack is a small absolute number, not a share of the part", tq.VIOL_MAX)

# 7) a rewrite that adds a foreign-script character is refused, as before
foreign = GOOD.replace("عنوان", "عنوانΩ", 1)
ok7, _r7, _p7 = tq.relat_guard(TXT, foreign)
check(not ok7, "a character from another script is refused", ok7)

# 8) nothing to accept: an unchanged text, or one with no conversion at all
check(not tq.relat_guard(TXT, TXT)[0], "an unchanged text is not accepted as a conversion")
check(not tq.relat_guard(TXT, drop_only := TXT.replace("لو السؤال اتحدد", "اتحدد", 1))[0],
      "a rewrite that converts nothing is refused", drop_only)
check(not tq.relat_guard("", GOOD)[0] and not tq.relat_guard(TXT, "")[0], "empty input never passes")
check(not tq.relat_guard(None, None)[0], "missing input never raises")

# 9) the guard is still wired into the second pass
src = io.open(os.path.join(HERE, "tq.py"), encoding="utf-8").read()
check("ok, ratio, repl = relat_guard(txt, out or \"\")" in src, "relatinize still asks the guard before it accepts a rewrite")
check("ratio <= 0.10" not in src, "the 10% allowance is gone from the source")

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
