# -*- coding: utf-8 -*-
"""The venue a reference names comes back whole.

The defect this file guards: one cleanup line removed any word that started with p, no or vol, because it
did not require a dot or a number after the marker. In a shipped file a real reference read "LOS ONE" for
PLOS ONE, "Journal of ublic Health" for Public Health, "algrave Macmillan" for Palgrave. Every publisher
below was named by the reviewer as a case that was broken, and each one is checked against the exact venue
string, because "contains the title" would have passed while the first letter was missing.

It calls parse_line, the function the bot uses to read a pasted reference.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic.refs import parse_line

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

LINE = "Smith, J. (2020). A study of reading in secondary schools. %s, 12(3), 45-67."
PUBLISHERS = [
    "PLOS ONE",
    "Journal of Public Health",
    "Palgrave Macmillan",
    "Proceedings of the National Academy of Sciences",
    "Educational Psychology Review",
    "Policy Press",
    "Nordic Journal of Music",
    "Nova Science",
    "Volta Review",
    "Public Health Reports",
]
for name in PUBLISHERS:
    ref = parse_line(LINE % name)
    ok(ref.get("venue") == name, "the publisher survives whole: %s" % name, ref.get("venue"))
    ok(ref.get("volume") == "12" and ref.get("pages") == "45-67",
       "and its volume and pages are still read: %s" % name, (ref.get("volume"), ref.get("pages")))

# the markers this line was written for must still be removed
MARKERS = [
    ("Journal of Learning, vol. 12, no. 3, pp. 44-51.", "Journal of Learning", "12", "44-51"),
    ("Journal of Learning, vol. 12, pp. 44-51.", "Journal of Learning", "12", "44-51"),
    ("Journal of Learning, 12(3), pp. 44-51.", "Journal of Learning", "12", "44-51"),
]
for tail, venue, volume, pages in MARKERS:
    ref = parse_line("Smith, J. (2020). A study of reading. " + tail)
    ok(ref.get("venue") == venue, "the marker words are removed: %s" % tail, ref.get("venue"))
    ok(ref.get("volume") == volume and ref.get("pages") == pages,
       "and the numbers they carried are read: %s" % tail, (ref.get("volume"), ref.get("pages")))

# a word that only looks like a marker, with no number after it, keeps every letter
for word in ("Policy", "Public", "Nordic", "Nova", "Volta", "Proceedings", "Palgrave", "Psychology"):
    ref = parse_line("Smith, J. (2020). A study of reading. %s Review, 12, 45-67." % word)
    ok(ref.get("venue") == "%s Review" % word, "a word starting like a marker keeps its first letter: %s" % word,
       ref.get("venue"))

# and the title itself is never touched by that line
ref = parse_line("Smith, J. (2020). Public policy and Nordic reading. Journal of Learning, 12, 45-67.")
ok(ref.get("title") == "Public policy and Nordic reading", "the title keeps its words", ref.get("title"))

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
