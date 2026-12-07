# -*- coding: utf-8 -*-
"""The production entry points of integrity.py, called the way pipeline.py calls them.

This file exists because a broken module-level name survived three test files that all called
support_check directly: nothing exercised process() or foreign_check(), so a NameError in
foreign_check could only be found in production. Every check here goes through the same call
pipeline.py makes.
"""
import os, sys, json
os.environ.setdefault("GEMINI_API_KEY", "g")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import llm, integrity as I

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

ABS = "Students who received spaced retrieval practice retained 45 percent more vocabulary after 12 weeks."
REFS = [
    {"authors": [("A", "Smith")], "year": 2020, "title": "Spaced retrieval and vocabulary", "abstract": ABS},
    {"authors": [("B", "Jones")], "year": 2019, "title": "Feedback in classrooms",
     "abstract": "Teacher feedback timing affects motivation in secondary schools."},
]

CALLS = []
def fake_ask(prompt, system=None, json_mode=False, media=None, temperature=0.6, timeout=60):
    CALLS.append(prompt)
    if json_mode:
        if "supported" in prompt:
            return {"results": [{"id": 0, "supported": True}, {"id": 1, "supported": True}]}
        if "names" in prompt:
            return {"names": []}
        return {}
    return prompt.split("TEXT:", 1)[-1].strip()[:400] or "نص"

llm.ask = fake_ask

# ---------------------------------------------------------------- process(): the call pipeline.py makes
st = {}
try:
    out = I.process("هذه فقرة تمهيدية عن التعلم. " * 6, REFS, "ar", st)
    ok(isinstance(out, str) and out, "process() runs end to end on a plain text", type(out))
except Exception as ex:
    ok(False, "process() runs end to end on a plain text", "%s: %s" % (type(ex).__name__, ex))

# ---------------------------------------------------------------- the number gate, through process()
text = ("زاد التحصيل بنسبة 65% بعد البرنامج (Smith, 2020). "
        "زاد التحصيل بنسبة 45% بعد البرنامج (Smith, 2020). "
        "توقيت التغذية الراجعة بيأثر على الدافعية (Jones, 2019).")
st = {}
out = I.process(text, REFS, "ar", st)
ok("65%" not in out, "a number the abstract never states does not survive process()", out)
ok("45%" in out, "a number the abstract does state survives process()", out)
ok(st.get("support_number_removed", 0) >= 1, "the removal is counted through process()", st.get("support_number_removed"))

# ---------------------------------------------------------------- foreign_check(): the _ATTR_LAT path
st = {}
txt = "أظهرت دراسة Brown أن النتائج إيجابية جدا. أظهرت دراسة Smith أن النتائج واضحة."
out = I.foreign_check(txt, REFS, st)
ok("Brown" not in out, "a finding attributed to a name that is not in the references is removed", out)
ok("Smith" in out, "a finding attributed to a cited author stays", out)

st = {}
out = I.foreign_check("نص عادي بدون أي إسناد لأي باحث.", REFS, st)
ok(out.strip(), "foreign_check returns text it has nothing to do with", out)

# ---------------------------------------------------------------- empty references never crash
for fn, args in (("process", ("نص قصير.", [], "ar")), ("foreign_check", ("نص قصير.", [], {}))):
    try:
        getattr(I, fn)(*args)
        ok(True, "%s() survives an empty reference list" % fn)
    except Exception as ex:
        ok(False, "%s() survives an empty reference list" % fn, "%s: %s" % (type(ex).__name__, ex))

# ---------------------------------------------------------------- every module-level name the module uses exists
import ast
src = open(I.__file__, encoding="utf-8").read()
tree = ast.parse(src)
defined = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
defined |= {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
used_at_module_level = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
missing = {u for u in used_at_module_level if u.startswith("_") and u.isupper() and u not in defined}
ok(not missing, "every module-level constant the module uses is defined in it", missing)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
