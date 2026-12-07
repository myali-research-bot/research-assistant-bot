# -*- coding: utf-8 -*-
"""integrity.process: the number gate on the real entry point every generated part goes through.

process() is what pipeline.py calls per part. The model is stubbed, so what is measured here is the
deterministic gate and the sentence handling around it, not a model's opinion.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import integrity
import llm

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:400]) if x and not c else ""))
    if not c: FAIL.append(n)

ABSTRACT = ("The intervention raised vocabulary retention by 45% after four weeks in 3 schools that took "
            "part. Mean scores rose from 12.5 to 18.0 points.")
REFS = [{"title": "Spaced retrieval and vocabulary practice", "authors": [("Mona", "Hassan")],
         "year": 2020, "abstract": ABSTRACT, "doi": "10.1/good", "venue": "Journal of Learning"}]

_ask = llm.ask
def stub_ask(prompt, json_mode=False, temperature=0.0):
    return {"results": [{"id": 0, "supported": True}, {"id": 1, "supported": True}]}

GOOD = "زاد التحصيل بنسبة 45% في 3 مدارس بعد أربعة أسابيع (Hassan, 2020, p. 37)."
BAD = "زاد التحصيل بنسبة 78% في المدارس نفسها (Hassan, 2020)."
TEXT = GOOD + " " + BAD

llm.ask = stub_ask
try:
    stats = {}
    out = integrity.process(TEXT, REFS, lang="ar", stats=stats)
    ok(isinstance(out, str), "process returns text", type(out))
    ok("45%" in out, "a sentence whose numbers the source reports survives, page number and year included", out)
    ok("78%" not in out, "a sentence with a number the source never reports is removed", out)
    ok(stats.get("support_number_removed") == 1, "the counter records the removal", stats)
except Exception as ex:
    ok(False, "process runs end to end", "%s: %s" % (type(ex).__name__, ex))
finally:
    llm.ask = _ask

# the same sentence, with the model unavailable: the deterministic gate still runs
def dead_ask(*a, **k):
    raise RuntimeError("no model")
llm.ask = dead_ask
try:
    stats2 = {}
    out2 = integrity.process(TEXT, REFS, lang="ar", stats=stats2)
    ok("78%" not in out2, "with no model at all, the number gate still removes the unsupported sentence", out2)
    ok("45%" in out2, "with no model, the supported sentence is untouched", out2)
except Exception as ex:
    ok(False, "the gate works without a model", "%s: %s" % (type(ex).__name__, ex))
finally:
    llm.ask = _ask

# a source that was never fetched cannot judge, and the sentence is not silently kept as if checked
REFS_NO_ABS = [{"title": "Spaced retrieval and vocabulary practice", "authors": [("Mona", "Hassan")], "year": 2020, "abstract": ""}]
llm.ask = stub_ask
try:
    stats3 = {}
    out3 = integrity.process(TEXT, REFS_NO_ABS, lang="ar", stats=stats3)
    ok(stats3.get("support_no_abstract", 0) >= 1,
       "with no abstract fetched, the citation is counted as unjudged instead of passing quietly", stats3)
    ok("45%" in out3, "the sentence is not deleted on the strength of a source that was never read", out3)
except Exception as ex:
    ok(False, "no abstract is handled without a crash", "%s: %s" % (type(ex).__name__, ex))
finally:
    llm.ask = _ask

# a plain paragraph with no numbers and no citations is left alone
llm.ask = dead_ask
try:
    plain = "تتناول هذه الدراسة أثر التعلم النشط على التحصيل في المرحلة الابتدائية."
    ok(integrity.process(plain, REFS, lang="ar", stats={}) == plain, "text with no numbers and no citations is unchanged")
except Exception as ex:
    ok(False, "text with no numbers and no citations is unchanged", "%s: %s" % (type(ex).__name__, ex))
finally:
    llm.ask = _ask

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
