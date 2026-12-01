import time, json, os, shutil, traceback, re
import llm, pipeline, docgen, bot_logo, integrity
T0 = time.time(); log = []
def L(m): s = f"[{time.time()-T0:6.1f}s] {m}"; print(s, flush=True); log.append(s)
O = "testout_integ"; os.makedirs(O, exist_ok=True)
llm.on_wait[0] = lambda m: L("WAIT: " + m)
L("providers active: " + str(llm.active_providers()))
RUNS = [("ar5", "أثر استخدام وسائل التواصل الاجتماعي على التحصيل الدراسي لدى طلاب الجامعة", "علم النفس التربوي", "research", 5, "ar"),
        ("ar8", "دور الذكاء الاصطناعي في تحسين جودة التعليم الجامعي", "تكنولوجيا التعليم", "research", 8, "ar"),
        ("en5", "The effect of sleep deprivation on memory consolidation in university students", "Psychology", "research", 5, "en")]
_only = os.environ.get("ONLY", "").strip()
if _only: RUNS = [r for r in RUNS if r[0] in _only.split(",")]
meta = {"university": "جامعة الزقازيق", "faculty": "كلية الآداب", "student": "محمد علي", "supervisor": "أ.د أحمد حسن", "year": "2026"}
for tag, topic, field, kind, N, lang in RUNS:
    t1 = time.time()
    for _att in (1, 2):
     try:
        res = pipeline.build(topic, field, kind, N, lang, dict(meta, logo=bot_logo.get()), f"{O}/work{tag}", lambda m: L(f"[{tag}] PROGRESS: " + m), {})
        L(f"DONE {tag}: pages={res['pages']} refs={res['refs']} took {time.time()-t1:.0f}s")
        L("INTEGRITY: " + json.dumps(res.get("integrity"), ensure_ascii=False, default=str))
        shutil.copy(res["docx"], f"{O}/{tag}.docx"); shutil.copy(res["pdf"], f"{O}/{tag}.pdf")
        import docx
        d = docx.Document(res["docx"]); txt = "\n".join(p.text for p in d.paragraphs)
        open(f"{O}/{tag}.txt", "w", encoding="utf-8").write(txt)
        L(f"last_provider={llm.last_provider[0]}")
        body, _, rl = txt.partition("قائمة المراجع") if "قائمة المراجع" in txt else txt.partition("References")
        names = [m.group(1) for m in integrity._ATTR_LAT.finditer(body)]
        unlisted = [n for n in names if n.split()[0].lower() not in rl.lower()]
        L(f"NAMED-STUDY MENTIONS in text: {names}; NOT IN REFERENCE LIST: {unlisted}")
        L("REFLIST:\n" + "\n".join(l for l in txt.splitlines() if "doi.org" in l))
        break
     except Exception:
        L(f"FAILED {tag} attempt {_att} after {time.time()-t1:.0f}s:\n" + traceback.format_exc())
        if _att == 1: time.sleep(45); continue
    open(f"{O}/timing.log", "w").write("\n".join(log))
