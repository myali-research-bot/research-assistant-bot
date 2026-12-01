import time, json, os, shutil, traceback
import llm, pipeline, refs
T0 = time.time(); log = []
def L(m): s = f"[{time.time()-T0:6.1f}s] {m}"; print(s, flush=True); log.append(s)
os.makedirs("testout", exist_ok=True)
import requests
try:
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", headers={"x-goog-api-key": llm.KEY}, timeout=30)
    L("LISTMODELS %s: " % r.status_code + ",".join(m["name"].split("/")[1] for m in r.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])))
except Exception as e: L("listmodels err " + str(e))
for m in llm.MODELS:
    for think in (True, False):
        try:
            llm._nothink["on"] = think
            r = llm._call(m, [{"text": "قل: تمام"}], timeout=30); L(f"DIAG {m} nothink={think} -> {r.status_code} {r.text[:260]!r}")
        except Exception as e: L(f"DIAG {m} nothink={think} -> EXC {type(e).__name__}")
llm._nothink["on"] = False
try:
    L("health: " + json.dumps(llm.health(), ensure_ascii=False))
    llm.on_wait[0] = lambda m: L("WAIT: " + m)
    res = pipeline.build("الإدمان وتأثيره على الصحة النفسية", "علوم", "research", 8, "ar", {"university": "جامعة الزقازيق", "faculty": "كلية العلوم"}, "testout/work", lambda m: L("PROGRESS: " + m), {})
    L(f"DONE pages={res['pages']} refs={res['refs']} title={res['title']}")
    shutil.copy(res["docx"], "testout/research.docx"); shutil.copy(res["pdf"], "testout/research.pdf")
except Exception:
    L("FAILED:\n" + traceback.format_exc())
open("testout/timing.log", "w").write("\n".join(log))
