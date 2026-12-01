import time, json, os, shutil, traceback
import llm, pipeline, refs
T0 = time.time(); log = []
def L(m): s = f"[{time.time()-T0:6.1f}s] {m}"; print(s, flush=True); log.append(s)
os.makedirs("testout", exist_ok=True)
try:
    L("health: " + json.dumps(llm.health(), ensure_ascii=False))
    llm.on_wait[0] = lambda m: L("WAIT: " + m)
    res = pipeline.build("الإدمان وتأثيره على الصحة النفسية", "علوم", "research", 5, "ar", {}, "testout/work", lambda m: L("PROGRESS: " + m), {})
    L(f"DONE pages={res['pages']} refs={res['refs']} title={res['title']}")
    shutil.copy(res["docx"], "testout/research.docx"); shutil.copy(res["pdf"], "testout/research.pdf")
except Exception:
    L("FAILED:\n" + traceback.format_exc())
open("testout/timing.log", "w").write("\n".join(log))
