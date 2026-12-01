import time, json, os, shutil, traceback
import llm, pipeline, refs, docgen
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
def check_mabhath(pdf, tag):
    n = docgen.pdf_pages(pdf)
    hits = [k for k in range(1, n + 1) if "المبحث" in docgen.page_text(pdf, k)]
    L(f"[{tag}] MABHATH pages: {hits if hits else 'NONE'}")
RUNS = [
    ("ar5", "الإدمان وتأثيره على الصحة النفسية", "علوم", "research", 5, "ar",
     {"university": "جامعة الزقازيق", "faculty": "كلية العلوم", "student": "محمد علي", "supervisor": "أ.د أحمد حسن", "year": "2026"}),
    ("en5", "The impact of social media on adolescent mental health", "Psychology", "research", 5, "en",
     {"university": "Zagazig University", "faculty": "Faculty of Arts", "student": "Mohamed Ali", "supervisor": "Prof. Ahmed Hassan", "year": "2026"}),
]
for tag, topic, field, kind, N, lang, meta in RUNS:
    t1 = time.time()
    try:
        res = pipeline.build(topic, field, kind, N, lang, dict(meta, logo=bot_logo.get()), f"testout/work{tag}", lambda m: L(f"[{tag}] PROGRESS: " + m), {})
        L(f"DONE {tag} -> pages={res['pages']} refs={res['refs']} (ar {res['refs_ar']}, en {res['refs_en']}) took {time.time()-t1:.0f}s title={res['title']!r}")
        shutil.copy(res["docx"], f"testout/research_{tag}.docx"); shutil.copy(res["pdf"], f"testout/research_{tag}.pdf")
        check_mabhath(res["pdf"], tag)
    except Exception:
        L(f"FAILED {tag} after {time.time()-t1:.0f}s:\n" + traceback.format_exc())
    open("testout/timing.log", "w").write("\n".join(log))
