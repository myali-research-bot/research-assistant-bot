# -*- coding: utf-8 -*-
"""
modA_similarity.py — وحدة فحص التشابه وإعادة الصياغة (وحدة مستقلة للبوت).

لا تستورد bot.py. المدخلات + دالة progress فقط، والمخرجات ملفات + نص.

الوظائف العامة:
    check_similarity(src, workdir, progress) -> dict
        فحص تشابه تقديري مقابل مصادر مفتوحة (Crossref, OpenAlex, Wikipedia ar/en,
        Europe PMC، و Semantic Scholar اختياريًا). ينتج تقرير Word + PDF مع
        تمييز المقاطع المطابقة بالأصفر وجدول بالمصادر.
    rewrite(text, mode, lang, progress) -> str
        إعادة صياغة/تنسيق/تبسيط/اختصار/توسيع مع الحفاظ على التوثيق والأرقام.
    rewrite_to_lower_similarity(text, matched_chunks, progress) -> str
        إعادة صياغة المقاطع المُعلَّمة فقط لتقليل التشابه.

يعتمد على llm.ask من llm.py (وسيط واحد لكل نداء Gemini). كل الأخطاء تُعالج لكل
مقطع على حدة، ولا تُفشل المهمة كلها.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

try:  # python-docx
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    _DOCX_OK = True
except Exception:  # pragma: no cover
    _DOCX_OK = False

try:
    import llm  # helper المُقدَّم من المشروع (llm.ask / llm.LLMError)
except Exception:  # pragma: no cover - dry run بدون llm.py
    llm = None


# --------------------------------------------------------------------------
# ثوابت
# --------------------------------------------------------------------------
FONT = "Simplified Arabic"
LATIN_FONT = "Times New Roman"   # لتقارير المستندات الإنجليزية
_REPORT_RTL = True               # يضبطه _write_report حسب لغة المستند
BODY_PT = 14
SMALL_PT = 11
TITLE_PT = 20
HEAD_PT = 15

DEADLINE_SIM = 540.0      # ثانية (9 دقائق) لفحص التشابه
DEADLINE_REWRITE = 420.0  # ثانية لإعادة الصياغة

CHUNK_WORDS = 25
CHUNKS_TARGET = 40
SHINGLE_N = 5
MATCH_THRESHOLD = 0.25
MAX_CANDIDATES = 8
MAX_TEXT_CHARS = int(os.environ.get("SIM_MAX_CHARS", "3000000"))   # no more cutting a long thesis to its first third: passages are sampled over the WHOLE text

# ويكيميديا تردّ 429 على أي User-Agent بلا وسيلة تواصل. يُفضّل أن يضبط المُجمِّع
# MODA_CONTACT ببريد المالك أو رابط مستودعه.
_CONTACT = os.environ.get("MODA_CONTACT",
                         "academic-assistant-bot@users.noreply.github.com")
USER_AGENT = (f"AcademicAssistantBot/1.0 (academic similarity checker; "
              f"contact: {_CONTACT}) python-requests")
_MAILTO = os.environ.get("CROSSREF_MAILTO", _CONTACT).strip()

# ملاحظات آخر تشغيل (لا تغيّر توقيع الدوال)
LAST_NOTES = []


# --------------------------------------------------------------------------
# أدوات نصية
# --------------------------------------------------------------------------
_AR_DIAC = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed\u0640]")
_TOKEN_JUNK = re.compile(r"[^\w\u0600-\u06ff]+", re.UNICODE)

_AR_STOP = set(
    """في من على إلى عن أن إن كان كانت هذا هذه ذلك التي الذي مع أو ثم قد لقد
    ما لا لم لن هو هي هم كل بعض بين بعد قبل حيث كما عند منذ حتى إذا لكن غير
    هناك هنا أيضا أيضاً يكون تكون وهو وهي ولا وما ومن وفي على إليه عليها به بها
    له لها لهم ذات ذو أي أيُّ وقد فقد""".split()
)
_EN_STOP = set(
    """the a an and or of to in for on with by from as at is are was were be been
    being that this these those it its their there here which who whom whose what
    we they he she you i not no but if then than so such can could may might
    have has had do does did into about over under between among during""".split()
)


def _ltr(txt: str) -> str:
    """يغلّف قيمة لاتينية/رقمية بعلامتي LTR حتى تُعرض صحيحة داخل نص عربي."""
    return "\u202a" + str(txt) + "\u202c"


def _now_str() -> str:
    return time.strftime("%Y-%m-%d %H:%M")


def _norm_token(w: str) -> str:
    w = w.strip().lower()
    w = _AR_DIAC.sub("", w)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"),
                 ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي"), ("ة", "ه")):
        w = w.replace(a, b)
    w = _TOKEN_JUNK.sub("", w)
    return w


def _norm_tokens(text: str):
    out = []
    for raw in (text or "").split():
        t = _norm_token(raw)
        if t:
            out.append(t)
    return out


def _shingles(tokens, n=SHINGLE_N):
    if len(tokens) < n:
        return [tuple(tokens)] if tokens else []
    return [tuple(tokens[i:i + n]) for i in range(len(tokens) - n + 1)]


def _clean_spaces(t: str) -> str:
    t = (t or "").replace("\u200f", "").replace("\u200e", "").replace("\ufeff", "")
    t = re.sub(r"[ \t\u00a0]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


# --------------------------------------------------------------------------
# استخراج النص
# --------------------------------------------------------------------------
def _read_text_file(path: str) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1256", "latin-1"):
        try:
            with open(path, "r", encoding=enc) as f:
                return f.read()
        except UnicodeDecodeError:
            continue
        except Exception:
            break
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "replace")


def _extract_docx(path: str) -> str:
    doc = Document(path)
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _extract_pdf(path: str) -> str:
    out = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", path, "-"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
    )
    txt = out.stdout.decode("utf-8", "replace")
    if not txt.strip():
        try:  # pdfplumber كخطة بديلة
            import pdfplumber  # type: ignore

            with pdfplumber.open(path) as pdf:
                txt = "\n".join((pg.extract_text() or "") for pg in pdf.pages[:60])
        except Exception:
            pass
    return txt


def extract_text(src: dict, workdir: str = ".") -> tuple[str, str]:
    """يرجع (النص، وصف المصدر). يقبل path أو text أو كلاهما."""
    src = src or {}
    path = (src.get("path") or "").strip()
    text = src.get("text") or ""
    name = "نص مُرسل"
    if path and os.path.exists(path):
        name = os.path.basename(path)
        ext = os.path.splitext(path)[1].lower()
        try:
            if ext == ".pdf":
                text = _extract_pdf(path)
            elif ext in (".docx", ".doc"):
                text = _extract_docx(path)
            elif ext in (".txt", ".md", ".csv"):
                text = _read_text_file(path)
            elif ext in (".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".heic"):
                if not text:
                    raise ValueError("الصور تُقرأ نصيًا في البوت (OCR) ثم تُمرَّر كنص.")
            elif not text:
                text = _read_text_file(path)
        except Exception as exc:
            if not text:
                raise ValueError(f"تعذر استخراج النص من الملف: {exc}")
    text = _clean_spaces(text)
    if not text:
        raise ValueError("لا يوجد نص لفحصه.")
    return text, name


# --------------------------------------------------------------------------
# تنظيف: المراجع والمقتبسات
# --------------------------------------------------------------------------
_REF_HEAD = re.compile(
    r"^[\s#*\-–—]*(?:references|bibliography|works\s+cited|literature\s+cited|"
    r"المراجع(?:\s+والمصادر)?|المصادر(?:\s+والمراجع)?|قائمة\s+المراجع|"
    r"قائمة\s+المصادر|مراجع\s+ومصادر|المصادر\s+والمراجع)\s*:?\s*$",
    re.IGNORECASE | re.UNICODE,
)


def strip_references(text: str) -> tuple[str, int]:
    """يحذف قسم المراجع/المصادر إن وُجد كعنوان مستقل."""
    lines = text.split("\n")
    cut = None
    for i, line in enumerate(lines):
        if len(line.strip()) <= 40 and _REF_HEAD.match(line.strip()):
            cut = i  # آخر عنوان (الأقرب لنهاية الملف)
    if cut is None:
        return text, 0
    removed = len("\n".join(lines[cut:]))
    kept = "\n".join(lines[:cut]).strip()
    if len(kept) < 200:  # لا تقتطع النص كله
        return text, 0
    return kept, removed


_QUOTE_PATTERNS = [
    re.compile(r"^[ \t]*>.*$", re.MULTILINE),                      # blockquote
    re.compile(r"«[^»]{60,}»"),                                     # عربي مطوّل
    re.compile(r"“[^”]{60,}”"),
    re.compile(r"\"[^\"]{60,}\""),
]


def strip_quotes(text: str) -> tuple[str, int]:
    """يحذف المقتبسات الطويلة (أكثر من ~10 كلمات) لأنها ليست كلام المؤلف."""
    removed = 0
    out = text
    for pat in _QUOTE_PATTERNS:
        def _rep(m):
            nonlocal removed
            removed += len(m.group(0))
            return " "
        out = pat.sub(_rep, out)
    return _clean_spaces(out), removed


# --------------------------------------------------------------------------
# تقطيع
# --------------------------------------------------------------------------
def sample_chunks(text: str, target: int = CHUNKS_TARGET, size: int = CHUNK_WORDS):
    """يوزّع ~target مقطعًا من size كلمة على كامل النص."""
    words = text.split()
    total = len(words)
    if total < 40:
        size = max(8, total // 3 or 8)
    if total <= size:
        return [{"idx": 0, "start": 0, "words": words, "text": " ".join(words)}] if words else []
    span = total - size
    n = min(target, span + 1)
    step = max(1, span // max(1, n - 1)) if n > 1 else span
    chunks, seen = [], set()
    start = 0
    while start <= span and len(chunks) < target:
        seg = words[start:start + size]
        key = start // max(1, step // 2 or 1)
        if key not in seen:
            seen.add(key)
            chunks.append({"idx": len(chunks), "start": start, "words": seg,
                           "text": " ".join(seg)})
        start += step
    return chunks


def _chunk_usable(chunk_text: str) -> bool:
    toks = _norm_tokens(chunk_text)
    if len(toks) < 6:
        return False
    letters = sum(1 for t in toks if re.search(r"[A-Za-z\u0600-\u06ff]", t))
    if letters < max(4, int(0.45 * len(toks))):
        return False
    if len(set(toks)) < max(4, int(0.35 * len(toks))):  # تكرار مفرط (جداول/أرقام)
        return False
    return True


# --------------------------------------------------------------------------
# نداءات المصادر المفتوحة
# --------------------------------------------------------------------------
class _Gate:
    def __init__(self, interval: float):
        self.interval = interval
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self):
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.interval
            delay = start - now
        if delay > 0:
            time.sleep(delay)


_GATES = {
    "crossref": _Gate(0.25),   # Crossref: ~4 طلبات/ثانية مع mailto
    "openalex": _Gate(0.50),   # OpenAlex يرد 429 بسرعة عند التزامن
    "wiki": _Gate(0.60),       # سياسة ويكيميديا: طلب كل ~0.6 ثانية من نفس العنوان
    "epmc": _Gate(0.50),
    "s2": _Gate(1.20),
}
# عدد الإخفاقات المتتالية قبل إيقاف مصدر في هذا التشغيل
_SRC_THRESH = {"crossref": 4, "openalex": 4, "wiki": 3, "epmc": 3, "s2": 2}
_SRC_LOCK = threading.Lock()
_SRC_STATE = {}   # key -> {"fail": int, "off": bool}
_SRC_NAMES = {"crossref": "Crossref", "openalex": "OpenAlex",
              "wiki": "ويكيبيديا", "epmc": "Europe PMC",
              "s2": "Semantic Scholar"}
_SRC_NAMES_EN = {"crossref": "Crossref", "openalex": "OpenAlex",
                 "wiki": "Wikipedia", "epmc": "Europe PMC",
                 "s2": "Semantic Scholar"}
_SESSION = None
_SESSION_LOCK = threading.Lock()
_STATS = {"calls": 0, "fail": 0}
_STATS_LOCK = threading.Lock()


def _session() -> requests.Session:
    global _SESSION
    with _SESSION_LOCK:
        if _SESSION is None:
            s = requests.Session()
            s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
            _SESSION = s
        return _SESSION


def _src_off(key: str) -> bool:
    with _SRC_LOCK:
        return bool((_SRC_STATE.get(key) or {}).get("off"))


def _src_note(key: str, bad: bool):
    with _SRC_LOCK:
        st = _SRC_STATE.setdefault(key, {"fail": 0, "off": False})
        if bad:
            st["fail"] += 1
            if st["fail"] >= _SRC_THRESH.get(key, 4):  # نوقف المصدر لهذا التشغيل
                st["off"] = True
        else:
            st["fail"] = 0


def _get_json(url: str, params: dict, gate_key: str, timeout: int = 15):
    """GET يرجع JSON أو None. يتعامل مع 429/503 (انتظار وإعادة محاولة واحدة)
    ويوقف المصدر بعد ثلاثة إخفاقات متتالية حتى لا نُغرق الخدمة أو نُحظر."""
    if _src_off(gate_key):
        return None
    gate = _GATES.get(gate_key)
    for attempt in (1, 2):
        if gate:
            gate.wait()
        with _STATS_LOCK:
            _STATS["calls"] += 1
        try:
            r = _session().get(url, params=params, timeout=timeout)
        except Exception:
            with _STATS_LOCK:
                _STATS["fail"] += 1
            _src_note(gate_key, True)
            return None
        if r.status_code == 200:
            _src_note(gate_key, False)
            try:
                return r.json()
            except Exception:
                with _STATS_LOCK:
                    _STATS["fail"] += 1
                return None
        with _STATS_LOCK:
            _STATS["fail"] += 1
        if r.status_code in (429, 503) and attempt == 1:
            delay = 1.5
            ra = r.headers.get("Retry-After")
            if ra:
                try:
                    delay = min(4.0, float(ra))
                except Exception:
                    pass
            time.sleep(max(0.8, delay))
            continue
        _src_note(gate_key, r.status_code in (429, 403, 503))
        return None
    return None


def _invert_abstract(idx) -> str:
    if not isinstance(idx, dict) or not idx:
        return ""
    pos = {}
    for word, places in idx.items():
        for p in places or []:
            pos[p] = word
    return " ".join(pos[k] for k in sorted(pos))


def _strip_tags(s: str) -> str:
    return re.sub(r"<[^>]+>", " ", s or "")


def _q_variants(chunk_text: str, lang: str = "en"):
    """استعلامان على الأكثر: المقطع كاملًا، ثم أول 12 كلمة، ثم كلمات مميزة."""
    words = chunk_text.split()
    out = [" ".join(words)]
    if len(words) > 14:
        out.append(" ".join(words[:12]))
    stop = _AR_STOP | _EN_STOP
    terms = [w for w in _norm_tokens(chunk_text) if w not in stop and len(w) > 3]
    if terms:
        out.append(" ".join(terms[:10]))
    seen, uniq = set(), []
    for q in out:
        if q and q not in seen:
            seen.add(q)
            uniq.append(q)
    return uniq[:2]


def _search_crossref(q: str):
    params = {
        "query.bibliographic": q,
        "rows": 3,
        "select": "title,abstract,DOI,URL,container-title",
    }
    if _MAILTO:
        params["mailto"] = _MAILTO
    data = _get_json("https://api.crossref.org/works", params, "crossref")
    items = ((data or {}).get("message") or {}).get("items") or []
    out = []
    for it in items:
        title = " ".join(it.get("title") or []) or ""
        abstract = _strip_tags(it.get("abstract") or "")
        doi = it.get("DOI") or ""
        url = it.get("URL") or (f"https://doi.org/{doi}" if doi else "")
        cont = " ".join(it.get("container-title") or []) or "Crossref"
        if title:
            display = f"doi.org/{doi}" if doi else url.replace("https://", "").replace("http://", "")
            out.append({"source": cont[:90], "kind": "Crossref", "title": title,
                        "url": url, "display": display[:90],
                        "text": f"{title}. {abstract}"})
    return out


def _search_openalex(q: str):
    params = {
        "search": q,
        "per-page": 3,
        "select": "display_name,abstract_inverted_index,doi,primary_location,publication_year",
    }
    if _MAILTO:
        params["mailto"] = _MAILTO
    data = _get_json("https://api.openalex.org/works", params, "openalex")
    out = []
    for it in (data or {}).get("results") or []:
        title = it.get("display_name") or ""
        abstract = _invert_abstract(it.get("abstract_inverted_index"))
        loc = (it.get("primary_location") or {}).get("landing_page_url") or ""
        doi = it.get("doi") or ""
        url = doi or loc or ""
        src = ((it.get("primary_location") or {}).get("source") or {}).get("display_name") or "OpenAlex"
        if title:
            display = (url.replace("https://", "").replace("http://", "")
                       if url else "")
            out.append({"source": str(src)[:90], "kind": "OpenAlex", "title": title,
                        "url": url, "display": display[:90],
                        "text": f"{title}. {abstract}"})
    return out


_WIKI_CACHE = {}
_WIKI_LOCK = threading.Lock()


def _wiki_extract(lang: str, title: str) -> str:
    key = (lang, title)
    with _WIKI_LOCK:
        if key in _WIKI_CACHE:
            return _WIKI_CACHE[key]
    data = _get_json(
        f"https://{lang}.wikipedia.org/w/api.php",
        {"action": "query", "prop": "extracts", "explaintext": 1, "exchars": 1200,
         "titles": title, "format": "json", "redirects": 1},
        "wiki",
    )
    txt = ""
    pages = ((data or {}).get("query") or {}).get("pages") or {}
    for _pid, page in pages.items():
        txt = page.get("extract") or ""
    with _WIKI_LOCK:
        _WIKI_CACHE[key] = txt
    return txt


def _search_wikipedia(q: str, lang: str):
    data = _get_json(
        f"https://{lang}.wikipedia.org/w/api.php",
        {"action": "query", "list": "search", "srsearch": q, "srlimit": 2,
         "srnamespace": 0, "srprop": "", "format": "json"},
        "wiki",
    )
    hits = (((data or {}).get("query") or {}).get("search") or [])
    out = []
    for h in hits:
        title = h.get("title") or ""
        if not title:
            continue
        body = _wiki_extract(lang, title)
        if not body:
            continue
        url = f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
        out.append({"source": "ويكيبيديا (ar)" if lang == "ar" else "Wikipedia (en)",
                    "kind": "Wikipedia", "title": title, "url": url,
                    "display": f"{lang}.wikipedia.org/wiki/{title}"[:90],
                    "text": f"{title}. {body}"})
    return out


def _search_epmc(q: str):
    data = _get_json(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        {"query": f'"{q}"', "format": "json", "pageSize": 3, "resultType": "core"},
        "epmc", timeout=8,
    )
    out = []
    for it in (((data or {}).get("resultList") or {}).get("result") or []):
        title = it.get("title") or ""
        abstract = _strip_tags(it.get("abstractText") or "")
        doi = it.get("doi") or ""
        pmid = it.get("pmid") or ""
        url = f"https://doi.org/{doi}" if doi else (
            f"https://europepmc.org/article/MED/{pmid}" if pmid else "")
        if title and url:
            display = (f"doi.org/{doi}" if doi else f"europepmc.org/article/MED/{pmid}")
            out.append({"source": (it.get("journalTitle") or "Europe PMC")[:90],
                        "kind": "Europe PMC", "title": title, "url": url,
                        "display": display[:90],
                        "text": f"{title}. {abstract}"})
    return out


def _search_s2(q: str):
    if os.environ.get("MODA_S2", "0") != "1":
        return []
    data = _get_json(
        "https://api.semanticscholar.org/graph/v1/paper/search",
        {"query": q, "limit": 3, "fields": "title,abstract,url,venue,year"},
        "s2",
    )
    out = []
    for it in (data or {}).get("data") or []:
        title = it.get("title") or ""
        if title and it.get("url"):
            out.append({"source": (it.get("venue") or "Semantic Scholar")[:90],
                        "kind": "Semantic Scholar", "title": title,
                        "url": it["url"],
                        "text": f"{title}. {it.get('abstract') or ''}"})
    return out


def _search_all(chunk_text: str, lang_hint: str = "ar"):
    """يبحث عن المقطع في المصادر المفتوحة. لكل مصدر استعلامه المناسب:
    Crossref/OpenAlex: أول 15 كلمة (بحث ببليوغرافي)، ويكيبيديا و Europe PMC:
    عبارة بين علامتي تنصيص (العبارة الحرفية هي التي تكشف النسخ)."""
    words = chunk_text.split()
    full = " ".join(words)
    head15 = " ".join(words[:15])
    head10 = " ".join(words[:10])
    phrase = '"%s"' % head10
    stop = _AR_STOP | _EN_STOP
    terms = [w for w in _norm_tokens(chunk_text) if w not in stop and len(w) > 3]
    terms_q = " ".join(terms[:10])

    def _try(fn, q, *args, **kw):
        try:
            return fn(q, *args, **kw) or []
        except Exception:
            return []

    cands = []
    cands += _try(_search_crossref, head15 or full)
    cands += _try(_search_openalex, head15 or full)
    langs = ("ar", "en") if lang_hint == "ar" else ("en", "ar")
    for lang in langs:
        if _src_off("wiki"):
            break
        got = _try(_search_wikipedia, phrase, lang)
        cands += got
        if got:      # وجدنا المقالة في اللغة الأولى: لا داعي لنداء ثانٍ
            break
    if not _src_off("epmc"):
        cands += _try(_search_epmc, phrase)
    if not cands and terms_q:   # لا نتيجة إطلاقًا: بحث واسع بكلمات مميزة
        cands += _try(_search_wikipedia, terms_q, lang_hint)
    if not cands:
        cands += _try(_search_s2, head10 or full)
    return cands[:MAX_CANDIDATES]


# --------------------------------------------------------------------------
# حساب التطابق
# --------------------------------------------------------------------------
def _overlap(chunk_words_norm, cand_text: str):
    """يرجع (نسبة تغطية مقاطع الخُماسيات، فهرس الكلمات المطابقة)."""
    sh_list = _shingles(chunk_words_norm)
    if not sh_list:
        return 0.0, set()
    cand = set(_shingles(_norm_tokens(cand_text)))
    if not cand:
        return 0.0, set()
    hit_idx = set()
    hits = 0
    for i, sh in enumerate(sh_list):
        if sh in cand:
            hits += 1
            hit_idx.update(range(i, min(i + SHINGLE_N, len(chunk_words_norm))))
    return hits / len(sh_list), hit_idx


def _percent_from(chunk_results, evaluated: int) -> float:
    if not evaluated:
        return 0.0
    total = 0.0
    for c in chunk_results:
        if c.get("matched"):
            total += float(c.get("overlap") or 0.0)
    return round(min(100.0, 100.0 * total / evaluated), 1)


def _verdict(pct: float, lang: str = "ar") -> str:
    ar = ("منخفض", "متوسط", "مرتفع", "مرتفع جدًا")
    en = ("Low", "Medium", "High", "Very high")
    names = ar if lang != "en" else en
    if pct < 10:
        return names[0]
    if pct < 25:
        return names[1]
    if pct < 50:
        return names[2]
    return names[3]


# --------------------------------------------------------------------------
# بناء تقرير Word
# --------------------------------------------------------------------------
def _rtl_para(p, align="right"):
    """اتجاه الفقرة حسب لغة التقرير: عربي = bidi + محاذاة يمين، إنجليزي = يسار."""
    pPr = p._p.get_or_add_pPr()
    if _REPORT_RTL:
        pPr.append(OxmlElement("w:bidi"))
    # jc is LOGICAL in bidi paragraphs: start edge (visual right in RTL) = jc left
    if align == "center":
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    elif align == "right":
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    else:
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT


def _run_font(run, size=BODY_PT, bold=False, color=None, highlight=False):
    font_name = FONT if _REPORT_RTL else LATIN_FONT
    run.font.size = Pt(size)
    run.bold = bold
    if color is not None:
        run.font.color.rgb = color
    if highlight:
        run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    run.font.name = font_name
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rFonts.set(qn(attr), font_name)
    szcs = OxmlElement("w:szCs")
    szcs.set(qn("w:val"), str(int(size * 2)))
    rPr.append(szcs)
    if _REPORT_RTL:
        rPr.append(OxmlElement("w:rtl"))
        if bold:
            rPr.append(OxmlElement("w:bCs"))


def _para(doc, text="", size=BODY_PT, bold=False, color=None, align="right",
          space_after=6, highlight=False):
    p = doc.add_paragraph()
    _rtl_para(p, align)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.25
    if text:
        r = p.add_run(text)
        _run_font(r, size=size, bold=bold, color=color, highlight=highlight)
    return p


def _heading(doc, text, size=HEAD_PT, color=None, space_before=10):
    p = doc.add_paragraph()
    _rtl_para(p, "right")
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(6)
    r = p.add_run(text)
    _run_font(r, size=size, bold=True, color=color or RGBColor(0x1F, 0x3B, 0x57))
    return p


def _segments_para(doc, segments, size=BODY_PT, space_after=8, prefix=None):
    """segments = [(نص, highlight_bool), ...]"""
    p = doc.add_paragraph()
    _rtl_para(p, "right")
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.3
    if prefix:
        r = p.add_run(prefix)
        _run_font(r, size=SMALL_PT, color=RGBColor(0x77, 0x77, 0x77))
    for txt, hl in segments:
        if not txt:
            continue
        r = p.add_run(txt)
        _run_font(r, size=size, highlight=hl)
    return p


def _fix_widths(table, widths):
    """يضبط عرض الأعمدة فعليًا: tblLayout=fixed + tblGrid + كل خلية."""
    table.autofit = False
    tbl = table._tbl
    tblPr = tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)
    tblW = tblPr.find(qn("w:tblW"))
    if tblW is None:
        tblW = OxmlElement("w:tblW")
        tblPr.append(tblW)
    tblW.set(qn("w:type"), "dxa")
    tblW.set(qn("w:w"), str(int(sum(widths) * 567)))
    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            if i < len(widths):
                gc.set(qn("w:w"), str(int(widths[i] * 567)))
    for row in table.rows:
        for i, w in enumerate(widths):
            if i < len(row.cells):
                row.cells[i].width = Cm(w)


def _table(doc, headers, rows, widths=None, font_size=SMALL_PT):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    tblPr = table._tbl.tblPr
    if _REPORT_RTL:
        tblPr.append(OxmlElement("w:bidiVisual"))
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        cell = hdr[i]
        cell.text = ""
        p = cell.paragraphs[0]
        _rtl_para(p, "center")
        r = p.add_run(h)
        _run_font(r, size=font_size, bold=True)
    for row in rows:
        cells = table.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            p = cells[i].paragraphs[0]
            _rtl_para(p, "right" if i == 0 else "center")
            r = p.add_run(str(val))
            _run_font(r, size=font_size)
    if widths:
        _fix_widths(table, widths)
    return table


def _docx_setup(doc):
    font_name = FONT if _REPORT_RTL else LATIN_FONT
    st = doc.styles["Normal"]
    st.font.name = font_name
    st.font.size = Pt(BODY_PT)
    rPr = st.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        rFonts.set(qn(attr), font_name)
    sec = doc.sections[0]
    sec.top_margin = Cm(2)
    sec.bottom_margin = Cm(2)
    sec.left_margin = Cm(2)
    sec.right_margin = Cm(2)
    if _REPORT_RTL:
        sec._sectPr.append(OxmlElement("w:bidi"))


_LABELS = {
    "ar": {
        "title": "تقرير فحص التشابه التقديري",
        "subtitle": "تحليل آلي مقابل مصادر مفتوحة على الإنترنت",
        "meta_head": ["البيان", "القيمة"],
        "meta_rows": ["اسم الملف", "عدد الكلمات المفحوصة", "عدد المقاطع المفحوصة",
                      "المقاطع المطابقة", "تاريخ الفحص"],
        "result": "النتيجة",
        "pct": "النسبة التقديرية للتشابه: {}",
        "verdict": "التقدير: {} (تقديري، ليس درجة رسمية)",
        "invalid": "تنبيه: تعذّر الوصول إلى قواعد البيانات المفتوحة أثناء الفحص، لذلك "
                   "هذه النسبة غير صالحة للحكم على النص. أعد المحاولة لاحقًا.",
        "limits": "حدود هذه النتيجة (اقرأها قبل الاعتماد على الرقم)",
        "limits_bullets": [
            "هذا تقدير تقريبي مقابل مصادر مفتوحة فقط (Crossref و OpenAlex وويكيبيديا "
            "و Europe PMC)، وليس فحصًا رسميًا.",
            "هذا الفحص ليس بديلًا عن Turnitin أو iThenticate أو أي نظام فحص رسمي "
            "تعتمده الجامعة، ولا يعطي درجة رسمية.",
            "الرقم المنخفض لا يثبت الأصالة: قد يكون النص منقولًا من كتاب ورقي أو محاضرة "
            "أو موقع غير مفهرس أو من نص زميل لم يُنشر.",
            "الرقم المرتفع لا يعني سرقة أدبية بالضرورة: قد تكون الجمل شائعة أو مصطلحًا "
            "علميًا متكررًا أو اقتباسًا موثقًا.",
            "التغطية تعتمد على عيّنة من المقاطع (حوالي 40 مقطعًا) لا على كل كلمة، "
            "والحكم النهائي للباحث والمشرف.",
        ],
        "sources": "المصادر الأقرب التي ظهرت في الفحص",
        "src_head": ["#", "العنوان", "المصدر", "الرابط", "التطابق"],
        "src_none": "لم يُعثر على مصادر قريبة من المقاطع المفحوصة.",
        "matched": "المقاطع المطابقة (مميزة بالأصفر)",
        "matched_none": "لا توجد مقاطع مطابقة بدرجة كافية في هذه العيّنة.",
        "src_line": "↳ المصدر: {} — {} (تطابق {})",
        "sample": "نص العيّنة كاملًا (التمييز موضع التشابه)",
        "sample_hint": "المقاطع بترتيب ظهورها في النص الأصلي؛ المقطع المميز بالأصفر هو "
                       "موضع التطابق مع المصدر المذكور أعلاه.",
        "method": "المنهجية",
        "method_bullets": [
            "استُخرج النص من الملف (PDF عبر pdftotext، وWord عبر python-docx).",
            "استُبعد قسم المراجع والمصادر ({refs} حرفًا) والمقتبسات الطويلة "
            "({quotes} حرفًا) من الفحص.",
            "اختيرت {chunks} عيّنة موزّعة على النص، كل عيّنة نحو {words} كلمة.",
            "بحثنا عن كل عيّنة نصيًا في Crossref و OpenAlex وويكيبيديا (العربية "
            "والإنجليزية) و Europe PMC، ثم قارنّا العيّنة بعناوين وملخصات النتائج "
            "بمقاطع من خمس كلمات متتالية.",
            "تُعد العيّنة مطابقة عند تغطية {threshold}% أو أكثر من مقاطعها الخماسية، "
            "والنسبة النهائية متوسط تغطية المقاطع المطابقة من إجمالي المقاطع المفحوصة.",
            "لا تُنشأ أي مراجع أو أرقام من عندنا؛ كل عنوان ورابط هنا جاء من استجابة "
            "حقيقية لواجهة برمجية مفتوحة.",
        ],
        "notes": "ملاحظات الفحص",
        "footer": "أُعدّ هذا التقرير آليًا بواسطة المساعد الأكاديمي. النتيجة تقديرية "
                  "ولا تُغني عن الفحص الرسمي.",
    },
    "en": {
        "title": "Similarity Check Report",
        "subtitle": "Automated analysis against open online sources",
        "meta_head": ["Item", "Value"],
        "meta_rows": ["File name", "Words checked", "Passages checked",
                      "Matched passages", "Check date"],
        "result": "Result",
        "pct": "Estimated similarity: {}",
        "verdict": "Estimate: {} (approximate, not an official score)",
        "invalid": "Warning: the open databases could not be reached during this check, "
                   "so this percentage is not valid for judging the text. Please try again later.",
        "limits": "Limits of this result (read before relying on the number)",
        "limits_bullets": [
            "This is an approximate estimate against open sources only (Crossref, "
            "OpenAlex, Wikipedia and Europe PMC); it is not an official check.",
            "This check is not a replacement for Turnitin, iThenticate or any official "
            "system your university requires, and it does not produce an official score.",
            "A low number does not prove originality: the text may be copied from a "
            "printed book, a lecture, an unindexed website, or a classmate's unpublished work.",
            "A high number does not necessarily mean plagiarism: the sentences may be "
            "common phrasing, a frequently repeated scientific term, or a properly cited quotation.",
            "Coverage relies on a sample of passages (about 40), not on every word, and "
            "the final judgement belongs to the researcher and the supervisor.",
        ],
        "sources": "Closest sources found in the check",
        "src_head": ["#", "Title", "Source", "Link", "Overlap"],
        "src_none": "No closely matching sources were found for the passages checked.",
        "matched": "Matched passages (highlighted in yellow)",
        "matched_none": "No passage in this sample matched closely enough.",
        "src_line": "Source: {} — {} ({} match)",
        "sample": "Full sample text (highlight shows where the match is)",
        "sample_hint": "Passages appear in the order they occur in the original text; a "
                       "passage highlighted in yellow is where the match with the source "
                       "listed above occurs.",
        "method": "Method",
        "method_bullets": [
            "Text was extracted from the file (PDF via pdftotext, Word via python-docx).",
            "The references section ({refs} characters) and long quotations "
            "({quotes} characters) were excluded from the check.",
            "{chunks} passages spread across the text were sampled, about {words} words each.",
            "Each passage was searched as text in Crossref, OpenAlex, Wikipedia (Arabic "
            "and English) and Europe PMC, then compared with the titles and abstracts of "
            "the results using runs of five consecutive words.",
            "A passage counts as matched when {threshold}% or more of its five-word runs "
            "are covered; the final percentage is the average coverage of the matched "
            "passages over all passages checked.",
            "No reference or number here is invented: every title and link came from a "
            "real response from an open API.",
        ],
        "notes": "Check notes",
        "footer": "Produced automatically by the Academic Assistant. The result is "
                  "approximate and does not replace an official check.",
    },
}


def _chunk_segments(chunk, matched_span):
    """يبني مقاطع (نص، تمييز) لمقطع، مع تمييز الجزء المطابق فقط."""
    words = chunk["words"]
    if not matched_span:
        return [(" ".join(words), False)]
    a, b = matched_span
    a = max(0, min(a, len(words) - 1))
    b = max(a, min(b, len(words) - 1))
    segs = []
    if a > 0:
        segs.append((" ".join(words[:a]) + " ", False))
    segs.append((" ".join(words[a:b + 1]), True))
    if b + 1 < len(words):
        segs.append((" " + " ".join(words[b + 1:]), False))
    return segs


def _write_report(docx_path: str, meta: dict, result: dict, notes,
                  notes_en=None, lang: str = "ar"):
    """يبني التقرير بلغة المستند: عربي (RTL) أو إنجليزي (LTR)."""
    global _REPORT_RTL
    if not _DOCX_OK:
        raise RuntimeError("python-docx غير متاح لبناء التقرير.")
    lang = "en" if lang == "en" else "ar"
    _REPORT_RTL = lang != "en"
    L = _LABELS[lang]
    notes_show = (notes_en or []) if lang == "en" else (notes or [])

    doc = Document()
    _docx_setup(doc)
    pct = float(result.get("percent") or 0.0)

    _para(doc, L["title"], size=TITLE_PT, bold=True, align="center",
          color=RGBColor(0x1F, 0x3B, 0x57), space_after=2)
    _para(doc, L["subtitle"], size=SMALL_PT, align="center",
          color=RGBColor(0x66, 0x66, 0x66), space_after=12)

    matched_n = meta.get("matched", 0)
    evaluated_n = meta.get("evaluated", 0)
    matched_val = (f"{matched_n} of {evaluated_n}" if lang == "en"
                   else f"{matched_n} من {evaluated_n}")
    _table(doc, L["meta_head"], [
        [L["meta_rows"][0], meta.get("source_name", "-")],
        [L["meta_rows"][1], f"{meta.get('words', 0):,}"],
        [L["meta_rows"][2], str(meta.get("chunks", 0))],
        [L["meta_rows"][3], matched_val],
        [L["meta_rows"][4], meta.get("when", _now_str())],
    ], widths=[4.4, 11.6], font_size=11)

    _heading(doc, L["result"])
    _para(doc, L["pct"].format(_ltr(f"{pct:.1f}%")), size=18, bold=True,
          color=RGBColor(0xB0, 0x2A, 0x2A), space_after=2)
    _para(doc, L["verdict"].format(_verdict(pct, lang)), size=BODY_PT, bold=True,
          space_after=8)
    if not result.get("valid", True):
        _para(doc, L["invalid"], bold=True, color=RGBColor(0xB0, 0x2A, 0x2A))

    _heading(doc, L["limits"])
    for line in L["limits_bullets"]:
        _para(doc, "• " + line, space_after=4)

    _heading(doc, L["sources"])
    sources = result.get("sources") or []
    if sources:
        rows = []
        for i, src in enumerate(sources[:15], 1):
            rows.append([_ltr(i), (src.get("title") or "")[:110],
                         src.get("kind") or "",
                         src.get("display") or (src.get("url") or ""),
                         _ltr("%.0f%%" % float(src.get("overlap_pct") or 0))])
        _table(doc, L["src_head"], rows, widths=[0.9, 4.1, 2.2, 6.8, 2.2],
               font_size=10)
    else:
        _para(doc, L["src_none"], space_after=6)

    _heading(doc, L["matched"])
    matched = [c for c in (result.get("chunks") or []) if c.get("matched")]
    if not matched:
        _para(doc, L["matched_none"], space_after=6)
    for c in matched[:25]:
        _segments_para(doc, _chunk_segments(c, c.get("span")),
                       prefix=f"[{c.get('idx', 0) + 1}] ", space_after=2)
        src = c.get("best") or {}
        _para(doc, L["src_line"].format(
            (src.get("title") or "")[:120],
            src.get("display") or src.get("url") or "",
            _ltr("%.0f%%" % (float(c.get("overlap") or 0) * 100))),
            size=SMALL_PT, color=RGBColor(0x55, 0x55, 0x55), space_after=10)

    _heading(doc, L["sample"])
    _para(doc, L["sample_hint"], size=SMALL_PT, color=RGBColor(0x66, 0x66, 0x66),
          space_after=8)
    for c in (result.get("chunks") or []):
        _segments_para(doc, _chunk_segments(c, c.get("span")), space_after=8)

    _heading(doc, L["method"])
    fmt = {"refs": f"{meta.get('refs_removed', 0):,}",
           "quotes": f"{meta.get('quotes_removed', 0):,}",
           "chunks": meta.get("chunks", 0),
           "words": CHUNK_WORDS,
           "threshold": int(MATCH_THRESHOLD * 100)}
    for line in L["method_bullets"]:
        _para(doc, "• " + line.format(**fmt), space_after=4)

    if notes_show:
        _heading(doc, L["notes"])
        for n in notes_show:
            _para(doc, "• " + n, size=SMALL_PT, space_after=4)

    _para(doc, L["footer"], size=SMALL_PT, align="center",
          color=RGBColor(0x77, 0x77, 0x77), space_after=0)

    doc.save(docx_path)
    return docx_path


def _to_pdf(docx_path: str):
    outdir = os.path.dirname(os.path.abspath(docx_path))
    env = dict(os.environ)
    env["HOME"] = env.get("HOME") or "/tmp"
    import tempfile as _tf, shutil as _sh
    _prof = _tf.mkdtemp(prefix="lo_prof_")   # own LibreOffice profile (parallel conversions)
    try:
        subprocess.run(
            ["soffice", "-env:UserInstallation=file://" + _prof, "--headless", "--norestore", "--nolockcheck", "--convert-to", "pdf",
             "--outdir", outdir, docx_path],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=240, env=env,
        )
    except Exception as exc:
        return None, f"تعذر تحويل التقرير إلى PDF: {exc}"
    finally: _sh.rmtree(_prof, ignore_errors=True)
    pdf = os.path.splitext(docx_path)[0] + ".pdf"
    if os.path.exists(pdf) and os.path.getsize(pdf) > 1500:
        return pdf, ""
    return None, "تعذر تحويل التقرير إلى PDF (libreoffice)."


# --------------------------------------------------------------------------
# check_similarity
# --------------------------------------------------------------------------
def check_similarity(src: dict, workdir: str, progress=lambda msg: None) -> dict:
    """فحص تشابه تقديري. يرجع {"files", "text", "notes"} مع الحقول الإضافية."""
    global LAST_NOTES
    t0 = time.monotonic()
    notes = []
    os.makedirs(workdir, exist_ok=True)
    _STATS["calls"] = 0
    _STATS["fail"] = 0
    with _SRC_LOCK:
        _SRC_STATE.clear()
    with _WIKI_LOCK:
        _WIKI_CACHE.clear()

    progress("جارٍ استخراج النص من الملف…")
    text, source_name = extract_text(src, workdir)
    original_len = len(text)
    truncated = len(text) > MAX_TEXT_CHARS
    if truncated:
        text = text[:MAX_TEXT_CHARS]
        notes.append(f"النص طويل جدًا ({original_len:,} حرفًا)، فُحص أول "
                     f"{MAX_TEXT_CHARS:,} حرف فقط.")

    progress("استبعاد قسم المراجع والمقتبسات…")
    text, refs_removed = strip_references(text)
    text, quotes_removed = strip_quotes(text)
    if refs_removed:
        notes.append("استُبعد قسم المراجع/المصادر من الفحص.")
    if quotes_removed:
        notes.append("استُبعدت المقتبسات الطويلة (أكثر من عشرة كلمات) من الفحص.")

    words = text.split()
    if len(words) < 30:
        raise ValueError("النص قصير جدًا لفحص التشابه (أقل من 30 كلمة بعد التنظيف).")

    lang_hint = "ar" if len(re.findall(r"[\u0600-\u06ff]", text)) > len(text) * 0.15 else "en"
    chunks_all = sample_chunks(text, target=(CHUNKS_TARGET if len(words) < 20000 else int(os.environ.get("SIM_TARGET_LONG", "60"))))
    chunks = [c for c in chunks_all if _chunk_usable(c["text"])] or chunks_all
    total = len(chunks)

    # دمج المقاطع المتكررة نصًا حتى لا نكرر الاستعلامات نفسها
    groups, order = {}, []
    for c in chunks:
        key = " ".join(_norm_tokens(c["text"]))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(c)

    progress(f"فحص {total} مقطعًا ({len(order)} استعلامًا فريدًا) في المصادر المفتوحة…")

    deadline = t0 + DEADLINE_SIM
    done = [0]
    results = []
    lock = threading.Lock()

    def _skip(c):
        return {"idx": c["idx"], "text": c["text"], "words": c["words"],
                "matched": False, "overlap": 0.0, "span": None, "best": None,
                "skipped": True, "cands": 0}

    def _work(key):
        members = groups[key]
        chunk = members[0]
        if time.monotonic() > deadline:
            out = [_skip(c) for c in members]
            with lock:
                done[0] += len(members)
                d = done[0]
            progress(f"@w {d}/{total}")
            return out
        cands = _search_all(chunk["text"], lang_hint)
        cw = _norm_tokens(chunk["text"])
        best, best_ratio, best_span, best_idx = None, 0.0, None, set()
        for cand in cands:
            ratio, idx = _overlap(cw, cand.get("text") or cand.get("title") or "")
            if ratio > best_ratio:
                best, best_ratio, best_idx = cand, ratio, idx
                best_span = (min(idx), max(idx)) if idx else None
        matched = best_ratio >= MATCH_THRESHOLD and best is not None
        out = []
        for c in members:
            out.append({"idx": c["idx"], "text": c["text"], "words": c["words"],
                        "matched": matched, "overlap": round(best_ratio, 3),
                        "span": best_span if matched else None,
                        "best": best if matched else None, "skipped": False,
                        "cands": len(cands)})
        with lock:
            done[0] += len(members)
            d = done[0]
        progress(f"@w {d}/{total}")
        return out

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(_work, k) for k in order]
        for fut in as_completed(futures):
            try:
                results.extend(fut.result())
            except Exception as exc:  # مقطع واحد لا يُفشل المهمة
                notes.append(f"تعذر فحص مقطع واحد: {exc}")

    results.sort(key=lambda r: r["idx"])
    evaluated = [r for r in results if not r.get("skipped")]
    matched = [r for r in evaluated if r["matched"]]
    pct = _percent_from(evaluated, len(evaluated))

    # مصادر مجمّعة
    by_url = {}
    for r in matched:
        src = r["best"] or {}
        url = src.get("url") or ""
        if not url:
            continue
        item = by_url.setdefault(url, {"title": src.get("title") or "",
                                       "url": url, "kind": src.get("kind") or "",
                                       "display": src.get("display") or url,
                                       "overlap_pct": 0.0, "chunks": 0})
        item["overlap_pct"] = max(item["overlap_pct"], r["overlap"] * 100)
        item["chunks"] += 1
    sources = sorted(by_url.values(), key=lambda s: (-s["overlap_pct"], -s["chunks"]))

    valid = len(evaluated) >= max(3, int(0.3 * total))
    if not valid:
        notes.append("تعذّر الوصول إلى قواعد البيانات المفتوحة في معظم المحاولات، "
                     "فالنتيجة غير صالحة للحكم على النص.")
    if len(evaluated) < total:
        notes.append(f"فُحص {len(evaluated)} مقطعًا من {total} بسبب حد الوقت "
                     f"({DEADLINE_SIM / 60:.0f} دقائق).")

    # honest coverage: how much of the text was really looked at, and whether an empty result can mean anything
    cov_words = len(evaluated) * CHUNK_WORDS
    cov_pct = round(min(100.0, 100.0 * cov_words / max(1, len(words))), 1)
    answered = [r for r in evaluated if r.get("cands", 0) > 0]
    partial = (cov_pct < 10.0) or (lang_hint == "ar" and len(answered) < max(3, int(0.5 * len(evaluated))))
    notes.append(f"التغطية: فُحص {len(evaluated)} مقطعًا (حوالي {cov_words:,} كلمة من {len(words):,}) موزّعة على كل الملف = نحو {cov_pct:.1f}% من الكلمات. "
                 f"المقاطع التي وجدنا لها مصادر للمقارنة: {len(answered)}.")
    off = [_SRC_NAMES[k] for k in _SRC_NAMES if _src_off(k)]
    if off:
        notes.append("تعذّر إكمال البحث في: " + "، ".join(off) +
                     " (حدّ الطلبات أو انقطاع)، فقد تكون النسبة أقل من الحقيقة.")
    notes.append("هذا تقدير تقريبي مقابل مصادر مفتوحة فقط، وليس بديلًا عن Turnitin "
                 "أو أي فحص رسمي، والرقم المنخفض لا يثبت الأصالة.")

    result = {
        "percent": pct,
        "valid": valid,
        "verdict": _verdict(pct), "coverage_pct": cov_pct, "partial": partial, "answered": len(answered),
        "sources": sources,
        "chunks": results,
        "matched_chunks": [{"text": r["text"], "overlap_pct": round(r["overlap"] * 100, 1),
                            "source": (r["best"] or {}).get("title") or "",
                            "url": (r["best"] or {}).get("url") or "",
                            "span": r.get("span")} for r in matched],
        "stats": {"words": len(words), "chars": len(text), "chunks": total,
                  "evaluated": len(evaluated), "matched": len(matched),
                  "api_calls": _STATS["calls"], "api_failures": _STATS["fail"],
                  "seconds": round(time.monotonic() - t0, 1)},
    }

    # التقرير
    progress("جارٍ بناء تقرير Word…")
    base = "similarity_report"
    docx_path = os.path.join(workdir, base + ".docx")
    meta = {"source_name": source_name, "words": len(words), "chunks": total,
            "matched": len(matched), "evaluated": len(evaluated),
            "refs_removed": refs_removed, "quotes_removed": quotes_removed,
            "when": _now_str()}
    report_lang = "en" if lang_hint == "en" else "ar"
    notes_en = []
    if truncated:
        notes_en.append(f"The text was long ({original_len:,} characters); only the "
                        f"first {MAX_TEXT_CHARS:,} characters were checked.")
    if refs_removed:
        notes_en.append("The references section was excluded from the check.")
    if quotes_removed:
        notes_en.append("Long quotations (more than about ten words) were excluded "
                        "from the check.")
    if not valid:
        notes_en.append("The open databases could not be reached for most attempts, "
                        "so the result is not valid for judging the text.")
    if len(evaluated) < total:
        notes_en.append(f"{len(evaluated)} of {total} passages were checked within the "
                        f"time limit ({DEADLINE_SIM / 60:.0f} minutes).")
    if off:
        notes_en.append("Search could not be completed in: " +
                        ", ".join(_SRC_NAMES_EN[k] for k in _SRC_NAMES if _src_off(k)) +
                        " (rate limit or outage); the percentage may be lower than the real one.")
    notes_en.append(f"Coverage: {len(evaluated)} passages (about {cov_words:,} of {len(words):,} words) spread over the whole file = about {cov_pct:.1f}% of the words; {len(answered)} passages had sources to compare against.")
    notes_en.append("This is an approximate estimate against open sources only; it is not "
                    "a replacement for Turnitin or any official check, and a low number "
                    "does not prove originality.")
    _write_report(docx_path, meta, result, notes, notes_en, report_lang)

    files = [{"path": docx_path, "caption": "Word"}]
    progress("جارٍ تحويل التقرير إلى PDF…")
    pdf_path, pdf_err = _to_pdf(docx_path)
    if pdf_path:
        files.append({"path": pdf_path, "caption": "PDF"})
    elif pdf_err:
        notes.append(pdf_err)
        notes_en.append("The report could not be converted to PDF (libreoffice).")

    # نص المحادثة
    if partial and not matched:
        lines = ["🔍 لم يظهر أي تطابق في المصادر المفتوحة اللي قدرنا نبحث فيها (فحص جزئي).",
                 "⚠️ ده مش معناه إن النص أصلي: المصادر دي أغلبها أبحاث إنجليزية وعدد قليل من النصوص العربية الكاملة، فالنتيجة الفاضية هنا مش مقياس موثوق."]
    else:
        lines = [f"🔍 نتيجة فحص التشابه التقديري: {pct:.1f}% — {_verdict(pct)}"]
    lines += [f"المقاطع المطابقة: {len(matched)} من {len(evaluated)} مقطعًا.",
              f"التغطية: فحصنا حوالي {cov_words:,} كلمة من {len(words):,} ({cov_pct:.1f}% من الكلمات)، موزّعة على كل الملف مش على أوله بس. المقاطع اللي لقينا لها مصادر نقارن بيها: {len(answered)}."]
    if not valid:
        lines = ["⚠️ تعذّر إتمام الفحص: لم نصل إلى قواعد البيانات المفتوحة. "
                 "النتيجة غير صالحة، أعد المحاولة.", ""]
    if sources:
        lines.append("أقرب المصادر:")
        for s in sources[:4]:
            lines.append(f"• {s['title'][:90]} — {s['overlap_pct']:.0f}%\n{s['url']}")
    lines.append("")
    lines.append("⚠️ هذا تقدير تقريبي مقابل مصادر مفتوحة فقط، وليس بديلًا عن "
                 "Turnitin أو الفحص الرسمي للجامعة. الرقم المنخفض لا يثبت الأصالة، "
                 "والمرتفع لا يثبت السرقة.")
    text_msg = "\n".join(lines)[:3500]

    LAST_NOTES = notes
    result["files"] = files
    result["text"] = text_msg
    result["notes"] = " | ".join(notes)
    return result


# --------------------------------------------------------------------------
# إعادة الصياغة
# --------------------------------------------------------------------------
_MODE_AR = {
    "paraphrase": "أعد الصياغة بأسلوب مختلف تمامًا في التركيب والكلمات مع الحفاظ "
                  "الكامل على المعنى، وغيّر ترتيب الجمل حيث يسمح المعنى.",
    "formal": "أعد الصياغة بأسلوب أكاديمي رسمي رصين مناسب للبحث العلمي والجامعة.",
    "simplify": "أعد الصياغة بأسلوب بسيط واضح بجمل قصيرة سهلة الفهم.",
    "shorten": "اختصر النص إلى نحو نصف طوله مع الحفاظ على كل الأفكار الأساسية.",
    "expand": "وسّع النص بشرح أوضح للمفاهيم المذكورة فيه فقط، دون إضافة معلومات "
              "أو أمثلة أو مراجع جديدة.",
}
_MODE_EN = {
    "paraphrase": "Rewrite with clearly different wording and sentence structure, "
                  "keeping the full meaning, and reorder sentences where the meaning allows.",
    "formal": "Rewrite in a formal academic register suitable for university work.",
    "simplify": "Rewrite in plain, simple language with short sentences.",
    "shorten": "Shorten to about half the length while keeping every main idea.",
    "expand": "Expand by explaining the concepts already stated more fully, without "
              "adding new facts, examples or references.",
}
_SYS_AR = ("أنت محرر لغوي عربي محترف. أعد صياغة النص العربي الذي يصلك. "
           "القواعد: أخرج النص المعاد صياغته فقط، دون أي شرح أو عنوان أو رموز "
           "تنسيق (لا نجوم ولا شرطات ولا ماركداون). حافظ على المعنى والأفكار كما هي. "
           "لا تحذف ولا تغيّر أي علامة توثيق مثل [[0]] أو [[1]] ولا أي رقم؛ أعدها "
           "في مكانها المناسب. لا تضف معلومات أو مراجع أو أسماء جديدة. "
           "اكتب بالعربية الفصحى.")
_SYS_EN = ("You are a professional academic editor. Rewrite the text you receive. "
           "Rules: output only the rewritten text, with no explanation, heading or "
           "markdown symbols. Keep the meaning and all ideas. Never delete or change "
           "any citation marker such as [[0]] or [[1]] and never change numbers; put "
           "them back in the right place. Do not add new information, references or "
           "names. Write in English.")

_PLACEHOLDER = "[[{}]]"
_PH_RE = re.compile(r"(?:\[\[|\[|⟦)\s*(\d{1,3})\s*(?:\]\]|\]|⟧)")
_PROTECT_PATTERNS = [
    r"10\.\d{4,9}/[^\s،؛)\]]+",                       # DOI
    r"https?://[^\s،؛)\]]+",                           # URL
    r"\([^()\n]{0,90}?\b(?:19|20)\d{2}[a-z]?\b[^()\n]{0,40}?\)",  # (Smith, 2020)
    r"\[[0-9٠-٩]{1,3}(?:\s*[,،\-–]\s*[0-9٠-٩]{1,3})*\]",          # [1] [1,2]
    r"[0-9٠-٩]+(?:[.,:][0-9٠-٩]+)*\s*%?",              # أرقام
]


_PROTECT_RE = re.compile("|".join("(?:%s)" % p for p in _PROTECT_PATTERNS))


def _protect(text: str):
    """يستبدل التوثيق والأرقام بعلامات [[n]] في تمريرة واحدة.

    تمريرة واحدة ضرورية: لو طُبّقت الأنماط واحدًا بعد الآخر لأعاد نمط الأقواس
    أو الأرقام اصطياد العلامات نفسها ([[0]]) وأفسدها.
    """
    store = []

    def _rep(m):
        store.append(m.group(0))
        return _PLACEHOLDER.format(len(store) - 1)

    return _PROTECT_RE.sub(_rep, text), store


def _restore(text: str, store):
    missing = []

    def _rep(m):
        i = int(m.group(1))
        if 0 <= i < len(store):
            return store[i]
        return m.group(0)

    out = _PH_RE.sub(_rep, text)
    for i, val in enumerate(store):
        if _PLACEHOLDER.format(i) in out or val not in out:
            missing.append(i)
    return out, missing


def _split_paragraphs(text: str):
    parts = re.split(r"\n\s*\n", text)
    return [p for p in parts if p.strip()]


def _split_long(par: str, limit: int = 1200):
    if len(par) <= limit:
        return [par]
    sents = re.split(r"(?<=[.!?؟])\s+", par)
    out, buf = [], ""
    for s in sents:
        if len(buf) + len(s) + 1 <= limit:
            buf = (buf + " " + s).strip()
        else:
            if buf:
                out.append(buf)
            buf = s
    if buf:
        out.append(buf)
    return out


def _llm_rewrite_one(par: str, mode: str, lang: str, timeout: float = 90.0) -> str:
    """يُعيد صياغة فقرة واحدة مع حماية التوثيق والأرقام. يرجع الأصل عند الفشل."""
    if llm is None:
        raise RuntimeError("llm.py غير متاح: لا يمكن إعادة الصياغة.")
    if mode not in _MODE_AR:
        mode = "paraphrase"
    is_ar = lang != "en"
    system = _SYS_AR if is_ar else _SYS_EN
    instruction = (_MODE_AR if is_ar else _MODE_EN)[mode]
    masked, store = _protect(par)
    prompt = (f"{instruction}\n\nالنص:\n{masked}" if is_ar
              else f"{instruction}\n\nText:\n{masked}")
    last = par
    for attempt in (1, 2):
        try:
            out = llm.ask(prompt, system=system, temperature=0.7, timeout=timeout, fc="similarity:rewrite")
        except Exception as exc:
            if attempt == 2:
                raise
            time.sleep(2.0)
            continue
        out = (out or "").strip()
        if not out:
            continue
        out = re.sub(r"[*_#]+", "", out).strip()
        restored, missing = _restore(out, store)
        if not missing:
            return restored
        # محاولة ثانية بتشديد الطلب على العلامات
        if attempt == 1:
            prompt = (prompt + "\n\nأعد كتابة النص مع إبقاء كل العلامات بين "
                      "الأقواس المزدوجة كما هي تمامًا." if is_ar else
                      prompt + "\n\nRewrite it keeping every double-bracket marker exactly.")
            last = restored
            continue
        return par  # لم نحافظ على التوثيق: نرجع الأصل
    return last


def rewrite(text: str, mode: str, lang: str = "ar", progress=lambda msg: None) -> str:
    """إعادة صياغة/تنسيق النص فقرة فقرة مع الحفاظ على التوثيق والأرقام."""
    global LAST_NOTES
    text = (text or "").strip()
    if not text:
        return ""
    if llm is None:
        raise RuntimeError("llm.py غير متاح: لا يمكن إعادة الصياغة.")
    t0 = time.monotonic()
    deadline = t0 + DEADLINE_REWRITE
    paras = _split_paragraphs(text)
    units, index_map = [], []
    for pi, par in enumerate(paras):
        for piece in _split_long(par):
            units.append(piece)
            index_map.append(pi)
    total = len(units)
    progress(f"إعادة الصياغة ({mode}) — {total} فقرة…")

    out_units = [None] * total
    fails = [0]
    lock = threading.Lock()
    done = [0]

    def _work(i):
        if time.monotonic() > deadline:
            out_units[i] = units[i]
            with lock:
                fails[0] += 1
                done[0] += 1
                progress(f"@w {done[0]}/{total}")
            return
        try:
            out_units[i] = _llm_rewrite_one(units[i], mode, lang)
        except Exception:
            out_units[i] = units[i]
            with lock:
                fails[0] += 1
        finally:
            with lock:
                done[0] += 1
                progress(f"@w {done[0]}/{total}")

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(_work, range(total)))

    # إعادة تجميع الفقرات الأصلية
    rebuilt, buf = [], []
    for i, u in enumerate(out_units):
        buf.append(u or units[i])
        if i + 1 == total or index_map[i + 1] != index_map[i]:
            rebuilt.append(" ".join(x.strip() for x in buf if x.strip()))
            buf = []
    notes = []
    if fails[0]:
        notes.append(f"لم تُعد صياغة {fails[0]} فقرة (تعذّر الاتصال بالنموذج أو "
                     f"انتهى الوقت) وأُبقيت كما هي.")
    LAST_NOTES = notes
    progress("تمّت إعادة الصياغة.")
    return "\n\n".join(rebuilt)


def rewrite_to_lower_similarity(text: str, matched_chunks, progress=lambda msg: None) -> str:
    """يعيد صياغة المقاطع المُعلَّمة فقط (من نتيجة check_similarity) ويُبقي الباقي."""
    global LAST_NOTES
    text = (text or "").strip()
    if not text:
        return ""
    spans = []
    for item in (matched_chunks or []):
        chunk_text = item.get("text") if isinstance(item, dict) else str(item)
        if not chunk_text or len(chunk_text.split()) < 6:
            continue
        pattern = r"\s+".join(re.escape(w) for w in chunk_text.split())
        m = re.search(pattern, text)
        if m:
            spans.append((m.start(), m.end(), m.group(0)))
        else:  # بحث مرن بالكلمات الأولى
            head = r"\s+".join(re.escape(w) for w in chunk_text.split()[:8])
            m2 = re.search(head, text)
            if m2:
                spans.append((m2.start(), m2.start() + len(chunk_text), None))
    if not spans:
        LAST_NOTES = ["لم يُعثر على المقاطع المُعلَّمة داخل النص الحالي، "
                      "لذلك لم يتغيّر شيء."]
        return text

    spans.sort(key=lambda s: s[0])
    picked, last_end = [], -1
    for s, e, seg in spans:
        if s >= last_end:
            picked.append((s, e, seg or text[s:e]))
            last_end = e

    total = len(picked)
    progress(f"إعادة صياغة {total} مقطعًا مُعلَّمًا…")
    results = [None] * total
    fails = [0]
    lock = threading.Lock()
    done = [0]

    def _work(i, seg):
        try:
            results[i] = _llm_rewrite_one(seg, "paraphrase", "ar")
        except Exception:
            results[i] = None
            with lock:
                fails[0] += 1
        finally:
            with lock:
                done[0] += 1
                progress(f"@w {done[0]}/{total}")

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda a: _work(*a), list(enumerate([p[2] for p in picked]))))

    out, cursor = [], 0
    changed = 0
    for (s, e, seg), new in zip(picked, results):
        out.append(text[cursor:s])
        if new and new.strip() and new.strip() != seg.strip():
            out.append(new.strip())
            changed += 1
        else:
            out.append(text[s:e])
        cursor = e
    out.append(text[cursor:])
    notes = [f"أُعيدت صياغة {changed} من {total} مقطعًا مُعلَّمًا."]
    if fails[0]:
        notes.append(f"تعذّرت {fails[0]} محاولة وأُبقيت المقاطع كما هي.")
    notes.append("الفحص بعد التعديل غير مضمون: النتيجة تقديرية مقابل مصادر مفتوحة.")
    LAST_NOTES = notes
    progress("تمّ تقليل التشابه في المقاطع المُعلَّمة.")
    return "".join(out)


# --------------------------------------------------------------------------
# CLI للتجربة السريعة
# --------------------------------------------------------------------------
if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("usage: python3 modA_similarity.py <file.pdf|docx|txt>")
        raise SystemExit(1)
    out = check_similarity({"path": sys.argv[1]}, "/tmp/moda_run",
                           progress=lambda m: print(m, flush=True))
    print(out["text"])
    print("files:", [f["path"] for f in out["files"]])
    print("notes:", out["notes"])
