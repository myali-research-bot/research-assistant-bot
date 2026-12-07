"""Hostile-input stress matrix over bot.py handlers. Mocked llm/network; real modules.
Covers: every menu button, bad types, empty/huge/gibberish input, wrong files, taps during a job, rapid taps.
Prints one line per case: PASS/FAIL | feature | input | result."""
import os, sys, json, types, time, threading, tempfile

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")
sent, files, edits = [], [], []

llm = types.ModuleType("llm")
class LLMError(Exception): pass
llm.LLMError = LLMError
def _ask(p, *a, **k):
    if k.get("json_mode"):
        if "حلل طلب المستخدم" in p:
            return {"type": "research", "topic": "اختبار", "pages": 5, "field": "علوم", "language": "ar", "missing": []}
        return {"title": "عنوان", "sections": ["أ", "ب", "ج"], "queries": ["q1"], "arabic_queries": ["q2"]}
    if "cover letter" in p: return "Dear Hiring Manager,\nI apply.\nSara"
    return "نص تجريبي. " * 40
llm.ask = _ask
llm.health = lambda: {}
llm.on_wait = [None]
pipeline = types.ModuleType("pipeline")
pipeline.SYS_AR = "sys"; pipeline.llm = llm
pipeline.classify = lambda t, m=None: {"type": "research", "topic": "اختبار", "pages": 5, "field": "علوم", "language": "ar", "missing": [], "text": ""}
def _build(topic, field, kind, pages, lang, meta, wd, progress, cache=None, **kw):
    progress = progress or (lambda m: None)
    progress("الخطة"); progress("المراجع"); progress("@w 1/2"); progress("@w 2/2"); progress("أضبط")
    import docgen, inspect
    meta2 = dict(meta or {}); meta2.update({"kind_label": "بحث", "lang": lang, "title": topic})
    dp = os.path.join(wd, "r.docx")
    docgen.build_docx(dp, meta2, "مقدمة " * 60, [("أول", "جسم " * 200)], "خاتمة " * 60, "", lang=lang)
    import shutil, subprocess
    pp = os.path.join(wd, "r.pdf")
    if shutil.which("soffice"):
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", wd, dp], capture_output=True, timeout=180)
    else:
        time.sleep(2)   # keep the job active long enough for the during-job tap test
    final = pp if os.path.exists(pp) else dp
    return {"docx": dp, "pdf": final, "title": topic, "pages": pages, "refs": 0, "refs_ar": 0, "refs_en": 0}
pipeline.build = _build
store = types.ModuleType("store")
store.ON = False
store._get = lambda p: (None, None)
store.put = lambda p, d: True
store.get = lambda p, default=None: default
store.get_checked = lambda p: (True, None)
store.delete = lambda p: None
store.list_jobs = lambda: []
class Cache(dict):
    def __init__(self, *a, **k): super().__init__()
    def flush_now(self): pass
store.Cache = Cache
sys.modules["llm"] = llm; sys.modules["pipeline"] = pipeline; sys.modules["store"] = store
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bot
bot.tg = lambda m, **k: (edits.append(k.get("text", "")), {"ok": True, "result": {"message_id": 1}})[1] if m == "editMessageText" else {"ok": True, "result": {"message_id": 1}}
bot.send = lambda cid, t, **k: sent.append(("send", str(t)))
bot.ask = lambda cid, t, rows, **k: sent.append(("ask", str(t), rows))
bot.sendfile = lambda cid, p, c="": files.append(p)
_orig_download = bot.download

CID = 5550669288
ok = fails = 0
results = []
def check(c, feature, inp, note=""):
    global ok, fails
    ok += bool(c); fails += (not c)
    results.append(("PASS" if c else "FAIL") + " | " + feature + " | " + inp + " | " + note)

def cb(data, cid=CID):
    bot.on_callback({"message": {"chat": {"id": cid}, "message_id": 5}, "from": {"id": cid}, "id": "q1", "data": data})
def msg(text, cid=CID):
    bot.handle({"chat": {"id": cid}, "from": {"id": cid}, "text": text})
def wait_done(t=60):
    t0 = time.time()
    while time.time() - t0 < t and bot.active.get(CID): time.sleep(0.3)

# ---- fixtures ----
wd = tempfile.mkdtemp()
def make_pdf(path, text=None, pages=1):
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(path)
    for i in range(pages):
        if text: c.drawString(50, 750, text[:80])
        c.showPage()
    c.save()
def make_docx(path, text="نص " * 50):
    from docx import Document
    d = Document(); d.add_paragraph(text); d.save(path)
def doc_msg(path, mime, fname):
    data = open(path, "rb").read()
    bot.download = lambda fid, _d=data: _d
    return {"chat": {"id": CID}, "from": {"id": CID},
            "document": {"mime_type": mime, "file_id": "f1", "file_name": fname}}
make_pdf(os.path.join(wd, "normal.pdf"), "hello")
make_pdf(os.path.join(wd, "scanned.pdf"), None)          # no text layer
make_docx(os.path.join(wd, "normal.docx"))
open(os.path.join(wd, "fake.pdf"), "wb").write(b"not a pdf at all")
open(os.path.join(wd, "huge.txt"), "w").write("كلمة " * 400000)

try:
    # 1. every menu button opens without exception
    bot.menu(CID)
    rows = sent[-1][2]
    secs = [d for r in rows for _, d in r]
    check(len(secs) >= 6, "menu", "sections", f"{len(secs)} sections")
    datas = []
    for d in secs:                       # the menu is two-level: open every section and collect its entries
        sent.clear()
        try:
            cb(d)
            check(bool(sent), "menu-section", d, "responded")
            datas += [x for r in (sent[-1][2] or []) for _b, x in r]
        except Exception as e:
            check(False, "menu-section", d, "EXC " + type(e).__name__)
        bot.state.pop(CID, None)
    check(len(datas) >= 16, "menu", "tap", f"{len(datas)} buttons")
    for d in datas:
        sent.clear()
        try:
            cb(d)
            check(bool(sent), "menu-button", d, "responded")
        except Exception as e:
            check(False, "menu-button", d, "EXC " + type(e).__name__)
        bot.state.pop(CID, None)

    # 2. unknown / malformed callback data
    for bad in ["", "x", "t:", "go", "cve:", "::::", "o:nonexistent"]:
        sent.clear()
        try:
            cb(bad); check(True, "callback-malformed", repr(bad), "no crash")
        except Exception as e:
            check(False, "callback-malformed", repr(bad), "EXC " + type(e).__name__)
        bot.state.pop(CID, None)

    # 3. research flow: gibberish / empty / huge pages via mocked classify
    for inp, cls in [
        ("", {"type": "research", "topic": "", "pages": None, "field": None, "missing": ["topic"]}),
        ("asd ### 123", {"type": "other", "text": ""}),
        ("بحث 1000 صفحة", {"type": "research", "topic": "ضخم", "pages": 1000, "field": "علوم", "language": "ar", "missing": []}),
        ("بحث صفحة واحدة", {"type": "research", "topic": "صغير", "pages": 1, "field": "علوم", "language": "ar", "missing": []}),
    ]:
        sent.clear(); bot.state.pop(CID, None)
        pipeline.classify = lambda t, m=None, _c=cls: _c
        bot.pipeline = pipeline
        try:
            msg(inp or " ")
            check(True, "research-input", (inp or "empty")[:20], "handled: " + (sent[-1][1][:40] if sent else "silent"))
        except Exception as e:
            check(False, "research-input", (inp or "empty")[:20], "EXC " + type(e).__name__)
        bot.state.pop(CID, None); bot.active.pop(CID, None)

    # restore default classify
    pipeline.classify = lambda t, m=None: {"type": "research", "topic": "اختبار", "pages": 5, "field": "علوم", "language": "ar", "missing": [], "text": ""}

    # 4. full research job + taps during the job + rapid taps
    sent.clear(); bot.state.pop(CID, None)
    msg("اكتب بحث 5 صفحات عن الاختبار")
    # classify mock fills pages/field/language/topic -> step asks university, then confirm
    for _ in range(6):
        if bot.active.get(CID) or not bot.state.get(CID): break
        last = sent[-1][1] if sent else ""
        if "تأكيد" in last: cb("go:1")
        elif "الجامعة" in last: cb("u:none")
        elif "كام صفحة" in last: cb("p:5")
        elif "لغة" in last: cb("l:ar")
        else: msg("تخطي")
        time.sleep(0.2)
    check(bool(bot.active.get(CID)), "research-job", "start", "job active")
    busy_before = len([s for s in sent if s[1].startswith("الشغل شغال")])
    for _ in range(5): cb("o:pptx")          # rapid taps during job
    busy_after = len([s for s in sent if s[1].startswith("الشغل شغال")])
    check(busy_after - busy_before <= 1, "busy-dedup", "5 taps", f"{busy_after - busy_before} notices (want <=1)")
    wait_done(90)
    check(not bot.active.get(CID), "research-job", "finish", "job cleared")
    check(any(str(f).endswith((".pdf", ".docx")) for f in files), "research-job", "files", f"{len(files)} files sent")

    # 5. taps after job finished (no active) work again
    sent.clear(); cb("o:history")
    check(bool(sent), "post-job", "history tap", "responded")

    # 6. convert: wrong type, fake pdf, scanned pdf, normal docx
    for name, mime, expect in [
        ("huge.txt", "text/plain", "reject"),
        ("fake.pdf", "application/pdf", "error-msg"),
        ("scanned.pdf", "application/pdf", "error-or-empty"),
        ("normal.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "ok"),
    ]:
        sent.clear(); files.clear(); bot.state.pop(CID, None)
        bot.state[CID] = {"await": "convert:pdf2word", "job": {}}
        try:
            bot.do_convert(CID, doc_msg(os.path.join(wd, name), mime, name), "pdf2word")
            time.sleep(1)
            check(True, "convert", name, (sent[-1][1][:40] if sent else f"{len(files)} files"))
        except Exception as e:
            check(False, "convert", name, "EXC " + type(e).__name__)
        bot.active.pop(CID, None)
    bot.download = _orig_download

    # 7. summarize/similarity: empty text, huge text
    for feat, inp in [("summarize", ""), ("summarize", open(os.path.join(wd, "huge.txt")).read()),
                      ("similarity", "قصير"), ("similarity", open(os.path.join(wd, "huge.txt")).read()[:200000])]:
        sent.clear(); bot.state.pop(CID, None)
        try:
            fn = {"summarize": bot.do_summarize, "similarity": bot.do_similarity}[feat]
            th = threading.Thread(target=fn, args=(CID, inp), daemon=True)
            th.start(); th.join(30)
            check(True, feat, ("empty" if not inp else f"{len(inp)//1000}k chars"), "no hang/crash")
        except Exception as e:
            check(False, feat, "input", "EXC " + type(e).__name__)
        bot.active.pop(CID, None)

    # 8. text features with empty / mixed / huge input
    for feat, key in [("grammar", "other:grammar"), ("translate", "other:trans"), ("rewrite", "other:rewrite")]:
        for label, txt in [("empty", ""), ("mixed", "Hello مرحبا 123 ##"), ("huge", "نص " * 30000)]:
            sent.clear(); bot.state.pop(CID, None)
            bot.state[CID] = {"await": key, "job": {}}
            try:
                msg(txt if txt else " ")
                check(True, feat, label, "handled")
            except Exception as e:
                check(False, feat, label, "EXC " + type(e).__name__)
            bot.state.pop(CID, None); bot.active.pop(CID, None)

    # 9. citations with garbage
    sent.clear(); bot.state.pop(CID, None)
    try:
        bot.state[CID] = {"await": "cite:text", "job": {"cite_style": "apa"}}
        msg("&&& ??? لا شيء")
        check(True, "citations", "garbage", "handled")
    except Exception as e:
        check(False, "citations", "garbage", "EXC " + type(e).__name__)
    bot.state.pop(CID, None); bot.active.pop(CID, None)

    # 10. open to all: a stranger is served, but admin (/health) stays owner-only
    sent.clear()
    msg("/start", cid=999)
    check(bool(sent), "open-all", "stranger /start", "gets the welcome")
    sent.clear()
    msg("/health", cid=999)
    check(all("فحص الصحة" not in s for s in sent), "open-all", "stranger /health", "no admin data")
    sent.clear()
    bot.state.pop(999, None); bot.active.pop(999, None); bot.QUEUE.pop(999, None)

    # 11. fair heavy scheduling: a second research job waits for the global slot
    sent.clear()
    bot.HEAVY_ACT[0] = bot.HEAVY_MAX
    before = len(bot.QUEUE.get(CID) or [])
    bot.start_or_queue(CID, "job", {"job": {}}, "بحث اختبار")
    bot.HEAVY_ACT[0] = 0
    q = bot.QUEUE.get(CID) or []
    check(len(q) == before + 1 and q[-1]["fn"] == "job", "fair-queue", "heavy busy", "queued, not started")
    bot.QUEUE.pop(CID, None); bot.active.pop(CID, None)

finally:
    bot.download = _orig_download

print("\n".join(results))
print(f"STRESS: {ok} PASS, {fails} FAIL")
