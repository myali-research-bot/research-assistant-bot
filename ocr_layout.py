# -*- coding: utf-8 -*-
"""ocr_layout: turn a photographed document into (a) clean copyable plain text and
(b) a .docx that follows the original layout (RTL, alignment, bold/underline, sizes, tables).

Schema (produced by extract(), accepted by to_text()/to_docx(), dict or JSON string):
{"kind": "printed|handwritten|mixed", "language": "ar|en|mixed", "uncertain": int,
 "blocks": [{"type": "letterhead|title|heading|paragraph|list_item|table|signature|stamp|footer|note",
             "align": "right|left|center|justify", "bold": bool, "underline": bool,
             "size": "large|normal|small", "handwritten": bool,
             "text": str (may contain \\n), "rows": [[str, ...], ...]  (type=table only)}]}
Row blocks (one VISUAL line of the page with several fields/items on it, e.g. "للعام الجامعي  2023/2024  دور  الثاني  بنجاح",
or the three signature labels at the bottom, or the two logos at the top):
  {"type":"row","size":"normal","segments":[{"text":str,"bold":bool,"underline":bool,"handwritten":bool,
     "align":"right|left|center","kind":"text|logo|stamp|signature"}, ...]}
  Segments are listed in READING ORDER of the document (Arabic: right-most first). A row is rendered as ONE line (borderless
  table, one cell per segment) and copied as one text line.
Document level: "border": true when the page has a visible frame/border line around it.
Pure functions. The only network use is the single vision call inside extract().
"""
import json, re, time

# ------------------------------------------------------------------ constants
TYPES = ("letterhead", "title", "heading", "paragraph", "list_item", "table",
         "signature", "stamp", "footer", "note", "pagebreak", "row")
ALIGNS = ("right", "left", "center", "justify")
SEG_KINDS = ("text", "logo", "stamp", "signature")
SIZES = {"large": 16, "normal": 12, "small": 10}
UNC = "[؟]"
HAND_PREFIX = "[بخط اليد] "
MAX_BLOCKS = 1000
MAX_TEXT = 50000
LATIN_FONT = "Arial"
ARABIC_FONT = "Traditional Arabic"      # complex-script slot; viewers without it fall back to Arial
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_AR = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_LAT = re.compile(r"[A-Za-z]")
_MARK = re.compile(r"^\s*\[(ختم|توقيع|شعار)\]")

PROMPT = (
    "You are an exact document transcriber. The image is a photo of a document (Arabic, English or mixed); it may be tilted, "
    "photographed from a screen, or partly blurred. Reproduce EVERY line in reading order. Never summarise, never translate, "
    "never correct spelling, never add or invent anything that is not on the page. Copy the words character for character in "
    "their own language: Arabic stays Arabic, English stays English. Keep numbers, dates, IDs and names exactly as written. "
    "If a character or word is unclear write [؟] in its place; never guess a word that you cannot read. "
    "Mark handwritten parts with handwritten:true. "
    "READ ROW BY ROW across the page. A form line that has several fields on the same visual line (for example a label, a value, "
    "another label, another value) is ONE block of type \"row\" with its fields as ordered \"segments\" (reading order: for Arabic the "
    "right-most field first). A ruled grid (visible borders around the cells) that covers several consecutive lines is ONE block of "
    "type \"table\" with every line as a \"rows\" entry: never split a bordered grid into separate row blocks. Never split one visual line into several blocks. Also use a row for items placed side by side: logos "
    "at the top, the signature titles at the bottom (each title is its own segment), signatures and stamps. "
    "Segment kind is text, logo (text [شعار] plus any legible words), stamp (text [ختم] plus legible words) or signature "
    "(text [توقيع] plus legible words). A segment that is underlined on the page (a filled-in blank) has underline:true; labels "
    "printed bold have bold:true. Use separate blocks only for separate lines/paragraphs; a paragraph that wraps over several "
    "lines is one block with the lines separated by \\n exactly as on the page. "
    "Set \"border\":true when the page shows a frame line around it. "
    "Return JSON only, no commentary, in this exact shape: "
    "{\"kind\":\"printed|handwritten|mixed\",\"language\":\"ar|en|mixed\",\"border\":false,\"uncertain\":<number of [؟]>,"
    "\"blocks\":[{\"type\":\"letterhead|title|heading|paragraph|list_item|table|row|signature|stamp|footer|note\","
    "\"align\":\"right|left|center|justify\",\"bold\":false,\"underline\":false,\"size\":\"large|normal|small\","
    "\"handwritten\":false,\"text\":\"line1\\nline2\",\"rows\":[[\"cell\",\"cell\"]],"
    "\"segments\":[{\"text\":\"\",\"kind\":\"text\",\"bold\":false,\"underline\":false,\"align\":\"right\"}]}]}. "
    "\"align\" is the PHYSICAL position on the page (right means the right edge). \"rows\" only for type table (real ruled tables), "
    "\"segments\" only for type row. Order of blocks = order on the page, top to bottom."
)

# Short second-shape prompt: used for the last attempts and for the free vision fallbacks when the full prompt returns nothing usable.
COMPACT_PROMPT = (
    "Transcribe this document photo exactly. Arabic stays Arabic, English stays English; numbers, dates, IDs and names exactly as "
    "written. Never summarise, translate, correct spelling or invent anything. Mark handwritten parts handwritten:true and every "
    "character you cannot read as [؟]. A visual line with several fields on it is ONE block of type \"row\" with its fields as "
    "ordered \"segments\" (right-most first for Arabic). A ruled grid (borders round the cells) over several lines is ONE \"table\" block with all its lines as \"rows\". Order = top to bottom. "
    "Return JSON only, no commentary: {\"kind\":\"printed|handwritten|mixed\",\"language\":\"ar|en|mixed\",\"border\":false,"
    "\"uncertain\":0,\"blocks\":[{\"type\":\"title|heading|paragraph|list_item|table|row|signature|stamp|footer|note\","
    "\"align\":\"right|left|center|justify\",\"bold\":false,\"underline\":false,\"size\":\"large|normal|small\","
    "\"handwritten\":false,\"text\":\"line1\\nline2\",\"rows\":[[\"cell\",\"cell\"]],"
    "\"segments\":[{\"text\":\"\",\"kind\":\"text\",\"bold\":false,\"underline\":false,\"align\":\"right\"}]}]}"
)

VERIFY_PROMPT = (
    "Below is a draft transcription (JSON) of the document photo. Compare it with the image line by line and return the corrected "
    "JSON in exactly the same shape. Fix only real differences: a wrong, missing or invented word or number, a line that was split "
    "or merged wrongly, a field placed in the wrong row or order. Where you still cannot read something write [؟]; never guess. "
    "Do not rephrase, translate or improve the wording. Return JSON only.\n\nDRAFT:\n"
)


# ------------------------------------------------------------------ helpers
def _clean(t):
    return _CTRL.sub("", "" if t is None else str(t))

def _b(v):
    if isinstance(v, str): return v.strip().lower() in ("1", "true", "yes")
    return bool(v)

def _has_ar(s): return bool(_AR.search(s or ""))

def _is_rtl(s, ar_doc=False):
    """RTL when the text has Arabic and (the first strong letter is Arabic, or Arabic letters are at least as
    common as Latin ones, or the whole document is Arabic)."""
    s = s or ""
    m = re.search(r"[A-Za-z\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]", s)
    if not m or not _has_ar(s): return False
    if ar_doc or _has_ar(m.group(0)): return True
    return len(_AR.findall(s)) >= len(_LAT.findall(s))

def _norm_block(b):
    if isinstance(b, str): b = {"type": "paragraph", "text": b}
    if not isinstance(b, dict): return None
    t = str(b.get("type") or "paragraph").strip().lower()
    if t not in TYPES: t = "paragraph"
    text = _clean(b.get("text"))[:MAX_TEXT].replace("\r\n", "\n").replace("\r", "\n")
    rows = []
    if t == "table":
        raw = b.get("rows")
        for r in raw if isinstance(raw, list) else []:
            if not isinstance(r, (list, tuple)): r = [r]
            rows.append([_clean(c.get("text") if isinstance(c, dict) else c).replace("\n", " ").strip() for c in r])
        rows = [r for r in rows if any(c for c in r)][:MAX_BLOCKS]
        if not rows:       # a "table" with no rows: keep whatever text it has as a paragraph
            t = "paragraph"
    if t == "row":
        segs = []
        raw = b.get("segments")
        for sg in raw if isinstance(raw, list) else []:
            if isinstance(sg, str): sg = {"text": sg}
            if not isinstance(sg, dict): continue
            k = str(sg.get("kind") or "text").strip().lower()
            if k not in SEG_KINDS: k = "text"
            tx = _clean(sg.get("text")).replace("\r\n", "\n").replace("\n", " ").strip()[:MAX_TEXT]
            if not tx and k == "text": continue
            sa = str(sg.get("align") or "").strip().lower()
            segs.append({"text": tx, "kind": k, "bold": _b(sg.get("bold")), "underline": _b(sg.get("underline")),
                         "handwritten": _b(sg.get("handwritten")), "align": sa if sa in ("right", "left", "center") else None})
        if not segs: return None
        sz = str(b.get("size") or "normal").strip().lower()
        return {"type": "row", "align": None, "bold": _b(b.get("bold")), "bold_set": "bold" in b, "underline": False,
                "size": sz if sz in SIZES else "normal", "handwritten": False, "text": "", "rows": [], "segments": segs}
    if t == "pagebreak": return {"type": "pagebreak", "align": None, "bold": False, "bold_set": False, "underline": False, "size": "normal", "handwritten": False, "text": "", "rows": []}
    if t != "table" and not text.strip() and t not in ("stamp", "signature"):
        return None
    if t == "table" and not rows: return None
    al = str(b.get("align") or "").strip().lower()
    sz = str(b.get("size") or "normal").strip().lower()
    return {"type": t, "align": al if al in ALIGNS else None,
            "bold": _b(b.get("bold")), "bold_set": "bold" in b,
            "underline": _b(b.get("underline")),
            "size": sz if sz in SIZES else "normal",
            "handwritten": _b(b.get("handwritten")),
            "text": text.strip("\n") if t != "table" else "", "rows": rows}

def _merge_row_runs(blocks):
    """Consecutive field rows with the same number of fields are a grid: render them as a bordered table."""
    out = []; i = 0
    while i < len(blocks):
        b = blocks[i]
        segs = b.get("segments") or []
        if b.get("type") == "row" and len(segs) >= 2:
            n = len(segs); j = i
            while (j < len(blocks) and blocks[j].get("type") == "row"
                   and len(blocks[j].get("segments") or []) == n):
                j += 1
            if j - i >= 2:
                rows = [[sg.get("text", "") for sg in blocks[k]["segments"]] for k in range(i, j)]
                out.append({"type": "table", "align": None, "bold": False, "bold_set": False, "underline": False,
                            "size": "normal", "handwritten": False, "text": "", "rows": rows})
                i = j; continue
        out.append(b); i += 1
    return out

def _finish(kind, lang, blocks, border=False):
    _cut = len(blocks) > MAX_BLOCKS
    blocks = _merge_row_runs([x for x in (_norm_block(b) for b in blocks[:MAX_BLOCKS]) if x])
    unc = sum(b["text"].count(UNC) + sum(c.count(UNC) for r in b["rows"] for c in r)
              + sum(g["text"].count(UNC) for g in b.get("segments", [])) for b in blocks)
    kind = kind if kind in ("printed", "handwritten", "mixed", "unclear") else (
        "handwritten" if blocks and all(b["handwritten"] for b in blocks) else
        "mixed" if any(b["handwritten"] for b in blocks) else "printed")
    if lang not in ("ar", "en", "mixed"):
        alltxt = " ".join(b["text"] + " ".join(" ".join(r) for r in b["rows"]) for b in blocks)
        a, l = len(_AR.findall(alltxt)), len(_LAT.findall(alltxt))
        lang = "ar" if a and a >= 3 * l else ("en" if l and not a else "mixed")
    if _cut:      # never drop the tail of a page in silence: say it on the page itself
        blocks.append(_norm_block({"type": "paragraph", "text": f"[الصفحة فيها عناصر أكتر من الحد ({MAX_BLOCKS})، اتعرض أول {MAX_BLOCKS} عنصر فقط]"}))
    return {"kind": kind, "language": lang, "uncertain": unc, "blocks": blocks, "border": bool(border), "_norm": True}

def _plain_fallback(text):
    """No usable JSON: keep the lines. Blank line = paragraph break."""
    text = _clean(text).replace("\r\n", "\n")
    text = re.sub(r"^```[a-zA-Z]*\s*|\s*```\s*$", "", text.strip())
    blocks = []
    for para in re.split(r"\n\s*\n", text):
        para = "\n".join(l.rstrip() for l in para.split("\n") if l.strip())
        if para: blocks.append({"type": "paragraph", "text": para})
    return _finish(None, None, blocks)

def parse_doc(raw):
    """Defensive parse. Accepts dict, list of blocks, JSON text with code fences / trailing text /
    truncation. Returns a normalized doc, or None for empty input. Never raises."""
    try:
        if raw is None: return None
        if isinstance(raw, (bytes, bytearray)): raw = raw.decode("utf-8", "replace")
        obj = None
        if isinstance(raw, (dict, list)): obj = raw
        else:
            s = str(raw).strip()
            if not s: return None
            cands = [s]
            m = re.search(r"```(?:json)?\s*(.*?)```", s, re.S)
            if m: cands.append(m.group(1).strip())
            a, z = s.find("{"), s.rfind("}")
            if a >= 0 and z > a: cands.append(s[a:z + 1])
            for c in cands:
                try: obj = json.loads(c); break
                except Exception: continue
            if obj is None and "{" in s:
                # truncated / broken: rescue each complete block object (blocks contain no nested braces)
                found = []
                for m in re.finditer(r"\{(?:[^{}]|\{[^{}]*\})*\}", s):
                    try: o = json.loads(m.group(0))
                    except Exception: continue
                    if isinstance(o, dict) and ("segments" in o or "rows" in o or ("text" in o and ("type" in o or '"segments"' not in s))): found.append(o)
                if found: obj = {"blocks": found}
            if obj is None:
                if re.match(r"^[`\s]*(?:json)?\s*[\{\[]", s, re.I): return None   # broken JSON with nothing rescuable: never show it as text
                return _plain_fallback(s)
        if isinstance(obj, list): obj = {"blocks": obj}
        if not isinstance(obj, dict): return _plain_fallback(str(raw))
        bl = obj.get("blocks")
        if not isinstance(bl, list):
            for k in ("content", "lines", "paragraphs"):
                if isinstance(obj.get(k), list): bl = obj[k]; break
        if not isinstance(bl, list):
            if isinstance(obj.get("text"), str): bl = [{"type": "paragraph", "text": obj["text"]}]
            else: return None
        return _finish(str(obj.get("kind") or "").lower(), str(obj.get("language") or "").lower(), bl, _b(obj.get("border")))
    except Exception:
        return None


# ------------------------------------------------------------------ extract (the one network call)
BUDGET = 150.0          # seconds the whole attempt ladder may take before we stop trying
MAX_TRIES = 3

def _doc_of(out):
    """A usable doc from one model answer, or None (never raises)."""
    try:
        d = parse_doc(out)
        return d if (d and d.get("blocks")) else None
    except Exception:
        return None

def _one_ask(ask, prompt, mime, data, timeout, temperature):
    try: return ask(prompt, media=(mime, data), temperature=temperature, timeout=timeout)
    except Exception: return None

def extract(image_bytes, mime="image/jpeg", ask=None, prep=True, verify=True, tries=MAX_TRIES):
    """Photo -> doc dict, or None when no attempt produced a usable document.
    Attempts, in order: the cleaned image with the full prompt, then a different model order, then the raw photo with the
    compact prompt; if all fail, the free vision fallbacks get one turn. The whole ladder is bounded by BUDGET seconds.
    prep: deskew/crop/contrast first (ocr_prep). verify: second look that compares the draft with the image.
    `ask` is injectable for tests; default is llm.ask."""
    if not image_bytes: return None
    t0 = time.time()
    orig_mime = mime or "image/jpeg"
    clean, info = image_bytes, {}
    if prep:
        try:
            import ocr_prep
            clean, info = ocr_prep.prep(image_bytes)
            mime = "image/jpeg"
        except Exception: clean, info = image_bytes, {}
    own = ask is None
    llm = None
    if own:
        import llm
        ask = lambda *a, **k: llm.ask(*a, fc="ocr_layout", pages=1, **k)   # one page per call: the row carries the page cost
    # A real OCR engine first: it reads characters and reports a confidence per word, so an unreadable word is marked
    # [؟] instead of guessed. The vision model is only a fallback here, and its answer must never add a word the
    # engine did not read (see _engine_guard).
    eng_text = ""
    try:
        import ocr_engine
        if ocr_engine.available():
            r = ocr_engine.read(clean)
            if r and (r.get("text") or "").strip():
                d = parse_doc(ocr_engine.to_doc(r))
                if d and d.get("blocks"):
                    eng_text = r.get("text") or ""
                    if verify and time.time() - t0 <= BUDGET:
                        try:
                            draft = json.dumps({k: d[k] for k in ("kind", "language", "border", "blocks")}, ensure_ascii=False)
                            v = _doc_of(_one_ask(ask, VERIFY_PROMPT + draft[:60000], mime or orig_mime, clean, 90, 0.0))
                            if v and _sane_verify(d, v) and _engine_guard(eng_text, v): d = v
                        except Exception:
                            pass
                    d["_prep"] = dict(info or {}, engine="tesseract", langs=r.get("langs"))
                    d["unclear_ratio"] = r.get("unclear_ratio")
                    return d
    except Exception:
        pass
    plan = [(clean, mime or orig_mime, PROMPT, 120),
            (clean, mime or orig_mime, PROMPT, 90),
            (image_bytes, orig_mime, COMPACT_PROMPT, 60)]
    doc = None; used = 0
    for i in range(max(1, min(int(tries or 1), len(plan)))):
        if time.time() - t0 > BUDGET: break
        data, m, prompt, to = plan[i]
        used = i + 1
        if own:
            try: llm.set_pref(i)   # spread the attempts over the free models instead of hitting the same one
            except Exception: pass
        doc = _doc_of(_one_ask(ask, prompt, m, data, to, 0.1))
        if doc: break
    if doc is None and own and time.time() - t0 <= BUDGET:
        # every main attempt came back empty or unreadable: give the other free vision models one turn
        try: doc = _doc_of(llm._fallback(COMPACT_PROMPT, None, True, (orig_mime, image_bytes), 0.0, 90))
        except Exception: doc = None
    if doc is None: return None
    if verify and time.time() - t0 <= BUDGET:
        try:
            draft = json.dumps({k: doc[k] for k in ("kind", "language", "border", "blocks")}, ensure_ascii=False)
            v = _doc_of(_one_ask(ask, VERIFY_PROMPT + draft[:60000], mime or orig_mime, clean, 120, 0.0))
            if v and _sane_verify(doc, v): doc = v
        except Exception:
            pass
    info = dict(info or {})
    info["attempts"] = used
    doc["_prep"] = info
    return doc

def _engine_guard(eng_text, doc):
    """The engine's own text must contain the words the structure carries: a rewrite that adds a word the engine never
    read is rejected, so an invented word can never reach the user."""
    try:
        import ocr_engine
        return ocr_engine.containment(eng_text, to_text(doc)) >= 0.9
    except Exception:
        return False


READ_UNCLEAR_MIN = 0.15    # the share of unsure words that makes a page worth warning about


def reading_notes(doc):
    """What can honestly be said about how the page was read, in the customer's language.

    The handwriting note is only for a page a model that saw the image marked as handwritten. The second note is for a
    page the engine itself could not read: it names the measurement it has (a high share of unread words) and the two
    things that cause it, and it never claims to know which one it was."""
    out, d = [], (doc or {})
    if d.get("kind") in ("handwritten", "mixed"):
        out.append("✍️ فيه خط يد في المستند ده. قريته بأقصى دقة، والكلمات اللي مش واضحة علّمت عليها [؟] بدل ما أخمّن.")
    if d.get("kind") == "unclear" or float(d.get("unclear_ratio") or 0) >= READ_UNCLEAR_MIN:
        out.append("⚠️ الصفحة دي المحرك مش واثق في قراءتها (نسبة الكلمات اللي مش مقروءة عالية). لو فيها خط يد أو التصوير وحش، ارفعها أوضح وأنا أقراها تاني.")
    return out


def _sane_verify(a, b):
    """Accept the verify pass only when it did not drop content (guards against a lazy or truncated second answer)."""
    def n(d): return len(re.sub(r"\s+", "", to_text(d)))
    na, nb = n(a), n(b)
    return na > 0 and 0.85 * na <= nb <= 1.25 * na


# ------------------------------------------------------------------ plain text
def _display(b):
    """Text of a block as shown to the user (stamp / signature markers added when missing)."""
    t = b["text"]
    if b["type"] in ("stamp", "signature") and not _MARK.match(t):
        mk = "[ختم]" if b["type"] == "stamp" else "[توقيع]"
        t = (mk + " " + t.strip()).strip()
    return t

def _seg_display(g):
    t = g["text"]
    mk = {"logo": "[شعار]", "stamp": "[ختم]", "signature": "[توقيع]"}.get(g["kind"])
    if mk and not _MARK.match(t): t = (mk + " " + t).strip()
    return t

def _row_text(b):
    return "   ".join(x for x in (_seg_display(g) for g in b["segments"]) if x)

def to_text(doc, handwriting_marks=False):
    """Copyable text: every line kept, blank line between blocks, list items on consecutive lines,
    tables as aligned rows joined by ' | '. handwriting_marks=True prefixes handwritten blocks."""
    d = doc if (isinstance(doc, dict) and doc.get("_norm") is True) else parse_doc(doc)
    if not d: return ""
    out = []; prev_list = False; pg = 1; prev_row = False
    for b in d["blocks"]:
        if b["type"] == "pagebreak":
            pg += 1; out.append(f"――――― صفحة {pg} ―――――"); prev_list = False; prev_row = False; continue
        if b["type"] == "row":
            body = _row_text(b)
            if handwriting_marks and any(g["handwritten"] for g in b["segments"]): body = HAND_PREFIX + body
            if out and prev_row: out[-1] += "\n" + body
            else: out.append(body)
            prev_row = True; prev_list = False; continue
        prev_row = False
        if b["type"] == "table":
            ncol = max(len(r) for r in b["rows"])
            rows = [r + [""] * (ncol - len(r)) for r in b["rows"]]
            w = [max(len(r[i]) for r in rows) for i in range(ncol)]
            body = "\n".join(" | ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in rows)
        else:
            body = _display(b)
        if handwriting_marks and b["handwritten"]: body = HAND_PREFIX + body
        if b["type"] == "list_item" and prev_list and out: out[-1] += "\n" + body
        else: out.append(body)
        prev_list = b["type"] == "list_item"
    return "\n\n".join(out).strip() + "\n" if out else ""


# ------------------------------------------------------------------ docx
_RPR_ORDER = ["rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow", "emboss",
              "imprint", "noProof", "snapToGrid", "vanish", "webHidden", "color", "spacing", "w", "kern", "position", "sz", "szCs",
              "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout",
              "specVanish", "oMath"]

def _order_rpr(root):
    """Word is strict about the order of w:rPr children (schema sequence); sort them and drop duplicates."""
    from docx.oxml.ns import qn
    rank = {qn("w:" + n): i for i, n in enumerate(_RPR_ORDER)}
    for rpr in root.iter(qn("w:rPr")):
        kids = list(rpr)
        seen = set(); keep = []
        for k in kids:
            if k.tag in seen: continue
            seen.add(k.tag); keep.append(k)
        keep.sort(key=lambda k: rank.get(k.tag, 999))
        for k in kids: rpr.remove(k)
        for k in keep: rpr.append(k)

def to_docx(doc, path, highlight_uncertain=False):
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    d = doc if (isinstance(doc, dict) and doc.get("_norm") is True) else parse_doc(doc)
    if not d: d = {"kind": "printed", "language": "mixed", "uncertain": 0, "blocks": []}
    AL = {"center": WD_ALIGN_PARAGRAPH.CENTER, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY,
          "left": WD_ALIGN_PARAGRAPH.LEFT, "right": WD_ALIGN_PARAGRAPH.RIGHT}

    def run_fmt(r, size, bold, italic, underline, rtl):
        r.font.name = LATIN_FONT; r.font.size = Pt(size)
        r.bold = bold; r.italic = italic; r.underline = underline
        rPr = r._r.get_or_add_rPr()
        f = rPr.find(qn("w:rFonts"))
        if f is None: f = OxmlElement("w:rFonts"); rPr.insert(0, f)
        f.set(qn("w:ascii"), LATIN_FONT); f.set(qn("w:hAnsi"), LATIN_FONT); f.set(qn("w:eastAsia"), LATIN_FONT)
        f.set(qn("w:cs"), ARABIC_FONT if rtl else LATIN_FONT)
        if bold: rPr.append(OxmlElement("w:bCs"))
        if italic: rPr.append(OxmlElement("w:iCs"))
        if rtl: rPr.append(OxmlElement("w:rtl"))
        e = OxmlElement("w:szCs"); e.set(qn("w:val"), str(int(size * 2))); rPr.append(e)

    def para_dir(p, rtl, align):
        """align = physical side. Inside a w:bidi paragraph jc is logical (start/end), so left/right swap."""
        a = AL.get(align or "")
        if rtl:
            pPr = p._p.get_or_add_pPr()
            e = OxmlElement("w:bidi")
            pPr.insert_element_before(e, "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
                                      "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
                                      "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl",
                                      "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
            if a is None: a = WD_ALIGN_PARAGRAPH.RIGHT
            a = {WD_ALIGN_PARAGRAPH.RIGHT: WD_ALIGN_PARAGRAPH.LEFT,
                 WD_ALIGN_PARAGRAPH.LEFT: WD_ALIGN_PARAGRAPH.RIGHT}.get(a, a)
        elif a is None:
            a = WD_ALIGN_PARAGRAPH.LEFT
        p.alignment = a

    def add_text(p, text, size, bold, italic, underline, rtl):
        lines = text.split("\n")
        for i, ln in enumerate(lines):
            if i: p.add_run().add_break()
            parts = re.split(r"(\[؟\])", ln) if highlight_uncertain else [ln]
            for part in parts:
                if part == "": continue
                r = p.add_run(part)
                run_fmt(r, size, bold, italic, underline, rtl and _has_ar(part))
                if highlight_uncertain and part == UNC: r.font.highlight_color = WD_COLOR_INDEX.YELLOW

    def tbl_borders(tbl):
        tblPr = tbl._tbl.tblPr
        bd = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            e = OxmlElement("w:" + side)
            e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "6"); e.set(qn("w:space"), "0"); e.set(qn("w:color"), "000000")
            bd.append(e)
        for tag in ("w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook"):
            a = tblPr.find(qn(tag))
            if a is not None: a.addprevious(bd); return
        tblPr.append(bd)

    def tbl_bidi(tbl):
        tblPr = tbl._tbl.tblPr; e = OxmlElement("w:bidiVisual")
        for tag in ("w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd",
                    "w:tblLayout", "w:tblCellMar", "w:tblLook"):
            a = tblPr.find(qn(tag))
            if a is not None: a.addprevious(e); return
        tblPr.append(e)

    D = Document()
    s = D.sections[0]
    s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    s.left_margin = s.right_margin = Cm(2.2); s.top_margin = s.bottom_margin = Cm(2.0)
    st = D.styles["Normal"]; st.font.name = LATIN_FONT; st.font.size = Pt(12)
    f = st.element.get_or_add_rPr().find(qn("w:rFonts"))
    if f is None: f = OxmlElement("w:rFonts"); st.element.get_or_add_rPr().insert(0, f)
    for a in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
        if f.get(qn(a)) is not None: del f.attrib[qn(a)]
    for a in ("w:ascii", "w:hAnsi", "w:eastAsia"): f.set(qn(a), LATIN_FONT)
    f.set(qn("w:cs"), ARABIC_FONT)
    doc_ar = d["language"] == "ar"
    # lines ended by a manual break (the original's line ends) must not be stretched in justified paragraphs
    cp = D.settings.element.find(qn("w:compat"))
    if cp is not None: cp.insert(0, OxmlElement("w:doNotExpandShiftReturn"))
    tl = D.settings.element.find(qn("w:themeFontLang"))
    if tl is not None: tl.set(qn("w:bidi"), "ar-SA")

    if d.get("border"):
        pb = OxmlElement("w:pgBorders"); pb.set(qn("w:offsetFrom"), "page")
        for side in ("top", "left", "bottom", "right"):
            e = OxmlElement("w:" + side); e.set(qn("w:val"), "single"); e.set(qn("w:sz"), "8"); e.set(qn("w:space"), "24"); e.set(qn("w:color"), "000000"); pb.append(e)
        sp_ = s._sectPr
        anchor = sp_.find(qn("w:pgMar"))
        if anchor is not None: anchor.addnext(pb)
        else: sp_.append(pb)
    for b in d["blocks"]:
        t = b["type"]
        if t == "pagebreak":
            D.add_page_break(); continue
        if t == "row":
            segs = b["segments"]; n = len(segs); size = SIZES[b["size"]]
            alltxt = " ".join(g["text"] for g in segs)
            rrtl = doc_ar or _is_rtl(alltxt, doc_ar)
            tbl = D.add_table(rows=1, cols=n)
            tbl.autofit = False
            if rrtl: tbl_bidi(tbl)
            order = segs   # bidiVisual puts cell 1 at the right edge, so reading order = cell order
            width = 16.6 / n
            for ci, g in enumerate(order):
                cell = tbl.cell(0, ci); cell.width = Cm(width)
                p = cell.paragraphs[0]
                txt = _seg_display(g)
                if g["handwritten"]: txt = HAND_PREFIX + txt
                crtl = _is_rtl(txt, rrtl) if txt else rrtl
                al = g["align"] or ("center" if g["kind"] in ("logo", "stamp", "signature") else None)
                if al is None: al = ("right" if crtl else "left") if n == 1 else ("right" if (crtl and ci == 0) else "left" if (not crtl and ci == 0) else "center" if 0 < ci < n - 1 else ("left" if crtl else "right"))
                para_dir(p, crtl, al)
                p.paragraph_format.space_after = Pt(2)
                if txt: add_text(p, txt, size, g["bold"] or b["bold"], g["kind"] in ("stamp", "signature"), g["underline"], crtl)
            sp = D.add_paragraph(); sp.paragraph_format.space_after = Pt(0); sp.paragraph_format.line_spacing = 0.4
            for r_ in sp.runs: pass
            continue
        size = SIZES[b["size"]]
        bold = b["bold"] or (t in ("title", "letterhead", "heading") and not b["bold_set"])
        if t == "table":
            rows = b["rows"]; ncol = max(len(r) for r in rows)
            if b["handwritten"]:
                p = D.add_paragraph(); para_dir(p, True, "right"); add_text(p, HAND_PREFIX.strip(), 10, False, True, False, True)
            cells = [c for r in rows for c in r if c]
            trtl = (sum(_is_rtl(c, doc_ar) for c in cells) * 2 >= len(cells)) if cells else doc_ar
            tbl = D.add_table(rows=len(rows), cols=ncol)
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            tbl_borders(tbl)
            if trtl: tbl_bidi(tbl)
            for ri, r in enumerate(rows):
                for ci in range(ncol):
                    txt = r[ci] if ci < len(r) else ""
                    p = tbl.cell(ri, ci).paragraphs[0]
                    crtl = trtl if (not txt or not _LAT.search(txt) or _has_ar(txt)) and trtl else _is_rtl(txt, doc_ar)
                    para_dir(p, crtl, b["align"] if b["align"] in ("center",) else None)
                    p.paragraph_format.space_after = Pt(2)
                    if txt: add_text(p, txt, size, bold, False, b["underline"], crtl)
            sp = D.add_paragraph(); sp.paragraph_format.space_after = Pt(4)
            continue
        text = _display(b)
        if b["handwritten"]: text = HAND_PREFIX + text
        rtl = _is_rtl(text, doc_ar)
        italic = t in ("stamp", "signature")
        align = "center" if t in ("stamp", "signature") else b["align"]
        if align is None and (t in ("title", "letterhead") or text.lstrip().startswith("[شعار]")): align = "center"
        p = D.add_paragraph()
        para_dir(p, rtl, align)
        pf = p.paragraph_format
        pf.line_spacing = 1.15
        pf.space_after = Pt(3 if t == "list_item" else 8)
        if t in ("title", "heading"): pf.keep_with_next = True
        add_text(p, text, size, bold, italic, b["underline"], rtl)
    D.core_properties.title = "Document"
    _order_rpr(D.element); _order_rpr(D.styles.element)
    D.save(path)
    return path


def merge_pages(docs):
    """Several single-page docs (scanned PDF pages, in order) -> one doc with a pagebreak between pages."""
    blocks = []; kinds = set(); langs = set()
    for i, d in enumerate(x for x in docs if x):
        if i and blocks: blocks.append({"type": "pagebreak"})
        blocks += d["blocks"]; kinds.add(d.get("kind")); langs.add(d.get("language"))
    kinds = {k for k in kinds if k}
    # handwriting wins, then a page the engine could not read, then a clean printed page: "mixed" is never used to mean
    # "printed and unclear", because a reader of this field takes it as handwriting.
    kind = ("handwritten" if kinds == {"handwritten"} else "mixed" if "handwritten" in kinds else
            "unclear" if "unclear" in kinds else "printed")
    lang = langs.pop() if len(langs) == 1 else "mixed"
    out = _finish(kind, lang, blocks, any(x.get("border") for x in docs if x))
    out["unclear_ratio"] = max([float(x.get("unclear_ratio") or 0) for x in docs if x] or [0.0])
    return out


def render(raw, docx_path):
    """Convenience: (doc, text, docx_path) from raw model output / dict."""
    d = parse_doc(raw)
    if not d: return None, "", None
    return d, to_text(d), to_docx(d, docx_path)
