import time, json, os, shutil, traceback, re
import llm, pipeline, docgen, bot_logo, integrity
T0 = time.time(); log = []
def L(m): s = f"[{time.time()-T0:6.1f}s] {m}"; print(s, flush=True); log.append(s)
O = "testout_integ"; os.makedirs(O, exist_ok=True)
llm.on_wait[0] = lambda m: L("WAIT: " + m)
L("providers active: " + str(llm.active_providers()))
RUNS = [("ar5", "أثر استخدام وسائل التواصل الاجتماعي على التحصيل الدراسي لدى طلاب الجامعة", "علم النفس التربوي", "research", 5, "ar")]
meta = {"university": "جامعة الزقازيق", "faculty": "كلية الآداب", "student": "محمد علي", "supervisor": "أ.د أحمد حسن", "year": "2026"}
for tag, topic, field, kind, N, lang in RUNS:
    t1 = time.time()
    try:
        res = pipeline.build(topic, field, kind, N, lang, dict(meta, logo=bot_logo.get()), f"{O}/work{tag}", lambda m: L(f"[{tag}] PROGRESS: " + m), {})
        L(f"DONE {tag}: pages={res['pages']} refs={res['refs']} took {time.time()-t1:.0f}s")
        L("INTEGRITY: " + json.dumps(res.get("integrity"), ensure_ascii=False, default=str))
        shutil.copy(res["docx"], f"{O}/{tag}.docx"); shutil.copy(res["pdf"], f"{O}/{tag}.pdf")
        import docx
        d = docx.Document(res["docx"]); txt = "\n".join(p.text for p in d.paragraphs)
        open(f"{O}/{tag}.txt", "w", encoding="utf-8").write(txt)
        L(f"last_provider={llm.last_provider[0]}")
    except Exception:
        L(f"FAILED {tag} after {time.time()-t1:.0f}s:\n" + traceback.format_exc())
    open(f"{O}/timing.log", "w").write("\n".join(log))
