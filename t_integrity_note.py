# -*- coding: utf-8 -*-
"""The customer is told when citations could not be checked at all, not only when one was removed.

The defect: support_no_abstract was counted for every citation whose source had no abstract, and the report
line in bot.py printed support_removed and support_unchecked only. A customer whose sources carried no
abstracts read "0 removed" and concluded everything had been checked. This file calls _integrity_note, the
function that builds that line for the final message.
"""
import os, sys
os.environ.setdefault("TELEGRAM_TOKEN", "x")
os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

BASE = {"abstracts_available": 0, "refs_listed": 3, "cites": 3, "cites_unmatched": 0, "refs_uncited": 0}

note = bot._integrity_note(dict(BASE, support_no_abstract=2))
ok("مفيش ملخص للمصدر: 2" in note, "the note says the citations had no abstract to check against, and how many", note[-400:])
ok("0" in note or "اتشالت" not in note, "it does not claim anything was removed when nothing was", note[-400:])

plain = bot._integrity_note(dict(BASE))
ok("مفيش ملخص للمصدر" not in plain, "no line when every source had an abstract", plain[-300:])

removed = bot._integrity_note(dict(BASE, support_removed=3))
ok("اتشالت" in removed and "3" in removed, "the removed count is still reported", removed[-300:])
unchecked = bot._integrity_note(dict(BASE, support_unchecked=1))
ok("دعم 1 استشهاد" in unchecked, "the unchecked count is still reported", unchecked[-300:])
both = bot._integrity_note(dict(BASE, support_no_abstract=4, support_removed=1, support_unchecked=1))
ok("مفيش ملخص للمصدر: 4" in both and "مايدعمهاش: 1" in both and "دعم 1 استشهاد" in both,
   "all three are said together", both[-400:])
ok("مراجع لها ملخص اتقارن بيه" in both, "the abstract comparison line is untouched", both[-400:])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
