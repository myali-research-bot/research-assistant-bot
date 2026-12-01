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
llm._nothink["on"] = False
import bot_logo
llm.on_wait[0] = lambda m: L("WAIT: " + m)
for N in (5, 12, 20, 50):
    t1 = time.time()
    try:
        res = pipeline.build("الإدمان وتأثيره على الصحة النفسية", "علوم", "research", N, "ar", {"university": "جامعة الزقازيق", "faculty": "كلية العلوم", "logo": bot_logo.get()}, f"testout/work{N}", lambda m: L(f"[{N}p] PROGRESS: " + m), {})
        L(f"DONE {N}p -> pages={res['pages']} refs={res['refs']} (ar {res['refs_ar']}, en {res['refs_en']}) took {time.time()-t1:.0f}s")
        shutil.copy(res["docx"], f"testout/research_{N}.docx"); shutil.copy(res["pdf"], f"testout/research_{N}.pdf")
    except Exception:
        L(f"FAILED {N}p after {time.time()-t1:.0f}s:\n" + traceback.format_exc())
    open("testout/timing.log", "w").write("\n".join(log))
