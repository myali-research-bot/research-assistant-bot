"""modB_convert.py - file conversion + summarisation module.

Public functions (all return {"files": [...], "text": str, "notes": str}):
    pdf_to_word(pdf_path, workdir, progress)
    word_to_pdf(docx_path, workdir, progress)
    summarize(src, length, lang, workdir, progress)

Pure module: no bot imports. Gemini only through llm.ask.
Self-contained docx helpers (does not need docgen).
"""
import os
import re
import time
import shutil
import zipfile
import subprocess
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor

import llm

FONT = "Simplified Arabic"
LATIN_FONT = "Calibri"
DEADLINE_SECONDS = 540          # ~9 minutes, below the 10 minute rule
MAX_OCR_PAGES = 30             # OCR budget inside a text file that also has some picture pages
MAX_SCAN_PAGES = 50            # a fully scanned file: every page below this is read, above it the request is refused before any charge
MAX_TEXT_PAGES = 250
CHUNK_CHARS = 12000
MAX_CHUNKS = 25

_AR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_BIDI_CTRL = re.compile(r"[\u202A-\u202E\u2066-\u2069\u200E\u200F\u061C\uFEFF\u00AD]")
_PRES_FORMS = re.compile(r"[\uFB50-\uFDFF\uFE70-\uFEFF]")
_TERMINAL = ".!?؟:؛…)"
_BULLET_RE = re.compile(r"^\s*([•●▪◦·\-–—*]|\(?\d{1,2}[.)]|\(?[a-zA-Z][.)]|[٠-٩]{1,2}[.)])\s+")


# ----------------------------------------------------------------- utils
def _safe(progress, msg):
    try:
        progress(msg)
    except Exception:
        pass


def _ar_ratio(s):
    letters = [c for c in s if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if _AR_RE.match(c)) / len(letters)


def _is_rtl(s):
    return _ar_ratio(s) >= 0.4


_LRE_GROUP = re.compile(r"\u202a([^\u202a\u202c]*)\u202c")


def _fix_lre_group(m):
    """poppler wraps LTR runs in LRE..PDF and the neighbouring space often ends up
    inside the group (before punctuation, or missing after a number). Repair it."""
    inner = m.group(1)
    core = inner.strip()
    core2 = core.replace("/", "").strip()
    if core == "/" or (not core2 and "/" in core):
        return " "
    if len(core2) == 1 and core2 in "،.؛:؟!?,;":
        return core2 + " "
    if core and inner[:1] == " " and inner[-1:] != " ":
        return " " + core + " "
    return inner


def _clean(s):
    """Remove bidi control chars, normalise Arabic presentation forms."""
    if not s:
        return ""
    s = _LRE_GROUP.sub(_fix_lre_group, s)
    s = _BIDI_CTRL.sub("", s)
    if _PRES_FORMS.search(s):
        s = _PRES_FORMS.sub(lambda m: unicodedata.normalize("NFKC", m.group(0)), s)
    s = s.replace("\x0c", "").replace("\x00", "")
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    return s.strip()


def _run(cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def _pdf_pages(path):
    try:
        out = _run(["pdfinfo", path], 30).stdout.decode("utf-8", "ignore")
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        return int(m.group(1)) if m else 0
    except Exception:
        return 0


def _stem(path):
    st = os.path.splitext(os.path.basename(path))[0]
    st = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", "_", st).strip() or "file"
    return st[:80]


def _ensure_dir(d):
    os.makedirs(d, exist_ok=True)
    return d


def _soffice(args, timeout=150):
    prof = tempfile.mkdtemp(prefix="lo_prof_")
    try:
        cmd = ["soffice", "-env:UserInstallation=file://" + prof, "--headless",
               "--norestore", "--nolockcheck"] + args
        return _run(cmd, timeout)
    finally:
        shutil.rmtree(prof, ignore_errors=True)


# ------------------------------------------------------------ docx writer
def _set_fonts(run, rtl, size_pt, bold=False):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt
    run.font.size = Pt(size_pt)
    run.bold = bool(bold)
    rPr = run._r.get_or_add_rPr()
    rf = rPr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rPr.insert(0, rf)
    name = FONT if rtl else LATIN_FONT
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rf.set(qn(a), name)
    rf.set(qn("w:cs"), FONT)
    if rtl:
        szcs = OxmlElement("w:szCs")
        szcs.set(qn("w:val"), str(int(size_pt * 2)))
        rPr.append(szcs)
        if bold:
            rPr.append(OxmlElement("w:bCs"))
        rPr.append(OxmlElement("w:rtl"))


def _add_para(container, text, rtl=None, size=None, bold=False, align=None,
              space_after=6):
    from docx.oxml import OxmlElement
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    if rtl is None:
        rtl = _is_rtl(text)
    p = container.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    if rtl:
        p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY if align is None else align
    elif align is not None:
        p.alignment = align
    r = p.add_run(text)
    _set_fonts(r, rtl, size or (14 if rtl else 11), bold)
    return p


def _new_doc(rtl_default=True):
    from docx import Document
    from docx.shared import Cm, Pt
    from docx.oxml.ns import qn
    d = Document()
    sec = d.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)
    sec.left_margin = sec.right_margin = Cm(2.2)
    sec.top_margin = sec.bottom_margin = Cm(2.2)
    st = d.styles["Normal"]
    st.font.name = FONT if rtl_default else LATIN_FONT
    st.font.size = Pt(14 if rtl_default else 11)
    rf = st.element.rPr.rFonts
    rf.set(qn("w:cs"), FONT)
    rf.set(qn("w:ascii"), FONT if rtl_default else LATIN_FONT)
    rf.set(qn("w:hAnsi"), FONT if rtl_default else LATIN_FONT)
    return d


def _add_table(doc, rows, rtl):
    from docx.oxml import OxmlElement
    from docx.shared import Pt
    ncols = max(len(r) for r in rows)
    t = doc.add_table(rows=len(rows), cols=ncols)
    t.style = "Table Grid"
    if rtl:
        t._tbl.tblPr.append(OxmlElement("w:bidiVisual"))
    for i, row in enumerate(rows):
        for j in range(ncols):
            txt = row[j] if j < len(row) else ""
            p = t.cell(i, j).paragraphs[0]
            cr = _is_rtl(txt) if txt.strip() else rtl
            if cr:
                p._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
            r = p.add_run(txt)
            _set_fonts(r, cr, 12 if cr else 10.5, bold=(i == 0))
            p.paragraph_format.space_after = Pt(2)
    doc.add_paragraph()
    return t


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _textbox_lines(el):
    """Text inside Word text boxes / shapes: python-docx does not expose them, the XML does."""
    out = []
    for box in el.iter(_W + "txbxContent"):
        for p in box.iter(_W + "p"):
            t = "".join(n.text or "" for n in p.iter(_W + "t")).strip()
            if t:
                out.append(t)
    return out


def _docx_text(path):
    """Plain text of a docx (paragraphs + tables + text boxes), for checks and summarising."""
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        d = Document(path)
    except Exception:
        return ""
    parts = []
    for child in d.element.body.iterchildren():
        tag = child.tag.split("}")[1]
        if tag == "p":
            t = Paragraph(child, d).text.strip()
            if t:
                parts.append(t)
            parts.extend(_textbox_lines(child))
        elif tag == "tbl":
            for row in Table(child, d).rows:
                cells = []
                for c in row.cells:
                    ct = c.text.strip().replace("\n", " ")
                    if not cells or cells[-1] != ct:
                        cells.append(ct)
                if any(cells):
                    parts.append(" | ".join(cells))
            parts.extend(_textbox_lines(child))
    return "\n".join(parts)


docx_text = _docx_text   # public name: bot.py's extractor uses this one reader, so a table cannot be visible to one feature and invisible to another


# ------------------------------------------------------- PDF text layer
def _pdftotext(pdf, page, bbox=None, timeout=60):
    cmd = ["pdftotext", "-enc", "UTF-8", "-f", str(page), "-l", str(page)]
    if bbox:
        x0, y0, x1, y1 = bbox
        cmd += ["-r", "72", "-x", str(int(max(0, x0))), "-y", str(int(max(0, y0))),
                "-W", str(int(x1 - x0) + 1), "-H", str(int(y1 - y0) + 1)]
    cmd += [pdf, "-"]
    try:
        return _run(cmd, timeout).stdout.decode("utf-8", "ignore")
    except Exception:
        return ""


def _mu_lines(pdf, page, bbox=None):
    """Visual lines of one page in LOGICAL order (MuPDF gets Arabic/English runs and digits in the right order; pdftotext
    returns visual chunks). None when MuPDF is not available or fails, so the caller falls back to pdftotext."""
    try:
        import pymupdf
    except Exception:
        try:
            import fitz as pymupdf
        except Exception:
            return None
    try:
        doc = pymupdf.open(pdf)
        try:
            pg = doc[page - 1]
            clip = pymupdf.Rect(*bbox) if bbox else None
            d = pg.get_text("dict", clip=clip)
            lines = []
            for b in d.get("blocks", []):
                for l in b.get("lines", []):
                    t = "".join(sp.get("text", "") for sp in l.get("spans", []))
                    if t.strip():
                        lines.append((l["bbox"][1], l["bbox"][0], t))
        finally:
            doc.close()
        lines.sort(key=lambda x: (round(x[0] / 3), x[1]))
        txt = "\n".join(t for _y, _x, t in lines) + "\n"
        # MuPDF drops the space glyph between a run of one script and the next (Arabic|digits|Latin): put it back
        ar = "\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF"
        txt = re.sub(r"([%s])([A-Za-z0-9])" % ar, r"\1 \2", txt)
        txt = re.sub(r"([A-Za-z0-9])([%s])" % ar, r"\1 \2", txt)
        return txt
    except Exception:
        return None


def _page_lines_style(page, y0, y1):
    """Visual lines (top, bottom, size, bold) between y0 and y1 from pdfplumber chars."""
    chars = [c for c in page.chars if c["top"] >= y0 - 1 and c["bottom"] <= y1 + 1
             and c.get("text", "").strip()]
    lines = []
    for c in sorted(chars, key=lambda c: c["top"]):
        if lines and abs(lines[-1]["top"] - c["top"]) < max(3.0, c["size"] * 0.45):
            L = lines[-1]
            L["chars"].append(c)
            L["top"] = min(L["top"], c["top"])
            L["bottom"] = max(L["bottom"], c["bottom"])
        else:
            lines.append({"top": c["top"], "bottom": c["bottom"], "chars": [c]})
    out = []
    for L in lines:
        sizes = [round(c["size"], 1) for c in L["chars"]]
        size = max(set(sizes), key=sizes.count)
        nb = sum(1 for c in L["chars"] if any(w in c.get("fontname", "").lower() for w in ("bold", "black")))
        out.append({"top": L["top"], "bottom": L["bottom"], "size": size,
                    "bold": nb > 0.7 * len(L["chars"])})
    return out


def _script(s):
    """'ar' / 'en' when one script clearly dominates the letters of s, else None (mixed)."""
    ar = sum(1 for c in s if _AR_RE.match(c)); la = sum(1 for c in s if c.isascii() and c.isalpha())
    if ar + la < 3: return None
    if ar >= 0.85 * (ar + la): return "ar"
    if la >= 0.85 * (ar + la): return "en"
    return None

def _dir_flip(prev, line):
    """A wrapped paragraph keeps its language; a line that is purely Arabic after a purely English one (or the reverse) starts a new paragraph."""
    a, b = _script(prev[-120:]), _script(line)
    return bool(a and b and a != b)


def _segment_paragraphs(raw, styles, body_size):
    """pdftotext output of one segment -> [(text, kind)], kind in h1/h2/p."""
    lines = raw.split("\n")
    ne = [l for l in lines if _clean(l)]
    use_style = bool(styles) and len(styles) == len(ne)
    maxlen = max([len(_clean(l)) for l in ne] or [1])
    leading = None
    if use_style and len(styles) > 2:
        gaps = sorted(styles[i + 1]["top"] - styles[i]["top"] for i in range(len(styles) - 1))
        leading = gaps[len(gaps) // 4]
    paras, cur, si = [], None, 0
    prev_top = None
    pending_break = False
    for l in lines:
        t = _clean(l)
        if not t:
            pending_break = True
            continue
        st = styles[si] if use_style else None
        si += 1
        kind = "p"
        if st and body_size and st["size"] >= body_size * 1.5:
            kind = "h1"
        elif st and body_size and (st["size"] >= body_size * 1.18 or
                                   (st["bold"] and len(t) < 90 and t[-1] not in _TERMINAL)):
            kind = "h2"
        new = cur is None or pending_break or kind != "p" or cur["kind"] != "p"
        if not new and _BULLET_RE.match(t):
            new = True
        if not new and _dir_flip(cur["text"], t):
            new = True
        if not new and st and leading and prev_top is not None and st["top"] - prev_top > leading * 1.3:
            new = True
        if not new and cur["text"][-1] in _TERMINAL and cur["lastlen"] < 0.72 * maxlen:
            new = True
        if new:
            cur = {"text": t, "kind": kind, "lastlen": len(t)}
            paras.append(cur)
        else:
            joiner = " "
            if (cur["text"].endswith("-") and len(cur["text"]) > 2 and cur["text"][-2].isalpha()
                    and t[:1].islower() and not _AR_RE.match(t[:1])):
                cur["text"] = cur["text"][:-1]
                joiner = ""
            cur["text"] += joiner + t
            cur["lastlen"] = len(t)
        pending_break = False
        if st:
            prev_top = st["top"]
    return [(p["text"], p["kind"]) for p in paras]


def _extract_page(pdf, plumber_page, pno):
    """Blocks of one page: ('p'|'h1'|'h2', text) or ('table', rows)."""
    H = float(plumber_page.height)
    W = float(plumber_page.width)
    blocks, tables = [], []
    try:
        for t in plumber_page.find_tables():
            if len(t.rows) >= 2 and max(len(r.cells) for r in t.rows) >= 2:
                tables.append(t)
    except Exception:
        tables = []
    tables.sort(key=lambda t: t.bbox[1])
    sizes = [round(c["size"], 1) for c in plumber_page.chars if c.get("text", "").strip()]
    body = max(set(sizes), key=sizes.count) if sizes else 0
    y = 0.0
    segs = []
    for t in tables:
        _, top, _, bottom = t.bbox
        if top - y > 2:
            segs.append(("text", y, top - 0.5))
        segs.append(("table", t))
        y = bottom + 0.5
    if H - y > 2:
        segs.append(("text", y, H))
    for seg in segs:
        if seg[0] == "text":
            _, y0, y1 = seg
            raw = _pdftotext(pdf, pno, (0, y0, W, y1)) if tables else _pdftotext(pdf, pno)
            if not _clean(raw):
                continue
            if _AR_RE.search(raw):          # Arabic or mixed text: take the lines in logical order from MuPDF
                mu = _mu_lines(pdf, pno, (0, y0, W, y1) if tables else None)
                if mu and _clean(mu):
                    raw = mu
            styles = _page_lines_style(plumber_page, y0, y1)
            for text, kind in _segment_paragraphs(raw, styles, body):
                blocks.append((kind, text))
        else:
            rows_out = []
            for r in seg[1].rows:
                row = []
                for cb in r.cells:
                    if cb is None:
                        row.append("")
                        continue
                    txt = _clean(_pdftotext(pdf, pno, cb))
                    row.append(re.sub(r"\s*\n\s*", " ", txt))
                rows_out.append(row)
            rows_out = [r for r in rows_out if any(c for c in r)]
            if rows_out:
                if _is_rtl(" ".join(c for r in rows_out for c in r)):
                    rows_out = [list(reversed(r)) for r in rows_out]
                blocks.append(("table", rows_out))
    return blocks


def _merge_across_pages(pages_blocks):
    """Join a paragraph cut by a page break with the next page's first paragraph."""
    flat = []
    for blocks in pages_blocks:
        first = True
        for kind, val in blocks:
            if first and flat and kind == "p" and flat[-1][0] == "p":
                prev = flat[-1][1]
                if prev and prev[-1] not in _TERMINAL and not _BULLET_RE.match(val):
                    flat[-1] = ("p", prev + " " + val)
                    first = False
                    continue
            first = False
            flat.append((kind, val))
    return flat


def _build_docx(blocks, out_path, rtl_default):
    doc = _new_doc(rtl_default)
    for kind, val in blocks:
        if kind == "table":
            _add_table(doc, val, _ar_ratio(" ".join(c for r in val for c in r)) >= 0.4)
        elif kind == "h1":
            _add_para(doc, val, size=20 if _is_rtl(val) else 18, bold=True, space_after=10)
        elif kind == "h2":
            _add_para(doc, val, size=16 if _is_rtl(val) else 13.5, bold=True, space_after=8)
        else:
            _add_para(doc, val)
    doc.save(out_path)


def _blocks_text(blocks):
    out = []
    for k, v in blocks:
        if k == "table":
            out.extend(" ".join(r) for r in v)
        else:
            out.append(v)
    return "\n".join(out)


def _docx_all_text(path):
    """Every w:t in the docx (also text boxes/frames that python-docx skips)."""
    try:
        with zipfile.ZipFile(path) as z:
            x = z.read("word/document.xml").decode("utf-8", "ignore")
        return " ".join(re.findall(r"<w:t(?: [^>]*)?>([^<]*)</w:t>", x))
    except Exception:
        return ""


def _words(s):
    return re.findall(r"\w+", unicodedata.normalize("NFKC", s).lower())


# ----------------------------------------------------------------- OCR
def _render_png(pdf, page, dpi=110):
    tmp = tempfile.mkdtemp(prefix="ocr_")
    try:
        _run(["pdftoppm", "-r", str(dpi), "-png", "-f", str(page), "-l", str(page), pdf,
              os.path.join(tmp, "p")], 90)
        files = sorted(f for f in os.listdir(tmp) if f.endswith(".png"))
        if not files:
            return None
        with open(os.path.join(tmp, files[0]), "rb") as f:
            return f.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


_OCR_PROMPT = (
    "انسخ كل النص الظاهر في هذه الصورة كما هو حرفيا، بنفس لغته وترتيب قراءته الصحيح. "
    "لا تترجم ولا تلخص ولا تصحح ولا تضف أي شيء من عندك. "
    "افصل الفقرات بسطر فارغ. إذا وجد جدول فاكتب كل صف في سطر واحد وافصل الخلايا بالرمز | "
    "(بنفس ترتيب الأعمدة من بداية القراءة). "
    "إذا كانت الصفحة فارغة أو لا يمكن قراءتها اكتب: [صفحة غير مقروءة]. "
    "أخرج النص فقط بلا أي مقدمة ولا علامات ماركداون ولا نجوم."
)


def _ocr_page(pdf, page, deadline):
    png = _render_png(pdf, page)
    if not png:
        return None
    for attempt in range(3):
        if time.time() > deadline:
            break
        try:
            txt = llm.ask(_OCR_PROMPT, media=("image/png", png), temperature=0.1, timeout=90, fc="convert:ocr")
            if txt and txt.strip():
                return re.sub(r"[*`]{1,3}", "", txt).strip()
            time.sleep(2)
        except llm.CapacityError: raise   # no capacity: keep the request and come back, never fail it
        except llm.LLMError:
            time.sleep(4 * (attempt + 1))
        except Exception:
            time.sleep(3)
    return None


def _ocr_text_to_blocks(txt):
    """OCR plain text -> blocks; lines containing '|' become table rows."""
    blocks = []
    for para in re.split(r"\n\s*\n", txt.strip()):
        cur = []
        for l in (x.strip() for x in para.split("\n")):
            if not l:
                continue
            if "|" in l:
                if cur:
                    blocks.append(("p", " ".join(cur)))
                    cur = []
                blocks.append(("table", [[c.strip() for c in l.strip("|").split("|")]]))
            else:
                cur.append(l)
        if cur:
            blocks.append(("p", " ".join(cur)))
    merged = []
    for b in blocks:
        if b[0] == "table" and merged and merged[-1][0] == "table":
            merged[-1] = ("table", merged[-1][1] + b[1])
        else:
            merged.append(b)
    # a lone one-row "table" is more likely a stray bar char: keep as text
    out = []
    for b in merged:
        if b[0] == "table" and len(b[1]) < 2:
            out.append(("p", " ".join(b[1][0])))
        else:
            out.append(b)
    return out


# ------------------------------------------------------------ pdf -> word
def _layout_page(pdf, page, deadline):
    """One scanned page -> ocr_layout doc (alignment, bold, tables, stamps kept), or None."""
    import ocr_layout
    png = _render_png(pdf, page, dpi=130)
    if not png: return None
    for attempt in range(3):
        if time.time() > deadline: break
        try:
            d = ocr_layout.extract(png, "image/png")
            if d and d.get("blocks"): return d
        except Exception:
            pass
        time.sleep(3 * (attempt + 1))
    return None


def _layout_scanned(pdf_path, low, deadline, progress, res):
    """Scanned PDF: every page goes through the layout reader; pages stay pages (pagebreak between them). None if nothing could be read."""
    import ocr_layout
    todo = low[:MAX_SCAN_PAGES]
    docs = {}
    done = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {p: ex.submit(_layout_page, pdf_path, p, deadline) for p in todo}
        for p in todo:
            docs[p] = futs[p].result(); done += 1
            _safe(progress, f"@w {done}/{len(todo)}")
    ok = [p for p in todo if docs.get(p)]
    if not ok: return None
    failed = [p for p in todo if not docs.get(p)]
    seq = []
    for p in range(1, res["pages"] + 1):
        if p in docs and docs[p]: seq.append(docs[p])
        elif p in docs: seq.append(ocr_layout.parse_doc({"blocks": [{"type": "note", "text": f"[تعذرت قراءة الصفحة {p} لانشغال الخدمة، أعد المحاولة لاحقا]"}]}))
        elif p in low: seq.append(ocr_layout.parse_doc({"blocks": [{"type": "note", "text": f"[لم تتم قراءة الصفحة {p}: تجاوزت حد الصفحات الممسوحة]"}]}))
    res["failed_ocr"] = failed; res["ocr_pages"] = len(ok)
    return ocr_layout.merge_pages(seq)


def _extract_pdf(pdf_path, progress, deadline, allow_ocr=True):
    import pdfplumber
    res = {"blocks": [], "pages": 0, "mode": "text", "notes": [], "ocr_pages": 0, "failed_ocr": []}
    pages = _pdf_pages(pdf_path)
    res["pages"] = pages
    per_page, low = {}, []
    limit = min(pages, MAX_TEXT_PAGES)
    if pages > MAX_TEXT_PAGES:
        res["notes"].append(f"الملف كبير ({pages} صفحة)، حوّلت أول {MAX_TEXT_PAGES} صفحة فقط.")
    with pdfplumber.open(pdf_path) as pdf:
        for i in range(1, limit + 1):
            if time.time() > deadline:
                res["notes"].append(f"توقفت عند الصفحة {i - 1} لأن الوقت المخصص انتهى.")
                limit = i - 1
                break
            try:
                blocks = _extract_page(pdf_path, pdf.pages[i - 1], i)
            except Exception:
                blocks = []
                res["notes"].append(f"تعذر تحليل بنية الصفحة {i} فاستخدمت النص الخام.")
                raw = _clean(_pdftotext(pdf_path, i))
                if raw:
                    blocks = [("p", p) for p in re.split(r"\n\s*\n", raw)]
            per_page[i] = blocks
            if len(re.sub(r"\s", "", _blocks_text(blocks))) < 25:
                low.append(i)
            _safe(progress, f"@w {i}/{limit}")
    n_low = len(low)
    scanned_doc = limit > 0 and n_low >= max(1, int(0.8 * limit))
    if n_low and allow_ocr and scanned_doc:
        try:
            _safe(progress, "🔍 جاري قراءة الصفحات الممسوحة مع الحفاظ على التنسيق...")
            lay = _layout_scanned(pdf_path, low, deadline, progress, res)
        except Exception:
            lay = None
        if lay:
            import ocr_layout
            res["mode"] = "scanned"; res["layout"] = lay
            res["notes"].append("الملف ممسوح ضوئيا (صور بلا نص قابل للنسخ)، فقرأت كل صفحة بالذكاء الاصطناعي وحافظت على ترتيب السطور والجداول والمحاذاة وكل صفحة في صفحتها. "
                                "راجع علامات [؟] لأنها أماكن مش واضحة، خصوصا الأرقام والأسماء.")
            if res["failed_ocr"]: res["notes"].append("تعذرت قراءة الصفحات: " + "، ".join(map(str, res["failed_ocr"])) + ".")
            res["blocks"] = [("p", ocr_layout.to_text(lay))]
            return res
    if n_low and allow_ocr:
        if scanned_doc:
            res["mode"] = "scanned"
            res["notes"].append("الملف يبدو ممسوحا ضوئيا (صور بلا نص قابل للنسخ)، فقرأته آليا بالذكاء "
                                "الاصطناعي وقد تظهر أخطاء إملائية بسيطة، راجع النص.")
        else:
            res["mode"] = "mixed"
            res["notes"].append(f"{n_low} صفحة بلا نص قابل للنسخ (صور) فتمت قراءتها آليا.")
        todo = low[:MAX_OCR_PAGES]
        if len(low) > MAX_OCR_PAGES:
            res["notes"].append(f"القراءة الآلية تمت لأول {MAX_OCR_PAGES} صفحة ممسوحة فقط من أصل {len(low)}.")
            for p in low[MAX_OCR_PAGES:]:
                per_page[p] = [("p", f"[لم تتم قراءة الصفحة {p}: تجاوزت حد الصفحات الممسوحة]")]
        _safe(progress, "🔍 جاري قراءة الصفحات الممسوحة بالذكاء الاصطناعي...")
        done = 0
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {p: ex.submit(_ocr_page, pdf_path, p, deadline) for p in todo}
            for p in todo:
                txt = futs[p].result()
                done += 1
                _safe(progress, f"@w {done}/{len(todo)}")
                if txt is None:
                    res["failed_ocr"].append(p)
                    per_page[p] = [("p", f"[تعذرت قراءة الصفحة {p} لانشغال الخدمة، أعد المحاولة لاحقا]")]
                else:
                    per_page[p] = _ocr_text_to_blocks(txt) or [("p", "[صفحة فارغة]")]
        res["ocr_pages"] = len(todo) - len(res["failed_ocr"])
        if res["failed_ocr"]:
            res["notes"].append("تعذرت قراءة الصفحات: " + "، ".join(map(str, res["failed_ocr"])) + ".")
    elif n_low:
        res["notes"].append(f"{n_low} صفحة بلا نص قابل للنسخ.")
    res["blocks"] = _merge_across_pages([per_page.get(i, []) for i in range(1, limit + 1)])
    return res


def _lo_pdf_import(pdf_path, workdir):
    d = _ensure_dir(os.path.join(workdir, "_lo_import"))
    src = os.path.join(d, "in.pdf")
    shutil.copy(pdf_path, src)
    keep = None
    try:
        _soffice(["--infilter=writer_pdf_import", "--convert-to", "docx:MS Word 2007 XML",
                  "--outdir", d, src], 150)
        out = os.path.join(d, "in.docx")
        if os.path.exists(out) and os.path.getsize(out) > 2000:
            keep = os.path.join(workdir, "_lo_result.docx")
            shutil.copy(out, keep)
    except Exception:
        keep = None
    shutil.rmtree(d, ignore_errors=True)
    return keep


def _compare(src_text, mine_path, lo_path):
    from collections import Counter
    src_w = _words(src_text)
    if not src_w:
        return {"pick": "mine", "note": ""}
    sc = Counter(src_w)

    def cov(path):
        w = Counter(_words(_docx_all_text(path)))
        hit = sum(min(n, w.get(k, 0)) for k, n in sc.items())
        extra = sum(max(0, n - sc.get(k, 0)) for k, n in w.items())
        return hit / len(src_w), extra / len(src_w)
    cm, _ = cov(mine_path)
    cl, el = cov(lo_path)
    pick = "lo" if (cl > cm + 0.05 and el < 0.25) else "mine"
    note = (f"مقارنة الطريقتين (نسبة تطابق كلمات النص الأصلي): الاستخراج النصي {int(cm * 100)}%، "
            f"استيراد LibreOffice {int(cl * 100)}%، فاعتمدت "
            + ("استيراد LibreOffice." if pick == "lo" else "الاستخراج النصي."))
    return {"pick": pick, "note": note}


def pdf_to_word(pdf_path, workdir, progress=lambda msg: None):
    t0 = time.time()
    deadline = t0 + DEADLINE_SECONDS
    _ensure_dir(workdir)
    notes = []
    try:
        if not os.path.exists(pdf_path):
            return {"files": [], "text": "لم أجد الملف.", "notes": "الملف غير موجود."}
        pages = _pdf_pages(pdf_path)
        if pages == 0:
            return {"files": [], "text": "تعذرت قراءة ملف PDF، قد يكون تالفا أو محميا بكلمة مرور.",
                    "notes": "pdfinfo لم يستطع قراءة الملف."}
        _safe(progress, "📄 جاري قراءة ملف PDF...")
        res = _extract_pdf(pdf_path, progress, deadline)
        notes.extend(res["notes"])
        blocks = res["blocks"]
        text_all = _blocks_text(blocks)
        if len(re.sub(r"\s", "", text_all)) < 10:
            return {"files": [], "text": "لم أستطع استخراج نص من هذا الملف.",
                    "notes": " ".join(notes) or "لا يوجد نص."}
        stem = _stem(pdf_path)
        final = os.path.join(workdir, stem + ".docx")
        mine = os.path.join(workdir, "_mine.docx")
        _safe(progress, "📝 جاري بناء ملف Word...")
        if res.get("layout"):
            import ocr_layout
            ocr_layout.to_docx(res["layout"], mine)
        else:
            _build_docx(blocks, mine, _ar_ratio(text_all) >= 0.4)
        chosen, engine = mine, "الاستخراج النصي"
        if res["mode"] != "text":
            engine = "قراءة آلية بالذكاء الاصطناعي للصفحات الممسوحة"
        if res["mode"] == "text" and pages <= 40 and time.time() < deadline - 120:
            _safe(progress, "⚖️ جاري مقارنة طريقتين للتحويل واختيار الأفضل...")
            lo_path = _lo_pdf_import(pdf_path, workdir)
            if lo_path:
                try:
                    v = _compare(text_all, mine, lo_path)
                    if v["pick"] == "lo":
                        chosen, engine = lo_path, "استيراد LibreOffice (يحافظ على التخطيط)"
                    notes.append(v["note"])
                except Exception:
                    notes.append("تعذرت المقارنة بين الطريقتين فاعتمدت الاستخراج النصي.")
            else:
                notes.append("استيراد LibreOffice لم ينجح فاعتمدت الاستخراج النصي.")
        shutil.copy(chosen, final)
        for f in ("_mine.docx", "_lo_result.docx"):
            try:
                os.remove(os.path.join(workdir, f))
            except OSError:
                pass
        if len(_words(_docx_text(final))) < 3:
            notes.append("تحذير: الملف الناتج يكاد يخلو من النص.")
        notes.append("التحويل الآلي قد يغير التنسيق في الملفات المعقدة (أعمدة متعددة، معادلات)، والصور والرسوم "
                     "لا تُنقل في طريقة الاستخراج النصي. راجع الملف قبل الاعتماد عليه.")
        n_tables = sum(1 for k, _ in blocks if k == "table")
        lines = [f"✅ تم تحويل الملف إلى Word ({pages} صفحة).", f"الطريقة: {engine}."]
        if n_tables and chosen == mine:
            lines.append(f"عدد الجداول المنقولة: {n_tables}.")
        if res["mode"] == "scanned":
            lines.append("⚠️ الملف ممسوح ضوئيا، النص مقروء آليا وقد يحتوي أخطاء، راجعه.")
        lines.append(f"استغرق التحويل {int(time.time() - t0)} ثانية.")
        _safe(progress, "✅ اكتمل التحويل")
        out = {"files": [{"path": final, "caption": "Word"}],
               "text": "\n".join(lines)[:3500], "notes": "\n".join(notes)}
        if res.get("layout"): out["layout_doc"] = res["layout"]
        return out
    except Exception as e:
        return {"files": [], "text": "حدث خطأ أثناء التحويل، لم يكتمل الملف.",
                "notes": f"خطأ داخلي: {type(e).__name__}: {str(e)[:200]}. " + " ".join(notes)}


# ------------------------------------------------------------ word -> pdf
def _docx_fonts(path):
    fonts = set()
    try:
        with zipfile.ZipFile(path) as z:
            for n in ("word/document.xml", "word/styles.xml"):
                if n in z.namelist():
                    x = z.read(n).decode("utf-8", "ignore")
                    fonts.update(re.findall(r'w:(?:ascii|hAnsi|cs)="([^"]+)"', x))
    except Exception:
        pass
    return fonts


def _font_available(name):
    try:
        out = _run(["fc-match", "-f", "%{family}", name], 15).stdout.decode("utf-8", "ignore")
        return name.lower() in [f.strip().lower() for f in out.split(",")]
    except Exception:
        return True


def word_to_pdf(docx_path, workdir, progress=lambda msg: None):
    _ensure_dir(workdir)
    notes = []
    try:
        if not os.path.exists(docx_path):
            return {"files": [], "text": "لم أجد الملف.", "notes": "الملف غير موجود."}
        ext = os.path.splitext(docx_path)[1].lower()
        if ext not in (".docx", ".doc", ".odt", ".rtf", ".txt"):
            return {"files": [], "text": "هذا النوع غير مدعوم، أرسل ملف Word (docx أو doc).",
                    "notes": f"الامتداد {ext} غير مدعوم."}
        if os.path.getsize(docx_path) == 0:
            return {"files": [], "text": "الملف فارغ.", "notes": "حجم الملف صفر."}
        if ext == ".docx" and not zipfile.is_zipfile(docx_path):
            return {"files": [], "text": "ملف Word تالف أو غير صالح.", "notes": "الملف ليس docx صالحا."}
        stem = _stem(docx_path)
        work = _ensure_dir(os.path.join(workdir, "_w2p"))
        src = os.path.join(work, "input" + ext)
        shutil.copy(docx_path, src)
        out = os.path.join(work, "input.pdf")
        _safe(progress, "📄 جاري تحويل Word إلى PDF...")
        r = _soffice(["--convert-to", "pdf", "--outdir", work, src], 180)
        if not os.path.exists(out):
            _safe(progress, "🔁 إعادة المحاولة...")
            r = _soffice(["--convert-to", "pdf", "--outdir", work, src], 180)
        if not os.path.exists(out) or os.path.getsize(out) < 500:
            err = (r.stderr or b"").decode("utf-8", "ignore")[:150]
            return {"files": [], "text": "تعذر تحويل الملف إلى PDF.", "notes": "فشل LibreOffice. " + err}
        final = os.path.join(workdir, stem + ".pdf")
        shutil.move(out, final)
        shutil.rmtree(work, ignore_errors=True)
        pages = _pdf_pages(final)
        if pages < 1:
            return {"files": [], "text": "تعذر التحقق من ملف PDF الناتج.", "notes": "pdfinfo فشل."}
        sample = _clean(_run(["pdftotext", "-f", "1", "-l", "1", final, "-"], 30).stdout.decode("utf-8", "ignore"))
        if not sample:
            notes.append("الصفحة الأولى بلا نص قابل للنسخ (قد تحتوي صورا فقط).")
        if ext == ".docx":
            missing = [f for f in _docx_fonts(docx_path) if not _font_available(f)]
            if missing:
                notes.append("خطوط غير متوفرة على الخادم استُبدلت بخطوط قريبة، فقد يختلف الشكل قليلا عن Word: "
                             + "، ".join(sorted(missing)[:5]) + ".")
        size_kb = max(1, os.path.getsize(final) // 1024)
        _safe(progress, "✅ اكتمل التحويل")
        return {"files": [{"path": final, "caption": "PDF"}],
                "text": f"✅ تم تحويل الملف إلى PDF.\nعدد الصفحات: {pages}\nالحجم: {size_kb} ك.ب",
                "notes": "\n".join(notes)}
    except subprocess.TimeoutExpired:
        return {"files": [], "text": "استغرق التحويل وقتا طويلا وتوقف، جرب ملفا أصغر.",
                "notes": "انتهت مهلة LibreOffice."}
    except Exception as e:
        return {"files": [], "text": "حدث خطأ أثناء التحويل.",
                "notes": f"خطأ داخلي: {type(e).__name__}: {str(e)[:200]}"}


# -------------------------------------------------------------- summarise
def _read_text_file(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "cp1256", "cp1252"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", "ignore")


def _pptx_text(path):
    from pptx import Presentation
    out = []
    for i, slide in enumerate(Presentation(path).slides, 1):
        parts = []
        for sh in slide.shapes:
            if getattr(sh, "has_text_frame", False) and sh.has_text_frame:
                t = sh.text_frame.text.strip()
                if t:
                    parts.append(t)
            if getattr(sh, "has_table", False) and sh.has_table:
                for row in sh.table.rows:
                    parts.append(" | ".join(c.text.strip() for c in row.cells))
        if parts:
            out.append(f"[شريحة {i}]\n" + "\n".join(parts))
    return "\n\n".join(out)


def _clean_long(t):
    t = _BIDI_CTRL.sub("", t or "").replace("\r", "")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _load_source(src, progress, deadline, notes):
    if src.get("text"):
        return _clean_long(src["text"])
    path = src.get("path")
    if not path or not os.path.exists(path):
        raise ValueError("لا يوجد مصدر")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        res = _extract_pdf(path, progress, deadline)
        notes.extend(res["notes"])
        return _clean_long(_blocks_text(res["blocks"]))
    if ext == ".docx":
        return _clean_long(_docx_text(path))
    if ext == ".pptx":
        return _clean_long(_pptx_text(path))
    if ext in (".txt", ".md", ".csv"):
        return _clean_long(_read_text_file(path))
    tmp = tempfile.mkdtemp(prefix="sum_")
    try:
        cp = os.path.join(tmp, "in" + ext)
        shutil.copy(path, cp)
        _soffice(["--convert-to", "docx", "--outdir", tmp, cp], 150)
        out = os.path.join(tmp, "in.docx")
        if os.path.exists(out):
            return _clean_long(_docx_text(out))
        raise ValueError("نوع الملف غير مدعوم")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _chunks(text, size=CHUNK_CHARS):
    paras = [p for p in re.split(r"\n+", text) if p.strip()]
    out, cur, n = [], [], 0
    for p in paras:
        while len(p) > size:
            cut = p.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            if cur:
                out.append("\n".join(cur))
                cur, n = [], 0
            out.append(p[:cut])
            p = p[cut:].lstrip()
        if n + len(p) > size and cur:
            out.append("\n".join(cur))
            cur, n = [], 0
        cur.append(p)
        n += len(p) + 1
    if cur:
        out.append("\n".join(cur))
    return out


_LEN = {
    "short": {"bullets": "من 5 إلى 7 نقاط", "n": 7, "name": "قصير"},
    "medium": {"bullets": "من 10 إلى 14 نقطة", "n": 14, "name": "متوسط"},
    "long": {"bullets": "من 18 إلى 26 نقطة مجمعة تحت عناوين فرعية قصيرة (كل عنوان في سطر يبدأ بـ # )",
             "n": 26, "name": "مفصل"},
}

_SYS = ("أنت مساعد أكاديمي دقيق جدا. تلخص فقط ما ورد صراحة في النص المعطى. "
        "ممنوع إضافة أي معلومة أو رقم أو اسم أو تاريخ أو مرجع أو رابط أو استنتاج من خارج النص. "
        "إذا كان النص غير واضح فلا تخمن. اكتب نصا عاديا بلا نجوم ولا ماركداون.")


def _lang_rule(lang):
    if lang == "en":
        return "اكتب الملخص بالإنجليزية الواضحة."
    return ("اكتب الملخص بالعربية الفصحى المبسطة. المصطلحات الأجنبية التقنية اكتبها كما وردت "
            "بين قوسين مرة واحدة بعد ترجمتها. الأرقام والأسماء كما وردت في النص تماما.")


def _ask_retry(prompt, deadline, tries=3):
    for i in range(tries):
        if time.time() > deadline:
            break
        try:
            r = llm.ask(prompt, system=_SYS, temperature=0.3, timeout=90, fc="convert")
            if r and r.strip():
                return r.strip()
        except llm.CapacityError: raise   # no capacity: keep the request and come back, never fail it
        except llm.LLMError:
            time.sleep(5 * (i + 1))
        except Exception:
            time.sleep(3)
    return None


def _strip_md(s):
    s = re.sub(r"\*\*|__|`", "", s)
    s = re.sub(r"(?m)^\s*\*\s+", "- ", s)
    return s.replace("*", "")


def _parse_bullets(s):
    """-> list of ('h', text) / ('b', text)."""
    items = []
    for line in _strip_md(s).split("\n"):
        l = line.strip()
        if not l:
            continue
        if l.startswith("#"):
            items.append(("h", l.lstrip("# ").strip().rstrip(":")))
            continue
        if re.match(r"^\[?(الجزء|Part) ?\d+\]?$", l):
            continue
        m = re.match(r"^(?:[-•●▪◦–—]\s*)+(.*)$", l) or re.match(r"^(?:\d{1,2}[.)]|[٠-٩]{1,2}[.)])\s*(.*)$", l)
        if m:
            if m.group(1).strip() and not re.match(r"^\[?(الجزء|Part) ?\d+\]?$", m.group(1).strip()):
                items.append(("b", m.group(1).strip()))
        elif items and items[-1][0] == "b":
            items[-1] = ("b", items[-1][1] + " " + l)
        else:
            items.append(("b", l))
    return items


_DIGIT_MAP = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _norm_nums(s):
    s = s.translate(_DIGIT_MAP)
    s = re.sub(r"(?<=\d)[,٬،](?=\d{3}\b)", "", s)
    s = s.replace("٫", ".")
    return re.findall(r"\d+(?:\.\d+)?", s)


def _unverified_numbers(items, source):
    src = set(_norm_nums(source))
    bad = set()
    for k, t in items:
        if k == "b":
            for n in _norm_nums(t):
                if n not in src:
                    bad.add(n)
    return sorted(bad)


def _map_prompt(chunk, lang, nb, idx, total):
    return (f"هذا الجزء رقم {idx} من {total} من ملف. استخرج أهم الأفكار والحقائق فيه في نقاط واضحة "
            f"(حتى {nb} نقطة)، كل نقطة في سطر يبدأ بـ - وتتضمن فقط ما ورد صراحة في النص، مع الاحتفاظ "
            f"بالأرقام والأسماء والمصطلحات كما هي. إن كان الجزء بلا مضمون (فهرس أو ترقيم) اكتب: - لا يوجد مضمون.\n"
            f"{_lang_rule(lang)}\n\nالنص:\n<<<\n{chunk}\n>>>")


def _final_prompt(material, lang, length, from_partials):
    kind = ("هذه ملخصات جزئية لأجزاء متتالية من ملف واحد. ادمجها في ملخص واحد متماسك دون تكرار"
            if from_partials else "لخص نص الملف التالي")
    return (f"{kind}، في {_LEN[length]['bullets']}. كل نقطة في سطر يبدأ بـ - . رتب النقاط حسب ترتيب ورودها "
            f"في الملف، واحتفظ بالأرقام والأسماء كما وردت ولا تضف أي شيء غير موجود في المادة. "
            f"لا تكتب مقدمة ولا خاتمة.\n{_lang_rule(lang)}\n\nالمادة:\n<<<\n{material}\n>>>")


def summarize(src, length="medium", lang="ar", workdir=".", progress=lambda msg: None):
    t0 = time.time()
    deadline = t0 + DEADLINE_SECONDS
    _ensure_dir(workdir)
    notes = []
    length = length if length in _LEN else "medium"
    lang = "en" if lang == "en" else "ar"
    src = src or {}
    try:
        _safe(progress, "📖 جاري قراءة الملف...")
        try:
            text = _load_source(src, progress, deadline, notes)
        except Exception as e:
            return {"files": [], "text": "تعذرت قراءة الملف، تأكد أنه PDF أو Word أو PowerPoint أو نص.",
                    "notes": f"{type(e).__name__}: {str(e)[:150]}"}
        if len(re.sub(r"\s", "", text)) < 80:
            return {"files": [], "text": "النص في الملف قليل جدا ولا يكفي للتلخيص.",
                    "notes": " ".join(notes)}
        chunks = _chunks(text)
        if len(chunks) > MAX_CHUNKS:
            notes.append(f"الملف طويل جدا ({len(text)} حرف)، لخصت أول {MAX_CHUNKS * CHUNK_CHARS // 1000} ألف حرف تقريبا.")
            chunks = chunks[:MAX_CHUNKS]
        total = len(chunks)
        spec = _LEN[length]
        _safe(progress, "🧠 جاري التلخيص...")
        busy = {"files": [], "text": "الخدمة مشغولة الآن ولم أستطع التلخيص، أعد المحاولة بعد قليل.",
                "notes": "فشلت كل النماذج (LLMError)."}
        if total == 1:
            res = _ask_retry(_final_prompt(chunks[0], lang, length, False), deadline)
            if res is None:
                return busy
            items = _parse_bullets(res)
            _safe(progress, "@w 1/1")
        else:
            per = 6 if total > 6 else 10
            partials = [None] * total
            with ThreadPoolExecutor(max_workers=3) as ex:
                futs = [ex.submit(_ask_retry, _map_prompt(chunks[i], lang, per, i + 1, total), deadline)
                        for i in range(total)]
                for i, f in enumerate(futs):
                    partials[i] = f.result()
                    _safe(progress, f"@w {i + 1}/{total}")
            ok = [p for p in partials if p]
            if not ok:
                return busy
            if len(ok) < total:
                miss = [str(i + 1) for i, p in enumerate(partials) if not p]
                notes.append(f"تعذر تلخيص الأجزاء رقم {'، '.join(miss)} من {total} لانشغال الخدمة، فالملخص لا يغطيها.")
            material = "\n\n".join(f"[الجزء {i + 1}]\n{p}" for i, p in enumerate(partials) if p)
            while len(material) > 24000 and time.time() < deadline:
                red = [r for r in (_ask_retry(_map_prompt(g, lang, 10, 1, 1), deadline)
                                   for g in _chunks(material, 12000)) if r]
                if not red or len("\n\n".join(red)) >= len(material):
                    material = material[:24000]
                    notes.append("اختصرت الملخصات الوسيطة لضيق الوقت.")
                    break
                material = "\n\n".join(red)
            _safe(progress, "🧩 جاري دمج الملخص النهائي...")
            res = _ask_retry(_final_prompt(material, lang, length, True), deadline)
            if res is None:
                notes.append("تعذر الدمج النهائي فعرضت الملخصات الجزئية كما هي.")
                items = [x for p in ok for x in _parse_bullets(p)]
            else:
                items = _parse_bullets(res)
        items = [(k, v) for k, v in items if v.strip("-• ") and "لا يوجد مضمون" not in v]
        if not any(k == "b" for k, _ in items):
            return {"files": [], "text": "لم أحصل على ملخص صالح، أعد المحاولة.", "notes": " ".join(notes)}
        bad = _unverified_numbers(items, text)
        if bad:
            notes.append("أرقام في الملخص لم أجدها حرفيا في الملف (قد تكون مكتوبة بالحروف أو محسوبة)، تحقق منها: "
                         + "، ".join(bad[:10]) + ".")
        notes.append("الملخص مولد بالذكاء الاصطناعي من نص الملف فقط؛ راجع النقاط المهمة قبل الاعتماد عليها.")

        title = f"📝 ملخص الملف ({spec['name']})"
        lines = [title, ""] + [(f"▪️ {v}" if k == "h" else f"• {v}") for k, v in items]
        chat = "\n".join(lines)
        if len(chat) > 3400:
            keep, n = [], 0
            for l in lines:
                if n + len(l) + 1 > 3250:
                    break
                keep.append(l)
                n += len(l) + 1
            chat = "\n".join(keep) + "\n\n… باقي الملخص في ملف Word المرفق."
        name = "ملخص_" + _stem(src["path"]) if src.get("path") else "ملخص"
        path = os.path.join(workdir, name + ".docx")
        rtl = lang == "ar"
        doc = _new_doc(rtl)
        head = "ملخص الملف" + (f": {_stem(src['path'])}" if src.get("path") else "")
        _add_para(doc, head, rtl=True, size=20, bold=True, space_after=10)
        _add_para(doc, f"النوع: {spec['name']}", rtl=True, size=12, space_after=10)
        for k, v in items:
            if k == "h":
                _add_para(doc, v, rtl=rtl, size=16 if rtl else 13.5, bold=True, space_after=6)
            else:
                _add_para(doc, "• " + v, rtl=rtl)
        _add_para(doc, "ملاحظة: الملخص مولد آليا من نص الملف فقط، راجع النقاط المهمة.",
                  rtl=True, size=11, space_after=4)
        doc.save(path)
        _safe(progress, "✅ اكتمل التلخيص")
        return {"files": [{"path": path, "caption": "Word"}], "text": chat[:3500],
                "notes": "\n".join(notes)}
    except Exception as e:
        return {"files": [], "text": "حدث خطأ أثناء التلخيص.",
                "notes": f"خطأ داخلي: {type(e).__name__}: {str(e)[:200]} " + " ".join(notes)}
