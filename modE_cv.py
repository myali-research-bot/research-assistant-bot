# -*- coding: utf-8 -*-
"""Module E: student CV + cover letter maker (Word + PDF).

Public API (never raises; each returns {"files": [...], "text": str, "notes": [...]}):
  questions(lang)                       -> list of step dicts for the button flow
  Session(lang)                         -> step-by-step collector (next_question/answer/data)
  parse_text(text, lang, progress)      -> structured data from pasted text
  parse_docx(path, lang, progress)      -> structured data from an existing Word file
  build_cv(data, out_dir, lang, pages, progress)
  build_cover_letter(data, job, out_dir, lang, progress)
  make_all(data, out_dir, lang, job, pages, progress) -> CV (+ letter if job given)
progress callback receives strings like "@w 2/5".
Facts rule: the model only rephrases; numbers/names not found in the user's source are rejected.
"""
import os, re, json, subprocess, shutil, tempfile
from docx import Document
from docx.shared import Pt, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

try:
    import llm
except Exception:  # pragma: no cover
    llm = None

LRM = "\u200e"
SECTIONS = {
    "ar": {"summary": "نبذة مختصرة", "education": "التعليم", "experience": "الخبرات",
           "skills": "المهارات", "languages": "اللغات", "courses": "الدورات التدريبية",
           "objective": "الوظيفة المستهدفة"},
    "en": {"summary": "Professional Summary", "education": "Education", "experience": "Experience",
           "skills": "Skills", "languages": "Languages", "courses": "Courses & Certificates",
           "objective": "Target Position"},
}

# ---------------------------------------------------------------- questions
# key, ar, en, buttons, required
_NONE_AR, _NONE_EN = "ما عنديش", "I have none"
_Q = [
    ("lang", "اختر لغة السيرة الذاتية:", "Choose the CV language:", [("عربي", "ar"), ("English", "en")], True),
    ("name", "اكتب اسمك الكامل:", "Your full name:", [], True),
    ("phone", "رقم الهاتف (مثال: 01001234567):", "Phone number (e.g. +20 100 123 4567):", [], True),
    ("email", "البريد الإلكتروني (مثال: name@example.com):", "Email address (e.g. name@example.com):", [], True),
    ("target", "ما الوظيفة أو التدريب أو المجال المستهدف؟", "What job, training or field are you targeting?", [], True),
    ("education", "اكتب تعليمك: المؤهل، الجامعة أو المدرسة، السنوات، والمعدل إن أحببت:",
     "Your education: degree, university/school, years, GPA if you like:", [], True),
    ("skills", "اكتب مهاراتك مفصولة بفواصل:", "Your skills, comma separated:", [], True),
    ("languages", "اللغات التي تتقنها ومستواك في كل لغة:", "Languages you speak and your level in each:", [], True),
    ("experience", "اكتب خبراتك أو تدريبك أو أنشطتك: الوظيفة، الجهة، المدة، وماذا فعلت. أو اضغط (ما عنديش).",
     "Your experience, internships or activities: title, organisation, dates, what you did. Or tap (I have none).",
     [(_NONE_AR + " / " + _NONE_EN, "")], False),
    ("courses", "الدورات أو الشهادات (الاسم، الجهة، السنة). أو اضغط (ما عنديش).",
     "Courses or certificates (name, provider, year). Or tap (I have none).", [(_NONE_AR + " / " + _NONE_EN, "")], False),
    ("city", "المدينة ورابط LinkedIn إن وجد (اختياري).", "City and LinkedIn link if any (optional).",
     [(_NONE_AR + " / " + _NONE_EN, "")], False),
    ("job_post", "هل تريد خطاب تقديم؟ الصق وصف الوظيفة أو اسم الشركة والوظيفة، أو اضغط (ما عنديش).",
     "Want a cover letter? Paste the job description or company + role, or tap (I have none).",
     [(_NONE_AR + " / " + _NONE_EN, "")], False),
]
REQUIRED = [q[0] for q in _Q if q[4]]
SKIP_WORDS = {"", "skip", "تخطي", "ما عنديش", "ما عندي", "i have none", "none", "no", "لا",
              "ما عنديش / i have none", "تخطي / skip"}
_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$")
_MSG = {
    "ar": {"empty": "الإجابة فاضية. من فضلك اكتب {f}.", "phone": "رقم الهاتف غير واضح. اكتبه بأرقام فقط، مثل 01001234567.",
           "email": "البريد غير صحيح. اكتبه بالشكل name@example.com.", "short": "الإجابة قصيرة جدا. اكتب تفاصيل أكتر من فضلك.",
           "name": "اكتب الاسم الكامل (كلمتين على الأقل).",
           "fields": {"name": "الاسم", "phone": "رقم الهاتف", "email": "البريد", "target": "الوظيفة المستهدفة",
                      "education": "التعليم", "skills": "المهارات", "languages": "اللغات"},
           "labels": {"name": "الاسم", "phone": "الهاتف", "email": "البريد", "target": "المستهدف", "education": "التعليم",
                      "skills": "المهارات", "languages": "اللغات", "experience": "الخبرات", "courses": "الدورات"},
           "none": "لا يوجد", "head": "هذه بياناتك بعد تحسين الصياغة (الحقائق كما هي):", "ask": "هل تريد إنشاء السيرة؟ اضغط (تأكيد) أو (تعديل)."},
    "en": {"empty": "That answer is empty. Please write your {f}.", "phone": "That phone number looks off. Digits only, like +20 100 123 4567.",
           "email": "That email looks wrong. Use the form name@example.com.", "short": "That is too short. Please add more detail.",
           "name": "Please write your full name (at least two words).",
           "fields": {"name": "name", "phone": "phone number", "email": "email", "target": "target job",
                      "education": "education", "skills": "skills", "languages": "languages"},
           "labels": {"name": "Name", "phone": "Phone", "email": "Email", "target": "Target", "education": "Education",
                      "skills": "Skills", "languages": "Languages", "experience": "Experience", "courses": "Courses"},
           "none": "none", "head": "Here are your details with polished wording (facts unchanged):",
           "ask": "Generate the CV? Tap (Confirm) or (Edit)."},
}


def questions(lang="ar"):
    out = []
    for key, qa, qe, btn, req in _Q:
        out.append({"key": key, "text": qa if lang == "ar" else qe, "required": req,
                    "buttons": [{"label": l, "value": v} for l, v in btn]})
    return out


def validate(key, text, lang="ar"):
    """Returns (ok, cleaned_or_message). Required fields never accept empty."""
    t = (text or "").strip()
    m = _MSG[lang if lang in _MSG else "ar"]
    if key in REQUIRED and (not t or t.lower() in SKIP_WORDS):
        return False, m["empty"].format(f=m["fields"].get(key, ""))
    if key == "phone":
        d = re.sub(r"[\s\-().]", "", t.translate(_AR_DIG))
        if not re.fullmatch(r"\+?\d{8,15}", d):
            return False, m["phone"]
        return True, t.translate(_AR_DIG)
    if key == "email":
        if not _EMAIL_RE.match(t):
            return False, m["email"]
        return True, t
    if key == "name":
        if len(t.split()) < 2:
            return False, m["name"]
    if key in ("education", "skills", "languages", "target") and len(t) < 3:
        return False, m["short"]
    return True, t


class Session:
    """Asks one question at a time. Required answers are validated; an invalid answer is re-asked
    with a polite hint (and keeps being re-asked: the CV is never built without valid required fields).
    Flow: asking -> confirm (polished summary) -> accept() -> done."""
    def __init__(self, lang="ar"):
        self.lang = lang if lang in ("ar", "en") else "ar"
        self.data = {"lang": self.lang}
        self.i = 1  # language chosen up front
        self.fails = {}
        self.stage = "asking"
        self.polished = None

    def next_question(self):
        qs = questions(self.lang)
        return qs[self.i] if self.i < len(qs) else None

    def missing(self):
        return [k for k in REQUIRED if not self.data.get(k)]

    def load_raw(self, raw):
        """Shortcut: pasted text / Word data already split into fields. Only valid values are kept."""
        for k, v in (raw or {}).items():
            if k in dict((q[0], 1) for q in _Q) and v:
                ok, c = validate(k, str(v), self.lang)
                if ok and k != "lang":
                    self.data[k] = c
        self._advance()

    def _advance(self):
        qs = questions(self.lang)
        while self.i < len(qs) and self.data.get(qs[self.i]["key"]):
            self.i += 1
        # required gaps are always asked before the optional questions
        miss = self.missing()
        if miss:
            self.i = [q["key"] for q in qs].index(miss[0])
        elif self.i >= len(qs) or not self.next_question():
            self.stage = "confirm"

    def answer(self, text):
        """Returns {"ok", "message", "next", "stage"}. message is set when re-asking."""
        if self.stage != "asking":
            return {"ok": True, "message": "", "next": None, "stage": self.stage}
        q = self.next_question()
        key = q["key"]
        t = (text or "").strip()
        if not q["required"] and t.lower() in SKIP_WORDS:
            self.data.pop(key, None); self.data[key + "_skipped"] = True
        else:
            ok, res = validate(key, t, self.lang)
            if not ok:
                self.fails[key] = self.fails.get(key, 0) + 1
                pre = "" if self.fails[key] == 1 else ("مرة أخيرة من فضلك. " if self.lang == "ar" else "One more try please. ")
                return {"ok": False, "message": pre + res, "next": q, "stage": "asking"}
            self.data[key] = res
        self.i += 1
        qs = questions(self.lang)
        while self.i < len(qs) and self.data.get(qs[self.i]["key"]):
            self.i += 1
        if self.i >= len(qs):
            self.stage = "confirm"
        return {"ok": True, "message": "", "next": self.next_question(), "stage": self.stage}

    def done(self):
        return self.stage != "asking"

    def summary(self, progress=None):
        """Polishes the answers (model rephrases only) and returns the confirmation text.
        Never raises; refuses while required answers are missing."""
        if self.missing():
            return {"files": [], "text": "missing: " + ", ".join(self.missing()), "notes": []}
        notes = []
        raw = self.raw_for_build()
        self.polished = structure(raw, self.lang, progress, notes)
        return {"files": [], "text": format_summary(self.polished, self.lang), "notes": notes}

    def edit(self, key, text):
        """User edited a field in the confirmation step: re-validate, store, re-polish."""
        ok, res = validate(key, text, self.lang)
        if not ok:
            return {"files": [], "text": res, "notes": []}
        self.data[key] = res
        return self.summary()

    def raw_for_build(self):
        d = dict(self.data)
        c = [d.get("phone", ""), d.get("email", "")] + _lines(d.get("city", ""))
        d["contact"] = "\n".join(x for x in c if x)
        return d

    def accept(self, out_dir, pages=2, progress=None):
        """Builds files from the polished data the user confirmed."""
        if self.missing() or self.stage not in ("confirm", "asking") or self.polished is None:
            return {"files": [], "text": "error: required answers missing or summary not confirmed", "notes": []}
        self.stage = "done"
        return make_all(self.polished, out_dir, self.lang, job=self.data.get("job_post"), pages=pages, progress=progress)


def format_summary(d, lang):
    m = _MSG[lang]; L = m["labels"]
    def ents(v):
        out = []
        for e in v or []:
            if isinstance(e, dict):
                out.append(" - ".join(x for x in (_s(e.get("title")), _s(e.get("org")), _s(e.get("years"))) if x)
                           + ("".join("\n    \u2022 " + b for b in _clean_list(e.get("bullets")))))
            else:
                out.append(_s(e))
        return out
    sep = "\u060c " if lang == "ar" else ", "
    lines = [m["head"], "",
             f"{L['name']}: {_s(d.get('name'))}", f"{L['phone']}/{L['email']}: " + " | ".join(_clean_list(d.get("contact"))),
             f"{L['target']}: {_s(d.get('target'))}",
             f"{L['education']}: " + ("; ".join(ents(d.get("education"))) or m["none"]),
             f"{L['skills']}: " + (sep.join(_clean_list(d.get("skills"))) or m["none"]),
             f"{L['languages']}: " + (sep.join(_clean_list(d.get("languages"))) or m["none"])]
    ex = ents(d.get("experience"))
    lines.append(f"{L['experience']}: " + ("\n  " + "\n  ".join(ex) if ex else m["none"]))
    lines.append(f"{L['courses']}: " + ("; ".join(_clean_list(d.get("courses"))) or m["none"]))
    lines += ["", m["ask"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- llm helpers
def _ask(prompt):
    if llm is None:
        raise RuntimeError("llm unavailable")
    return llm.ask(prompt)


def _json_from(s):
    s = s.strip()
    m = re.search(r"\{.*\}", s, re.S)
    return json.loads(m.group(0) if m else s)


_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_AR_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _norm(s):
    s = (s or "").translate(_AR_DIG).lower()
    s = re.sub(r"[\u064b-\u0652\u0640]", "", s)
    s = re.sub("[أإآ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    return s


def _tokens(s):
    return set(re.findall(r"\w+", _norm(s)))


def grounded(value, source, min_ratio=0.6):
    """True if every number in value is in source and most words come from source."""
    if isinstance(value, (list, tuple)):
        return all(grounded(v, source, min_ratio) for v in value)
    if isinstance(value, dict):
        return all(grounded(v, source, min_ratio) for v in value.values())
    v = str(value or "")
    ns = _norm(source)
    for n in _NUM.findall(_norm(v)):
        if n not in ns:
            return False
    vt = _tokens(v)
    if not vt:
        return True
    return len(vt & _tokens(source)) / len(vt) >= min_ratio


def _lines(t):
    return [x.strip(" -•*\t") for x in re.split(r"[\n\r]+", t or "") if x.strip(" -•*\t")]


def _split_list(t):
    return [x.strip() for x in re.split(r"[,،;\n]+", t or "") if x.strip()]


def _heuristic_structure(raw):
    """No-model fallback: only reshapes user's own text, invents nothing."""
    d = {}
    for k in ("target", "name"):
        if raw.get(k):
            d[k] = raw[k].strip()
    c = _lines(raw.get("contact", ""))
    d["contact"] = c
    d["education"] = [{"title": l, "org": "", "years": "", "bullets": []} for l in _lines(raw.get("education", ""))]
    d["experience"] = [{"title": l, "org": "", "years": "", "bullets": []} for l in _lines(raw.get("experience", ""))]
    d["skills"] = _split_list(raw.get("skills", ""))
    d["languages"] = _split_list(raw.get("languages", ""))
    d["courses"] = _lines(raw.get("courses", ""))
    d["summary"] = ""
    return d


_SCHEMA = ('{"name":"","target":"","contact":["..."],"summary":"",'
           '"education":[{"title":"degree","org":"school","years":"","bullets":[]}],'
           '"experience":[{"title":"","org":"","years":"","bullets":["..."]}],'
           '"skills":[],"languages":[],"courses":[]}')


def structure(raw, lang="ar", progress=None, notes=None):
    """Turn raw answers into clean CV data. Model may rephrase only; grounded() guards it."""
    notes = notes if notes is not None else []
    base = _heuristic_structure(raw)
    src = "\n".join(str(v) for k, v in raw.items() if k != "job_post" and not k.endswith("_skipped"))
    try:
        langname = "Arabic" if lang == "ar" else "English"
        p = ("You format a student's CV data. Output ONLY JSON with this shape: " + _SCHEMA +
             f"\nWrite values in {langname}. STRICT RULES: use only facts present in the user data below. "
             "Never add jobs, degrees, employers, dates, numbers, skills or achievements. IMPROVE the wording: fix grammar and "
             "spelling, use professional CV phrasing, split entries, and turn the user's own described duties into short "
             "action-verb bullets, keeping every fact unchanged. "
             "If summary data is not provided, set summary to an empty string. Keep missing fields empty.\n"
             f"Target role: {raw.get('target','')}\nUSER DATA:\n{src}")
        got = _json_from(_ask(p))
        out = dict(base)
        bad = []
        for k in ("education", "experience", "skills", "languages", "courses", "contact"):
            v = got.get(k)
            if v and grounded(v, src, 0.35 if k in ("experience", "education") else 0.6):
                out[k] = v
            elif v:
                bad.append(k)
        for k in ("name", "target"):
            if got.get(k) and grounded(got[k], src):
                out[k] = got[k]
        # summary: only keep if grounded in source
        sm = got.get("summary") or ""
        out["summary"] = sm if sm and grounded(sm, src, 0.5) else ""
        if bad:
            notes.append("kept your original wording for: " + ", ".join(bad))
        return out
    except Exception as e:
        notes.append("model unavailable, used your text as written")
        return base


def parse_text(text, lang="ar", progress=None):
    notes = []
    try:
        if progress: progress("@w 1/2")
        p = ("Split this CV text into JSON with keys: name,target,contact,education,experience,skills,languages,courses. "
             "Values are copied from the text only, strings, no invention. Output ONLY JSON.\n" + text)
        try:
            got = _json_from(_ask(p))
            raw = {k: ("\n".join(got[k]) if isinstance(got.get(k), list) else str(got.get(k) or ""))
                   for k in ("name", "target", "contact", "education", "experience", "skills", "languages", "courses")}
            raw["lang"] = lang
            for k in list(raw):
                if raw[k] and not grounded(raw[k], text):
                    notes.append(f"dropped ungrounded field {k}")
                    raw[k] = ""
        except Exception:
            raw = {"education": text}
            notes.append("could not split the text automatically; put everything under education, please check")
        if progress: progress("@w 2/2")
        return {"files": [], "text": "ok", "notes": notes, "raw": raw}
    except Exception as e:
        return {"files": [], "text": f"error: {e}", "notes": notes, "raw": {}}


def parse_docx(path, lang="ar", progress=None):
    try:
        d = Document(path)
        t = "\n".join(p.text for p in d.paragraphs if p.text.strip())
        for tb in d.tables:
            for r in tb.rows:
                t += "\n" + " | ".join(c.text for c in r.cells)
        return parse_text(t, lang, progress)
    except Exception as e:
        return {"files": [], "text": f"error: {e}", "notes": [], "raw": {}}


# ---------------------------------------------------------------- docx builder
class _Fmt:
    def __init__(self, lang, size):
        self.ar = lang == "ar"
        self.font = "Simplified Arabic" if self.ar else "Times New Roman"
        self.size = size
        self.name_size = size + (8 if self.ar else 9)
        self.head_size = size + (1 if self.ar else 1)


def _rfonts(run, font):
    rpr = run._r.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), font)


def _para(doc, f, align="start", space_after=2, space_before=0, indent=0):
    """align: start | center | justify. 'start' = right edge in Arabic, left edge in English.
    In a bidi paragraph jc is LOGICAL: start edge = jc left. So never write jc=right for Arabic."""
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_after = Pt(space_after); pf.space_before = Pt(space_before)
    pf.line_spacing = 1.0
    ppr = p._p.get_or_add_pPr()
    if f.ar:
        bidi = OxmlElement("w:bidi"); ppr.insert(0, bidi)
    jc = {"start": "left", "center": "center", "justify": "both"}[align]
    p.alignment = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                   "both": WD_ALIGN_PARAGRAPH.JUSTIFY}[jc]
    if indent:
        if f.ar: pf.right_indent = Cm(indent)  # python-docx right_indent -> w:right; in bidi paragraph w:right is... see below
        else: pf.left_indent = Cm(indent)
    return p


def _run(p, f, text, bold=False, size=None, color=None, italic=False):
    r = p.add_run(text)
    r.bold = bold; r.italic = italic
    sz = size or f.size
    r.font.size = Pt(sz)
    _rfonts(r, f.font)
    rpr = r._r.get_or_add_rPr()
    if f.ar:
        rtl = OxmlElement("w:rtl"); rpr.append(rtl)
        szcs = OxmlElement("w:szCs"); szcs.set(qn("w:val"), str(int(sz * 2))); rpr.append(szcs)
        if bold:
            bcs = OxmlElement("w:bCs"); rpr.append(bcs)
    if color:
        r.font.color.rgb = RGBColor(*color)
    return r


def _border_bottom(p, color="444444"):
    ppr = p._p.get_or_add_pPr()
    b = OxmlElement("w:pBdr"); bt = OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", "6"), ("space", "1"), ("color", color)):
        bt.set(qn("w:" + k), v)
    b.append(bt); ppr.append(b)


def _heading(doc, f, label):
    p = _para(doc, f, "start", space_after=3, space_before=8)
    _run(p, f, label, bold=True, size=f.head_size, color=(0x1F, 0x3A, 0x5F))
    _border_bottom(p)
    p.paragraph_format.keep_with_next = True


def _bullet(doc, f, text):
    p = _para(doc, f, "start", space_after=1)
    # plain dash bullet inside text: ATS-safe, no numbering definitions, no tab stops
    _run(p, f, "\u2022 " + text)
    return p


def _iso(c):
    """Isolate each contact item so +, digits and Latin text keep their order inside RTL lines."""
    return "\u2068" + c + "\u2069"


def _s(x):
    return str(x).strip() if x is not None else ""


def _clean_list(v):
    return [_s(x) for x in (v or []) if _s(x)]


def _entry_block(doc, f, e):
    t, o, y = _s(e.get("title")), _s(e.get("org")), _s(e.get("years"))
    head = " \u2013 ".join(x for x in (t, o) if x)
    if head or y:
        p = _para(doc, f, "start", space_after=1, space_before=3)
        if head: _run(p, f, head, bold=True)
        if y: _run(p, f, ("  |  " if head else "") + y, italic=False)
    for b in _clean_list(e.get("bullets")):
        _bullet(doc, f, b)


def _render_cv(data, lang, size, path):
    f = _Fmt(lang, size)
    S = SECTIONS[lang]
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    for m in ("left_margin", "right_margin"): setattr(sec, m, Cm(1.9))
    sec.top_margin = Cm(1.6); sec.bottom_margin = Cm(1.6)
    if f.ar:
        sp = OxmlElement("w:bidi"); sec._sectPr.append(sp)
    st = doc.styles["Normal"]
    st.font.name = f.font; st.font.size = Pt(size)
    rf = st.element.get_or_add_rPr().find(qn("w:rFonts"))
    if rf is not None:
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"): rf.set(qn(a), f.font)
    # name + contact (centered)
    p = _para(doc, f, "center", space_after=2)
    _run(p, f, _s(data.get("name")) or "", bold=True, size=f.name_size, color=(0x1F, 0x3A, 0x5F))
    contact = _clean_list(data.get("contact"))
    if contact:
        p = _para(doc, f, "center", space_after=2)
        _run(p, f, ("  |  ").join(_iso(c) for c in contact), size=size - 1)
    if _s(data.get("target")):
        p = _para(doc, f, "center", space_after=2)
        _run(p, f, _s(data["target"]), bold=True, size=size + 1)
    if _s(data.get("summary")):
        _heading(doc, f, S["summary"])
        p = _para(doc, f, "justify"); _run(p, f, _s(data["summary"]))
    for key in ("education", "experience"):
        items = [e for e in (data.get(key) or []) if isinstance(e, dict) and (_s(e.get("title")) or _s(e.get("org")))]
        if items:
            _heading(doc, f, S[key])
            for e in items: _entry_block(doc, f, e)
    for key in ("skills", "languages"):
        items = _clean_list(data.get(key))
        if items:
            _heading(doc, f, S[key])
            p = _para(doc, f, "start"); _run(p, f, ("، " if f.ar else ", ").join(items))
    items = _clean_list(data.get("courses"))
    if items:
        _heading(doc, f, S["courses"])
        for c in items: _bullet(doc, f, c)
    doc.core_properties.author = _s(data.get("name"))
    doc.core_properties.title = ("السيرة الذاتية - " if f.ar else "CV - ") + _s(data.get("name"))
    doc.save(path)


def _to_pdf(docx_path, out_dir):
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    prof = tempfile.mkdtemp(prefix="lo_")
    try:
        subprocess.run([soffice, f"-env:UserInstallation=file://{prof}", "--headless", "--convert-to", "pdf",
                        "--outdir", out_dir, docx_path], capture_output=True, timeout=120)
    finally:
        shutil.rmtree(prof, ignore_errors=True)
    pdf = os.path.splitext(docx_path)[0] + ".pdf"
    return pdf if os.path.exists(pdf) else None


def _pages(pdf):
    try:
        o = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True, timeout=20).stdout
        return int(re.search(r"Pages:\s+(\d+)", o).group(1))
    except Exception:
        return 0


def build_cv(data, out_dir, lang="ar", pages=2, progress=None):
    """data: structured dict (see structure()). pages: max 1 or 2; font shrinks to fit, min 11 (ar) / 10 (en)."""
    notes = []
    try:
        os.makedirs(out_dir, exist_ok=True)
        lang = lang if lang in ("ar", "en") else "ar"
        pages = 1 if pages == 1 else 2
        size = 14 if lang == "ar" else 11
        lo = 11 if lang == "ar" else 10
        base = re.sub(r"[^\w\-]+", "_", _s(data.get("name")) or "CV")[:40]
        path = os.path.join(out_dir, f"CV_{base}_{lang}.docx")
        if progress: progress("@w 1/3")
        pdf = None
        while True:
            _render_cv(data, lang, size, path)
            pdf = _to_pdf(path, out_dir)
            n = _pages(pdf) if pdf else 0
            if not pdf or n <= pages or size <= lo:
                break
            size -= 1
        if progress: progress("@w 2/3")
        if pdf and n > pages:
            notes.append(f"content needs {n} pages at the smallest font; shorten some entries to fit {pages}")
        if not pdf:
            notes.append("PDF conversion unavailable; Word file only")
        if size != (14 if lang == "ar" else 11):
            notes.append(f"font reduced to {size}pt to fit {pages} page(s)")
        if progress: progress("@w 3/3")
        files = [path] + ([pdf] if pdf else [])
        return {"files": files, "text": "CV ready" if lang == "en" else "السيرة الذاتية جاهزة", "notes": notes}
    except Exception as e:
        return {"files": [], "text": f"error: {e}", "notes": notes}


# ---------------------------------------------------------------- cover letter
def _letter_fallback(data, job, lang):
    name, tgt = _s(data.get("name")), _s(job) or _s(data.get("target"))
    skills = _clean_list(data.get("skills"))[:5]
    edu = data.get("education") or []
    e0 = _s(edu[0].get("title")) if edu and isinstance(edu[0], dict) else ""
    if lang == "ar":
        a = f"السادة المحترمون،\n\nأتقدم بطلبي للتقدم لوظيفة/تدريب: {tgt}."
        b = (f"أحمل {e0}." if e0 else "")
        c = ("من مهاراتي: " + "، ".join(skills) + ".") if skills else ""
        d = "أرفقت سيرتي الذاتية وأتشرف بفرصة مقابلتكم.\n\nمع خالص التقدير،\n" + name
    else:
        a = f"Dear Hiring Manager,\n\nI am writing to apply for the {tgt} position."
        b = (f"I hold {e0}." if e0 else "")
        c = ("My skills include " + ", ".join(skills) + ".") if skills else ""
        d = "My CV is attached and I would welcome the chance to speak with you.\n\nSincerely,\n" + name
    return "\n\n".join(x for x in (a, b, c, d) if x)


def build_cover_letter(data, job, out_dir, lang="ar", progress=None):
    notes = []
    try:
        os.makedirs(out_dir, exist_ok=True)
        lang = lang if lang in ("ar", "en") else "ar"
        if progress: progress("@w 1/3")
        src = json.dumps(data, ensure_ascii=False) + "\n" + (job or "")
        try:
            langname = "Arabic" if lang == "ar" else "English"
            p = (f"Write a short professional cover letter in {langname}, 3 short paragraphs, from the candidate to the employer. "
                 "Use ONLY facts in the candidate data. Do not invent employers, degrees, dates, numbers or achievements. "
                 "Do not claim skills not listed. Output only the letter text, no markdown.\n"
                 f"Job / company: {job}\nCandidate data JSON: {json.dumps(data, ensure_ascii=False)}")
            txt = _ask(p).strip()
            if not grounded(txt, src):
                notes.append("model letter added unsupported facts; used a safe template instead")
                txt = _letter_fallback(data, job, lang)
        except Exception:
            notes.append("model unavailable, used a template letter")
            txt = _letter_fallback(data, job, lang)
        if progress: progress("@w 2/3")
        f = _Fmt(lang, 14 if lang == "ar" else 11)
        doc = Document()
        s = doc.sections[0]
        s.page_width, s.page_height = Cm(21), Cm(29.7)
        s.left_margin = s.right_margin = Cm(2.5); s.top_margin = s.bottom_margin = Cm(2.5)
        if f.ar: s._sectPr.append(OxmlElement("w:bidi"))
        st = doc.styles["Normal"]; st.font.name = f.font; st.font.size = Pt(f.size)
        rf = st.element.get_or_add_rPr().find(qn("w:rFonts"))
        if rf is not None:
            for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"): rf.set(qn(a), f.font)
        p = _para(doc, f, "start", space_after=2); _run(p, f, _s(data.get("name")), bold=True, size=f.size + 2)
        c = _clean_list(data.get("contact"))
        if c:
            p = _para(doc, f, "start", space_after=14); _run(p, f, "  |  ".join(_iso(x) for x in c), size=f.size - 1)
        for para in re.split(r"\n\s*\n", txt):
            p = _para(doc, f, "justify" if len(para) > 60 else "start", space_after=10)
            lines = para.split("\n")
            for i, ln in enumerate(lines):
                r = _run(p, f, ln)
                if i < len(lines) - 1: r.add_break()
            p.paragraph_format.line_spacing = 1.15
        base = re.sub(r"[^\w\-]+", "_", _s(data.get("name")) or "Letter")[:40]
        path = os.path.join(out_dir, f"CoverLetter_{base}_{lang}.docx")
        doc.save(path)
        pdf = _to_pdf(path, out_dir)
        if not pdf: notes.append("PDF conversion unavailable; Word file only")
        if progress: progress("@w 3/3")
        return {"files": [path] + ([pdf] if pdf else []), "text": txt, "notes": notes}
    except Exception as e:
        return {"files": [], "text": f"error: {e}", "notes": notes}


def make_all(raw_or_data, out_dir, lang="ar", job=None, pages=2, progress=None):
    """raw_or_data: Session.data (raw answers) or an already structured dict."""
    notes = []
    try:
        data = raw_or_data
        if "education" not in data or isinstance(data.get("education"), str):
            miss = [k for k in ("name", "phone", "email", "target", "education", "skills", "languages")
                    if not (data.get(k) or (k in ("phone", "email") and data.get("contact")))]
            if miss:
                return {"files": [], "text": "error: missing required answers: " + ", ".join(miss), "notes": []}
            if "contact" not in data:
                data = dict(data); data["contact"] = "\n".join(x for x in (data.get("phone"), data.get("email"), data.get("city")) if x)
        if isinstance(data.get("education"), str) or isinstance(data.get("contact"), str) or "education" not in data:
            data = structure(raw_or_data, lang, progress, notes)
        r = build_cv(data, out_dir, lang, pages, progress)
        files, text = list(r["files"]), r["text"]
        notes += r["notes"]
        if job:
            l = build_cover_letter(data, job, out_dir, lang, progress)
            files += l["files"]; notes += l["notes"]
        return {"files": files, "text": text, "notes": notes}
    except Exception as e:
        return {"files": [], "text": f"error: {e}", "notes": notes}
