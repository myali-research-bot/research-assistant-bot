import subprocess, os, tempfile, re
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

FONT = "Simplified Arabic"
def _rtl(p, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
    pPr = p._p.get_or_add_pPr()
    b = OxmlElement("w:bidi"); pPr.append(b)
    p.alignment = align if align != WD_ALIGN_PARAGRAPH.LEFT else WD_ALIGN_PARAGRAPH.RIGHT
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
def _pagebreak(doc): doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

def build_docx(path, meta, intro, sections, conclusion, refs_text, margin_cm=2.54):
    """meta: title, university, faculty, student, supervisor, year. sections: [(heading, body)]"""
    d = Document()
    s = d.sections[0]
    s.page_height, s.page_width = Cm(29.7), Cm(21.0)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Cm(margin_cm)
    st = d.styles["Normal"]; st.font.name = FONT; st.font.size = Pt(14)
    _page_number_footer(s)
    # cover (page 1)
    for k, size, bold in (("university", 18, True), ("faculty", 16, True)):
        if meta.get(k): _para(d, meta[k], size, bold, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for _ in range(4): _para(d, "", 14, False, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    _para(d, meta["title"], 24, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for _ in range(4): _para(d, "", 14, False, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for k, label in (("student", "إعداد الطالب"), ("supervisor", "إشراف")):
        if meta.get(k): _para(d, f"{label}: {meta[k]}", 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    if meta.get("year"): _para(d, str(meta["year"]), 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    _pagebreak(d)
    # intro (page 2)
    _para(d, "مقدمة", 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for t in intro.split("\n\n"): _para(d, t.strip())
    for h, body in sections:
        _para(d, h, 16, True, WD_ALIGN_PARAGRAPH.RIGHT, 1.5, False)
        for t in body.split("\n\n"): _para(d, t.strip())
    _para(d, "خاتمة", 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for t in conclusion.split("\n\n"): _para(d, t.strip())
    _pagebreak(d)
    _para(d, "قائمة المراجع", 16, True, WD_ALIGN_PARAGRAPH.CENTER, 1.5, False)
    for r in refs_text:
        p = _para(d, r, 14, False, WD_ALIGN_PARAGRAPH.RIGHT if re.search(r"[\u0600-\u06FF]", r) else WD_ALIGN_PARAGRAPH.LEFT, 1.5, False)
        if not re.search(r"[\u0600-\u06FF]", r):  # foreign refs LTR
            bidi = p._p.pPr.find(qn("w:bidi")); p._p.pPr.remove(bidi); p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.left_indent = Cm(1.25); p.paragraph_format.first_line_indent = Cm(-1.25)
    d.save(path); return path

def to_pdf(docx_path):
    out = os.path.dirname(docx_path) or "."
    subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", out, docx_path],
                   check=True, capture_output=True, timeout=120)
    return docx_path.rsplit(".", 1)[0] + ".pdf"
def pdf_pages(pdf):
    o = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True).stdout
    return int(re.search(r"Pages:\s+(\d+)", o).group(1))
