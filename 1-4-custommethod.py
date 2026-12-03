"""Custom method enforcement: the method the customer dictated (job["custom"]) is a hard constraint.
parse() turns his words into constraints, clause() puts them into every generation prompt,
check() reports violations on the produced parts, enforce() fixes the mechanical ones, so a
delivered file never contradicts the card he approved. Pure text functions, no network, no personal data."""
import re

_AR = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_NUMW = {"واحد": 1, "واحدة": 1, "كلمة": 1, "اتنين": 2, "اثنين": 2, "تلاتة": 3, "ثلاثة": 3, "اربعة": 4, "أربعة": 4, "خمسة": 5, "عشرة": 10}


def _n(t):
    t = (t or "").translate(_AR)
    t = re.sub(r"[\u064B-\u0652\u0640]", "", t)
    return re.sub(r"[إأآ]", "ا", t).replace("ة", "ه").replace("ى", "ي").lower()


def _num(s):
    s = (s or "").strip()
    if s.isdigit(): return int(s)
    return _NUMW.get(s) or _NUMW.get(_n(s)) or _NUMW.get(s.replace("ه", "ة"))


def parse(custom):
    """-> dict with any of: refs ('every_page'|'end'), intro_words (int), max_pages (int), raw."""
    raw = (custom or "").strip()
    if not raw or raw == "-": return {}
    t = _n(raw); c = {"raw": raw}
    if re.search(r"(?:مراجع|مصادر|references|sources)[^.\n]{0,25}(?:كل\s+صفح|every\s+page|each\s+page|اسفل\s+كل|تحت\s+كل)|(?:كل\s+صفح\w*|every\s+page)[^.\n]{0,25}(?:مراجع|مصادر|references)", t):
        c["refs"] = "every_page"
    elif re.search(r"(?:مراجع|مصادر|references|sources)[^.\n]{0,25}(?:اخر|نهايه|اخير|end|only\s+at|بس|فقط)|(?:في\s+الاخر|في\s+النهايه|at\s+the\s+end)[^.\n]{0,20}(?:مراجع|مصادر|references)", t):
        c["refs"] = "end"
    m = re.search(r"(?:مقدم\w*|intro\w*)\s*(?:من\s+|ب|of\s+|is\s+)?(?:(\d+)|(\w+))?\s*(?:كلم\w*|words?)", t)
    if m:
        v = int(m.group(1)) if m.group(1) else _num(m.group(2))
        if v is None and re.search(r"(?:كلمه\s+واحده|one\s+word|single\s+word)", t): v = 1
        if v: c["intro_words"] = v
    elif re.search(r"(?:مقدم\w*|intro\w*)[^.\n]{0,15}(?:كلمه\s+واحده|one[\s-]word|single\s+word)", t):
        c["intro_words"] = 1
    m = re.search(r"(?:(\d+)\s*(?:صفح\w*|pages?))|(?:صفح\w*\s+(واحده)|(one)\s+page)", t)
    if m:
        c["max_pages"] = int(m.group(1)) if m.group(1) else 1
    return c


def clause(c, lang="ar"):
    """Hard-constraint text appended to every generation prompt."""
    if not c: return ""
    L = []
    if lang == "en":
        if c.get("intro_words"): L.append(f"The introduction must be exactly {c['intro_words']} word(s).")
        if c.get("refs") == "every_page": L.append("Cite sources in every section; each section ends with its own references.")
        if c.get("refs") == "end": L.append("Sources appear only in the final reference list, no reference lists inside sections.")
        if c.get("max_pages"): L.append(f"The whole paper must fit {c['max_pages']} page(s).")
        return ("MANDATORY customer method, overrides every default (the customer wrote: %s). " % c["raw"][:300]) + " ".join(L) if L else ""
    if c.get("intro_words"): L.append(f"المقدمة {c['intro_words']} كلمة فقط بالضبط.")
    if c.get("refs") == "every_page": L.append("استشهد بمصادر في كل مبحث، وكل مبحث ينتهي بمراجعه الخاصة.")
    if c.get("refs") == "end": L.append("المراجع تظهر في القائمة الأخيرة فقط، ولا قوائم مراجع داخل المباحث.")
    if c.get("max_pages"): L.append(f"البحث كله لازم يدخل في {c['max_pages']} صفحة.")
    return ("\nشرط إلزامي من العميل، يلغي أي افتراضي (كتب: %s). " % c["raw"][:300]) + " ".join(L) if L else ""


_REF_HDR = re.compile(r"^\s*(?:المراجع|المصادر|references|sources)\s*[:：]", re.I | re.M)


def _words(t): return len(re.findall(r"\S+", t or ""))


def check(c, intro, secs, concl, pages=None):
    """-> list of violation codes (empty = the output obeys the method)."""
    v = []
    if not c: return v
    if c.get("intro_words") and _words(intro) != c["intro_words"]: v.append("intro_words")
    if c.get("refs") == "every_page" and not all(_REF_HDR.search(t or "") for _, t in secs): v.append("refs_every_page")
    if c.get("refs") == "end" and any(_REF_HDR.search(t or "") for t in [intro, concl] + [t for _, t in secs]): v.append("refs_end")
    if c.get("max_pages") and pages is not None and pages > c["max_pages"]: v.append("max_pages")
    return v


def _first_words(t, n):
    w = re.findall(r"\S+", t or "")[:n]
    return " ".join(w).rstrip("،,;:") if w else ""


def enforce(c, intro, secs, concl, ref_lines_for):
    """Fix mechanical violations. ref_lines_for(text) -> formatted reference lines cited by that text.
    Returns (intro, secs, concl)."""
    if not c: return intro, secs, concl
    if c.get("intro_words"):
        intro = _first_words(intro, c["intro_words"])
        if not intro: intro = "مقدمة"
    strip = lambda t: re.sub(r"\n*\s*(?:المراجع|المصادر|References|Sources)\s*[:：].*\Z", "", t or "", flags=re.S | re.I).rstrip()
    if c.get("refs") == "end":
        intro, concl = strip(intro), strip(concl)
        secs = [(h, strip(t)) for h, t in secs]
    elif c.get("refs") == "every_page":
        out = []
        for h, t in secs:
            t = strip(t); lines = ref_lines_for(t) or []
            out.append((h, t + ("\n\nالمراجع: " + " | ".join(lines) if lines else "\n\nالمراجع: لا يوجد استشهاد في هذا المبحث.")))
        secs = out
    return intro, secs, concl
