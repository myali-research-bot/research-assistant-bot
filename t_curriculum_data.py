# -*- coding: utf-8 -*-
"""The curriculum reference data is official, so the check is: nothing invalid can reach a student.

Two halves. The structure half proves the loader rejects what it cannot prove — a row with no page,
a duplicate code, hours that do not add up — so a broken data file fails here instead of in a chat.
The data half validates every program actually on file, and passes trivially while the index is
still empty, which is the state the scaffolding ships in.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")

FAIL, N = [], [0]


def ok(cond, name, extra=""):
    N[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)[:400]) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


import curriculum

# 1. the index is a real JSON list, and an empty index is a working, quiet state
raw_index = curriculum._read(curriculum.INDEX)
ok(isinstance(raw_index, list), "index.json is a JSON list", type(raw_index).__name__)
ok(curriculum.index() == [], "an empty index yields no programs", curriculum.index())
ok(curriculum.programs("جامعة الزقازيق", "كلية التربية النوعية") == [],
   "asking about a program that is not on file returns nothing instead of guessing")
ok(curriculum.courses("جامعة الزقازيق", "كلية التربية النوعية", "أي برنامج") == [],
   "courses of a missing program is an empty list")
ok(curriculum.find("جامعة الزقازيق", "كلية التربية النوعية", "أي برنامج") is None,
   "find on a missing program is None")
ok(curriculum.load("جامعة الزقازيق", "كلية التربية النوعية", "أي برنامج") is None,
   "load on a missing program is None")
ok(curriculum.lookup("TEC101") is None, "lookup with nothing on file is None")
ok(curriculum.problems() == [], "an empty tree has no problems", curriculum.problems())
ok("مفيش مقررات" in curriculum.summary("جامعة الزقازيق", "كلية التربية النوعية", "أي برنامج"),
   "summary says plainly that nothing is on file", curriculum.summary("جامعة الزقازيق", "كلية التربية النوعية", "أي برنامج"))

# 2. a clean program document validates clean
SOURCE = "http://www.zu.edu.eg/bylaw.pdf"
GOOD = {
    "university": "جامعة الزقازيق",
    "faculty": "كلية التربية النوعية",
    "program": "تكنولوجيا التعليم",
    "source_url": SOURCE,
    "verified_at": "2026-12-15",
    "courses": [
        {"code": "TEC101", "name_ar": "مدخل إلى تكنولوجيا التعليم", "level": 1, "semester": 1,
         "type": "إجباري", "theory_hours": 2, "practical_hours": 1, "total_hours": 3,
         "page": 42, "source_url": SOURCE},
        {"code": "TEC102", "name_ar": "الوسائط المتعددة", "level": 1, "semester": 2,
         "type": "إجباري", "theory_hours": 1, "practical_hours": 2, "total_hours": 3,
         "page": 43, "source_url": SOURCE},
    ],
}
ok(curriculum.validate_program(GOOD) == [], "a clean program validates clean", curriculum.validate_program(GOOD))
row = curriculum.clean_row(GOOD["courses"][0])
ok(row and row["code"] == "TEC101" and row["total_hours"] == 3 and row["page"] == 42,
   "a clean row keeps its code, hours and page", row)

# 3. every way a row can be untrustworthy is caught, and the row is dropped rather than guessed
def broken(**changes):
    doc = json.loads(json.dumps(GOOD))
    doc["courses"][0].update(changes)
    return doc

CASES = [
    ("no page", {"page": None}, "page"),
    ("no source url", {"source_url": ""}, "source_url"),
    ("no code", {"code": ""}, "code"),
    ("no name", {"name_ar": "  "}, "name_ar"),
    ("hours do not add up", {"total_hours": 5}, "الساعات"),
    ("bad semester", {"semester": 3}, "semester"),
    ("bad level", {"level": 0}, "level"),
    ("no hours", {"total_hours": None}, "total_hours"),
]
for label, change, needle in CASES:
    probs = curriculum.validate_program(broken(**change))
    ok(any(needle in p for p in probs), "a row with %s is reported" % label, probs)
    ok(curriculum.clean_row(dict(GOOD["courses"][0], **change)) is None,
       "a row with %s is dropped, not shown" % label)

dup = json.loads(json.dumps(GOOD))
dup["courses"].append(dict(dup["courses"][0]))
ok(any("مكرر" in p for p in curriculum.validate_program(dup)), "a duplicate code inside one program is reported",
   curriculum.validate_program(dup))
ok(curriculum.validate_program({"courses": []}) != [], "a program with no rows is reported")
ok(curriculum.validate_program("not a dict") != [], "a program file that is not an object is reported")

# 4. filtering by level and semester reads the same rows the caller asked for
ok([r["code"] for r in [curriculum.clean_row(x) for x in GOOD["courses"]]] == ["TEC101", "TEC102"],
   "both clean rows survive cleaning")
ok(curriculum.clean_row({"code": "X", "name_ar": "مادة", "level": "2", "semester": "2",
                         "total_hours": "3", "page": "7", "source_url": SOURCE})["level"] == 2,
   "numeric strings are read as numbers, not dropped")

# 5. the real tree: every program on file must be clean, and every index entry must point at a real file
for entry in curriculum.index():
    path = curriculum._program_path(entry)
    ok(os.path.isfile(path), "index entry %s points at a file that exists" % entry["program"], entry.get("file"))
    doc = curriculum._read(path)
    ok(isinstance(doc, dict), "program file %s is a JSON object" % entry["program"], type(doc).__name__)
    probs = curriculum.validate_program(doc, entry)
    ok(probs == [], "program %s validates clean" % entry["program"], probs)
    ok(curriculum.courses(entry["university"], entry["faculty"], entry["program"]) != [],
       "program %s yields courses" % entry["program"])
ok(curriculum.problems() == [], "the whole curriculum tree is clean", curriculum.problems())

print("\n%s" % ("t_curriculum_data: PASS" if not FAIL else "t_curriculum_data: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
