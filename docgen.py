import subprocess, os, tempfile, re
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

FONT = "Times New Roman"
def _fontconf():
    # make the PDF render use Liberation Serif (metric-compatible with Times New Roman) and Amiri/Noto Naskh for Arabic glyphs
    try:
        cd = os.path.expanduser("~/.config/fontconfig"); os.makedirs(cd, exist_ok=True)
        open(os.path.join(cd, "fonts.conf"), "w").write("""<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>
<alias binding="same"><family>Times New Roman</family><prefer><family>Liberation Serif</family><family>Amiri</family><family>Noto Naskh Arabic</family></prefer></alias></fontconfig>""")
        subprocess.run(["fc-cache", "-f"], capture_output=True, timeout=60)
    except Exception: pass
_fontconf()
_EN = [False]
def _rtl(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
    if _EN[0]:
        p.alignment = align   # English: physical alignment, no bidi
        return
    pPr = p._p.get_or_add_pPr()
    b = OxmlElement("w:bidi"); pPr.append(b)
    # callers pass VISUAL intent; in a bidi paragraph jc is logical (start/end), so left and right swap
    p.alignment = {WD_ALIGN_PARAGRAPH.RIGHT: WD_ALIGN_PARAGRAPH.LEFT,
                   WD_ALIGN_PARAGRAPH.LEFT: WD_ALIGN_PARAGRAPH.RIGHT}.get(align, align)
    # keep w:bidi in schema position (before w:spacing/w:ind/w:jc) so strict viewers do not drop it
    pPr.remove(b)
    pPr.insert_element_before(b, "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
                              "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
                              "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl",
                              "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
def _font(run, size=14, bold=False):
    run.font.name = FONT; run.font.size = Pt(size); run.bold = bold
    rPr = run._r.get_or_add_rPr()
    for tag in ("w:rFonts",):
        f = rPr.find(qn(tag))
        if f is None: f = OxmlElement(tag); rPr.append(f)
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"): f.set(qn(a), FONT)
    for tag in ("w:rtl", "w:bCs"):
        rPr.append(OxmlElement(tag)) if tag == "w:rtl" or bold else None
    szcs = OxmlElement("w:szCs"); szcs.set(qn("w:val"), str(size * 2)); rPr.append(szcs)
def _page_number_footer(section):
    p = section.footer.paragraphs[0]; p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run()
    for t, txt in (("begin", None), (None, "PAGE"), ("end", None)):
        if t:
            e = OxmlElement("w:fldChar"); e.set(qn("w:fldCharType"), t)
        else:
            e = OxmlElement("w:instrText"); e.set(qn("xml:space"), "preserve"); e.text = txt
        r._r.append(e)
    _font(r, 12)
def _para(doc, text, size=14, bold=False, align=WD_ALIGN_PARAGRAPH.JUSTIFY, spacing=1.5, indent=True):
    p = doc.add_paragraph(); _rtl(p, align)
    pf = p.paragraph_format; pf.line_spacing = spacing
    if indent and align == WD_ALIGN_PARAGRAPH.JUSTIFY: pf.first_line_indent = Cm(1)
    _font(p.add_run(text), size, bold); return p
def _color(run, hexcolor):
    from docx.shared import RGBColor
    run.font.color.rgb = RGBColor.from_string(hexcolor)
def _border(section, color="1F4E79"):
    sp = section._sectPr; pb = OxmlElement("w:pgBorders"); pb.set(qn("w:offsetFrom"), "page")
    for side, sz, sp_ in (("top", 24, 24), ("left", 24, 24), ("bottom", 24, 24), ("right", 24, 24)):
        e = OxmlElement(f"w:{side}"); e.set(qn("w:val"), "double"); e.set(qn("w:sz"), str(sz)); e.set(qn("w:space"), str(sp_)); e.set(qn("w:color"), color); pb.append(e)
    # pgBorders must come after pgMar
    mar = sp.find(qn("w:pgMar")); mar.addnext(pb)
def _heading(doc, text, size=16, align=WD_ALIGN_PARAGRAPH.CENTER, break_before=False, color="1F4E79"):
    p = _para(doc, text, size, True, align, 1.5, False)
    p.paragraph_format.page_break_before = break_before; p.paragraph_format.keep_with_next = True
    for r in p.runs: _color(r, color)
    return p

def force_times(path):
    """Rewrite the saved docx so every font slot (ascii, hAnsi, cs, eastAsia) of every run, style, default and theme is Times New Roman; no theme font is left."""
    import zipfile, shutil
    tmp = path + ".tnr"
    def fix_fonts(x):
        return re.sub(r"<w:rFonts\b[^>]*?/>", '<w:rFonts w:ascii="%s" w:hAnsi="%s" w:cs="%s" w:eastAsia="%s"/>' % ((FONT,) * 4), x)
    def fix_theme(x):
        x = re.sub(r'(<a:(?:latin|ea|cs)\b[^>]*?typeface=")[^"]*(")', r"\g<1>%s\2" % FONT, x)
        return re.sub(r'(<a:font\b[^>]*?typeface=")[^"]*(")', r"\g<1>%s\2" % FONT, x)
    with zipfile.ZipFile(path) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for it in zi.infolist():
            b = zi.read(it.filename)
            if it.filename.startswith("word/") and it.filename.endswith(".xml"):
                x = b.decode("utf-8")
                x = fix_theme(x) if "/theme/" in it.filename else fix_fonts(x)
                b = x.encode("utf-8")
            zo.writestr(it, b)
    shutil.move(tmp, path)
def build_docx(path, meta, intro, sections, conclusion, refs_text, margin_cm=2.54, logo=None, lang="ar"):
    """meta: title, university, faculty, student, supervisor, year. sections: [(heading, body)]"""
    from docx.enum.section import WD_SECTION
    _EN[0] = (lang == "en")
    d = Document()
    s = d.sections[0]
    s.page_height, s.page_width = Cm(29.7), Cm(21.0)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(margin_cm)
    st = d.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(14)
    # ---- cover (page 1, framed) ----
    if logo:
        p = d.add_paragraph(); _rtl(p, WD_ALIGN_PARAGRAPH.CENTER); p.alignment = WD_ALIGN_PARAGRAPH.LEFT   # bidi paragraph: start edge = far right
        p.add_run().add_picture(logo, height=Cm(3.2))
    for k, size in (("university", 16), ("faculty", 14)):
        if meta.get(k):
            q = _para(d, meta[k], size, True, WD_ALIGN_PARAGRAPH.CENTER, 1.1, False); q.alignment = WD_ALIGN_PARAGRAPH.LEFT   # bidi: start edge = far right
            q.paragraph_format.space_after = Pt(0)
            for r in q.runs: _color(r, "6B3A1E")
    tl = len(meta["title"])
    tsize = 40 if tl <= 45 else (34 if tl <= 85 else 28)   # title is the dominant element; long titles shrink a step and wrap
    est_lines = max(1, -(-tl // (18 if tsize == 40 else (22 if tsize == 34 else 28))))  # rough chars/line at that size
    for _ in range(5 if est_lines <= 1 else 3): _para(d, "", 14, False, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    kl = meta.get("kind_label", "بحث")
    q = _para(d, kl, 26 if len(kl) <= 20 else 20, True, WD_ALIGN_PARAGRAPH.CENTER, 1.2, False)
    for r in q.runs: _color(r, "B8860B"); pass
    q = _para(d, meta["title"], tsize, True, WD_ALIGN_PARAGRAPH.CENTER, 1.3, False)
    for r in q.runs: _color(r, "1F4E79")
    for _ in range(4 if est_lines <= 1 else 2): _para(d, "", 14, False, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for k, label in (("student", "Prepared by" if _EN[0] else "إعداد الطالب"), ("section", "Section" if _EN[0] else "السكشن"),
                     ("department", "Department" if _EN[0] else "القسم"), ("supervisor", "Supervised by" if _EN[0] else "إشراف")):
        if meta.get(k): _para(d, f"{label}: {meta[k]}", 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    if meta.get("year"): _para(d, str(meta["year"]), 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    # ---- body in a new section (no frame) ----
    body = d.add_section(WD_SECTION.NEW_PAGE)
    _border(d.sections[0])
    body.footer.is_linked_to_previous = False
    _page_number_footer(body)
    _heading(d, "Introduction" if _EN[0] else "مقدمة")
    for t in intro.split("\n\n"): _para(d, t.strip())
    first = True
    for h, txt in sections:
        _heading(d, h, 16, WD_ALIGN_PARAGRAPH.LEFT if _EN[0] else WD_ALIGN_PARAGRAPH.RIGHT, break_before=first); first = False
        for t in txt.split("\n\n"): _para(d, t.strip())
    _heading(d, "Conclusion" if _EN[0] else "خاتمة")
    for t in conclusion.split("\n\n"): _para(d, t.strip())
    _heading(d, "References" if _EN[0] else "قائمة المراجع", break_before=True)
    for r in refs_text:
        is_ar = (not _EN[0]) and bool(re.search(r"[\u0600-\u06FF]", r))
        p = _para(d, r, 14, False, WD_ALIGN_PARAGRAPH.RIGHT if is_ar else WD_ALIGN_PARAGRAPH.LEFT, 1.15, False)
        if not is_ar and not _EN[0]:  # foreign refs LTR inside Arabic doc
            bidi = p._p.pPr.find(qn("w:bidi"))
            if bidi is not None: p._p.pPr.remove(bidi)
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.left_indent = Cm(1.25); p.paragraph_format.first_line_indent = Cm(-1.25); p.paragraph_format.space_after = Pt(6)
    d.core_properties.keywords = "officemaster-formatted-v1"
    d.save(path); force_times(path); return path

def to_pdf(docx_path):
    out = os.path.dirname(docx_path) or "."
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out, docx_path],
                   check=True, capture_output=True, timeout=120)
    return docx_path.rsplit(".", 1)[0] + ".pdf"
def pdf_pages(pdf):
    o = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
    return int(re.search(r"Pages:\s+(\d+)", o).group(1))

def page_text(pdf, n):
    return subprocess.run(["pdftotext", "-f", str(n), "-l", str(n), "-layout", pdf, "-"], capture_output=True, text=True).stdout
