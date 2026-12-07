# -*- coding: utf-8 -*-
"""support_check with the number gate: a model cannot talk the bot into citing a source for a number it never reported."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import integrity

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

REF = {"authors": [("Mona", "Hassan")], "title": "Classroom attention",
       "year": 2020, "abstract": "The study found that 45 percent of pupils improved after 12 weeks, with a mean gain of 3.2 points."}
REFS = [REF]

def ask_raises(*a, **k):
    raise RuntimeError("no model keys in the sandbox")

def ask_all_supported(*a, **k):
    import json as _j
    n = len(_j.loads(a[0].split("\n")[1] if "\n" in a[0] else "[]"))
    return {"results": [{"id": i, "supported": True} for i in range(max(n, 1))]}

def ask_none_supported(*a, **k):
    import json as _j
    n = len(_j.loads(a[0].split("\n")[1] if "\n" in a[0] else "[]"))
    return {"results": [{"id": i, "supported": False} for i in range(max(n, 1))]}

_real = integrity.llm.ask

integrity.llm.ask = ask_raises
st = {}
out = integrity.support_check("زاد التحصيل بنسبة 65% بعد البرنامج (Hassan, 2020). جملة تانية بدون أرقام (Hassan, 2020).", REFS, st)
ok("65" not in out, "with no model at all, a number the abstract never states still loses its sentence", out)
ok("جملة تانية" in out, "and the numberless sentence is kept", out)
ok(st.get("support_number_removed") == 1, "the removal is counted", st)

integrity.llm.ask = ask_all_supported
st = {}
out = integrity.support_check("زاد التحصيل بنسبة 65% بعد البرنامج (Hassan, 2020). زاد التحصيل بنسبة 45% بعد البرنامج (Hassan, 2020).", REFS, st)
ok("65" not in out, "a model that says yes cannot keep a number the source never reported", out)
ok("45" in out, "the number the abstract does contain is kept", out)
ok(st.get("support_number_removed") == 1 and st.get("support_ok") == 1, "one removed, one supported", st)

st = {}
out = integrity.support_check("زاد التحصيل بنسبة ٤٥٪ خلال ١٢ أسبوعاً (Hassan, 2020).", REFS, st)
ok("٤٥" in out and not st.get("support_number_removed"), "Arabic-Indic digits match the same numbers", (out, st))

integrity.llm.ask = ask_none_supported
st = {}
out = integrity.support_check("هذه جملة بدون أي رقم (Hassan, 2020).", REFS, st)
ok("هذه جملة" not in out, "unchanged policy: a doubted sentence carrying a year in its citation is still dropped by the model", out)

st = {}
out = integrity.support_check("زاد التحصيل بنسبة 65% (Hassan, 2020).", [{"authors": [("Mona", "Hassan")], "title": "T", "year": 2020, "abstract": ""}], st)
ok("65" in out and not st.get("support_number_removed"), "with no abstract the gate does not touch the text", (out, st))

st = {}
out = integrity.support_check("جملة بدون استشهاد وفيها 65%.", REFS, st)
ok("65" in out, "a sentence with no citation is never touched", out)

integrity.llm.ask = ask_raises
st = {}
out = integrity.support_check("في دراسة 2019 زاد التحصيل (Hassan, 2020).", REFS, st)
ok("2019" in out, "a bare year is context, not a fabricated result", out)
ok(st.get("support_year_context") == 1, "the year case is counted", st)

integrity.llm.ask = _real
print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
