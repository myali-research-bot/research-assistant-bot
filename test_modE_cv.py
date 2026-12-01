# -*- coding: utf-8 -*-
"""Tests use a STUB llm (no Gemini key). Run: python test_modE_cv.py [outdir]"""
import sys, os, json, types, tempfile
stub = types.ModuleType("llm")
class LLMError(Exception): pass
MODE = {"m": "good"}
def ask(prompt, *a, **k):
    m = MODE["m"]
    if m == "down": raise LLMError("down")
    if "cover letter" in prompt:
        if m == "invent": return "I worked at Google for 7 years and earned a PhD."
        return "Dear Hiring Manager,\n\nI am applying for the Junior Accountant role. I study Accounting at Cairo University and know Excel.\n\nSincerely,\nSara Hassan"
    # structuring: echo user's data reshaped; "invent" adds a fake job
    j = json.loads(os.environ.get("STUB_JSON", "{}"))
    if m == "invent":
        j = dict(j); j["experience"] = [{"title": "Manager", "org": "Google", "years": "2015-2022", "bullets": ["Grew revenue 300%"]}]
    return json.dumps(j, ensure_ascii=False)
stub.ask = ask; stub.LLMError = LLMError
sys.modules["llm"] = stub
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modE_cv as E

out = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
ok = 0
def check(c, msg):
    global ok
    print(("PASS " if c else "FAIL ") + msg); ok += bool(c)
    if not c: sys.exit(1)

AR = {"target": "محاسب مبتدئ", "name": "سارة حسن علي", "phone": "+20 100 123 4567", "email": "sara.hassan@example.com", "city": "القاهرة، مصر",
      "education": "بكالوريوس محاسبة، جامعة القاهرة، 2020-2024، تقدير جيد جدا",
      "experience": "متدربة حسابات، شركة النيل للتجارة، صيف 2023: إدخال الفواتير ومراجعة كشوف الحساب",
      "skills": "إكسل, تحليل بيانات, العمل الجماعي", "languages": "العربية (لغة أم)، الإنجليزية (جيد)",
      "courses": "دورة محاسبة مالية، معهد المحاسبين، 2023",
      "objective": "خريجة محاسبة أبحث عن فرصة تدريب أطبق فيها ما تعلمته في المحاسبة المالية",
      "projects": "مشروع التخرج: تحليل القوائم المالية لشركة صناعية، حللت النسب المالية",
      "activities": "متطوعة في جمعية رسالة، منظمة فعاليات، 2022-2023",
      "extra": "الجنسية: مصرية\nرخصة قيادة: نعم\nالموقف من التجنيد: غير مطلوبة"}
AR_J = {"name": "سارة حسن علي", "target": "محاسب مبتدئ", "contact": ["+20 100 123 4567", "sara.hassan@example.com", "القاهرة، مصر"],
        "summary": "خريجة محاسبة أبحث عن فرصة تدريب أطبق فيها ما تعلمته في المحاسبة المالية.",
        "projects": [{"title": "مشروع التخرج: تحليل القوائم المالية لشركة صناعية", "org": "", "years": "", "bullets": ["تحليل النسب المالية"]}],
        "activities": [{"title": "متطوعة", "org": "جمعية رسالة", "years": "2022-2023", "bullets": ["تنظيم فعاليات"]}],
        "extra": ["الجنسية: مصرية", "رخصة قيادة: نعم", "الموقف من التجنيد: غير مطلوبة"],
        "education": [{"title": "بكالوريوس محاسبة", "org": "جامعة القاهرة", "years": "2020-2024", "bullets": ["تقدير جيد جدا"]}],
        "experience": [{"title": "متدربة حسابات", "org": "شركة النيل للتجارة", "years": "صيف 2023", "bullets": ["إدخال الفواتير", "مراجعة كشوف الحساب"]}],
        "skills": ["إكسل", "تحليل بيانات", "العمل الجماعي"], "languages": ["العربية (لغة أم)", "الإنجليزية (جيد)"],
        "courses": ["دورة محاسبة مالية، معهد المحاسبين، 2023"]}
EN = {"target": "Junior Accountant", "name": "Sara Hassan Ali", "phone": "+20 100 123 4567", "email": "sara.hassan@example.com", "city": "Cairo, Egypt",
      "education": "BSc Accounting, Cairo University, 2020-2024, GPA Very Good",
      "experience": "Accounts intern, Nile Trading Co., Summer 2023: entered invoices and reviewed account statements",
      "skills": "Excel, data analysis, teamwork", "languages": "Arabic (native), English (good)",
      "courses": "Financial Accounting course, Accountants Institute, 2023",
      "objective": "Accounting graduate seeking an internship to apply my financial accounting training",
      "projects": "Graduation project: financial statement analysis of an industrial company, I analysed financial ratios",
      "activities": "Volunteer at Resala Charity, event organiser, 2022-2023",
      "extra": "Nationality: Egyptian\nDriving licence: yes\nMilitary status: exempt"}
EN_J = {"name": "Sara Hassan Ali", "target": "Junior Accountant", "contact": ["+20 100 123 4567", "sara.hassan@example.com", "Cairo, Egypt"],
        "summary": "Accounting graduate seeking an internship to apply my financial accounting training.",
        "projects": [{"title": "Graduation project: financial statement analysis of an industrial company", "org": "", "years": "", "bullets": ["Analysed financial ratios"]}],
        "activities": [{"title": "Volunteer", "org": "Resala Charity", "years": "2022-2023", "bullets": ["Organised events"]}],
        "extra": ["Nationality: Egyptian", "Driving licence: yes", "Military status: exempt"],
        "education": [{"title": "BSc Accounting", "org": "Cairo University", "years": "2020-2024", "bullets": ["GPA Very Good"]}],
        "experience": [{"title": "Accounts Intern", "org": "Nile Trading Co.", "years": "Summer 2023", "bullets": ["Entered invoices", "Reviewed account statements"]}],
        "skills": ["Excel", "Data analysis", "Teamwork"], "languages": ["Arabic (native)", "English (good)"],
        "courses": ["Financial Accounting course, Accountants Institute, 2023"]}

# session flow: required, validation, re-ask, summary, confirm
s = E.Session("ar")
check(s.next_question()["key"] == "name", "first question after language is name")
r = s.answer("");  check(not r["ok"] and r["next"]["key"] == "name", "empty required answer re-asked")
r = s.answer("سارة");  check(not r["ok"], "one-word name rejected")
s.answer("سارة حسن علي")
r = s.answer("abc");  check(not r["ok"] and "01001234567" in r["message"], "bad phone re-asked politely")
r = s.answer("12");   check(not r["ok"] and r["message"].startswith("مرة أخيرة"), "second failure gets 'last try' wording")
check(s.answer("٠١٠٠١٢٣٤٥٦٧")["ok"], "Arabic-digit phone accepted")
r = s.answer("sara@@x");  check(not r["ok"], "bad email rejected")
s.answer("sara.hassan@example.com")
r = s.answer("ما عنديش"); check(not r["ok"], "required target cannot be skipped")
s.answer("محاسب مبتدئ"); s.answer("ما عنديش"); s.answer("بكالوريوس محاسبة جامعة القاهرة 2020-2024")
s.answer("ما عنديش"); s.answer("ما عنديش"); s.answer("ما عنديش")
check(s.stage == "asking" and s.next_question()["key"] == "skills", "still asking: required not done")
check(s.summary()["text"].startswith("missing"), "summary refuses while required missing")
check(E.make_all({"name": "a b"}, out + "/x", "ar")["text"].startswith("error: missing"), "make_all refuses without required")
s.answer("إكسل, تحليل بيانات"); s.answer("العربية لغة أم، الإنجليزية جيد")
check(s.next_question()["key"] == "courses" and not s.next_question()["required"], "courses optional with skip button")
check(any("ما عنديش" in b["label"] for b in s.next_question()["buttons"]), "skip button labelled ما عنديش")
s.answer("ما عنديش"); s.answer("ما عنديش"); s.answer("ما عنديش"); r = s.answer("ما عنديش")
check(s.stage == "confirm" and r["next"] is None, "flow reaches confirm stage after last question")
check(s.accept(out + "/early")["text"].startswith("error"), "cannot accept before summary shown")
os.environ["STUB_JSON"] = json.dumps({"name": "سارة حسن علي", "target": "محاسب مبتدئ", "contact": ["01001234567", "sara.hassan@example.com"],
    "education": [{"title": "بكالوريوس المحاسبة", "org": "جامعة القاهرة", "years": "2020-2024", "bullets": []}],
    "skills": ["إكسل", "تحليل بيانات"], "languages": ["العربية (لغة أم)", "الإنجليزية (جيد)"], "experience": [], "courses": []}, ensure_ascii=False)
sm = s.summary()
check("بكالوريوس المحاسبة" in sm["text"] and "تأكيد" in sm["text"], "summary shows polished wording + confirm prompt")
check("ممكن تقوّي السيرة" in sm["text"] and "المشاريع" in sm["text"], "thin data: confirmation lists optional questions that would add more")
r = s.accept(out + "/sess")
check(len(r["files"]) == 2 and r["files"][1].endswith(".pdf"), "accept builds docx+pdf from confirmed data")
check(s.edit("email", "bad")["text"].startswith("البريد"), "edit validates")

# shortcut load
s2 = E.Session("en"); s2.load_raw({"name": "Sara Hassan", "email": "bad", "phone": "+20 100 123 4567"})
check(s2.data.get("phone") and "email" not in s2.data and s2.next_question()["key"] == "email", "shortcut keeps valid fields, asks the invalid/missing ones")

# grounding
check(E.grounded("BSc Accounting 2020-2024", "BSc Accounting, Cairo University, 2020-2024"), "grounded accepts real facts")

# fact-guard: colloquial->fusha rewrites accepted, inventions/drops rejected
_exp = "اشتغلت سنة تدريب في مكتب محاسبة في الزقازيق وكنت بعمل قيود اليومية وبساعد في الضرايب"
check(E._polish_ok("experience", [{"title": "متدرب محاسبة", "org": "مكتب محاسبة", "years": "سنة واحدة",
      "bullets": ["تدريب لمدة عام في مكتب محاسبة بالزقازيق على إعداد قيود اليومية والمساعدة في إقرارات الضرائب"]}], _exp, _exp),
      "guard accepts fusha rewrite of colloquial experience")
check(not E._polish_ok("experience", [{"title": "متدرب", "org": "", "years": "2023", "bullets": ["تدريب عامين"]}], _exp, _exp),
      "guard rejects invented year")
check(not E._polish_ok("experience", [{"title": "مدير مالي", "org": "مكتب محاسبة", "years": "", "bullets": []}], _exp, _exp),
      "guard rejects invented job title")
check(not E._polish_ok("experience", [{"title": "متدرب", "org": "", "years": "", "bullets": ["عملت في مكان كويس"]}], _exp, _exp),
      "guard rejects dropped facts")
_sks = "اكسل كويس جدا وبعرف اشتغل على الاكسس وشوية ورد، وبحب الشغل في تيم"
check(E._polish_ok("skills", ["استخدام برامج اكسل واكسس وورد", "العمل ضمن فريق"], _sks, _sks), "guard accepts reworded skills keeping the tools")
check(not E._polish_ok("skills", ["إجادة برامج المحاسبة"], _sks, _sks), "guard rejects skills that drop the tools")
check(E._polish_ok("name", "محمد علي أحمد", "محمد علي احمد", ""), "guard accepts hamza fix in name")
check(not E._polish_ok("name", "محمد علي أحمد السيد", "محمد علي احمد", ""), "guard rejects appended name part")
check(not E.grounded("Grew revenue 300%", "intern at Nile"), "grounded rejects invented number")

# make_all Arabic, English with stub
events = []
for lang, raw, j in (("ar", AR, AR_J), ("en", EN, EN_J)):
    os.environ["STUB_JSON"] = json.dumps(j, ensure_ascii=False)
    MODE["m"] = "good"
    r = E.make_all(raw, out, lang, job="محاسب مبتدئ" if lang == "ar" else "Junior Accountant", progress=events.append)
    check(len(r["files"]) == 4 and all(os.path.exists(f) for f in r["files"]), f"{lang}: CV+letter docx+pdf produced")
    pdfp = [f for f in r["files"] if f.endswith(".pdf")][0]
    check(E._pages(pdfp) <= 2, f"{lang}: CV within 2 pages")
    check(E._fill(pdfp, 1) >= 0.7, f"{lang}: first page filled (>=70% of usable height)")
check(any(e.startswith("@w ") and "/" in e for e in events), "progress callback format @w done/total")

# bidi + logical jc checks on Arabic docx
from docx import Document
d = Document([f for f in r["files"]][0].replace("_en", "_ar")) if False else None
import glob
ar_docx = [f for f in glob.glob(os.path.join(out, "CV_*_ar.docx"))][0]
x = Document(ar_docx)
xml = x.element.xml
ps = [p for p in x.paragraphs if p.text.strip()]
check(all(p._p.pPr.find(E.qn("w:bidi")) is not None for p in ps), "Arabic: bidi on every paragraph")
check("w:jc w:val=\"right\"" not in xml, "Arabic: no jc=right anywhere (logical jc bug avoided)")
check(xml.count("<w:rtl/>") >= len(ps), "Arabic: w:rtl on runs")
check("Simplified Arabic" in xml and 'w:val="28"' in xml, "Arabic: Simplified Arabic 14pt")
en_docx = glob.glob(os.path.join(out, "CV_*_en.docx"))[0]
ex = Document(en_docx).element.xml
check("<w:bidi" not in ex and "Times New Roman" in ex, "English: LTR, Times New Roman")
check("<w:pgBorders" in xml and "<w:pgBorders" in ex and "w:tbl>" not in xml, "page border (double, not a table) in both")

# invented facts rejected
MODE["m"] = "invent"; os.environ["STUB_JSON"] = json.dumps(EN_J)
notes = []
dd = E.structure(EN, "en", None, notes)
check(all("Google" not in json.dumps(e) for e in dd["experience"]), "invented job from model rejected")
r = E.build_cover_letter(dd, "Junior Accountant", out + "/inv", "en")
check("Google" not in r["text"] and "PhD" not in r["text"], "invented cover letter replaced by template")

# thin data: no padding with invented facts
MODE["m"] = "down"
thin = {"name": "Omar Ali", "phone": "01012345678", "email": "o@x.com", "target": "Sales Trainee",
        "education": "BA Business, Ain Shams University, 2024", "skills": "Excel", "languages": "Arabic"}
r = E.make_all(thin, out + "/thin", "en")
txt = " ".join(p.text for p in Document(r["files"][0]).paragraphs)
check("Sales Trainee" in txt and "years" not in txt.lower() and "motivated" not in txt.lower(), "thin data: honest summary from his facts only")
check(any("fairly empty" in n for n in r["notes"]), "thin data: note says optional answers would strengthen")

# model down: never raises
MODE["m"] = "down"
r = E.make_all(EN, out + "/down", "en")
check(len(r["files"]) == 2, "model down: CV still built from user text")
r = E.make_all(None, out + "/bad", "en")
check(r["files"] == [] and r["text"].startswith("error"), "bad input does not raise")
r = E.parse_docx("/nonexistent.docx")
check(r["text"].startswith("error"), "parse_docx bad path does not raise")
# v3 guards: modesty, distinctive-fact survival, spell snap, filler strip
SRC = "بكالوريوس تجارة جامعة الزقازيق 2026 بتقدير جيد جدا\nاشتغلت سنة تدريب في مكتب محاسبة في الزقازيق وكنت بعمل قيود اليومية وبساعد في الضرايب\nاكسل كويس جدا"
check(E._modest_ok("إكسل (مستوى جيد جداً)", SRC), "modest: faithful level wording accepted")
check(not E._modest_ok("إكسل (متقدم)", SRC), "modest: invented (متقدم) rejected")
check(not E._modest_ok("مهارات قوية في بيئة عمل احترافية", SRC), "modest: قوية/احترافية rejected when unsourced")
check(E._modest_ok("خبير محاسبة", "انا خبير محاسبة"), "modest: sourced claim kept")
check("الزقازيق" in E._distinctive_missing("متدرب محاسبة - مكتب محاسبة", SRC), "distinctive: dropped place caught")
check(E._distinctive_missing("إعداد قيود اليومية والمساعدة في الأعمال الضريبية", "كنت بعمل قيود اليومية وبساعد في الضرايب") == [], "distinctive: fusha spelling of ضرايب counts as kept")
check(E._distinctive_missing("بكالوريوس التجارة - جامعة الزقازيق - 2026 - التقدير جيد جداً", "بكالوريوس تجارة جامعة الزقازيق 2026 بتقدير جيد جدا") == [], "distinctive: full-facts education passes")
check("التقدير" in E._spell_snap("الحصول على التتقدير العام: جيد جداً", SRC) and "التتقدير" not in E._spell_snap("الحصول على التتقدير العام: جيد جداً", SRC), "spell snap fixes doubled-letter typo")
check(E._strip_filler("الحصول على التقدير العام: جيد جداً") == "التقدير العام: جيد جداً", "filler opener stripped")
check(not E._polish_ok("skills", ["المايكروسوفت إكسل (متقدم)"], "اكسل كويس جدا", SRC), "polish_ok rejects upgraded skill level")
check(not E._polish_ok("experience", [{"title": "متدرب محاسبة", "org": "مكتب محاسبة", "years": "سنة واحدة", "bullets": ["إعداد قيود اليومية", "المساعدة في الأعمال الضريبية"]}], "اشتغلت سنة تدريب في مكتب محاسبة في الزقازيق وكنت بعمل قيود اليومية وبساعد في الضرايب", SRC), "polish_ok rejects dropped place")
check(E._polish_ok("experience", [{"title": "متدرب محاسبة", "org": "مكتب محاسبة بالزقازيق", "years": "سنة واحدة", "bullets": ["إعداد قيود اليومية", "المساعدة في الأعمال الضريبية"]}], "اشتغلت سنة تدريب في مكتب محاسبة في الزقازيق وكنت بعمل قيود اليومية وبساعد في الضرايب", SRC), "polish_ok accepts faithful formal rewrite")
check(not E._modest_ok("إجادة برامج الإكسل", SRC), "modest: إجادة rejected when user said كويس")
check(E._modest_ok("استخدام برامج الإكسل", SRC), "modest: neutral استخدام accepted")
print(f"ALL {ok} CHECKS PASSED; outputs in {out}")
