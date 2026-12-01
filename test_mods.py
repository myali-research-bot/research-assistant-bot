import os, time, json, shutil, subprocess, traceback

T0 = time.time()
log = []
def L(m):
    s = f"[{time.time()-T0:6.1f}s] {m}"
    print(s, flush=True); log.append(s)

OUT = "testout_mods"
shutil.rmtree(OUT, ignore_errors=True)
os.makedirs(OUT, exist_ok=True)
results = {}

def run(name, fn):
    t = time.time()
    try:
        fn()
        results[name] = ("PASS", time.time() - t, "")
        L(f"PASS {name} ({time.time()-t:.0f}s)")
    except Exception:
        results[name] = ("FAIL", time.time() - t, traceback.format_exc()[-1500:])
        L(f"FAIL {name} ({time.time()-t:.0f}s)\n{traceback.format_exc()[-1500:]}")

import modB_convert as B
import modC_pptx_quiz as C
import modD_cite_history_grammar as D
import modA_similarity as A

AR_PARAS = [
    "يُعد التعلم الإلكتروني من أهم التطورات التي شهدها التعليم الجامعي في العقدين الأخيرين. فقد أتاح للطلاب الوصول إلى المحتوى التعليمي في أي وقت ومن أي مكان، مما غيّر الأساليب التقليدية للتدريس.",
    "تشير الدراسات إلى أن التعلم الإلكتروني يحسّن دافعية الطلاب عندما يُصمم المحتوى بشكل تفاعلي. كما أنه يتيح لكل طالب أن يتعلم وفق سرعته الخاصة، وهو ما يقلل الفروق الفردية داخل القاعة الدراسية.",
    "ومع ذلك تواجه الجامعات تحديات في تطبيق هذا النمط، منها ضعف البنية التحتية الرقمية في بعض المناطق، والحاجة إلى تدريب أعضاء هيئة التدريس على الأدوات الحديثة.",
]
EN_PARAS = [
    "Sleep is a basic biological need that affects attention, memory and mood. University students often report irregular sleep schedules because of social activities and screen use.",
    "Research has found that shorter and more irregular sleep is associated with lower academic performance. Students who sleep after learning new material usually recall more of it.",
]

def make_docx(path, paras, rtl=True):
    from docx import Document
    d = Document()
    for p in paras:
        d.add_paragraph(p)
    d.save(path)

def soffice_pdf(docx, outdir):
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", outdir, docx],
                   capture_output=True, timeout=180, check=True)

# ---------- inputs ----------
IN = os.path.join(OUT, "in"); os.makedirs(IN, exist_ok=True)
ar_docx = os.path.join(IN, "ar.docx"); en_docx = os.path.join(IN, "en.docx")
make_docx(ar_docx, AR_PARAS); make_docx(en_docx, EN_PARAS)
soffice_pdf(ar_docx, IN); soffice_pdf(en_docx, IN)
ar_pdf = os.path.join(IN, "ar.pdf"); en_pdf = os.path.join(IN, "en.pdf")

def prog(m): pass

def t_convert():
    wd = os.path.join(OUT, "convert"); os.makedirs(wd, exist_ok=True)
    r1 = B.pdf_to_word(ar_pdf, os.path.join(wd, "p2w"), prog)
    assert r1["files"] and r1["files"][0]["path"].endswith(".docx"), "no docx: " + r1["text"]
    from docx import Document
    txt = "\n".join(p.text for p in Document(r1["files"][0]["path"]).paragraphs)
    assert "التعلم" in txt, "arabic text missing from converted docx"
    r2 = B.word_to_pdf(ar_docx, os.path.join(wd, "w2p"), prog)
    assert r2["files"] and r2["files"][0]["path"].endswith(".pdf"), "no pdf: " + r2["text"]
    for r in (r1, r2):
        for f in r["files"]:
            shutil.copy(f["path"], OUT)
    L("convert notes: " + (r1["notes"] or "")[:200] + " | " + (r2["notes"] or "")[:200])
run("convert", t_convert)

def t_summarize():
    wd = os.path.join(OUT, "summarize"); os.makedirs(wd, exist_ok=True)
    r = B.summarize({"text": "\n".join(AR_PARAS) * 6}, "short", "ar", wd, prog)
    assert r["text"] or r["files"], "empty summarize"
    for f in r["files"]:
        shutil.copy(f["path"], OUT)
    L("summarize text head: " + (r["text"] or "")[:300])
run("summarize", t_summarize)

def t_rewrite():
    out = A.rewrite("\n\n".join(AR_PARAS), "formal", "ar", prog)
    assert out and "التعلم" in out, "rewrite empty or lost content"
    assert out != "\n\n".join(AR_PARAS), "rewrite identical to input"
    open(os.path.join(OUT, "rewrite_formal.txt"), "w", encoding="utf-8").write(out)
    L("rewrite head: " + out[:250])
run("rewrite", t_rewrite)

REFS = [
 {"doi": "10.1016/j.compedu.2019.103647", "authors": [("John", "Smith"), ("Kate", "Lee")], "year": 2020, "title": "Deep learning in higher education", "venue": "Computers & Education", "url": "", "ar": False},
 {"doi": "", "authors": [("محمد", "الغامدي"), ("عمر", "حسن")], "year": 2019, "title": "أثر التعلم الإلكتروني على التحصيل الدراسي", "venue": "مجلة العلوم التربوية", "url": "https://example.org/a1", "ar": True},
 {"doi": "10.1038/s41586-020-2649-2", "authors": [("Charles R.", "Harris"), ("K. Jarrod", "Millman")], "year": 2020, "title": "Array programming with NumPy", "venue": "Nature", "url": "", "ar": False},
]

def t_cite():
    wd = os.path.join(OUT, "cite"); os.makedirs(wd, exist_ok=True)
    lines = []
    for st in D.STYLES:
        lst = D.format_refs(REFS, st)
        assert len(lst) == 3, f"{st}: wrong count"
        assert not any("None" in x for x in lst), f"{st}: None in output"
        lines.append("== %s ==\n%s" % (st, "\n".join(lst)))
    open(os.path.join(OUT, "cite_all_styles.txt"), "w", encoding="utf-8").write("\n\n".join(lines))
    r = D.run_cite(REFS, "apa", wd, prog)
    assert r["files"], "run_cite no file"
    shutil.copy(r["files"][0]["path"], OUT)
    L("cite inline: " + D.cite_inline(REFS[0], "apa"))
run("citation styles", t_cite)

DOC_AR = {
 "title": "الذكاء الاصطناعي في التعليم الجامعي",
 "intro": "أصبح الذكاء الاصطناعي من أبرز التقنيات التي تؤثر في مجال التعليم. تهدف هذه الورقة إلى عرض أهم تطبيقاته في الجامعات والفرص والتحديات المرتبطة بها.",
 "sections": [
  ("مفهوم الذكاء الاصطناعي", "يُقصد بالذكاء الاصطناعي قدرة الأنظمة الحاسوبية على أداء مهام تتطلب عادةً ذكاءً بشرياً مثل التعلم والاستدلال وفهم اللغة. ظهر المصطلح في منتصف خمسينيات القرن العشرين خلال مؤتمر دارتموث. ومنذ ذلك الحين تطورت المجالات الفرعية مثل التعلم الآلي ومعالجة اللغات الطبيعية."),
  ("أنظمة التعلم التكيفي", "تقوم أنظمة التعلم التكيفي بتعديل المحتوى التعليمي بحسب مستوى كل طالب وسرعة تقدمه. تجمع هذه الأنظمة بيانات عن إجابات الطالب ثم تقترح له تمارين مناسبة. يساعد هذا الأسلوب على تقليل الفجوة بين الطلبة ذوي المستويات المختلفة."),
  ("التحديات الأخلاقية", "تثير تقنيات الذكاء الاصطناعي في التعليم مخاوف تتعلق بخصوصية بيانات الطلبة. وقد تحمل الخوارزميات تحيزات موجودة في بيانات التدريب فتؤدي إلى نتائج غير عادلة. لذلك تدعو المؤسسات إلى وضع سياسات واضحة للاستخدام المسؤول."),
  ("متطلبات التطبيق", "يتطلب التطبيق بنية تحتية رقمية مناسبة واتصالاً موثوقاً بالإنترنت. ويلزم تدريب أعضاء هيئة التدريس على استخدام الأدوات الجديدة. ويساعد البدء بمشاريع تجريبية صغيرة على تقليل المخاطر."),
 ],
 "conclusion": "يمثل الذكاء الاصطناعي فرصة حقيقية لتحسين جودة التعليم الجامعي. لكن نجاحه مرهون بمعالجة التحديات الأخلاقية وحماية الخصوصية.",
 "refs": ["Russell, S., & Norvig, P. (2021). Artificial Intelligence: A Modern Approach (4th ed.). Pearson."],
 "meta": {"university": "جامعة الزقازيق", "faculty": "كلية العلوم"},
}

def t_pptx():
    wd = os.path.join(OUT, "pptx"); os.makedirs(wd, exist_ok=True)
    r = C.make_pptx(DOC_AR, wd, prog)
    assert r["files"], "make_pptx no files"
    assert 5 <= r.get("n_slides", 0) <= 14, "slides out of range: %s" % r.get("n_slides")
    for f in r["files"]:
        shutil.copy(f["path"], OUT)
    L("pptx slides=%s notes=%s" % (r.get("n_slides"), (r["notes"] or "")[:150]))
run("PowerPoint", t_pptx)

def t_quiz():
    wd = os.path.join(OUT, "quiz"); os.makedirs(wd, exist_ok=True)
    q = C.make_quiz(DOC_AR, 6, ["mcq", "tf"], wd, prog)
    assert q["questions"], "no questions"
    for x in q["questions"]:
        assert x["kind"] == "tf" or (len(x["options"]) == 4 and 0 <= x["answer_idx"] < 4), "bad question: %s" % x
    for f in q["files"]:
        shutil.copy(f["path"], OUT)
    L("quiz n=%d notes=%s" % (len(q["questions"]), (q["notes"] or "")[:150]))
run("study questions", t_quiz)

def t_history():
    sp = os.path.join(OUT, "jobs.json")
    st = D.JobStore(sp, owner="5550669288")
    st.add({"kind": "research", "title": "أثر التعلم الإلكتروني", "topic": "التعلم", "pages": 5, "ts": "2026-12-01 17:00"})
    st.add({"kind": "thesis", "title": "الذكاء الاصطناعي في التعليم", "topic": "ذكاء اصطناعي", "pages": 12, "ts": "2026-12-01 18:00"})
    txt = D.history_text(st)
    assert "أثر التعلم الإلكتروني" in txt and "الذكاء الاصطناعي" in txt, "history missing jobs"
    L("history: " + txt.replace("\n", " | "))
run("history", t_history)

BAD_AR = "الطالب ذهب الى المكتبه وقرا الكتاب الذي اعجبه كثيرا جدا. ثم رجع الي البيت في المساء وكتب الواجب الخاص به."

def t_grammar():
    wd = os.path.join(OUT, "grammar"); os.makedirs(wd, exist_ok=True)
    r = D.run_grammar(BAD_AR, "ar", wd, prog)
    assert r["files"] or r["text"], "grammar empty"
    for f in r.get("files", []):
        shutil.copy(f["path"], OUT)
    L("grammar notes: " + (r.get("notes") or "")[:200] + " text: " + (r.get("text") or "")[:200])
run("grammar", t_grammar)

open(os.path.join(OUT, "results.json"), "w", encoding="utf-8").write(
    json.dumps({k: [v[0], round(v[1], 1), v[2]] for k, v in results.items()}, ensure_ascii=False, indent=1))
open(os.path.join(OUT, "timing.log"), "w", encoding="utf-8").write("\n".join(log))
L("SUMMARY: " + ", ".join(f"{k}={v[0]}" for k, v in results.items()))
