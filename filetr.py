"""File translation: same file type out, text replaced in place so layout, tables, images and styles stay.
docx / pptx / xlsx / txt-like: translated in place. PDF: converted to Word, translated, converted back (layout approximate).
Images: text read from the picture, delivered as a translated Word file (picture layout is NOT reproduced).
Everything model-related goes through the injected ask(prompt, json_mode=False)."""
import os, re, json, shutil, subprocess, tempfile, time, zipfile

LANG_NAMES = {"en": "English", "ar": "Arabic", "fr": "French", "de": "German", "es": "Spanish", "tr": "Turkish", "it": "Italian"}
BATCH_CHARS = 3500; BATCH_ITEMS = 40; MAX_UNITS_TEXT = 1800
RTL_LANGS = ("Arabic", "عربي")
def _eng(lang):
    return {"عربي": "Arabic", "Français": "French", "Deutsch": "German", "Español": "Spanish", "Türkçe": "Turkish", "Italiano": "Italian"}.get(lang, lang)
def _has_letters(s): return bool(re.search(r"[A-Za-z\u0600-\u06FF\u00C0-\u024F]", s or ""))

# ------------------------------------------------------------------ counting for pricing
def count_units(path):
    """(kind, units) with units = real pages (docx/pdf via PDF render), slides, sheets, or ~1800-char blocks. Never raises: falls back to 1."""
    p = path.lower()
    try:
        if p.endswith(".pdf"): return "pdf", max(1, _pdf_pages(path))
        if p.endswith(".pptx"):
            from pptx import Presentation
            return "pptx", max(1, len(Presentation(path).slides))
        if p.endswith(".xlsx"):
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True); return "xlsx", max(1, len(wb.sheetnames))
        if p.endswith((".docx", ".doc")):
            if p.endswith(".docx") and not zipfile.is_zipfile(path): return "corrupt", 1   # a broken Word file is not an unknown type
            pdf = _to_pdf(path, tempfile.mkdtemp())
            return "docx", max(1, _pdf_pages(pdf)) if pdf else max(1, _docx_chars(path) // MAX_UNITS_TEXT)
        if p.endswith((".txt", ".md", ".csv")):
            return "txt", max(1, len(open(path, encoding="utf-8", errors="ignore").read()) // MAX_UNITS_TEXT + 1)
        if p.endswith((".jpg", ".jpeg", ".png", ".webp")): return "image", 1
    except Exception: pass
    return "other", 1
def unreadable(path, kind):
    """Why this file cannot be read at all (empty, broken, locked with a password), or "" when it can be read.
    A scan or a picture is readable (it goes through OCR), so only the cases with nothing to read are named. Never raises."""
    try:
        if os.path.getsize(path) == 0: return "empty"
    except Exception: return "empty"
    if kind == "pdf":
        try:
            from pypdf import PdfReader
        except Exception:
            return ""          # no reader on this box: judge nothing rather than refuse a readable file
        try:
            r = PdfReader(path)
            if getattr(r, "is_encrypted", False):
                try:
                    if not r.decrypt(""): return "locked"     # a password is needed: an owner-only password opens with ""
                except Exception: return "locked"
            if len(r.pages) < 1: return "empty"
        except Exception: return "broken"
        return ""
    if kind == "txt":
        try: return "" if open(path, encoding="utf-8", errors="ignore").read().strip() else "empty"
        except Exception: return "broken"
    return ""
def _pdf_pages(path):
    """Page count from pdfinfo, and from pypdf when pdfinfo is not on the box (it is an extra binary, not always there)."""
    try:
        out = subprocess.run(["pdfinfo", path], capture_output=True, timeout=30).stdout.decode("utf-8", "ignore")
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        if m: return int(m.group(1))
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        return len(PdfReader(path).pages)
    except Exception:
        return 0
def pdf_is_scan(path):
    """True when the PDF has no copyable text on its first and last page (a picture scan). Never raises."""
    try:
        pages = _pdf_pages(path)
        if pages < 1: return False
        for p in sorted({1, pages}):
            out = subprocess.run(["pdftotext", "-enc", "UTF-8", "-f", str(p), "-l", str(p), path, "-"],
                                 capture_output=True, timeout=30).stdout.decode("utf-8", "ignore")
            if len(re.sub(r"\s", "", out)) >= 25: return False
        return True
    except Exception:
        return False
def _to_pdf(path, wd):
    try:
        prof = tempfile.mkdtemp(prefix="lo_prof_")   # own LibreOffice profile (parallel conversions)
        try: subprocess.run(["soffice", "-env:UserInstallation=file://" + prof, "--headless", "--norestore", "--nolockcheck", "--convert-to", "pdf", "--outdir", wd, path], capture_output=True, timeout=120)
        finally: shutil.rmtree(prof, ignore_errors=True)
        out = os.path.join(wd, os.path.splitext(os.path.basename(path))[0] + ".pdf")
        return out if os.path.exists(out) else None
    except Exception: return None
def _docx_chars(path):
    import docx
    return sum(len(p.text) for p in docx.Document(path).paragraphs)

# ------------------------------------------------------------------ the translator
class Translator:
    def __init__(self, ask, lang, progress=lambda m: None):
        self.ask, self.lang, self.prog = ask, _eng(lang), progress
        self.cache = {}; self.done = 0; self.total = 0; self.failed = 0
    def _batch(self, items):
        prompt = (f"Translate every string in the JSON array into {self.lang}. Reply with ONLY a JSON array of exactly {len(items)} strings, same order, "
                  "one translation per input. Keep numbers, dates, URLs, e-mail addresses, code and placeholders unchanged. Names: transliterate naturally. "
                  "Do not explain, do not merge or split items, do not add notes.\n" + json.dumps(items, ensure_ascii=False))
        for _ in range(2):
            try:
                r = self.ask(prompt, True)
                if isinstance(r, list) and len(r) == len(items) and all(isinstance(x, str) for x in r): return r
            except Exception: pass
        if len(items) > 1:
            h = len(items) // 2; a, b = self._batch(items[:h]), self._batch(items[h:])
            return a + b
        self.failed += 1; return [items[0]]   # keep the original text rather than lose it
    def translate_all(self, strings):
        todo = []
        for s in strings:
            k = s.strip()
            if k and _has_letters(k) and k not in self.cache and k not in todo: todo.append(k)
        self.total = len(todo); cur, n = [], 0
        def flush():
            nonlocal cur, n
            if not cur: return
            for a, b in zip(cur, self._batch(cur)): self.cache[a] = b.strip() or a
            self.done += len(cur); self.prog(f"@w {min(self.done, self.total)}/{max(self.total, 1)}"); cur, n = [], 0
        for s in todo:
            if cur and (n + len(s) > BATCH_CHARS or len(cur) >= BATCH_ITEMS): flush()
            cur.append(s); n += len(s)
        flush()
    def get(self, s):
        k = (s or "").strip()
        if not k or k not in self.cache: return s
        lead = s[:len(s) - len(s.lstrip())]; trail = s[len(s.rstrip()):]
        return lead + self.cache[k] + trail

def _rtl(lang): return _eng(lang) == "Arabic"

# ------------------------------------------------------------------ docx
def _w_paragraphs(doc):
    from docx.table import Table
    seen = set()
    def walk_container(c):
        for p in c.paragraphs:
            if id(p._p) not in seen: seen.add(id(p._p)); yield p
        for t in getattr(c, "tables", []):
            for row in t.rows:
                for cell in row.cells:
                    if id(cell._tc) in seen: continue
                    seen.add(id(cell._tc)); yield from walk_container(cell)
    def walk_textboxes(root):
        # Word text boxes (shapes): python-docx does not expose them, the XML does. They are paragraphs like any other.
        from docx.oxml.ns import qn
        from docx.text.paragraph import Paragraph
        for box in root.iter(qn("w:txbxContent")):
            for p in box.iter(qn("w:p")):
                if id(p) in seen: continue
                seen.add(id(p)); yield Paragraph(p, doc._body)
    yield from walk_container(doc)
    yield from walk_textboxes(doc.element.body)
    for s in doc.sections:
        for part in (s.header, s.footer, s.first_page_header, s.first_page_footer, s.even_page_header, s.even_page_footer):
            try:
                yield from walk_container(part)
                yield from walk_textboxes(part._element)
            except Exception: pass
def _set_par_text(p, new, rtl):
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    runs = [r for r in p.runs if r.text != "" or r._r.findall(qn("w:t"))]
    if not runs:
        p.add_run(new); runs = p.runs
    runs[0].text = new
    for r in runs[1:]:
        for t in r._r.findall(qn("w:t")): r._r.remove(t)
    pPr = p._p.get_or_add_pPr()
    for e in pPr.findall(qn("w:bidi")): pPr.remove(e)
    for r in p.runs:
        rPr = r._r.get_or_add_rPr()
        for e in rPr.findall(qn("w:rtl")): rPr.remove(e)
        if rtl: rPr.append(OxmlElement("w:rtl"))
    if rtl: pPr.append(OxmlElement("w:bidi"))
_URLISH = None
def _urlish(t):
    import re as _re
    t = (t or "").strip()
    return bool(t) and " " not in t and bool(_re.fullmatch(r"(https?://\S+|www\.\S+|\S+@\S+\.\S+|[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+(/\S*)?)", t))
def _all_runs(p):
    """Runs of this paragraph only: a run that sits inside a text box or a nested paragraph belongs to that one, not here."""
    from docx.oxml.ns import qn
    from docx.text.run import Run
    out = []
    for r in p._p.iter(qn("w:r")):
        if not r.findall(qn("w:t")): continue
        anc = r.getparent(); nested = False
        while anc is not None and anc is not p._p:
            if anc.tag in (qn("w:txbxContent"), qn("w:p")): nested = True; break
            anc = anc.getparent()
        if not nested: out.append(Run(r, p))
    return out
def _fmt_key(r):
    f = r.font
    col = None
    try: col = f.color.rgb if f.color is not None and f.color.type is not None else None
    except Exception: col = None
    return (bool(f.bold), bool(f.italic), f.underline and str(f.underline), str(col), f.size and int(f.size), f.name)
def _is_mixed(p, runs):
    from docx.oxml.ns import qn
    if len(runs) <= 1: return False
    if p._p.findall(qn("w:hyperlink")): return True
    return len({_fmt_key(r) for r in runs}) > 1
def _rtl_flags(p, runs, rtl):
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    pPr = p._p.get_or_add_pPr()
    for e in pPr.findall(qn("w:bidi")): pPr.remove(e)
    for r in runs:
        rPr = r._r.get_or_add_rPr()
        for e in rPr.findall(qn("w:rtl")): rPr.remove(e)
        if rtl: rPr.append(OxmlElement("w:rtl"))
    if rtl: pPr.append(OxmlElement("w:bidi"))
def translate_docx(src, out, tr):
    """Whole-paragraph translation when the paragraph has one style. When styles differ inside a paragraph (bold/underline/italic/colour
    or hyperlinks) each run is translated on its own so every part keeps its own style and nothing is doubled; links that are just an address stay as they are."""
    import docx
    d = docx.Document(src); pars = list(_w_paragraphs(d)); plan = []; strings = []
    for p in pars:
        runs = _all_runs(p); text = "".join(r.text for r in runs) if runs else p.text
        if not text.strip() or not _has_letters(text): continue
        if _is_mixed(p, runs):
            parts = [r for r in runs if r.text.strip() and _has_letters(r.text) and not _urlish(r.text)]
            plan.append(("mixed", p, runs, parts)); strings += [r.text for r in parts]
        else:
            plan.append(("whole", p, runs, None)); strings.append(p.text)
    tr.translate_all(strings)
    rtl = _rtl(tr.lang); n = 0
    for kind, p, runs, parts in plan:
        if kind == "whole": _set_par_text(p, tr.get(p.text), rtl)
        else:
            for r in parts: r.text = tr.get(r.text)
            _rtl_flags(p, runs, rtl)
        n += 1
    d.save(out); return n

# ------------------------------------------------------------------ pptx
def _p_paragraphs(prs):
    def shapes(shs):
        for sh in shs:
            if sh.shape_type == 6:
                yield from shapes(sh.shapes)
            if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                yield from sh.text_frame.paragraphs
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    for c in row.cells: yield from c.text_frame.paragraphs
    for sl in prs.slides:
        yield from shapes(sl.shapes)
        if sl.has_notes_slide: yield from sl.notes_slide.notes_text_frame.paragraphs
def translate_pptx(src, out, tr):
    from pptx import Presentation
    prs = Presentation(src); pars = list(_p_paragraphs(prs))
    tr.translate_all(["".join(r.text for r in p.runs) for p in pars])
    rtl = _rtl(tr.lang); n = 0
    for p in pars:
        t = "".join(r.text for r in p.runs)
        if not (t.strip() and _has_letters(t)) or not p.runs: continue
        p.runs[0].text = tr.get(t)
        for r in p.runs[1:]: r.text = ""
        p._p.get_or_add_pPr().set("rtl", "1" if rtl else "0"); n += 1
    prs.save(out); return n

# ------------------------------------------------------------------ xlsx
def translate_xlsx(src, out, tr):
    import openpyxl
    wb = openpyxl.load_workbook(src); cells = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and not c.value.startswith("=") and _has_letters(c.value): cells.append(c)
    tr.translate_all([c.value for c in cells])
    for c in cells: c.value = tr.get(c.value)
    for ws in wb.worksheets:
        if len(ws.title) <= 31 and _has_letters(ws.title):
            pass   # sheet names stay (formulas may reference them)
    wb.save(out); return len(cells)

# ------------------------------------------------------------------ text
def _read_text(src):
    raw = open(src, "rb").read()
    for enc in ("utf-8-sig", "utf-16", "cp1256", "cp1252"):
        try:
            s = raw.decode(enc)
            if enc == "utf-16" and not raw[:2] in (b"\xff\xfe", b"\xfe\xff"): continue
            return s
        except Exception: continue
    return raw.decode("utf-8", errors="ignore")
def translate_text(src, out, tr):
    t = _read_text(src)
    lines = t.split("\n")
    if not any(l.strip() for l in lines): return 0   # nothing to translate: no output file, no charge
    tr.translate_all(lines)
    open(out, "w", encoding="utf-8").write("\n".join(tr.get(l) for l in lines)); return sum(1 for l in lines if l.strip())

# ------------------------------------------------------------------ driver
def translate_file(path, lang, ask, wd, progress=lambda m: None, convert=None, ocr=None):
    """Returns {"files":[{path,caption}], "text": honest note}. convert(direction, path, wd) -> result dict (pdf<->word); ocr(path) -> text."""
    tr = Translator(ask, lang, progress); base = os.path.splitext(os.path.basename(path))[0]; ext = os.path.splitext(path)[1].lower()
    suffix = LANG_NAMES_REV.get(tr.lang, "tr")
    os.makedirs(wd, exist_ok=True)
    def outp(e): return os.path.join(wd, f"{base}_{suffix}{e}")
    try:
        if ext == ".docx":
            if not zipfile.is_zipfile(path):
                return {"files": [], "text": "الملف ده تالف أو مش ملف Word سليم، فمقدرتش أفتحه. ابعته تاني أو حوّله PDF الأول. محدش اتخصم منك."}
            n = translate_docx(path, outp(".docx"), tr); res = [{"path": outp(".docx"), "caption": "الملف المترجم (Word)"}]
            note = "اتترجم الملف مع الحفاظ على التنسيق والجداول والصور. لو فيه تنسيق مختلف جوه نفس الفقرة (كلمة بالخط العريض مثلًا) بيتوحّد على أول جزء."
        elif ext == ".pptx":
            n = translate_pptx(path, outp(".pptx"), tr); res = [{"path": outp(".pptx"), "caption": "الملف المترجم (PowerPoint)"}]
            note = "اتترجم نص الشرائح والجداول وملاحظات المتحدث، والتصميم زي ما هو. النص الطويل ممكن يحتاج تظبيط حجم الخط يدويًا."
        elif ext == ".xlsx":
            n = translate_xlsx(path, outp(".xlsx"), tr); res = [{"path": outp(".xlsx"), "caption": "الملف المترجم (Excel)"}]
            note = "اتترجمت الخلايا النصية، والأرقام والمعادلات وأسماء الشيتات زي ما هي."
        elif ext in (".txt", ".md", ".csv"):
            n = translate_text(path, outp(ext), tr); res = [{"path": outp(ext), "caption": "الملف المترجم"}]
            note = "اتترجم النص سطر بسطر." + (" ملف CSV: راجع الأعمدة اللي فيها فواصل." if ext == ".csv" else "")
        elif ext == ".pdf":
            if convert is None: return {"files": [], "text": "ترجمة PDF مش متاحة دلوقتي."}
            progress("بحوّل الـ PDF لوورد الأول")
            r = convert("p2w", path, os.path.join(wd, "_p2w"))
            if not r.get("files"): return {"files": [], "text": "مقدرتش أقرأ الـ PDF ده. " + (r.get("text") or "")}
            docx_path = r["files"][0]["path"]; tmpd = outp(".docx"); n = translate_docx(docx_path, tmpd, tr)
            r2 = convert("w2p", tmpd, os.path.join(wd, "_w2p"))
            if r2.get("files"): res = [{"path": r2["files"][0]["path"], "caption": "الملف المترجم (PDF)"}, {"path": tmpd, "caption": "نسخة Word قابلة للتعديل"}]
            else: res = [{"path": tmpd, "caption": "الملف المترجم (Word)"}]
            note = "الـ PDF اتحوّل لوورد، اتترجم، ورجع PDF. الترتيب العام والجداول بتتنقل بتقريب، فراجع الشكل. معاك كمان نسخة Word للتعديل." + (" " + (r.get("text") or "").split("\n")[-2] if False else "")
        elif ext in (".jpg", ".jpeg", ".png", ".webp"):
            if ocr is None: return {"files": [], "text": "ترجمة الصور مش متاحة دلوقتي."}
            progress("بقرأ النص من الصورة"); t = (ocr(path) or "").strip()
            if not t: return {"files": [], "text": "مقدرتش أقرأ نص واضح من الصورة."}
            import docx
            d = docx.Document(); [d.add_paragraph(l) for l in t.split("\n")]
            tmp_in = os.path.join(wd, "ocr.docx"); d.save(tmp_in); n = translate_docx(tmp_in, outp(".docx"), tr)
            res = [{"path": outp(".docx"), "caption": "نص الصورة مترجم (Word)"}]
            note = "اتقرا النص من الصورة واتترجم في ملف وورد. شكل الصورة نفسه (الأماكن والألوان) مش بيتنقل، وقراءة النص آليًا ممكن يكون فيها أخطاء فراجعه."
        else:
            return {"files": [], "text": "نوع الملف ده مش مدعوم للترجمة. المدعوم: Word, PowerPoint, Excel, PDF, نصوص، وصور."}
    except Exception as e:
        return {"files": [], "text": "حصلت مشكلة وأنا بترجم الملف، ومحدش اتخصم منه. جرّب ملف تاني أو ابعته بعد شوية.", "notes": f"{type(e).__name__}: {str(e)[:200]}"}
    if tr.total and tr.failed >= tr.total:
        return {"files": [], "text": "الترجمة مش متاحة دلوقتي بسبب انشغال الخدمة. جرّب بعد دقايق."}
    if tr.total and tr.failed:
        note += f" ⚠️ {tr.failed} جزء ماتترجمش وفضل بلغته الأصلية."
    if n == 0: return {"files": [], "text": "ملقيتش نص أترجمه في الملف ده."}
    return {"files": res, "text": "✅ " + note}
LANG_NAMES_REV = {"English": "en", "Arabic": "ar", "French": "fr", "German": "de", "Spanish": "es", "Turkish": "tr", "Italian": "it"}
