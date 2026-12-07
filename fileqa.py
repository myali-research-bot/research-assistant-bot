"""fileqa.py - an answer taken from one page of the customer's own file.

The customer's file is the only source: nothing is searched, and nothing from outside it is added.

Two rules hold the whole thing together:
  * an answer is quoted. The writer must return a sentence copied from the page it names, and that sentence is checked
    against the text actually extracted from that page. A page number can never point at words the file does not have.
  * a refusal is decided before any model is called. If no page carries the words of the question, the answer is
    "not in the file" and no provider is asked at all: a model asked anyway will sometimes produce one.

Providers: the pages of a customer's file are file content. Every call that carries them is tagged
(llm.ask(..., fc=...)), so only the providers router.py allows for file content may serve it; with none of them free the
call raises CapacityError and nothing falls back to the old route. This module never imports a provider or a key.

Page numbers: a page number is only ever one the document really has.
  * a PDF has real pages, so the number is read from the file;
  * a Word file has none inside it, so it is rendered to PDF first (the same LibreOffice render the page count for
    pricing already uses) and the number is a page of that render, not a guess;
  * a scanned page has no text layer, so it is read by the local OCR engine (ocr_engine, Tesseract) and keeps its own
    number. OCR goes through no provider at all: the picture of a customer's page never leaves the process.
"""
import math, os, re

MAX_PAGES = 80              # a file longer than this is refused, honestly, instead of half-read
MAX_CHARS = 400000          # hard cap on extracted text, so one upload cannot fill the process
CHUNK = 900                 # characters per searchable chunk
OVERLAP = 150               # characters carried into the next chunk, so a sentence on the edge is not lost
TOP = 3                     # pages offered to the writer
MIN_COVER = 0.5             # share of the question's words a page must carry before it may answer
MIN_QUOTE = 12              # a shorter quote proves nothing: any two words appear in any file
PROMPT_CHARS = 6000         # keeps the call inside the smallest free provider's per-request cap
MIN_PAGE_TEXT = 25          # fewer letters than this on a page means it carries no text layer: the page is a picture
OCR_DPI = 200               # a scanned page is rendered at this resolution before the OCR engine reads it
OCR_MAX_PAGES = 20          # pages read by OCR in one file: a longer scan is refused honestly, never half-read
CONVERT_EXT = (".docx", ".doc", ".odt", ".rtf")   # rendered to PDF first, so the page numbers are real

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")
_NON_WORD = re.compile(r"[^\w\u0600-\u06FF]+", re.U)
_AR_PUNCT = re.compile(r"[\u060C\u061B\u061F\u066A-\u066D\u06D4]")
_STOP = set("""
في من على عن الى إلى اللي اللى اللي هو هي هم ان أن إن انه إنه كان كانت يكون تكون ده دي دا كده كدا ثم او أو و لكن بس
كل بعد قبل بين عند مع هل ما لا مش مو يعني ازاي إزاي ليه ليش امتى إمتى ايه إيه مين كام كم ذكر ذكرت اذكر قل قول
the a an of in on at to for and or but is are was were be been this that these those it its as by with from what
which who whom how why when where does do did can could should would will shall not no yes there their they them
""".split())
_PREFIX = ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ف", "ب", "ك", "ل")


def norm(t):
    """Lower-case Latin, unify the Arabic letter shapes that a search must treat as one, drop diacritics and punctuation."""
    t = (t or "")
    t = _TASHKEEL.sub("", t)
    t = (t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ٱ", "ا")
          .replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي"))
    t = _AR_PUNCT.sub(" ", t)
    t = t.lower()
    t = _NON_WORD.sub(" ", t)
    return " ".join(t.split())


def _stem(w):
    """The light stem Arabic needs for a search to find a word: a leading و/ب/ك/ل and a following ال are not part of it."""
    for p in _PREFIX:
        if w.startswith(p) and len(w) - len(p) >= 3:
            return w[len(p):]
    return w


def terms(t):
    """The words a question is really made of: normalized, stemmed, without the words every sentence carries."""
    out = []
    for w in norm(t).split():
        if w in _STOP or len(w) < 2:
            continue
        s = _stem(w)
        if s in _STOP or len(s) < 2:
            continue
        out.append(s)
    return out


# ---------------------------------------------------------------- reading a file into numbered pages
def _fitz():
    try:
        import pymupdf as m
        return m
    except Exception:
        import fitz as m
        return m


def _office_to_pdf(path):
    """Render a Word file to PDF, so the pages we cite are pages the document really has. None when it cannot.
    The same LibreOffice call the page count for pricing already uses, with its own profile so two conversions at once
    never share one."""
    import shutil, subprocess, tempfile
    if not shutil.which("soffice"): return None
    wd = tempfile.mkdtemp(prefix="fqa_pdf_"); prof = tempfile.mkdtemp(prefix="lo_prof_")
    try:
        subprocess.run(["soffice", "-env:UserInstallation=file://" + prof, "--headless", "--norestore",
                        "--nolockcheck", "--convert-to", "pdf", "--outdir", wd, path],
                       capture_output=True, timeout=180)
        out = os.path.join(wd, os.path.splitext(os.path.basename(path))[0] + ".pdf")
        return out if os.path.exists(out) else None
    except Exception:
        return None
    finally:
        try: shutil.rmtree(prof, ignore_errors=True)
        except Exception: pass


def _thin(t):
    """A page with almost no letters carries no text layer."""
    return len(re.sub(r"\s", "", t or "")) < MIN_PAGE_TEXT


def read_pages(path):
    """(pages, err, notes). pages = [{"n": 1, "text": ...}] for every page that carries text, notes =
    {"converted": bool, "ocr_pages": n}. err = None | unsupported | convert_failed | too_big | no_ocr | ocr_too_many |
    no_text | unreadable. A page number is only ever what the document says."""
    low = str(path or "").lower()
    converted = False
    src = path
    if low.endswith(CONVERT_EXT):
        src = _office_to_pdf(path)
        if not src: return [], "convert_failed", {}
        converted = True
    elif not low.endswith(".pdf"):
        return [], "unsupported", {}
    pages, err, ocr_n = _read_pdf(src)
    return pages, err, {"converted": converted, "ocr_pages": ocr_n}


def _read_pdf(path):
    """(pages, err, ocr_pages) for one PDF. A page with no text layer is read by the local OCR engine and keeps its
    own number: nothing is renumbered and nothing is invented."""
    try:
        m = _fitz(); doc = m.open(path)
    except Exception:
        pages = _pages_pdfplumber(path)
        if pages: return pages, None, 0
        return [], ("unreadable" if not _has_pdf_pages(path) else "no_text"), 0
    ocr_n = 0
    try:
        if doc.page_count > MAX_PAGES: return [], "too_big", 0
        pages = []
        for i, pg in enumerate(doc, 1):
            try: t = pg.get_text() or ""
            except Exception: t = ""
            pages.append({"n": i, "text": t})
        thin = [p["n"] for p in pages if _thin(p["text"])]
        if thin:
            try:
                import ocr_engine as eng
            except Exception:
                eng = None
            if eng is None or not eng.available(): return [], "no_ocr", 0
            if len(thin) > OCR_MAX_PAGES: return [], "ocr_too_many", 0
            for n in thin:
                try: png = doc[n - 1].get_pixmap(dpi=OCR_DPI).tobytes("png")
                except Exception: png = None
                if not png: continue
                try: r = eng.read(png)
                except Exception: r = None
                txt = (r or {}).get("text") or ""
                if txt.strip():
                    pages[n - 1]["text"] = txt; ocr_n += 1
    finally:
        try: doc.close()
        except Exception: pass
    pages = [p for p in pages if str(p["text"]).strip()]
    if not pages: return [], "no_text", ocr_n
    if sum(len(p["text"]) for p in pages) > MAX_CHARS: return [], "too_big", ocr_n
    return pages, None, ocr_n


def _pages_pdfplumber(path):
    """The second reader, for a PDF the first one could not open. Same shape, real page numbers."""
    out = []
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                return []
            for i, pg in enumerate(pdf.pages, 1):
                t = pg.extract_text() or ""
                if t.strip():
                    out.append({"n": i, "text": t})
    except Exception:
        return []
    return out


def _has_pdf_pages(path):
    try:
        m = _fitz()
        with m.open(path) as doc:
            return doc.page_count > 0
    except Exception:
        return False


# ---------------------------------------------------------------- the searchable index
def build(path, chunk=CHUNK, overlap=OVERLAP):
    """(index, err) for one file. The index holds the numbered pages, the searchable chunks and the page text a quote
    is checked against. Nothing is kept on disk: the caller holds it for the life of the session."""
    pages, err, notes = read_pages(path)
    if err:
        return None, err
    idx, err2 = index_pages(pages, chunk, overlap)
    if idx and notes: idx.update(notes)
    return idx, err2


def index_pages(pages, chunk=CHUNK, overlap=OVERLAP):
    """(index, err) from numbered pages already read: [{"n": 1, "text": "..."}]. Split out of build() so the search
    and the quote check can be tested on text without a file, and so a caller that already has the pages reuses them."""
    pages = [p for p in (pages or []) if str(p.get("text") or "").strip()]
    if not pages:
        return None, "no_text"
    if len(pages) > MAX_PAGES or sum(len(p["text"]) for p in pages) > MAX_CHARS:
        return None, "too_big"
    chunks = []
    for p in pages:
        for piece in _split(p["text"], chunk, overlap):
            t = terms(piece)
            if not t:
                continue
            tf = {}
            for w in t:
                tf[w] = tf.get(w, 0) + 1
            chunks.append({"page": p["n"], "text": piece, "len": len(t), "tf": tf, "set": set(t)})
    if not chunks:
        return None, "no_text"
    df = {}
    for c in chunks:
        for w in c["set"]:
            df[w] = df.get(w, 0) + 1
    idx = {"pages": len(pages), "chunks": chunks, "df": df, "N": len(chunks),
           "lang": _script(" ".join(p["text"] for p in pages)),
           "avgdl": sum(c["len"] for c in chunks) / float(len(chunks)),
           "page_text": {p["n"]: norm(p["text"]) for p in pages},
           "chars": sum(len(p["text"]) for p in pages)}
    return idx, None


def _split(text, size, overlap):
    """Split one page into pieces on whitespace, keeping a little of the end of each piece at the start of the next."""
    text = " ".join((text or "").split())
    if len(text) <= size:
        return [text] if text else []
    out, i = [], 0
    while i < len(text):
        piece = text[i:i + size]
        if i + size < len(text):
            cut = piece.rfind(" ")
            if cut > size // 2:
                piece = piece[:cut]
        if piece.strip():
            out.append(piece.strip())
        i += max(1, len(piece) - overlap)
    return out


# ---------------------------------------------------------------- finding the page that answers the question
def _script(t):
    """"ar" when the text is mostly Arabic letters, "latin" when it is mostly Latin ones, None when it says nothing."""
    t = t or ""
    ar = len(re.findall(r"[\u0621-\u064A]", t))
    la = len(re.findall(r"[A-Za-z]", t))
    if ar == 0 and la == 0: return None
    return "ar" if ar >= la else "latin"
def _idf(idx, w):
    n = idx["df"].get(w, 0)
    return math.log(1 + (idx["N"] - n + 0.5) / (n + 0.5))


def search(idx, question, k=TOP, k1=1.2, b=0.6):
    """[(score, coverage, chunk)] best first. BM25 over the chunks, plus the share of the question's words a chunk holds."""
    qt = terms(question)
    if not qt:
        return []
    uniq = sorted(set(qt))
    out = []
    for c in idx["chunks"]:
        s = 0.0
        for w in uniq:
            f = c["tf"].get(w, 0)
            if not f:
                continue
            s += _idf(idx, w) * (f * (k1 + 1)) / (f + k1 * (1 - b + b * c["len"] / idx["avgdl"]))
        if s <= 0:
            continue
        cov = len(set(uniq) & c["set"]) / float(len(uniq))
        out.append((s, cov, c))
    out.sort(key=lambda x: (-x[1], -x[0]))
    return out[:k]


def _prompt(question, picks):
    """The writer sees the question and the numbered pieces of the file, nothing else."""
    body = []
    used = 0
    for c in picks:
        piece = "[صفحة %d]\n%s" % (c["page"], c["text"])
        if used + len(piece) > PROMPT_CHARS:
            break
        body.append(piece)
        used += len(piece)
    return ("أنت تجيب على سؤال من داخل ملف واحد فقط. المقتطفات دي كل اللي عندك، وكل مقتطف معاه رقم صفحته في الملف.\n"
            "القواعد:\n"
            "١. جاوب من المقتطفات بس. ممنوع أي معلومة من برّه الملف، حتى لو إنت عارفها.\n"
            "٢. لو المقتطفات مش فيها الإجابة، ارجع found=false وما تخترعش إجابة.\n"
            "٣. quote: جملة منسوخة حرفياً من المقتطف اللي جبت منه الإجابة، من غير أي تغيير في الكلمات.\n"
            "٤. page: رقم الصفحة اللي الجملة دي فيها زي ما هو مكتوب في المقتطف.\n"
            "٥. الإجابة باللغة اللي السؤال بيها، وفي جملة أو جملتين، من غير أي زيادة.\n"
            "أعد JSON فقط بالشكل ده:\n"
            '{"found": true أو false, "answer": "...", "page": رقم, "quote": "..."}\n\n'
            "<السؤال>\n%s\n</السؤال>\n\n<المقتطفات>\n%s\n</المقتطفات>" % (question, "\n\n".join(body)))


def _page_int(v):
    try:
        return int(str(v).translate(_AR_DIGITS).strip())
    except Exception:
        return None


def _check(j, picks, idx):
    """The writer's answer, checked against the file. None = the answer cannot be trusted, ask once more."""
    if not isinstance(j, dict):
        return None
    f = j.get("found")
    if f is False or str(f).strip().lower() in ("false", "0", "no", "لا"):
        return {"ok": False, "why": "not_in_file"}
    ans = " ".join(str(j.get("answer") or "").split())
    quote = " ".join(str(j.get("quote") or "").split())
    if not ans:
        return {"ok": False, "why": "not_in_file"}
    if not quote:
        return None                     # an answer with no quote cannot be pointed at a page
    qn = norm(quote)
    if len(qn) < MIN_QUOTE:
        return None                     # too short to prove anything
    offered = [c["page"] for c in picks]
    hit = [p for p in offered if qn in idx["page_text"].get(p, "")]
    if not hit:
        return {"ok": False, "why": "quote_not_in_file"}   # the sentence is not on any page we gave it
    page = _page_int(j.get("page"))
    corrected = page is not None and page not in hit
    if page not in hit:
        page = hit[0]                   # the quote is the evidence: the number follows the quote, never the reverse
    return {"ok": True, "answer": ans, "page": page, "quote": quote, "corrected": corrected}


def answer(idx, question, ask, top=TOP, min_cover=MIN_COVER, translate=None):
    """{"ok": True, answer, page, quote} or {"ok": False, why}. ask(prompt, json_mode=True) is the tagged call.
    translate(question, lang) -> the question in the document's own language, or None. It is only asked for when the
    question is written in another script and the file itself answered nothing: "not in the file" must never be said
    about an answer the file does have, just because the question was in another language.
    why: not_in_file | empty_question | unavailable | unverified."""
    q = " ".join(str(question or "").split())
    if not terms(q):
        return {"ok": False, "why": "empty_question"}
    ranked = search(idx, q, top)
    picks = [c for _s, cov, c in ranked if cov >= min_cover]
    if not picks and translate is not None:
        ql, fl = _script(q), idx.get("lang")
        if ql and fl and ql != fl:
            try: tq = translate(q, fl)
            except Exception: tq = None
            if tq and terms(tq):
                picks = [c for _s, cov, c in search(idx, tq, top) if cov >= min_cover]
    if not picks:
        return {"ok": False, "why": "not_in_file"}      # decided here, before any provider is asked
    prompt = _prompt(q, picks)
    last = None
    for _ in range(2):
        try:
            j = ask(prompt, json_mode=True)
        except Exception:
            return {"ok": False, "why": "unavailable"}  # no compliant provider, or it failed: never a guessed answer
        r = _check(j, picks, idx)
        if r is not None:
            if r.get("ok"):
                r["pages"] = sorted({c["page"] for c in picks})
            return r
        last = j
    return {"ok": False, "why": "unverified"}
