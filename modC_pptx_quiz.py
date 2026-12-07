"""modC_pptx_quiz.py - PowerPoint + review-quiz generator (self-contained, no bot.py/docgen imports).

Public API:
  make_pptx(doc, workdir, progress=...) -> dict
  make_quiz(doc, n, kinds, workdir, progress=...) -> dict   (adds key "questions")
doc = {"title","sections":[(heading, body)],"intro","conclusion","refs":[str],"meta":{"university","faculty","logo"}}
Gemini is used only through llm.ask / llm.LLMError.
"""
import os, re, json, math, time, random, subprocess, difflib, hashlib

import llm

DEADLINE_S = 600
FONT_AR_DOCX = "Simplified Arabic"
FONT_PPTX = "Times New Roman"

# ----------------------------------------------------------------- helpers
_AR = re.compile(r"[\u0600-\u06FF\u0750-\u077F]")
_LAT = re.compile(r"[A-Za-z]")
_DIAC = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_AR_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def _is_ar(text, thr=0.3):
    a = len(_AR.findall(text or ""))
    l = len(_LAT.findall(text or ""))
    return a > 0 and a / max(1, a + l) >= thr


def _norm(s):
    s = _DIAC.sub("", s or "").translate(_AR_DIG).lower()
    s = re.sub("[إأآٱ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _toks(s):
    return _norm(s).split()


def _clean(s):
    s = str(s or "")
    s = re.sub(r"[*#`_]+", "", s)
    s = re.sub(r"^\s*(?:[-•–—\u2022]+|\d+[\.\)])\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _sentences(text):
    parts = re.split(r"(?<=[\.\!\?؟؛])\s+|\n+", text or "")
    return [p.strip() for p in parts if len(p.strip()) > 12]


def _parse_json(raw):
    if isinstance(raw, (dict, list)): return raw
    raw = (raw or "").strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    try:
        return json.loads(raw)
    except Exception:
        pass
    m = re.search(r"[\{\[].*[\}\]]", raw, flags=re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return None
    return None


class _Clock:
    def __init__(self, limit=DEADLINE_S):
        self.t0 = time.time()
        self.limit = limit

    def left(self):
        return self.limit - (time.time() - self.t0)

    def over(self, reserve=0):
        return self.left() <= reserve


def _ask_json(prompt, clock, retries=1, temperature=0.4):
    """Returns parsed JSON or None (never raises)."""
    for i in range(retries + 1):
        if clock.over(20):
            return None
        try:
            raw = llm.ask(prompt, json_mode=True, temperature=temperature, fc="pptx_quiz",
                          timeout=int(max(10, min(60, clock.left() - 5))))
        except llm.CapacityError: raise   # no capacity: keep the request and come back, never fail it
        except llm.LLMError:
            if i < retries and not clock.over(40):
                time.sleep(3)
                continue
            return None
        except Exception:
            return None
        data = _parse_json(raw)
        if data is not None:
            return data
    return None


def _nums_ok(text, src):
    """Every number in text must appear in src."""
    s = (src or "").translate(_AR_DIG)
    for n in re.findall(r"\d+(?:[\.,]\d+)?", (text or "").translate(_AR_DIG)):
        if n not in s:
            return False
    return True


def _to_pdf(path, outdir):
    import tempfile as _tf, shutil as _sh
    _prof = _tf.mkdtemp(prefix="lo_prof_")   # own LibreOffice profile (parallel conversions)
    try:
        subprocess.run(["soffice", "-env:UserInstallation=file://" + _prof, "--headless", "--norestore", "--nolockcheck", "--convert-to", "pdf", "--outdir", outdir, path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        p = os.path.join(outdir, os.path.splitext(os.path.basename(path))[0] + ".pdf")
        return p if os.path.exists(p) else None
    except Exception:
        return None
    finally: _sh.rmtree(_prof, ignore_errors=True)


def _labels(ar):
    if ar:
        return dict(intro="المقدمة", outline="المحاور", concl="الخاتمة", refs="المراجع",
                    quiz="أسئلة مراجعة", key="مفتاح الإجابة", sec="القسم", ev="الدليل من النص",
                    letters=["أ", "ب", "ج", "د"], tf=["صح", "خطأ"], q="السؤال", tfq="صح أم خطأ؟")
    return dict(intro="Introduction", outline="Outline", concl="Conclusion", refs="References",
                quiz="Review Questions", key="Answer Key", sec="Section", ev="Evidence from the text",
                letters=["A", "B", "C", "D"], tf=["True", "False"], q="Question", tfq="True or false?")


def _doc_parts(doc):
    """[(heading, text)] in order: intro, sections; plus language flag."""
    probe = " ".join([doc.get("title", "")] + [b for _, b in doc.get("sections", [])][:3])
    ar_doc = _is_ar(probe)
    L = _labels(ar_doc)
    parts = []
    if (doc.get("intro") or "").strip():
        parts.append((L["intro"], doc["intro"].strip()))
    for h, b in doc.get("sections", []):
        if (b or "").strip():
            parts.append((_clean(h) or "-", b.strip()))
    return parts, ar_doc


# ================================================================ PPTX
def _bullets_extractive(text, k):
    flow = re.sub(r"(?m)^\s*[0-9]{1,3}\s*$", " ", text)
    flow = re.sub(r"\s*\n\s*", " ", flow)
    flow = re.sub(r"\s+(مقدمة|تمهيد|خاتمة|الخلاصة)\s+", r". \1 ", flow)
    raw = []
    for s in re.split(r"(?<=[.!؟?…])\s+", flow):
        s = re.sub(r"^[:0-9 ]*(مقدمة|تمهيد|خاتمة|الخلاصة)\s+", "", s.strip())
        if s.strip():
            raw.append(s.strip())
    terminated, fragments = [], []
    for s in raw:
        if s[-1] in ".!?؟?…":
            terminated.append(s)
        else:
            fragments.append(s)
    pool = terminated if terminated else fragments
    out = []
    for s in pool:
        while len(s) > 140:
            cut = max(s.rfind("؛", 40, 140), s.rfind("،", 40, 140))
            if cut < 0:
                cut = s.rfind(" ", 60, 140)
            if cut < 0:
                break
            out.append(s[:cut])
            s = s[cut + 1:].strip()
        out.append(s)
    res = []
    for s in out:
        s = _clean_bullet(s)
        if s.endswith("؛"):
            s = s[:-1] + "."
        if not s or _URLISH.search(s):
            continue
        if len(s) > 140 or len(s.split()) < 3:
            continue
        res.append(s)
        if len(res) >= k:
            break
    return res


def _gen_bullets(heading, text, k, ar, clock):
    lang = "العربية" if ar else "English"
    prompt = (
        "TASK: bullets\nK=%d\n"
        "لخّص النص التالي في %d نقاط قصيرة لشريحة عرض تقديمي، باللغة %s.\n"
        "الشروط: كل نقطة جملة كاملة قصيرة (حتى 14 كلمة) تنتهي بعلامة ترقيم صحيحة. استخدم المعلومات الموجودة في النص فقط ولا تضف أي معلومة أو رقم أو اسم غير موجود فيه. "
        "بدون تنسيق ماركداون وبدون نجوم وبدون ترقيم. اكتب أيضاً عنواناً قصيراً للشريحة: عبارة اسمية من 2 إلى 4 كلمات تعبّر عن موضوع الجزء، وليست أول جملة منه. "
        "أعد JSON فقط بالشكل {\"title\": \"عنوان قصير\", \"bullets\": [\"...\", \"...\"]}.\n"
        "عنوان القسم: %s\nTEXT:\n%s\nEND_TEXT" % (k, k, lang, heading, text[:12000]))
    data = _ask_json(prompt, clock)
    items = []
    title = None
    if isinstance(data, dict):
        if isinstance(data.get("title"), str):
            title = _clean(data["title"])[:60] or None
        if isinstance(data.get("bullets"), list):
            for b in data["bullets"]:
                b = _clean(b)
                if len(b) < 8 or len(b) > 140 or not _nums_ok(b, text):
                    continue
                items.append(b)
    return title, items[:k]


def _fit_size(paras, width_in, height_in, ar, max_pt=28, min_pt=20, space_pt=10):
    """Largest font size (pt) whose estimated wrapped height fits the box."""
    for pt in range(max_pt, min_pt - 1, -1):
        cw = pt * (0.52 if ar else 0.55) / 72.0
        cpl = max(8, int((width_in - 0.8) / cw))
        lines = sum(max(1, math.ceil(len(p) / cpl)) for p in paras)
        h = lines * pt * 1.3 / 72.0 + len(paras) * space_pt / 72.0 + 0.2
        if h <= height_in:
            return pt, True
    return min_pt, False


def _clean_ref(r):
    return re.sub(r"\s+", " ", re.sub(r"[*_`]", "", r)).strip()


def _split_text(t, n):
    paras = [p for p in re.split(r"\n+", t) if p.strip()]
    if len(paras) < n:
        paras = [s for s in _sentences(t) if s.strip()]
    chunks, cur, csize = [], [], 0
    target = max(1, len(t) // n)
    for p in paras:
        cur.append(p)
        csize += len(p)
        if csize >= target and len(chunks) < n - 1:
            chunks.append("\n".join(cur))
            cur, csize = [], 0
    if cur:
        chunks.append("\n".join(cur))
    while len(chunks) > n:
        chunks[-2] += "\n" + chunks[-1]
        chunks.pop()
    return [c for c in chunks if c.strip()] or [t]


def _clean_bullet(s):
    s = re.sub(r" ([\u064B-\u0652\u0670]+)([\u0621-\u064A])", r"\2\1 ", s)  # fix PDF diacritic reorder
    s = s.replace("\u0640", "")
    for a in ("\u00AB", "\u00BB", "\u201E", "\u201C", "\u201D", "\u2033"):
        s = s.replace(a, '"')
    for a in ("\u2018", "\u2019"):
        s = s.replace(a, "'")
    s = re.sub(r"[\u02BA\u02B9\u02CA\u02CB]", "", s)
    s = re.sub(r"^[^0-9A-Za-z\u0600-\u06FF\"'(]+", "", s)
    s = re.sub(r"[^0-9A-Za-z\u0600-\u06FF\"'.!\u061F?)…]+$", "", s)
    s = re.sub(r"([\u0600-\u06FF])([A-Za-z])", r"\1 \2", s)
    s = re.sub(r"([A-Za-z])([\u0600-\u06FF])", r"\1 \2", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    words = s.split()
    while words and words[-1].rstrip("،,:؛") in ("و", "ف", "عن", "على", "إلى", "الى", "في", "من", "مع", "أو", "او", "ثم", "التي", "الذي", "مما", "وما", "بين", "كما", "حيث", "هو", "هي", "فضلاً", "فضلا", "خاصة", "لكن", "لكنها", "وهو", "وهي", "غير"):
        words.pop()
    s = " ".join(words)
    s = re.sub(r"[^0-9A-Za-z\u0600-\u06FF\"'.!\u061F?)…]+$", "", s)
    return s.rstrip(" \t\u060C,\u061B:\u00AB\u00BB")


_REF_HEAD = re.compile(r"^(قائمة\s+)?(المراجع|المصادر|references|bibliography)\s*:?\s*$", re.I)
def _drop_refs_section(t):
    out = []
    for ln in t.split("\n"):
        if _REF_HEAD.match(ln.strip()):
            break
        out.append(ln)
    return "\n".join(out)


_URLISH = re.compile(r"(doi\.org|https?://|www\.)", re.I)
_STOP_AR = set("في من على إلى الى عن أن إن ان الذي التي هذه هذا تلك ذلك مع كما بين بعد قبل عند حيث كل أي إذا اذا قد هو هي هم كان كانت يكون تكون غير بينما مما وما لما حتى إذ اذ أو او لا لم لن ليس ليست منذ عبر ضد حول لدى عندما أثناء اثناء نحو حسب خلال دون منها منه إليها إليه عليها عليه فيها فيه لها له دراسة أظهرت اظهرت أشارت اشارت هدفت تهدف نتائج أيضا ايضا مقدمة خاتمة بالتالي بالإضافة بالاضافة علاوة وأيضا لذلك وذلك حيثما أما اما فقد وقد تشهد يشهد باتت بات تبرز يبرز".split())
def _chunk_label(tx):
    toks = re.findall(r"[\u0621-\u064A]+", tx)
    best, bc, seen = None, 0, {}
    for i in range(len(toks) - 1):
        a, b = toks[i], toks[i + 1]
        if len(a) < 4 or len(b) < 4 or a in _STOP_AR or b in _STOP_AR:
            continue
        bg = a + " " + b
        seen[bg] = seen.get(bg, 0) + 1
        if seen[bg] > bc:
            best, bc = bg, seen[bg]
    return best


_COVER_LINE = re.compile(r"^(جامعة|جامعه|كلية|كليه|معهد|قسم|بحث|رسالة|مذكرة|مذكره|تقرير|مشروع|university|faculty|institute|college|school|research|thesis|report|paper)\b", re.I)
_AUTHOR_LINE = re.compile(r"(إعداد|اعداد|إشراف|اشراف|الطالب|الطالبة|الباحث|الباحثة|supervisor|prepared|submitted)", re.I)
def _strip_cover_meta(t):
    out = []
    for ln in t.split("\n"):
        s = ln.strip()
        if not s:
            out.append(ln)
            continue
        if re.match(r"^\d{4}$", s):
            continue
        if len(s) < 60 and (_COVER_LINE.match(s) or _AUTHOR_LINE.search(s)):
            continue
        out.append(ln)
    return "\n".join(out)


def make_pptx(doc, workdir, progress=lambda msg: None, render_pdf=True):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR
    from pptx.oxml.ns import qn
    from lxml import etree

    os.makedirs(workdir, exist_ok=True)
    clock = _Clock()
    notes = []
    parts, ar = _doc_parts(doc)
    parts = [(h, _drop_refs_section(t)) for h, t in parts]
    if parts:
        _nt = re.sub(r"[^\u0621-\u064AA-Za-z0-9]", "", _clean(doc.get("title") or ""))
        def _title_line(ln):
            nl = re.sub(r"[^\u0621-\u064AA-Za-z0-9]", "", ln)
            return nl and len(nl) > 4 and nl in _nt
        t0 = "\n".join(ln for ln in _strip_cover_meta(parts[0][1]).split("\n") if not _title_line(ln))
        parts[0] = (parts[0][0], t0)
    parts = [(h, t) for h, t in parts if len(t.strip()) > 80]
    L = _labels(ar)
    title = _clean(doc.get("title")) or ("عرض تقديمي" if ar else "Presentation")
    meta = doc.get("meta") or {}
    concl = (doc.get("conclusion") or "").strip()
    refs = [r.strip() for r in (doc.get("refs") or []) if r and r.strip()]
    if not parts and not concl:
        return {"files": [], "text": "لا يوجد نص كافٍ لإنشاء العرض.", "notes": "المستند فارغ."}

    NAVY = RGBColor(0x1F, 0x3A, 0x5F)
    GOLD = RGBColor(0xC9, 0xA2, 0x27)
    INK = RGBColor(0x22, 0x2B, 0x38)
    WHITE = RGBColor(0xFF, 0xFF, 0xFF)

    # ---- slide budget: title + outline + S + concl + R within 8..14
    R = 0 if not refs else (1 if len(refs) <= 5 else 2)
    C = 1 if concl else 0
    max_s = 14 - 2 - C - R
    specs = [{"h": h, "t": t, "chunks": 1} for h, t in parts]
    if len(specs) > max_s:
        size = math.ceil(len(specs) / max_s)
        merged = []
        for i in range(0, len(specs), size):
            g = specs[i:i + size]
            hh = g[0]["h"] if len(g) == 1 else " / ".join(x["h"] for x in g[:2]) + (" ..." if len(g) > 2 else "")
            merged.append({"h": hh, "t": "\n".join(x["t"] for x in g), "chunks": 1})
        specs = merged
        notes.append("تم دمج بعض الأقسام لتبقى الشرائح 14 أو أقل.")
    total_now = 2 + len(specs) + C + R
    if total_now < 8 and specs:
        # short doc: split big sections into more slide-chunks to approach 8 slides
        changed = True
        while total_now < 8 and changed:
            changed = False
            for sp in sorted(specs, key=lambda x: -len(x["t"]) / x["chunks"]):
                if total_now >= 8:
                    break
                if sp["chunks"] >= 6 or len(sp["t"]) // (sp["chunks"] + 1) < 500:
                    continue
                sp["chunks"] += 1
                total_now += 1
                changed = True

    # ---- generate bullets
    slides = []
    work = []
    for sp in specs:
        if sp["chunks"] > 1:
            cts = _split_text(sp["t"], sp["chunks"])
            for ci, ct in enumerate(cts):
                work.append((sp["h"], ct, 4, (ci, len(cts))))
        else:
            work.append((sp["h"], sp["t"], 4, None))
    if concl:
        work.append((L["concl"], concl, 4, None))
    total = len(work)
    progress("جارٍ تلخيص الأقسام في نقاط…" if ar else "summarizing")
    fallback_cnt = 0
    seen_h = {}
    for i, (hd, tx, k, part) in enumerate(work):
        gen_title, bl = _gen_bullets(hd, tx, k, ar, clock)
        if len(bl) < 3:
            bl2 = _bullets_extractive(tx, k)
            if len(bl2) > len(bl):
                bl = bl2
                fallback_cnt += 1
        bl = [c for c in (_clean_bullet(x) for x in bl) if len(c.split()) >= 3 and not _URLISH.search(c)]
        if not bl:
            sents = [s for s in (_clean_bullet(x) for x in _sentences(tx)) if len(s.split()) >= 3 and not _URLISH.search(s)]
            bl = sents[:k] or [_clean_bullet(tx[:140])]
        disp = hd
        if hd.strip() in ("النص", "Text"):
            lbl = gen_title or _chunk_label(tx)
            lead = re.sub(r"\s+", " ", tx.strip())[:60]
            if re.match(r"^[:0-9 ]*(مقدمة|تمهيد)", lead):
                lbl = lbl if gen_title else "المقدمة"
            if re.match(r"^[:0-9 ]*(خاتمة|الخلاصة|الاستنتاج)", lead):
                lbl = lbl if gen_title else "الخلاصة"
            disp = lbl or hd
            if part and disp == hd:
                disp = "%s (%d/%d)" % (hd, part[0] + 1, part[1])
        _n = lambda x: re.sub(r"[^\u0621-\u064AA-Za-z0-9]", "", x)
        bl = [c for c in bl if _n(c)[:25] != _n(disp)[:25] and _n(c)[:25] != _n(title)[:25]]
        if not bl:
            bl = [_chunk_label(tx) or disp]
        if disp in seen_h:
            seen_h[disp] += 1
            disp = "%s (%d)" % (disp, seen_h[disp])
        else:
            seen_h[disp] = 1
        slides.append({"h": disp, "b": bl[:5]})
        progress("@w %d/%d" % (i + 1, total))
    if fallback_cnt:
        notes.append("%d شريحة أُخذت نقاطها مباشرة من جمل النص (بدون تلخيص آلي) لانشغال الذكاء الاصطناعي." % fallback_cnt)

    # ---- deck
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]
    SW = 13.333

    def style_run(r, pt, color, bold=False):
        r.font.size = Pt(pt)
        r.font.bold = bold
        r.font.color.rgb = color
        r.font.name = FONT_PPTX
        rPr = r._r.get_or_add_rPr()
        rPr.set("lang", "ar-SA" if _is_ar(r.text) else "en-US")
        for tag in ("a:ea", "a:cs"):
            e = etree.SubElement(rPr, qn(tag))
            e.set("typeface", FONT_PPTX)

    def para_dir(p, text, center=False):
        rtl = _is_ar(text, 0.25)
        pPr = p._p.get_or_add_pPr()
        pPr.set("rtl", "1" if rtl else "0")
        pPr.set("algn", "ctr" if center else ("r" if rtl else "l"))
        return rtl

    def add_text(slide, x, y, w, h, text, pt, color, bold=False, center=False, anchor=MSO_ANCHOR.MIDDLE):
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = anchor
        p = tf.paragraphs[0]
        para_dir(p, text, center)
        r = p.add_run()
        r.text = text
        style_run(r, pt, color, bold)

    def rect(slide, x, y, w, h, color):
        s = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
        s.fill.solid()
        s.fill.fore_color.rgb = color
        s.line.fill.background()
        s.shadow.inherit = False

    def bg(slide, color):
        f = slide.background.fill
        f.solid()
        f.fore_color.rgb = color

    def header(slide, text):
        bg(slide, WHITE)
        rect(slide, 0, 0, SW, 1.35, NAVY)
        rect(slide, 0, 1.35, SW, 0.08, GOLD)
        pt = 32 if len(text) <= 38 else (28 if len(text) <= 60 else 24)
        add_text(slide, 0.6, 0.1, SW - 1.2, 1.15, text, pt, WHITE, bold=True)

    def bullets_slide(heading, items):
        s = prs.slides.add_slide(blank)
        header(s, heading)
        rect(s, SW - 0.52 if ar else 0.45, 1.75, 0.07, 5.2, GOLD)
        bx, by, bw, bh = 0.8, 1.7, SW - 1.6, 5.3
        pt, fits = _fit_size(items, bw, bh, ar)
        if not fits:
            for _ in range(6):
                items = [(i if len(i) < 70 else i[:68].rsplit(" ", 1)[0] + "…") for i in items]
                pt, fits = _fit_size(items, bw, bh, ar)
                if fits:
                    break
            if not fits:
                items = items[:4]
                pt, fits = _fit_size(items, bw, bh, ar)
            notes.append("اختُصرت بعض النقاط في شريحة «%s» لتناسب المساحة." % heading[:30])
        tb = s.shapes.add_textbox(Inches(bx), Inches(by), Inches(bw), Inches(bh))
        tf = tb.text_frame
        tf.word_wrap = True
        tf.vertical_anchor = MSO_ANCHOR.TOP
        for i, it in enumerate(items):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            p.space_after = Pt(10)
            para_dir(p, it)
            pPr = p._p.get_or_add_pPr()
            pPr.set("marL", str(int(Inches(0.45))))
            pPr.set("indent", str(-int(Inches(0.45))))
            clr = etree.SubElement(pPr, qn("a:buClr"))
            etree.SubElement(clr, qn("a:srgbClr")).set("val", "C9A227")
            etree.SubElement(pPr, qn("a:buFont")).set("typeface", "Times New Roman")
            etree.SubElement(pPr, qn("a:buChar")).set("char", "■")
            r = p.add_run()
            r.text = it
            style_run(r, pt, INK)

    # 1. title slide
    s = prs.slides.add_slide(blank)
    bg(s, NAVY)
    rect(s, 0, 5.1, SW, 0.08, GOLD)
    lpath = meta.get("logo")
    if lpath and os.path.exists(lpath):
        try:
            from PIL import Image
            with Image.open(lpath) as im:
                wpx, hpx = im.size
            ww = min(2.6, 1.5 * wpx / max(1, hpx))
            hh = ww * hpx / max(1, wpx)
            s.shapes.add_picture(lpath, Inches(SW - 0.5 - ww), Inches(0.4), Inches(ww), Inches(hh))
        except Exception:
            notes.append("تعذر إدراج الشعار.")
    tpt = 44 if len(title) <= 50 else (36 if len(title) <= 90 else 30)
    add_text(s, 0.8, 1.9, SW - 1.6, 2.9, title, tpt, WHITE, bold=True, center=True)
    lines = [x for x in (meta.get("university"), meta.get("faculty")) if x]
    if lines:
        add_text(s, 0.8, 5.35, SW - 1.6, 0.8, lines[0], 26, WHITE, center=True)
    if len(lines) > 1:
        add_text(s, 0.8, 6.15, SW - 1.6, 0.8, lines[1], 24, RGBColor(0xD8, 0xDF, 0xEA), center=True)

    # 2. outline
    outline = [sl["h"] for sl in slides]
    if outline:
        bullets_slide(L["outline"], [(o if len(o) < 70 else o[:68].rsplit(" ", 1)[0] + "…") for o in outline])
    # 3. content + conclusion
    for sl in slides:
        bullets_slide(sl["h"], sl["b"])
    # 4. references
    if refs:
        chunks = [refs[:5], refs[5:10]] if R == 2 else [refs]
        if len(refs) > 10:
            notes.append("ظهرت أول 10 مراجع فقط في العرض.")
        for ci, ch in enumerate(chunks):
            hd = L["refs"] + (" (%d/%d)" % (ci + 1, len(chunks)) if len(chunks) > 1 else "")
            s = prs.slides.add_slide(blank)
            header(s, hd)
            bx, by, bw, bh = 0.8, 1.7, SW - 1.6, 5.3
            items = [_clean_ref(r) for r in ch]
            pt, fits = _fit_size(items, bw, bh, False, max_pt=20, min_pt=20, space_pt=8)
            if not fits:
                items = [(i if len(i) <= 190 else i[:188].rsplit(" ", 1)[0] + "…") for i in items]
                notes.append("اختُصرت بعض المراجع في الشريحة لضيق المساحة.")
            tb = s.shapes.add_textbox(Inches(bx), Inches(by), Inches(bw), Inches(bh))
            tf = tb.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.TOP
            for i, it in enumerate(items):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.space_after = Pt(8)
                para_dir(p, it)
                r = p.add_run()
                r.text = it
                style_run(r, 20, INK)

    out = os.path.join(workdir, "presentation.pptx")
    prs.save(out)
    n_slides = len(prs.slides)
    files = [{"path": out, "caption": "PowerPoint"}]
    if render_pdf and not clock.over(60):
        pdf = _to_pdf(out, workdir)
        if pdf:
            files.append({"path": pdf, "caption": "PDF"})
    progress("تم إنشاء العرض" if ar else "done")
    names = [title] + ([L["outline"]] if outline else []) + [sl["h"] for sl in slides] + ([L["refs"]] if refs else [])
    listing = "\n".join("%d) %s" % (i + 1, t) for i, t in enumerate(names))
    text = ("تم إنشاء عرض تقديمي من %d شريحة.\n\nالشرائح:\n%s" % (n_slides, listing))[:3500]
    if n_slides < 8:
        notes.append("المستند قصير نسبياً، فجهزت %d شرائح تغطي محتواه كاملاً بدون حشو." % n_slides)
    return {"files": files, "text": text, "notes": " ".join(dict.fromkeys(notes)), "n_slides": n_slides}


# ================================================================ QUIZ
_BAD_OPT = re.compile(r"(all of the above|none of the above|both a and b|جميع (ما سبق|الإجابات|الخيارات)|كل ما سبق|لا شيء مما سبق|كل الاجابات)", re.I)


def _best_sentence(quote, text):
    qt = set(_toks(quote))
    if not qt:
        return None, 0.0
    best, bs = None, 0.0
    for s in _sentences(text):
        st = set(_toks(s))
        if not st:
            continue
        sc = len(qt & st) / len(qt)
        if sc > bs or (sc == bs and best and len(s) < len(best)):
            best, bs = s, sc
    return best, bs


def _gen_questions(heading, text, k, kind, ar, clock):
    lang = "العربية" if ar else "English"
    if kind == "tf":
        shape = '{"questions":[{"statement":"عبارة","answer":true,"quote":"جملة منقولة حرفياً من النص"}]}'
        task = "اكتب %d عبارات صح/خطأ من النص التالي، نصفها تقريباً صحيحة ونصفها خاطئة (الخاطئة تغيّر معلومة وردت في النص)." % k
    else:
        shape = '{"questions":[{"q":"نص السؤال","options":["...","...","...","..."],"answer_idx":0,"quote":"جملة منقولة حرفياً من النص"}]}'
        task = ("اكتب %d أسئلة اختيار من متعدد من النص التالي. لكل سؤال 4 خيارات بالضبط، واحد صحيح فقط، والخيارات الخاطئة معقولة ومن نفس النوع "
                "وقريبة في الطول من الصحيح لكنها خاطئة بحسب النص. ممنوع خيار مثل (كل ما سبق) أو (لا شيء مما سبق)." % k)
    prompt = ("TASK: quiz\nK=%d\nKIND: %s\n%s\n"
              "الشروط: اللغة %s. يجب أن يكون كل سؤال قابلاً للإجابة من النص وحده، ولا تستخدم أي معلومة خارجه. تنوّع ولا تكرر نفس المعلومة. "
              "حقل quote يجب أن يكون جملة منسوخة حرفياً من النص. بدون ماركداون. أعد JSON فقط بهذا الشكل:\n%s\n"
              "عنوان القسم: %s\nTEXT:\n%s\nEND_TEXT" % (k, kind, task, lang, shape, heading, text[:9000]))
    data = _ask_json(prompt, clock, temperature=0.5)
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        return None
    out = []
    for it in data["questions"]:
        try:
            if kind == "tf":
                st = _clean(it.get("statement"))
                ans = it.get("answer")
                if isinstance(ans, str):
                    ans = ans.strip().lower() in ("true", "صح", "صحيح", "1")
                if len(st) < 12 or not isinstance(ans, bool):
                    continue
                out.append({"kind": "tf", "q": st, "options": None, "answer_idx": 0 if ans else 1,
                            "quote": str(it.get("quote") or ""), "section": heading})
            else:
                opts = [_clean(o) for o in it.get("options", [])]
                ai = it.get("answer_idx")
                q = _clean(it.get("q"))
                if isinstance(ai, str) and ai.strip().isdigit():
                    ai = int(ai)
                if len(opts) != 4 or not isinstance(ai, int) or isinstance(ai, bool) or not 0 <= ai <= 3 or len(q) < 8:
                    continue
                out.append({"kind": "mcq", "q": q, "options": opts, "answer_idx": ai,
                            "quote": str(it.get("quote") or ""), "section": heading})
        except Exception:
            continue
    return out


def _validate_q(q, text, seen):
    """Returns reason string if bad, else None (and sets q['evidence'])."""
    if q["kind"] == "mcq":
        opts = q["options"]
        if any(len(o) < 1 or len(o) > 220 for o in opts):
            return "empty/long option"
        norm = [_norm(o) for o in opts]
        if len(set(norm)) < 4 or any(not n for n in norm):
            return "duplicate options"
        if any(_BAD_OPT.search(o) for o in opts):
            return "all-of-the-above"
        a = norm[q["answer_idx"]]
        if a and a in _norm(q["q"]) and len(a.split()) > 2:
            return "answer inside question"
        for i, o in enumerate(norm):
            if i != q["answer_idx"] and difflib.SequenceMatcher(None, a, o).ratio() > 0.92:
                return "near duplicate options"
    ev, sc = _best_sentence(q["quote"] or q["q"], text)
    if not ev or sc < 0.6:
        return "evidence not in text"
    q["evidence"] = ev if len(ev) <= 260 else ev[:258].rsplit(" ", 1)[0] + "…"
    qt = set(_toks(q["q"]))
    for s in seen:
        if len(qt & s) / max(1, len(qt | s)) > 0.7:
            return "duplicate question"
    seen.append(qt)
    return None


def _verify(text, qs, clock):
    """Independent answering pass. List of True/False/None (None = could not check)."""
    items = [{"q": q["q"], "options": (["صح", "خطأ"] if q["kind"] == "tf" else q["options"])} for q in qs]
    prompt = ("TASK: verify\n"
              "أجب عن الأسئلة التالية اعتماداً على النص فقط، بدون أي معلومة خارجية. لكل سؤال أعد رقم الخيار الصحيح (يبدأ من 0). "
              "إن لم يُجب النص عن السؤال أعد -1. أعد JSON فقط: {\"answers\": [0, 2]} بنفس ترتيب الأسئلة.\n"
              "QUESTIONS_JSON:\n%s\nEND_QUESTIONS\nTEXT:\n%s\nEND_TEXT" % (json.dumps(items, ensure_ascii=False), text[:9000]))
    data = _ask_json(prompt, clock, temperature=0.0)
    if not isinstance(data, dict) or not isinstance(data.get("answers"), list) or len(data["answers"]) != len(qs):
        return [None] * len(qs)
    return [(a == q["answer_idx"]) if isinstance(a, int) else False for a, q in zip(data["answers"], qs)]


def _chunks(parts, maxlen=8000):
    out = []
    for h, t in parts:
        if len(t) <= maxlen:
            out.append((h, t))
            continue
        cur, i = "", 1
        for s in _sentences(t):
            if len(cur) + len(s) > maxlen and cur:
                out.append(("%s (%d)" % (h, i), cur))
                cur, i = "", i + 1
            cur += s + " "
        if cur.strip():
            out.append(("%s (%d)" % (h, i) if i > 1 else h, cur))
    return out


def _allocate(chs, n):
    elig = [i for i, (_, t) in enumerate(chs) if len(t) >= 200] or list(range(len(chs)))
    tot = sum(len(chs[i][1]) for i in elig)
    raw = {i: n * len(chs[i][1]) / tot for i in elig}
    al = {i: int(raw[i]) for i in elig}
    rem = n - sum(al.values())
    for i in sorted(elig, key=lambda i: raw[i] - al[i], reverse=True)[:rem]:
        al[i] += 1
    return {i: v for i, v in al.items() if v > 0}


def make_quiz(doc, n, kinds, workdir, progress=lambda msg: None):
    os.makedirs(workdir, exist_ok=True)
    clock = _Clock()
    notes = []
    n = max(1, min(int(n or 10), 40))
    kinds = [k for k in (kinds or ["mcq"]) if k in ("mcq", "tf")] or ["mcq"]
    parts, ar = _doc_parts(doc)
    L = _labels(ar)
    concl = (doc.get("conclusion") or "").strip()
    if concl:
        parts.append((L["concl"], concl))
    if not parts or sum(len(t) for _, t in parts) < 200:
        return {"files": [], "questions": [], "text": "النص قصير جداً لإنشاء أسئلة مراجعة.", "notes": "النص أقل من 200 حرف."}
    chs = _chunks(parts)
    alloc = _allocate(chs, n)
    tf_share = 0.0 if "tf" not in kinds else (1.0 if "mcq" not in kinds else 0.3)
    rng = random.Random(int(hashlib.md5((doc.get("title", "") + str(n)).encode("utf-8")).hexdigest()[:8], 16))
    seen, kept, stats = [], {}, {"dropped": 0, "unverified": 0}
    todo = list(alloc.items())
    tf_by, acc = {}, 0.0
    for ci, k in todo:
        c = 0
        for _ in range(k):
            acc += tf_share
            if acc >= 0.999:
                acc -= 1.0
                c += 1
        tf_by[ci] = c
    progress("جارٍ صياغة الأسئلة…" if ar else "writing questions")

    def process(ci, k):
        h, t = chs[ci]
        n_tf = tf_by.get(ci, 0)
        cand, failed = [], False
        for kind, cnt in (("mcq", k - n_tf), ("tf", n_tf)):
            if cnt <= 0:
                continue
            got = _gen_questions(h, t, min(8, int(math.ceil(cnt * 1.5)) + (1 if cnt > 1 else 0)), kind, ar, clock)
            if got is None:
                failed = True
                continue
            good = []
            for q in got:
                if _validate_q(q, t, seen):
                    stats["dropped"] += 1
                    continue
                if q["kind"] == "mcq":
                    correct = q["options"][q["answer_idx"]]
                    rng.shuffle(q["options"])
                    q["answer_idx"] = q["options"].index(correct)
                good.append(q)
            if good:
                for q, v in zip(good, _verify(t, good, clock)):
                    if v is False:
                        stats["dropped"] += 1
                    else:
                        if v is None:
                            stats["unverified"] += 1
                        cand.append(q)
        return cand, failed

    retry = []
    for done, (ci, k) in enumerate(todo, 1):
        if clock.over(30):
            notes.append("انتهى الوقت المخصص قبل إكمال كل الأقسام.")
            break
        cand, failed = process(ci, k)
        if failed and not cand:
            retry.append((ci, k))
        kept[ci] = cand
        progress("@w %d/%d" % (done, len(todo)))
    for ci, k in retry:
        if clock.over(40):
            break
        time.sleep(4)
        kept[ci] = process(ci, k)[0]
    final, spare = [], []
    for ci, k in alloc.items():
        c = kept.get(ci, [])
        final += [(ci, q) for q in c[:k]]
        spare += [(ci, q) for q in c[k:]]
    if len(final) < n:
        final += spare[:n - len(final)]
    final = sorted(final, key=lambda x: x[0])[:n]
    if not final:
        return {"files": [], "questions": [], "text": "تعذر إنشاء أسئلة موثوقة الآن، حاول مرة أخرى بعد قليل.",
                "notes": "كل الأسئلة المولّدة رُفضت أو لم يستجب الذكاء الاصطناعي."}
    if len(final) < n:
        notes.append("طُلب %d سؤالاً وتوفّر %d سؤالاً اجتاز الفحص." % (n, len(final)))
    if stats["dropped"]:
        notes.append("استُبعد %d سؤالاً لم يجتز الفحص (خيارات مكررة أو إجابة غير مدعومة بالنص)." % stats["dropped"])
    if stats["unverified"]:
        notes.append("%d سؤالاً لم يمكن التحقق منه بمراجعة ثانية." % stats["unverified"])

    questions = [{"q": q["q"], "options": q["options"] or L["tf"], "answer_idx": q["answer_idx"],
                  "section": q["section"], "kind": q["kind"], "evidence": q["evidence"]} for _, q in final]
    path = _quiz_docx(doc, questions, ar, workdir)
    files = [{"path": path, "caption": "Word"}]
    pdf = _to_pdf(path, workdir) if not clock.over(30) else None
    if pdf:
        files.append({"path": pdf, "caption": "PDF"})
    prev = "\n".join("%d) %s" % (i + 1, q["q"]) for i, q in enumerate(questions[:5]))
    if ar:
        text = "تم إنشاء %d سؤال مراجعة من نص بحثك، مع مفتاح الإجابة وشاهد من النص لكل إجابة.\n\nمعاينة:\n%s" % (len(questions), prev)
    else:
        text = "Created %d review questions with an answer key and text evidence.\n\n%s" % (len(questions), prev)
    progress("تم إنشاء الأسئلة" if ar else "done")
    return {"files": files, "questions": questions, "text": text[:3500], "notes": " ".join(notes)}


# ---------------------------------------------------------------- docx
def _quiz_docx(doc, questions, ar, workdir):
    from docx import Document
    from docx.shared import Pt, Cm, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    L = _labels(ar)
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = sec.top_margin = sec.bottom_margin = Cm(2.2)
    font = FONT_AR_DOCX if ar else "Calibri"
    st = d.styles["Normal"]
    st.font.name = font
    st.font.size = Pt(14 if ar else 12)
    rpr = st.element.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts")
        rpr.append(rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), font)
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), str(28 if ar else 24))
    rpr.append(szcs)

    def para(text="", bold=False, size=None, center=False, color=None, after=6, indent_cm=0, keep=False):
        p = d.add_paragraph()
        pf = p.paragraph_format
        pf.space_after = Pt(after)
        pf.keep_with_next = keep
        rtl = bool(ar and (not text or _is_ar(text, 0.2)))
        if rtl:
            p._p.get_or_add_pPr().insert(0, OxmlElement("w:bidi"))
        if center:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if indent_cm:
            if rtl:
                pf.right_indent = Cm(indent_cm)
            else:
                pf.left_indent = Cm(indent_cm)
        if text:
            r = p.add_run(text)
            r.bold = bold
            if size:
                r.font.size = Pt(size)
            if color:
                r.font.color.rgb = RGBColor(*color)
            rp = r._r.get_or_add_rPr()
            if rtl:
                rp.append(OxmlElement("w:rtl"))
                if bold:
                    rp.append(OxmlElement("w:bCs"))
                s2 = OxmlElement("w:szCs")
                s2.set(qn("w:val"), str(int((size or 14) * 2)))
                rp.append(s2)
                lang = OxmlElement("w:lang")
                lang.set(qn("w:bidi"), "ar-SA")
                rp.append(lang)
        return p

    NAVY = (0x1F, 0x3A, 0x5F)
    title = _clean(doc.get("title")) or ""
    para(L["quiz"], bold=True, size=20, center=True, color=NAVY, after=4)
    if title:
        para(title, size=15 if ar else 13, center=True, after=14)
    for i, q in enumerate(questions):
        if q["kind"] == "tf" and not ar:
            head = "%d. %s  (%s)" % (i + 1, q["q"], L["tfq"])
        else:
            head = ("%d- %s" if ar else "%d. %s") % (i + 1, q["q"])
        para(head, bold=True, after=3, keep=True)
        for j, o in enumerate(q["options"]):
            para("%s) %s" % (L["letters"][j], o), after=2, indent_cm=0.8, keep=j < len(q["options"]) - 1)
        para("", after=6)
    d.add_page_break()
    para(L["key"], bold=True, size=20, center=True, color=NAVY, after=12)
    for i, q in enumerate(questions):
        ans = "%s) %s" % (L["letters"][q["answer_idx"]], q["options"][q["answer_idx"]])
        para(("%d- %s" if ar else "%d. %s") % (i + 1, ans), bold=True, after=2, keep=True)
        if ar:
            ev = "%s: «%s» (%s: %s)" % (L["ev"], q["evidence"], L["sec"], q["section"])
        else:
            ev = '%s: "%s" (%s: %s)' % (L["ev"], q["evidence"], L["sec"], q["section"])
        para(ev, size=12, after=8, indent_cm=0.8, color=(0x44, 0x4B, 0x58))
    out = os.path.join(workdir, "quiz.docx")
    d.save(out)
    return out
