# -*- coding: utf-8 -*-
"""اسأل في الملف: الإجابة من صفحة جوه الملف، والقيد إن صفحات ملف العميل متوصلش لمزود ممنوع.

The promises held here:
  1. an answer carries the page the quoted sentence is really on. A number the writer gets wrong is corrected to the
     quote, never the other way round, and a quote that is not in the file is never shown as an answer.
  2. a question the file does not answer is refused BEFORE any provider is called, so no model gets the chance to
     invent one; and an invented quote is refused after the call.
  3. a page number is a page the document really has: a Word file is rendered to PDF first, and a scanned page is read
     by the local OCR engine, so neither path invents a number.
  4. a question written in the other language is searched once in the document's language before "not in the file" is
     said, because a false refusal about an answer the file does have is worse than an honest one.
  5. the pages of a customer's file may only be served by a provider router.py allows for file content: a tagged call
     with no allowed provider raises (CapacityError) instead of falling back to the old (unpaid) route.
"""
import os, sys, io, json, shutil, tempfile, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")

FAIL, N, SKIP = [], [0], []
def chk(name, cond, info=""):
    N[0] += 1
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(info)[:400]) if (info and not cond) else ""))
    if not cond: FAIL.append(name)
def skip(name, why):
    SKIP.append(name); print("SKIP  " + name + "  (" + why + ")")

import fileqa

D = tempfile.mkdtemp(prefix="fqa_")
def make_pdf(name="doc.pdf", pages=None, textless=False):
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A4
    p = os.path.join(D, name)
    c = canvas.Canvas(p, pagesize=A4)
    for body in (pages or []):
        if textless:
            c.rect(60, 400, 400, 200, fill=1)          # a page that is a picture: no text layer at all
        else:
            y = 780
            for line in body.split("\n"):
                c.drawString(60, y, line)
                y -= 16
        c.showPage()
    c.save()
    return p

PAGES = [
    "Cairo University - Faculty of Engineering\nComputer department, general introduction to the course.",
    "The training course completion rate was 73 percent at the end of the first term.\nThe rate was measured on the students who attended every session.",
    "References: Fundamentals of Programming, second chapter.",
]
PDF = make_pdf(pages=PAGES)
EMPTY_PDF = make_pdf("scan.pdf", pages=["", ""], textless=True)

# ---------------------------------------------------------------- reading a file into real pages
idx, err = fileqa.build(PDF)
chk("a real PDF is read page by page", err is None and idx and idx["pages"] == 3, (err, idx and idx["pages"]))
chk("every page of the file has its own text", idx and set(idx["page_text"]) == {1, 2, 3}, idx and list(idx["page_text"]))
chk("a PDF needs no conversion and no OCR", idx and idx.get("converted") is False and idx.get("ocr_pages") == 0, idx and (idx.get("converted"), idx.get("ocr_pages")))

hits = fileqa.search(idx, "What was the course completion rate?")
chk("the question finds the page that answers it", hits and hits[0][2]["page"] == 2, [(round(h[0], 2), h[2]["page"]) for h in hits])

QUOTE = "The training course completion rate was 73 percent at the end of the first term."
def writer(page=2, quote=QUOTE, answer="The rate was 73 percent.", found=True):
    return lambda prompt, json_mode=False: {"found": found, "answer": answer, "page": page, "quote": quote}

r = fileqa.answer(idx, "What was the course completion rate?", writer())
chk("an answer comes back with the page it is on", r.get("ok") and r.get("page") == 2, r)
chk("the quote is carried back so the page can be seen", r.get("ok") and QUOTE[:40] in r.get("quote", ""), r)

r = fileqa.answer(idx, "What was the course completion rate?", writer(page=3))
chk("a wrong page number follows the quote, not the reverse", r.get("ok") and r.get("page") == 2 and r.get("corrected") is True, r)

r = fileqa.answer(idx, "What was the course completion rate?", writer(quote="The rate was 95 percent for everyone who applied."))
chk("an invented quote is never shown as an answer", (not r.get("ok")) and r.get("why") == "quote_not_in_file", r)

r = fileqa.answer(idx, "What was the course completion rate?", writer(found=False))
chk("a writer that says it is not there gives a refusal", (not r.get("ok")) and r.get("why") == "not_in_file", r)

CALLS = []
def counting(prompt, json_mode=False):
    CALLS.append(prompt)
    return {"found": True, "answer": "طوكيو", "page": 1, "quote": "عاصمة اليابان هي طوكيو"}
r = fileqa.answer(idx, "What is the capital of Japan?", counting)
chk("a question the file does not answer is refused", (not r.get("ok")) and r.get("why") == "not_in_file", r)
chk("and no provider is asked at all, so nothing can be invented", CALLS == [], CALLS)

# ---------------------------------------------------------------- Arabic: the same rules on his own language
AR = [
    {"n": 1, "text": "جامعة القاهرة، كلية الهندسة، قسم الحاسبات. مقدمة عامة عن المقرر."},
    {"n": 2, "text": "نسبة الطلاب الذين أكملوا الدورة التدريبية بلغت 73 بالمئة في نهاية الفصل الأول."},
    {"n": 3, "text": "المراجع: كتاب أساسيات البرمجة، الفصل الثاني."},
]
ar, aerr = fileqa.index_pages(AR)
chk("an Arabic file is indexed too", aerr is None and ar["pages"] == 3, aerr)
ahits = fileqa.search(ar, "كام نسبة الطلاب اللي أكملوا الدورة؟")
chk("an Egyptian-Arabic question finds its page", ahits and ahits[0][2]["page"] == 2, [(round(h[0], 2), h[2]["page"]) for h in ahits])
AQUOTE = "نسبة الطلاب الذين أكملوا الدورة التدريبية بلغت 73 بالمئة"
r = fileqa.answer(ar, "كام نسبة الطلاب اللي أكملوا الدورة؟",
                  lambda p, json_mode=False: {"found": True, "answer": "بلغت 73 بالمئة.", "page": 2, "quote": AQUOTE})
chk("the Arabic answer carries its page", r.get("ok") and r.get("page") == 2, r)
r = fileqa.answer(ar, "كام نسبة الطلاب اللي أكملوا الدورة؟",
                  lambda p, json_mode=False: {"found": True, "answer": "٩٥ بالمئة", "page": 2, "quote": "نسبة الطلاب الذين نجحوا 95 بالمئة"})
chk("an Arabic quote that is not in the file is refused", (not r.get("ok")) and r.get("why") == "quote_not_in_file", r)
r = fileqa.answer(ar, "ايه عاصمة اليابان؟", counting)
chk("an unrelated Arabic question is refused", (not r.get("ok")) and r.get("why") == "not_in_file", r)

# ---------------------------------------------------------------- the question in the other language
TRANSLATED = []
def tr(q, lang):
    TRANSLATED.append((q, lang))
    return "what was the training course completion rate"
r = fileqa.answer(idx, "كام نسبة الطلاب اللي أكملوا الدورة؟", writer(), translate=tr)
chk("an Arabic question over an English file is searched in English before any refusal",
    r.get("ok") and r.get("page") == 2 and TRANSLATED and TRANSLATED[0][1] == "latin", (r, TRANSLATED))
TRANSLATED.clear()
r = fileqa.answer(idx, "What was the course completion rate?", writer(), translate=tr)
chk("a question already in the file's language is not translated", r.get("ok") and TRANSLATED == [], (r, TRANSLATED))
TRANSLATED.clear()
def tr_nothing(q, lang):
    TRANSLATED.append((q, lang))
    return "what is the capital of japan"
r = fileqa.answer(idx, "ايه عاصمة اليابان؟", counting, translate=tr_nothing)
chk("a translated search that still finds nothing is refused", (not r.get("ok")) and r.get("why") == "not_in_file", r)
chk("and the translation is asked for only once", len(TRANSLATED) == 1, TRANSLATED)
r = fileqa.answer(idx, "كام نسبة الطلاب اللي أكملوا الدورة؟", writer())
chk("with no translator the same question is refused (the feature degrades, never invents)", (not r.get("ok")), r)

# ---------------------------------------------------------------- a Word file: rendered, so the pages are real
os.makedirs(os.path.join(D, "w"), exist_ok=True)
DOCX = os.path.join(D, "w", "note.docx")
import docx
_d = docx.Document()
_d.add_paragraph("Cairo University, faculty of engineering.")
_d.add_paragraph("The training course completion rate was 73 percent at the end of the first term.")
_d.save(DOCX)

REAL_SOFFICE = bool(shutil.which("soffice"))
OLD_CONV = fileqa._office_to_pdf
fileqa._office_to_pdf = lambda path: PDF            # the conversion is LibreOffice's job; the wiring is what is tested here
try:
    didx, derr = fileqa.build(DOCX)
    chk("a Word file is rendered and read page by page", derr is None and didx and didx["pages"] == 3, (derr, didx and didx["pages"]))
    chk("and the index says it was converted, so the chat can say so", didx and didx.get("converted") is True, didx and didx.get("converted"))
    r = fileqa.answer(didx, "What was the course completion rate?", writer())
    chk("an answer from a Word file carries a real page of the render", r.get("ok") and r.get("page") == 2, r)
finally:
    fileqa._office_to_pdf = OLD_CONV

if REAL_SOFFICE:
    try:
        didx2, derr2 = fileqa.build(DOCX)
        chk("LibreOffice really renders a Word file for this feature", derr2 is None and didx2 and didx2["pages"] >= 1, (derr2, didx2 and didx2["pages"]))
        chk("and the rendered page carries the file's own text", didx2 and "completion rate" in " ".join(didx2["page_text"].values()).replace("  ", " ").lower()
            or didx2 and "73" in " ".join(didx2["page_text"].values()), didx2 and list(didx2["page_text"].values())[:1])
    except Exception:
        chk("LibreOffice really renders a Word file for this feature", False, traceback.format_exc()[-300:])
else:
    skip("LibreOffice really renders a Word file for this feature", "soffice is not installed here")

fileqa._office_to_pdf = lambda path: None
try:
    b, be = fileqa.build(DOCX)
    chk("a Word file that cannot be rendered is refused, not given an invented page", b is None and be == "convert_failed", be)
finally:
    fileqa._office_to_pdf = OLD_CONV

# ---------------------------------------------------------------- a scanned page: read by the OCR engine, same page number
import ocr_engine
OLD_READ = ocr_engine.read
seen = []
def fake_read(data, **kw):
    seen.append(1)
    n = len(seen)
    return {"text": "Scanned page %d. The training course completion rate was 73 percent." % n, "lines": [], "words": [], "langs": ["eng"], "psm": 3}
ocr_engine.read = fake_read
try:
    sidx, serr = fileqa.build(EMPTY_PDF)
    chk("a scanned PDF is read by the OCR engine instead of being refused", serr is None and sidx and sidx["pages"] == 2, (serr, sidx and sidx["pages"]))
    chk("and the index says how many pages came from OCR", sidx and sidx.get("ocr_pages") == 2, sidx and sidx.get("ocr_pages"))
    chk("each scanned page keeps its own number", sidx and set(sidx["page_text"]) == {1, 2}, sidx and list(sidx["page_text"]))
    r = fileqa.answer(sidx, "What was the course completion rate?", writer(page=1, quote="The training course completion rate was 73 percent."))
    chk("an answer from a scanned page carries that page's number", r.get("ok") and r.get("page") == 1, r)
finally:
    ocr_engine.read = OLD_READ

OLD_AVAIL = ocr_engine.available
ocr_engine.available = lambda: False
try:
    sidx2, serr2 = fileqa.build(EMPTY_PDF)
    chk("with no OCR engine a scan is refused honestly", sidx2 is None and serr2 == "no_ocr", serr2)
finally:
    ocr_engine.available = OLD_AVAIL

if ocr_engine.available():
    try:
        from PIL import Image, ImageDraw, ImageFont
        font = None
        for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
            if os.path.exists(f):
                font = ImageFont.truetype(f, 40); break
        if font is None:
            skip("Tesseract really reads a scanned page", "no TrueType font on this machine")
        else:
            im = Image.new("RGB", (1400, 300), "white")
            ImageDraw.Draw(im).text((40, 100), "The training course completion rate was 73 percent", fill="black", font=font)
            PNG = os.path.join(D, "page.png"); im.save(PNG)
            from reportlab.pdfgen import canvas as _c
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.utils import ImageReader
            SCAN = os.path.join(D, "real_scan.pdf")
            cc = _c.Canvas(SCAN, pagesize=A4); cc.drawImage(ImageReader(PNG), 40, 500, width=520, height=112); cc.showPage(); cc.save()
            ridx, rerr = fileqa.build(SCAN)
            got = " ".join((ridx or {}).get("page_text", {}).values()).lower()
            chk("Tesseract really reads a scanned page", rerr is None and ridx and ridx.get("ocr_pages") == 1 and "completion" in got, (rerr, got[:120]))
    except Exception:
        chk("Tesseract really reads a scanned page", False, traceback.format_exc()[-300:])
else:
    skip("Tesseract really reads a scanned page", "tesseract is not installed here")

# ---------------------------------------------------------------- the files this phase still does not read
BROKEN = os.path.join(D, "broken.pdf")
open(BROKEN, "wb").write(b"%PDF-1.4 this is not a pdf at all")
try:
    idx3, err3 = fileqa.build(BROKEN)
    chk("a broken PDF is refused, never raised", idx3 is None and err3 in ("unreadable", "no_text"), err3)
except Exception:
    chk("a broken PDF is refused, never raised", False, traceback.format_exc()[-300:])

XLSX = os.path.join(D, "sheet.xlsx")
open(XLSX, "wb").write(b"PK not really a workbook")
idx4, err4 = fileqa.build(XLSX)
chk("a file type this phase does not read is refused", idx4 is None and err4 == "unsupported", err4)

idx5, err5 = fileqa.index_pages([{"n": i, "text": "page %d" % i} for i in range(1, 90)])
chk("a file over the page limit is refused, not half-read", idx5 is None and err5 == "too_big", err5)

# ---------------------------------------------------------------- the constraint: a customer's pages and a denied provider
import router, llm
try:
    router.assert_allowed("gemini"); ok_gem = False
except PermissionError:
    ok_gem = True
chk("Gemini may not serve file content", ok_gem)
try:
    router.assert_allowed("nvidia"); ok_nv = False
except PermissionError:
    ok_nv = True
chk("and neither may a provider that trains on what it is given", ok_nv)

SRC = io.open(os.path.join(HERE, "fileqa.py"), encoding="utf-8").read().lower()
chk("the module that carries the pages names no provider and no key", not any(
    x in SRC for x in ("generativelanguage", "api.groq.com", "openai", "api_key", "gemini_api")), "provider name found in fileqa.py")

for k in ("ROUTER_FILES", "GROQ_API_KEY", "GROQ_ZDR_CONFIRMED", "CF_API_TOKEN", "CF_ACCOUNT_ID"):
    os.environ.pop(k, None)
OLD_CALL = llm._call
touched = []
def boom(*a, **k):
    touched.append(1); raise RuntimeError("the old route was called")
llm._call = boom
try:
    raised = None
    try: llm.ask("x", fc="fileqa")
    except llm.CapacityError as e: raised = e
    chk("a tagged call with no allowed provider waits for capacity", isinstance(raised, llm.CapacityError), raised)
    chk("and nothing is sent: the old route is never called", touched == [], touched)
    other = None
    try: llm.ask("x")
    except Exception as e: other = e
    chk("an untagged call still takes the old route (the tag is what keeps the pages off it)",
        other is not None and touched != [], (other, touched))
finally:
    llm._call = OLD_CALL

def no_capacity(prompt, json_mode=False):
    raise llm.CapacityError("no provider may serve file content")
r = fileqa.answer(idx, "What was the course completion rate?", no_capacity)
chk("no capacity is an honest 'not now', never an answer", r.get("ok") is False and r.get("why") == "unavailable", r)

# ---------------------------------------------------------------- the wiring: the screen, the file, the question
import bot
OUT = []
def fake_tg(method, **kw):
    OUT.append((method, kw)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = fake_tg
def last(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid): return k.get("text", "")
    return ""
CID = 9001
chk("the owner sees the service", bot._offer(bot.OWNER, "📖 اسأل في الملف", "o:ask") is True)
chk("a customer does not see it until he decides how it ships", bot._offer(CID, "📖 اسأل في الملف", "o:ask") is False)

bot.state[CID] = {"await": "other:askfile", "job": {}}
bot.get_file = lambda msg: (PDF, "application/pdf")
bot.askfile_step(CID, {"document": {"file_id": "F1", "file_name": "doc.pdf", "mime_type": "application/pdf"}}, "")
chk("the file is read and the session opens", CID in bot.ASK and bot.ASK[CID]["idx"]["pages"] == 3, list(bot.ASK))
chk("the screen says how many pages it read", "٣" in last(CID) and "اسألني" in last(CID), last(CID))
chk("the session is waiting for a question", (bot.state[CID] or {}).get("await") == "askfile:q", bot.state.get(CID))

bot._fqa_ask = lambda prompt, json_mode=False: {"found": True, "answer": "النسبة 73 بالمئة.", "page": 2, "quote": QUOTE}
bot.askfile_step(CID, {"document": None}, "What was the course completion rate?")
t = last(CID)
chk("the answer names the page it came from", "صفحة ٢" in t, t[:300])
chk("and shows the sentence it was taken from", QUOTE[:40] in t, t[:300])

bot._fqa_ask = lambda prompt, json_mode=False: {"found": True, "answer": "طوكيو", "page": 1, "quote": "عاصمة اليابان هي طوكيو"}
bot.askfile_step(CID, {"document": None}, "What is the capital of Japan?")
t = last(CID)
chk("a question the file does not answer is refused in the chat", "مش موجودة" in t, t[:300])
chk("and the invented answer is not shown", "طوكيو" not in t, t[:300])

bot.askfile_step(CID, {"document": None}, "")
chk("an empty question is not sent to any model", "اكتب سؤالك" in last(CID), last(CID))

bot._on_callback_run(CID, "fa:close", {"message": {"chat": {"id": CID}, "message_id": 1}})
chk("closing the file ends the session", CID not in bot.ASK and not (bot.state.get(CID) or {}).get("await"), bot.state.get(CID))

bot.state[CID] = {"await": "other:askfile", "job": {}}
bot.get_file = lambda msg: (XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
bot.askfile_step(CID, {"document": {"file_id": "F2", "file_name": "sheet.xlsx", "mime_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}}, "")
chk("a file this phase does not read gets an honest answer", "PDF وWord" in last(CID) and CID not in bot.ASK, last(CID)[:200])

bot.state[CID] = {"await": "other:askfile", "job": {}}
bot.get_file = lambda msg: (DOCX, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
fileqa._office_to_pdf = lambda path: PDF
try:
    bot.askfile_step(CID, {"document": {"file_id": "F3", "file_name": "note.docx", "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}}, "")
    chk("a Word file is read in the chat", CID in bot.ASK, list(bot.ASK))
    chk("and the screen says it was rendered, so a page number is understood as real",
        "اتحول لـPDF" in last(CID), last(CID)[:300])
finally:
    fileqa._office_to_pdf = OLD_CONV

print()
print("checks: %d, failed: %d, skipped: %d" % (N[0], len(FAIL), len(SKIP)))
if FAIL:
    print("  FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
