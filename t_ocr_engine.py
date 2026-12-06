# -*- coding: utf-8 -*-
"""Test: documents are read by a real OCR engine, and no model may add a word the engine did not read.

Runs the real tesseract binary on a generated page (no network, no keys). Skips the binary checks with a clear
message when tesseract is not installed, but always tests the parsing and the anti-invention guard.
"""
import io, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import ocr_engine, ocr_layout

FAILS = []
CHECKS = [0]
def check(ok, msg):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


# ---------------------------------------------------------------- a page to read
def page_png(lines, size=40):
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):
        if os.path.exists(p):
            try: font = ImageFont.truetype(p, size); break
            except Exception: font = None
    if font is None: font = ImageFont.load_default()
    im = Image.new("RGB", (1400, 140 + size * 2 * len(lines)), "white")
    d = ImageDraw.Draw(im)
    y = 40
    for t in lines:
        d.text((40, y), t, fill="black", font=font)
        y += size * 2
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


LINES = ["Faculty of Science", "Lecture 3: plaque control", "Total 1250 EGP, 2026-12-05", "Student ID 20231145"]
HAVE = ocr_engine.available()

if HAVE:
    png = page_png(LINES)
    res = ocr_engine.read(png)
    check(bool(res) and bool(res.get("text")), "engine reads a clean page")
    txt = (res or {}).get("text") or ""
    check("plaque" in txt.lower(), "engine: English word kept (plaque)")
    check("1250" in txt, "engine: number kept exactly (1250)")
    check("2026" in txt, "engine: date kept exactly (2026)")
    doc = ocr_layout.parse_doc(ocr_engine.to_doc(res))
    check(bool(doc and doc.get("blocks")), "engine output converts to the document schema")
    out = ocr_layout.to_text(doc)
    check("plaque" in out.lower() and "1250" in out, "rendered text keeps the word and the number")
    check(ocr_engine.containment(txt, out) >= 0.9, "rendered text introduces no word the engine did not read")
else:
    print("SKIP engine binary checks: tesseract is not installed here")

# ---------------------------------------------------------------- parsing, fields and confidence
TSV = "\n".join([
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext",
    "5\t1\t1\t1\t1\t1\t900\t40\t120\t30\t95.0\tالجامعة",
    "5\t1\t1\t1\t1\t2\t600\t40\t200\t30\t92.0\tللعام",
    "5\t1\t1\t1\t1\t3\t100\t40\t200\t30\t93.0\t2023/2024",
    "5\t1\t1\t2\t1\t1\t1000\t90\t100\t30\t96.0\tالاسم",
    "5\t1\t1\t2\t1\t2\t300\t90\t120\t30\t12.0\tخربشة",
    "5\t1\t1\t3\t1\t1\t1000\t140\t150\t30\t97.0\tالتوقيع",
])
rows = ocr_engine._parse_tsv(TSV)
check(len(rows) == 6, "tsv: every word row parsed")
lines = ocr_engine._lines_of(rows)
check(len(lines) == 3, "tsv: words grouped into 3 visual lines")
doc = ocr_engine.to_doc({"lines": lines, "text": "x"})
check(bool(doc and doc.get("blocks")), "tsv: doc built")
flat = ocr_layout.to_text(ocr_layout.parse_doc(doc))
check("2023/2024" in flat, "tsv: number with a slash kept")
check(ocr_engine.UNC in flat, "tsv: a word the engine is unsure about is marked, not trusted")
check(doc.get("uncertain") == 1, "tsv: uncertain words counted for the user warning")
row = [b for b in doc["blocks"] if b["type"] in ("row", "table")]
check(bool(row), "tsv: a line with far-apart fields becomes one row, not several lines")

# ---------------------------------------------------------------- the anti-invention guard
SRC = "الجامعة للعام 2023/2024 الاسم التوقيع"
check(ocr_engine.containment(SRC, SRC) == 1.0, "guard: identical text scores 1.0")
bad = ocr_engine.containment(SRC, "الجامعة للعام 2023/2024 الاسم محمد علي التوقيع")
check(bad < 0.9, "guard: an added name lowers the score (%.2f)" % bad)
doc_bad = ocr_layout.parse_doc({"kind": "printed", "language": "mixed", "border": False, "uncertain": 0,
                                "blocks": [{"type": "paragraph", "text": "الاسم محمد علي"}]})
check(ocr_layout._engine_guard(SRC, doc_bad) is False, "guard: a doc carrying an invented word is rejected")
doc_ok = ocr_layout.parse_doc({"kind": "printed", "language": "mixed", "border": False, "uncertain": 0,
                               "blocks": [{"type": "paragraph", "text": "الاسم التوقيع"}]})
check(ocr_layout._engine_guard(SRC, doc_ok) is True, "guard: a doc of real words passes")

# ---------------------------------------------------------------- end to end through extract()
if HAVE:
    png = page_png(LINES)
    invented = {"kind": "printed", "language": "mixed", "border": False, "uncertain": 0,
                "blocks": [{"type": "paragraph", "text": "Faculty of Science Lecture 3 plaque control Total 1250 EGP 2026-12-05 Student ID 20231145 Professor Ahmed Hassan"}]}
    ask = lambda *a, **k: json.dumps(invented)
    d = ocr_layout.extract(png, "image/png", ask=ask)
    out = ocr_layout.to_text(d or {})
    check("plaque" in out.lower(), "extract: engine text reached the user")
    check("Hassan" not in out, "extract: a word the engine never read was rejected")
    check((d or {}).get("_prep", {}).get("engine") == "tesseract", "extract: engine recorded in the doc")

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
