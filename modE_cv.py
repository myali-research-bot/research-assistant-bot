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
import os, re, json, subprocess, shutil, tempfile, time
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
           "objective": "الوظيفة المستهدفة", "projects": "المشاريع",
           "activities": "الأنشطة والعمل التطوعي", "extra": "معلومات إضافية"},
    "en": {"summary": "Professional Summary", "education": "Education", "experience": "Experience",
           "skills": "Skills", "languages": "Languages", "courses": "Courses & Certificates",
           "objective": "Target Position", "projects": "Projects",
           "activities": "Volunteer Work & Activities", "extra": "Additional Information"},
}

# ---------------------------------------------------------------- questions
# key, ar, en, buttons, required
_NONE_AR, _NONE_EN = "ما عنديش", "I have none"
_Q = [
    ("lang", "اختر لغة السيرة الذاتية:", "Choose the CV language:", [("عربي", "ar"), ("English", "en")], True),
    ("name", "اكتب اسمك بالكامل زي ما هو في البطاقة.\nمثال: محمد أحمد علي حسن", "Your full name as on your ID.\nExample: Mohamed Ahmed Ali Hassan", [], True),
    ("phone", "رقم موبايلك (يفضل اللي عليه واتساب).\nمثال: 01001234567", "Your mobile number.\nExample: +20 100 123 4567", [], True),
    ("email", "إيميلك.\nمثال: name@gmail.com", "Your email.\nExample: name@gmail.com", [], True),
    ("target", "بتقدّم على إيه؟ وظيفة، تدريب، أو منحة؟\nمثال: محاسب مبتدئ - أو: تدريب صيفي في بنك", "What are you applying for: a job, internship or grant?\nExample: junior accountant - or: summer internship at a bank", [], True),
    ("objective", "جملة أو اتنين عن نفسك وعايز توصل لإيه، بكلامك العادي وأنا هحسّنها.\nمثال: خريج تجارة بحب الشغل المحاسبي وعايز أتعلم في شركة كبيرة.\nلو مش عارف تكتب اضغط (ما عنديش).",
     "One or two sentences about yourself and your goal, in your own words - I will polish them.\nExample: commerce graduate who enjoys accounting and wants to grow in a large company.\nOr tap (I have none).",
     [(_NONE_AR, "")], False),
    ("education", "مؤهلك ومدرستك أو جامعتك وسنة التخرج (والتقدير أو المجموع لو تحب).\nمثال: بكالوريوس تجارة قسم محاسبة، جامعة الزقازيق، 2025، تقدير جيد جداً",
     "Your degree, school or university, graduation year (and grade if you like).\nExample: B.Com Accounting, Zagazig University, 2025, very good", [], True),
    ("experience", "اشتغلت أو اتدربت في حتة قبل كده؟ اكتب المكان والمدة وكنت بتعمل إيه.\nمثال: تدريب شهرين في مكتب محاسبة، كنت بسجّل قيود اليومية.\nلو لسه ما اشتغلتش اضغط (ما عنديش).",
     "Any work or internship? Write the place, the period and what you did.\nExample: two-month internship at an accounting office, recorded daily entries.\nOr tap (I have none).",
     [(_NONE_AR, "")], False),
    ("projects", "عندك مشاريع دراسية أو شخصية (زي مشروع التخرج)؟ اكتب اسمه وعملت إيه فيه.\nمثال: مشروع تخرج عن تحليل بيانات المبيعات.\nلو مفيش اضغط (ما عنديش).",
     "Any study or personal projects (like a graduation project)? Name it and say what you did.\nExample: graduation project on sales data analysis.\nOr tap (I have none).",
     [(_NONE_AR, "")], False),
    ("activities", "شاركت في أنشطة أو تطوع أو عضويات؟\nمثال: عضو فريق تنظيم في أسرة بالجامعة.\nلو مفيش اضغط (ما عنديش).",
     "Any activities, volunteering or memberships?\nExample: organising-team member in a university student club.\nOr tap (I have none).",
     [(_NONE_AR, "")], False),
    ("skills", "مهاراتك مفصولة بفواصل.\nمثال: إكسل، Word، شغل جماعي، إدارة وقت", "Your skills, separated by commas.\nExample: Excel, Word, teamwork, time management", [], True),
    ("languages", "اللغات اللي بتعرفها ومستواك في كل واحدة.\nمثال: عربي (لغة أم)، إنجليزي (جيد)", "Languages you know and your level in each.\nExample: Arabic (native), English (good)", [], True),
    ("courses", "كورسات أو شهادات خدتها؟\nمثال: ICDL - كورس محاسبة من يوديمي 2024.\nلو مفيش اضغط (ما عنديش).",
     "Any courses or certificates?\nExample: ICDL - accounting course on Udemy, 2024.\nOr tap (I have none).", [(_NONE_AR, "")], False),
    ("extra", "معلومات إضافية لو مطلوبة: الجنسية، رخصة القيادة، الموقف من التجنيد، تاريخ الميلاد.\nمثال: مصري، رخصة قيادة سارية، أديت الخدمة.\nلو مفيش اضغط (ما عنديش).",
     "Extra info if needed: nationality, driving licence, military status, date of birth.\nExample: Egyptian, valid driving licence.\nOr tap (I have none).",
     [(_NONE_AR, "")], False),
    ("city", "المدينة اللي ساكن فيها، ورابط لينكدإن لو عندك (مش لازم).\nمثال: الزقازيق - linkedin.com/in/username",
     "Your city, and your LinkedIn link if you have one (optional).\nExample: Zagazig - linkedin.com/in/username",
     [(_NONE_AR, "")], False),
    ("job_post", "عايز خطاب تقديم (cover letter) للوظيفة؟ الصق إعلان الوظيفة أو اسم الشركة والوظيفة.\nلو مش عايز اضغط (ما عنديش).",
     "Want a cover letter? Paste the job ad or the company + role.\nOr tap (I have none).",
     [(_NONE_AR, "")], False),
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
           "opt": {"objective": "نبذة عنك", "experience": "الخبرات", "projects": "المشاريع", "activities": "الأنشطة والتطوع", "extra": "معلومات إضافية", "courses": "الدورات"},
           "more": "ممكن تقوّي السيرة لو أضفت:", "labels": {"name": "الاسم", "phone": "الهاتف", "email": "البريد", "target": "المستهدف", "education": "التعليم",
                      "skills": "المهارات", "languages": "اللغات", "experience": "الخبرات", "courses": "الدورات", "summary": "النبذة", "projects": "المشاريع", "activities": "الأنشطة", "extra": "إضافية"},
           "none": "لا يوجد", "head": "هذه بياناتك بعد تحسين الصياغة (الحقائق كما هي):", "ask": "هل تريد إنشاء السيرة؟ اضغط (تأكيد) أو (تعديل)."},
    "en": {"empty": "That answer is empty. Please write your {f}.", "phone": "That phone number looks off. Digits only, like +20 100 123 4567.",
           "email": "That email looks wrong. Use the form name@example.com.", "short": "That is too short. Please add more detail.",
           "name": "Please write your full name (at least two words).",
           "fields": {"name": "name", "phone": "phone number", "email": "email", "target": "target job",
                      "education": "education", "skills": "skills", "languages": "languages"},
           "opt": {"objective": "a short profile", "experience": "experience", "projects": "projects", "activities": "volunteer work/activities", "extra": "extra info", "courses": "courses"},
           "more": "You can strengthen the CV by adding:", "labels": {"name": "Name", "phone": "Phone", "email": "Email", "target": "Target", "education": "Education",
                      "skills": "Skills", "languages": "Languages", "experience": "Experience", "courses": "Courses", "summary": "Profile", "projects": "Projects", "activities": "Activities", "extra": "Extra"},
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
        if q.get("buttons") and t and not any(t == b["label"] or t.lower() == str(b["value"]).lower() for b in q["buttons"]):
            # سؤال بيختار من أزرار: نص حر مش إجابة. بنقوله كده بدل ما الرسالة تضيع ويرجع للقائمة
            return {"ok": False, "buttons_only": True, "next": q, "stage": "asking",
                    "message": ("اختار من الأزرار اللي تحت من فضلك." if self.lang == "ar" else "Please choose from the buttons below.")}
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
        self.unpolished = bool(self.polished.pop("_unpolished", False))
        txt = format_summary(self.polished, self.lang)
        m = _MSG[self.lang]
        gaps = [k for k in ("objective", "experience", "projects", "activities", "courses", "extra") if not self.data.get(k)]
        if gaps:
            sep = "\u060c " if self.lang == "ar" else ", "
            txt = txt.replace("\n\n" + m["ask"], "\n\n" + m["more"] + " " + sep.join(m["opt"][g] for g in gaps) + "\n\n" + m["ask"])
        return {"files": [], "text": txt, "notes": notes, "unpolished": getattr(self, "unpolished", False)}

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
    lines = [m["head"], "", f"{L['summary']}: {_s(d.get('summary'))}" if _s(d.get("summary")) else "",
             f"{L['name']}: {_s(d.get('name'))}", f"{L['phone']}/{L['email']}: " + " | ".join(_clean_list(d.get("contact"))),
             f"{L['target']}: {_s(d.get('target'))}",
             f"{L['education']}: " + ("; ".join(ents(d.get("education"))) or m["none"]),
             f"{L['skills']}: " + (sep.join(_clean_list(d.get("skills"))) or m["none"]),
             f"{L['languages']}: " + (sep.join(_clean_list(d.get("languages"))) or m["none"])]
    ex = ents(d.get("experience"))
    lines.append(f"{L['experience']}: " + ("\n  " + "\n  ".join(ex) if ex else m["none"]))
    for k in ("projects", "activities"):
        ex2 = ents(d.get(k))
        if ex2: lines.append(f"{L[k]}: " + "\n  " + "\n  ".join(ex2))
    if _clean_list(d.get("extra")): lines.append(f"{L['extra']}: " + " | ".join(_clean_list(d.get("extra"))))
    lines.append(f"{L['courses']}: " + ("; ".join(_clean_list(d.get("courses"))) or m["none"]))
    lines += ["", m["ask"]]
    return "\n".join(lines)


# ---------------------------------------------------------------- llm helpers
def _ask(prompt):
    if llm is None:
        raise RuntimeError("llm unavailable")
    return llm.ask(prompt, fc="cv")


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


_STOP = {_norm(w) for w in "في من إلى على عن أو ثم مع هو هي هذا هذه ذلك التي الذي لدى كان يكون ضمن خلال بين بعد قبل عند عبر نحو حسب حيث كل بعض غير ذات أي اي بشكل جدا طبعا واحده واحد".split()}
_PREFIXES = ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ك", "ل", "س")
_SUFFIXES = ("يات", "ات", "ون", "ين", "ان", "ية", "يه", "ته", "تك", "كم", "نا", "هم", "ها", "ة", "ه", "ك", "ي", "ن")

def _stem(w):
    """Light Arabic stemmer: normalize, strip one common prefix/suffix, cap at 5 chars."""
    w = _norm(w)
    for p in _PREFIXES:
        if w.startswith(p) and len(w) - len(p) >= 3:
            w = w[len(p):]; break
    for s in _SUFFIXES:
        if w.endswith(s) and len(w) - len(s) >= 3:
            w = w[:-len(s)]; break
    return w[:5]

def _stems(s):
    out = set()
    for w in re.findall(r"\w+", _norm(s)):
        if len(w) >= 3 and w not in _STOP:
            out.add(_stem(w))
    return out

def _smatch(a, b):
    """Same-root heuristic: equal, substring, or a shared 3-char run."""
    if a == b:
        return True
    if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
        return True
    if len(a) >= 3 and len(b) >= 3:
        sa = {a[i:i + 3] for i in range(len(a) - 2)}
        sb = {b[i:i + 3] for i in range(len(b) - 2)}
        return bool(sa & sb)
    return False

def _stem_in(st, others):
    return any(_smatch(st, o) for o in others)


_FILLER_STEMS = {_stem(w) for w in "اشتغل اشتغلت كنت كنا بعمل بشتغل بساعد ساعدت بحب بعرف عرفت شويه كويس كويسه لسه برضه برضو حاجه حاجات شغل يعني كده كدا كتير بتاع بتاعت عندي عندنا معايا عايز عاوز اعمل اعرف معنديش ماعنديش سنين دا ده دي ولا رخص طبعا بقالي بقاله ولاحاجه خبره خبرات".split()}

_MODEST_WORDS = ("متقدم متقدمه خبير خبيره اتقان متمكن متمكنه ممتاز ممتازه قوي قويه محترف محترفه احترافي احترافيه بارع بارعه رائد رائده "
                 "متفوق متفوقه متميز متميزه ناجح ناجحه متعمق متعمقه اجادة اتقان ماهر ماهرة اجاده advanced expert proficient senior excellent strong outstanding seasoned mastering").split()
_MODEST_NORM = {_norm(w) for w in _MODEST_WORDS}

_COLLOQ_WORDS = "بعرف معنديش ماعنديش كويس كويسه بحب بيحب دا ده كده كدا يعني ولا حاجه عايز عاوز عايزه بشتغل بتاع بتاعت عندي معايا كتير لسه برضه برضو شويه خالص اوي حاجه حاجات".split()
_COLLOQ_STEMS = {_stem(w) for w in _COLLOQ_WORDS}
_COLLOQ_RE = re.compile(r"(^|\s)(دا|ده|كده|كدا|ولا\s+حاجة|ولا\s+حاجه)(\s|$|[.,،])")


_SKILL_MAP = [
    (r"وورد|وررد", "Word"), (r"بور\s*بوينت|باوربوينت|بوربوينت|بور بوينت", "PowerPoint"),
    (r"اكسل|إكسل|اكسيل|إكسيل", "Excel"), (r"اكسس|أكسس", "Access"), (r"اوتلوك", "Outlook"),
    (r"بدي\s*اف|بي\s*دي\s*إف|بي\s*دي\s*اف|pdf", "PDF"),
    (r"ادار[هة]\s*الوقت", "إدارة الوقت"), (r"تيم|العمل\s*الجماعي|فريق", "العمل الجماعي"),
    (r"ايميل|بريد\s*الكتروني|بريد\s*إلكتروني", "البريد الإلكتروني"), (r"طباعة", "الطباعة"),
    (r"اكواد|برمجة", "البرمجة"), (r"تصميم", "التصميم"),
]


def _skills_formal(items):
    """Deterministic formal skills line when the model keeps colloquial wording: pull the known tools/time-management
    terms out of the sentence in order. Facts only, nothing invented; returns [] when nothing is recognised."""
    out = []
    for it in (items or []):
        t = _norm(_s(it))
        for pat, name in _SKILL_MAP:
            if re.search(pat, t) and name not in out:
                out.append(name)
    return out


def _flat_str(v):
    """The model sometimes returns objects for list-of-text fields (courses/skills/...); flatten to plain lines."""
    out = []
    for x in (v or []):
        if isinstance(x, dict):
            parts = [_s(x.get("title")), _s(x.get("org")), _s(x.get("years"))]
            line = " - ".join([p for p in parts if p])
            if line:
                out.append(line)
        elif isinstance(x, str):
            if x.strip():
                out.append(x.strip())
    return out


def _extra_formal(items):
    """Deterministic formal rewrite of the 'extra' line when the model keeps colloquial wording.
    Keeps only clear facts (nationality, residence); ambiguous colloquial clauses are left out, never printed as chat."""
    out = []; dropped = False
    for it in (items or []):
        t = _s(it)
        if not t:
            continue
        rest = t
        m = re.search(r"(مصري|مصريه|مصرية)\s*(?:من|من\s+ال)?\s*([\u0600-\u06FF ]{2,40})", t)
        if m:
            words = [w for w in m.group(2).split() if not _has_colloq(w) and _stem(w) not in _FILLER_STEMS][:2]
            if words:
                out.append("الجنسية: مصري، محل الإقامة: " + " ".join(words))
                if _has_colloq(t):
                    dropped = True
            rest = t.replace(m.group(0), "")
        if _has_colloq(rest):
            dropped = True
        elif rest.strip(" ،.،"):
            out.append(rest.strip(" ،.،"))
    return out, dropped


def _has_colloq(v):
    """True when a value still reads like Egyptian chat (عامية); a CV must be fusha."""
    t = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, tuple, dict)) else str(v or "")
    t = _norm(t)
    if _COLLOQ_RE.search(t):
        return True
    return bool({_stem(w) for w in re.findall(r"\w+", t)} & _COLLOQ_STEMS)


def _edit1(a, b):
    """True when stems differ by at most one char (colloquial vs fusha spelling, e.g. ضرايب/ضريب)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        return sum(x != y for x, y in zip(a, b)) == 1
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    i = j = skips = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1; j += 1
        else:
            skips += 1
            j += 1
            if skips > 1:
                return False
    return True


_TOOL_ALIASES = {
    "word": "ورد وورد", "excel": "اكسل اكسيل", "powerpoint": "بور بوينت بوربوينت باوربوينت بوروبوينت باور", "power point": "بور بوينت باوربوينت",
    "pdf": "بدي بي دي اف", "access": "اكسس", "outlook": "اوتلوك", "photoshop": "فوتوشوب", "spss": "اس بي اس اس", "email": "ايميل", "excel.": "اكسل",
    "microsoft": "ميكروسوفت مايكروسوفت", "office": "اوفيس اوفس", "teams": "تيمز", "zoom": "زوم", "autocad": "اوتوكاد",
}
def _alias_expand(v):
    """The model writes tool names in Latin (Word, PowerPoint, PDF); the student wrote them in Arabic letters. Count those as the same word."""
    low = (v or "").lower(); extra = []
    for lat, ar in _TOOL_ALIASES.items():
        if lat in low:
            for a in ar.split(): extra += [a, "و" + a]
    return v + " " + " ".join(extra) if extra else v

def _distinctive_missing(value, source):
    """Distinctive source content words (normalized len>=4, not filler, not digits) that vanished from the polished value."""
    v = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, tuple, dict)) else str(value or "")
    v = _alias_expand(v)
    vs = _stems(v)
    missing = []
    for w in re.findall(r"\w+", _norm(source)):
        if len(w) < 4 or w.isdigit() or w in _STOP:
            continue
        st = _stem(w)
        if st in _FILLER_STEMS or _stem(st) in _FILLER_STEMS:
            continue
        if not (_stem_in(st, vs) or any(_edit1(st, o) for o in vs)) and w not in missing:
            missing.append(w)
    return missing


def _modest_ok(value, source):
    """No strength/quality upgrades: banned claim words must exist in the user's own text."""
    v = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, tuple, dict)) else str(value or "")
    vt = _tokens(v)
    bad = _MODEST_NORM & vt
    if not bad:
        return True
    exact = {_stem(w) for w in re.findall(r"\w+", _norm(source))}
    return all(_stem(b) in exact for b in bad)


def _dedouble_variants(w):
    out = []
    for i in range(1, len(w)):
        if w[i] == w[i - 1]:
            out.append(w[:i] + w[i + 1:])
    return out


def _spell_snap(value, source):
    """Fix small model typos: a polished word that matches no source stem but whose de-doubled form does gets snapped back."""
    if isinstance(value, list):
        return [_spell_snap(v, source) for v in value]
    if isinstance(value, tuple):
        return tuple(_spell_snap(v, source) for v in value)
    if isinstance(value, dict):
        return {k: _spell_snap(v, source) for k, v in value.items()}
    v = str(value or "")
    if not v.strip():
        return value
    exact = {_stem(w) for w in re.findall(r"\w+", _norm(source))}
    def fix(m):
        w = m.group(0)
        if re.search(r"[a-zA-Z0-9]", w) or len(_norm(w)) < 4:
            return w
        if _stem(w) in exact:
            return w
        for var in _dedouble_variants(_norm(w)):
            if _stem(var) in exact:
                return var
        return w
    return re.sub(r"[\w\u0621-\u064a]+", fix, v)


def _strip_filler(value):
    """Remove empty filler openers the model adds (e.g. 'الحصول على') from bullets/lines."""
    if isinstance(value, list):
        return [_strip_filler(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_strip_filler(v) for v in value)
    if isinstance(value, dict):
        return {k: _strip_filler(v) for k, v in value.items()}
    v = str(value or "")
    v2 = re.sub(r"^\s*(الحصول على|الحصول علي)\s+", "", v.strip())
    return v2

def fact_guard(value, source):
    """Free-text guard: no invented numbers/dates. Rewording is allowed and expected."""
    if isinstance(value, (list, tuple)):
        return all(fact_guard(v, source) for v in value)
    if isinstance(value, dict):
        return all(fact_guard(v, source) for v in value.values())
    v = str(value or "")
    if not v.strip():
        return True
    ns = _norm(source)
    for n in _NUM.findall(_norm(v)):
        if n not in ns:
            return False
    return True

def _strict_ground(value, source):
    """Entity guard for names/titles/orgs/years: nothing checkable may be invented."""
    v = str(value or "")
    if not v.strip():
        return True
    if not fact_guard(v, source):
        return False
    ss = _stems(source)
    return all(_stem_in(st, ss) for st in _stems(v))

def _keeps_facts(value, source, ratio=0.5):
    """Dropped-fact guard: enough of the source's content stems must survive in the polished value."""
    ss = _stems(source)
    if not ss:
        return True
    vs = _stems(json.dumps(value, ensure_ascii=False) if isinstance(value, (list, tuple, dict)) else str(value or ""))
    kept = sum(1 for st in ss if _stem_in(st, vs))
    return kept / len(ss) >= ratio

def _entry_ok(e, source):
    if not isinstance(e, dict):
        return fact_guard(e, source)
    for k in ("title", "org"):
        if e.get(k) and not _strict_ground(e[k], source):
            return False
    return fact_guard(e.get("years", ""), source) and fact_guard(e.get("bullets") or [], source)

def _polish_ok(key, val, field_src, full_src):
    """Per-field acceptance of the model's polished version: no invented numbers/dates/entities, no dropped facts, no strength upgrades."""
    src = (field_src or "") + "\n" + (full_src or "")
    fsrc = field_src or full_src
    if not _modest_ok(val, fsrc):
        return False
    if key in ("name", "target"):
        return _strict_ground(val, fsrc) and _keeps_facts(val, fsrc, 0.8)
    if key in ("education", "experience", "projects", "activities"):
        return (all(_entry_ok(e, src) for e in val) and _keeps_facts(val, fsrc, 0.5)
                and not _distinctive_missing(val, fsrc))
    if key in ("skills", "languages", "courses", "extra", "contact"):
        return fact_guard(val, src) and _keeps_facts(val, fsrc, 0.25) and not _distinctive_missing(val, fsrc)
    if key == "summary":
        return fact_guard(val, full_src) and not _distinctive_missing(val, "")
    return True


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
    d["projects"] = [{"title": l, "org": "", "years": "", "bullets": []} for l in _lines(raw.get("projects", ""))]
    d["activities"] = [{"title": l, "org": "", "years": "", "bullets": []} for l in _lines(raw.get("activities", ""))]
    d["extra"] = _lines(raw.get("extra", ""))
    d["summary"] = _s(raw.get("objective")) or _fallback_summary(d, raw.get("lang", "ar"))
    return d


def _fallback_summary(d, lang):
    """Honest template built only from the user's own answers (no model, no invention)."""
    t = _s(d.get("target"))
    edu = d.get("education") or []
    e0 = edu[0] if edu else {}
    deg = _s(e0.get("title")) if isinstance(e0, dict) else ""
    org = _s(e0.get("org")) if isinstance(e0, dict) else ""
    sk = [x for x in _clean_list(d.get("skills")) if x and len(x.split()) <= 4 and not _has_colloq(x)][:4]
    if lang == "ar":
        parts = [f"أتطلع إلى العمل في: {t}." if t else ""]
        if deg: parts.append(f"أحمل {deg}" + (f" من {org}" if org else "") + ".")
        if sk: parts.append("من مهاراتي: " + "، ".join(sk) + ".")
    else:
        parts = [f"Seeking a {t} opportunity." if t else ""]
        if deg: parts.append(f"Holds {deg}" + (f" from {org}" if org else "") + ".")
        if sk: parts.append("Skills include " + ", ".join(sk) + ".")
    return " ".join(p for p in parts if p)


_SCHEMA = ('{"name":"","target":"","contact":["..."],"summary":"",'
           '"education":[{"title":"degree","org":"school","years":"","bullets":[]}],'
           '"experience":[{"title":"","org":"","years":"","bullets":["..."]}],'
           '"skills":[],"languages":[],"courses":[],'
           '"projects":[{"title":"","org":"","years":"","bullets":[]}],'
           '"activities":[{"title":"","org":"","years":"","bullets":[]}],"extra":["..."]}')


def structure(raw, lang="ar", progress=None, notes=None):
    """Turn raw answers into clean CV data. Model may rephrase only; grounded() guards it."""
    notes = notes if notes is not None else []
    raw = dict(raw, lang=lang)
    base = _heuristic_structure(raw)
    src = "\n".join(str(v) for k, v in raw.items() if k != "job_post" and not k.endswith("_skipped"))
    try:
        langname = "Arabic" if lang == "ar" else "English"
        p = ("You format a student's CV data. Output ONLY JSON with this shape: " + _SCHEMA +
             f"\nWrite values in {langname}" + (" (professional formal Modern Standard Arabic - fusha, NOT colloquial Egyptian)" if lang == "ar" else " (professional formal English)") + ". STRICT RULES: use only facts present in the user data below. "
             "Never add jobs, degrees, employers, dates, numbers, skills or achievements. IMPROVE the wording: fix grammar and "
             "spelling, use professional CV phrasing, split entries, and turn the user's own described duties into short "
             "action-verb bullets, keeping every fact unchanged (including every place, organization and named tool). "
             "Rewrite colloquial Egyptian (عامية) into formal fusha everywhere: a CV line must never read like a chat message. "
             "Words like بعرف / معنديش / دا / كده / ولا حاجة must not appear in the output. "
             "NEVER upgrade level or quality claims: if the user says good/كويس, write جيد or جيد جداً - never متقدم, خبير, ممتاز, قوي, محترف or احترافي, "
             "and never add adjectives about work environments or personal qualities. Write bullets directly, without openers like 'الحصول على'. "
             "summary: 2-3 modest fact-only sentences (never use إجادة/إتقان/ماهر: say استخدام or العمل على instead) polishing the user's own profile text; if none was given, write a short summary using ONLY the target role, education and skills given (no claims about experience level, years, skill strength or personal qualities). Keep missing fields empty.\n"
             f"Target role: {raw.get('target','')}\nUSER DATA:\n{src}")
        got = None; last_err = None
        for _try in range(3):
            try:
                got = _json_from(_ask(p)); break
            except Exception as e:
                last_err = e
                if _try < 2:
                    if progress:
                        try: progress("⏳ بحسّن الصياغة، لسه شوية بسيطة")
                        except Exception: pass
                    time.sleep(12 * (_try + 1))
        if got is None: raise last_err
        out = dict(base)
        bad = []
        for k in ("education", "experience", "projects", "activities", "extra", "skills", "languages", "courses", "contact"):
            v = got.get(k)
            if v and k in ("skills", "languages", "courses", "extra", "contact"):
                v = _flat_str(v) or v
            if v:
                v = _strip_filler(_spell_snap(v, src))
            if v and _polish_ok(k, v, str(raw.get(k, "")), src):
                out[k] = v
            elif v:
                bad.append(k)
        for k in ("name", "target"):
            if got.get(k) and _polish_ok(k, got[k], str(raw.get(k, "")), src):
                out[k] = got[k]
        # summary: reworded freely but no invented numbers/dates
        sm = got.get("summary") or ""
        out["summary"] = sm if sm and _polish_ok("summary", sm, "", src) else base["summary"]
        if bad:
            # one corrective re-ask naming exactly what was wrong, then final fallback to the user's own wording
            try:
                miss = {k: _distinctive_missing(got.get(k), str(raw.get(k, ""))) for k in bad}
                fb = ("Some fields in your previous JSON were rejected: " + ", ".join(bad) +
                      ". Reasons to fix: keep every named fact from the user data (missing: " +
                      "; ".join(f"{k}: {', '.join(v) or '-'}" for k, v in miss.items()) +
                      "), never add strength/level claims (متقدم, خبير, ممتاز, قوي, محترف, احترافي...) that the user did not say, and start bullets directly without 'الحصول على'. "
                      "Return ONLY the full corrected JSON, same shape.")
                got2 = _json_from(_ask(p + "\n\n" + fb))
                still = []
                for k in list(bad):
                    v2 = got2.get(k)
                    if v2:
                        v2 = _strip_filler(_spell_snap(v2, src))
                    if v2 and _polish_ok(k, v2, str(raw.get(k, "")), src):
                        out[k] = v2
                    else:
                        still.append(k)
                bad = still
            except Exception:
                pass
        if bad:
            notes.append("kept your original wording for: " + ", ".join(bad))
        # fusha pass: a field that still reads like chat gets one focused rewrite, guarded by the same fact checks
        _fix = [k for k in ("skills", "extra", "languages", "courses", "summary",
                            "education", "experience", "projects", "activities")
                if out.get(k) and _has_colloq(out.get(k))]
        for k in _fix:
            try:
                q = ("The value below is a CV field written in Egyptian colloquial Arabic. Rewrite its WORDING in "
                     "formal Modern Standard Arabic (fusha) - the exact words are NOT to be preserved, only the facts. "
                     "Example: \"بعرف اعمل كل دا وورد وبدي اف\" becomes \"استخدام برامج Word وملفات PDF\" - same meaning, "
                     "formal wording. Keep every fact, name, place, number, date and tool; add nothing new. "
                     "For a list field return a list of short formal items. Never leave a colloquial word "
                     "(بعرف, معنديش, دا, كده, بحب, ولا حاجة ...) in the output. "
                     "Return ONLY the rewritten value as JSON, same shape as the input.\n"
                     + json.dumps(out[k], ensure_ascii=False))
                nv = None
                for _a in range(2):
                    try:
                        nv = _json_from(_ask(q))
                    except Exception:
                        nv = None
                    if nv is not None and not _has_colloq(nv):
                        break
                ok_shape = (isinstance(nv, list) and isinstance(out[k], list) and len(nv) == len(out[k])) or \
                           (isinstance(nv, str) and isinstance(out[k], str))
                if ok_shape and not _has_colloq(nv) and _polish_ok(k, nv, str(raw.get(k, "")), src):
                    out[k] = nv
                else:
                    if k == "skills" and isinstance(out[k], list):
                        sk2 = _skills_formal(out[k])
                        if sk2:
                            out[k] = sk2
                            continue
                    if k == "extra" and isinstance(out[k], list):
                        nv2, dr = _extra_formal(out[k])
                        if nv2 and not _has_colloq(nv2):
                            out[k] = nv2
                            if dr:
                                notes.append("شيلت جزء من السطر الإضافي لأنه مش واضح (معنديش رخص ولا حاجة) - لو تقصد رخصة قيادة قولي وأنا أضيفها")
                            continue
                    notes.append("kept your original wording for: " + k)
            except Exception:
                notes.append("kept your original wording for: " + k)
        for k in list(out):
            if k.startswith("_"):
                continue
            out[k] = _strip_filler(_spell_snap(out[k], src))
        return out
    except Exception as e:
        base["_unpolished"] = True
        notes.append("polish unavailable after retries; showing the text exactly as written")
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
    def __init__(self, lang, size, sp=1.0, line=1.0):
        self.ar = lang == "ar"
        self.font = "Simplified Arabic" if self.ar else "Times New Roman"
        self.size = size
        self.sp, self.line = sp, line
        self.name_size = size + (10 if self.ar else 13)
        self.head_size = size + 1


def _rfonts(run, font):
    rpr = run._r.get_or_add_rPr()
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        rf = OxmlElement("w:rFonts"); rpr.insert(0, rf)
    for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rf.set(qn(a), font)


NAVY = (0x1F, 0x3A, 0x5F)
TEXT_W_CM = 17.2


def _para(doc, f, align="start", space_after=2, space_before=0, tab=False):
    """align: start | center | justify. 'start' = right edge in Arabic, left edge in English.
    In a bidi paragraph jc is LOGICAL: start edge = jc left. So never write jc=right for Arabic."""
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_after = Pt(space_after * f.sp); pf.space_before = Pt(space_before * f.sp)
    pf.line_spacing = f.line
    ppr = p._p.get_or_add_pPr()
    if f.ar:
        ppr.insert(0, OxmlElement("w:bidi"))
    p.alignment = {"start": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                   "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}[align]
    if tab:
        # dates sit at the END edge. Tab alignment is logical like jc: "right" = end edge (visual right in English,
        # visual left in Arabic). Verified in render: val=left in Arabic wraps, val=right lands on the left edge.
        tabs = OxmlElement("w:tabs"); t = OxmlElement("w:tab")
        t.set(qn("w:val"), "right"); t.set(qn("w:pos"), str(int((TEXT_W_CM - 0.2) / 2.54 * 1440)))
        tabs.append(t)
        ppr.insert(1 if f.ar else 0, tabs)
    return p


def _run(p, f, text, bold=False, size=None, color=None, italic=False):
    r = p.add_run(text)
    r.bold = bold; r.italic = italic
    sz = size or f.size
    r.font.size = Pt(sz)
    _rfonts(r, f.font)
    rpr = r._r.get_or_add_rPr()
    if f.ar:
        rpr.append(OxmlElement("w:rtl"))
        szcs = OxmlElement("w:szCs"); szcs.set(qn("w:val"), str(int(sz * 2))); rpr.append(szcs)
        if bold: rpr.append(OxmlElement("w:bCs"))
    if color:
        r.font.color.rgb = RGBColor(*color)
    return r


def _border_bottom(p, color="1F3A5F"):
    ppr = p._p.get_or_add_pPr()
    b = OxmlElement("w:pBdr"); bt = OxmlElement("w:bottom")
    for k, v in (("val", "single"), ("sz", "8"), ("space", "1"), ("color", color)):
        bt.set(qn("w:" + k), v)
    b.append(bt); ppr.append(b)


def _page_border(sec):
    """Thin double dark-blue frame as a real page border (w:pgBorders), not a table."""
    pb = OxmlElement("w:pgBorders"); pb.set(qn("w:offsetFrom"), "page")
    for side in ("top", "left", "bottom", "right"):
        e = OxmlElement("w:" + side)
        for k, v in (("val", "double"), ("sz", "6"), ("space", "24"), ("color", "1F3A5F")):
            e.set(qn("w:" + k), v)
        pb.append(e)
    sp = sec._sectPr
    # schema order: pgBorders goes after pgMar
    mar = sp.find(qn("w:pgMar"))
    mar.addnext(pb)


def _heading(doc, f, label):
    p = _para(doc, f, "start", space_after=3, space_before=9)
    _run(p, f, label, bold=True, size=f.head_size, color=NAVY)
    _border_bottom(p)
    p.paragraph_format.keep_with_next = True


def _bullet(doc, f, text):
    p = _para(doc, f, "start", space_after=1.5)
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
        p = _para(doc, f, "start", space_after=1.5, space_before=4, tab=bool(y))
        if head: _run(p, f, head, bold=True)
        if y:
            _run(p, f, "\t" + (_iso(y) if f.ar else y), color=(0x44, 0x44, 0x44))
        p.paragraph_format.keep_with_next = True
    for b in _clean_list(e.get("bullets")):
        _bullet(doc, f, b)


def _render_cv(data, lang, size, path, sp=1.0, line=1.0):
    f = _Fmt(lang, size, sp, line)
    S = SECTIONS[lang]
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(1.9)
    sec.top_margin = Cm(2.0); sec.bottom_margin = Cm(2.0)
    if f.ar:
        sec._sectPr.append(OxmlElement("w:bidi"))
    _page_border(sec)
    st = doc.styles["Normal"]
    st.font.name = f.font; st.font.size = Pt(size)
    rf = st.element.get_or_add_rPr().find(qn("w:rFonts"))
    if rf is not None:
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"): rf.set(qn(a), f.font)
    p = _para(doc, f, "center", space_after=3)
    _run(p, f, _s(data.get("name")), bold=True, size=f.name_size, color=NAVY)
    contact = _clean_list(data.get("contact"))
    if contact:
        p = _para(doc, f, "center", space_after=3)
        _run(p, f, "  |  ".join(_iso(c) for c in contact), size=size - 1)
    if _s(data.get("target")):
        p = _para(doc, f, "center", space_after=2)
        _run(p, f, _s(data["target"]), bold=True, size=size + 2, color=(0x33, 0x33, 0x33))
    if _s(data.get("summary")):
        _heading(doc, f, S["summary"])
        p = _para(doc, f, "justify"); _run(p, f, _s(data["summary"]))
    for key in ("education", "experience", "projects", "activities"):
        items = [e for e in (data.get(key) or []) if isinstance(e, dict) and (_s(e.get("title")) or _s(e.get("org")))]
        if items:
            _heading(doc, f, S[key])
            for e in items: _entry_block(doc, f, e)
    for key in ("skills", "languages"):
        items = _clean_list(data.get(key))
        if items:
            _heading(doc, f, S[key])
            p = _para(doc, f, "start"); _run(p, f, ("\u060c " if f.ar else ", ").join(items))
    items = _clean_list(data.get("courses"))
    if items:
        _heading(doc, f, S["courses"])
        for c in items: _bullet(doc, f, c)
    items = _clean_list(data.get("extra"))
    if items:
        _heading(doc, f, S["extra"])
        p = _para(doc, f, "start"); _run(p, f, "  |  ".join(items))
    doc.core_properties.author = _s(data.get("name"))
    doc.core_properties.title = ("السيرة الذاتية - " if f.ar else "CV - ") + _s(data.get("name"))
    doc.save(path)


PDF_AR_FONT = "Noto Naskh Arabic"  # Simplified Arabic is a Windows font; the PDF embeds a metric-similar free font


def _to_pdf(docx_path, out_dir, subst=True):
    """Word stays in Simplified Arabic. For the PDF we render a temp copy whose Arabic font is a free,
    installed one (fallback chain: Noto Naskh Arabic, else leave as is) so the glyphs are embedded."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    work = tempfile.mkdtemp(prefix="cvpdf_")
    prof = tempfile.mkdtemp(prefix="lo_")
    try:
        src = os.path.join(work, os.path.basename(docx_path))
        shutil.copy(docx_path, src)
        if subst and _has_font(PDF_AR_FONT):
            import zipfile
            tmp = src + ".t"
            with zipfile.ZipFile(src) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
                for it in zi.infolist():
                    data = zi.read(it.filename)
                    if it.filename.endswith(".xml"):
                        data = data.replace(b"Simplified Arabic", PDF_AR_FONT.encode())
                    zo.writestr(it, data)
            os.replace(tmp, src)
        subprocess.run([soffice, f"-env:UserInstallation=file://{prof}", "--headless", "--convert-to", "pdf",
                        "--outdir", work, src], capture_output=True, timeout=120)
        pdf_tmp = os.path.splitext(src)[0] + ".pdf"
        pdf = os.path.splitext(docx_path)[0] + ".pdf"
        if os.path.exists(pdf_tmp):
            shutil.copy(pdf_tmp, pdf)
            return pdf
        return None
    finally:
        shutil.rmtree(prof, ignore_errors=True); shutil.rmtree(work, ignore_errors=True)


def _has_font(name):
    try:
        return name.lower() in subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=10).stdout.lower()
    except Exception:
        return False


def _pages(pdf):
    try:
        o = subprocess.run(["pdfinfo", pdf], capture_output=True, text=True, timeout=20).stdout
        return int(re.search(r"Pages:\s+(\d+)", o).group(1))
    except Exception:
        return 0


def _fill(pdf, page=1):
    """Fraction of the usable page height filled on a page (0..1), measured from pixels."""
    try:
        d = tempfile.mkdtemp()
        subprocess.run(["pdftoppm", "-r", "40", "-f", str(page), "-l", str(page), "-gray", pdf, d + "/p"], capture_output=True, timeout=30)
        f = [x for x in os.listdir(d) if x.endswith(".pgm")][0]
        raw = open(os.path.join(d, f), "rb").read()
        parts = raw.split(b"\n", 3)
        w, h = map(int, parts[1].split()); px = parts[3]
        # ignore the page frame: look inside a 12% inset
        top, bot, l, r = int(h * .07), int(h * .93), int(w * .09), int(w * .91)
        last = top
        for y in range(top, bot):
            row = px[y * w + l: y * w + r]
            if min(row) < 170:
                last = y
        shutil.rmtree(d, ignore_errors=True)
        return (last - top) / float(bot - top)
    except Exception:
        return 1.0


def build_cv(data, out_dir, lang="ar", pages=2, progress=None):
    """data: structured dict (see structure()). pages: max 1 or 2.
    Layout: tries to fill the page with real spacing (never padding text); shrinks the font only if it overflows."""
    notes = []
    try:
        os.makedirs(out_dir, exist_ok=True)
        lang = lang if lang in ("ar", "en") else "ar"
        pages = 1 if pages == 1 else 2
        base_size = 14 if lang == "ar" else 11
        lo = 11 if lang == "ar" else 10
        base = re.sub(r"[^\w\-]+", "_", _s(data.get("name")) or "CV")[:40]
        path = os.path.join(out_dir, f"CV_{base}_{lang}.docx")
        if progress: progress("@w 1/3")
        size, pdf, n = base_size, None, 0
        # 1) shrink to fit
        while True:
            _render_cv(data, lang, size, path)
            pdf = _to_pdf(path, out_dir)
            n = _pages(pdf) if pdf else 0
            if not pdf or n <= pages or size <= lo:
                break
            size -= 1
        # 2) breathe: if the last page is sparse, add spacing (not text), keep the page count
        if pdf and n >= 1:
            sp, line = 1.0, 1.0
            steps = ((1.6, 1.08), (2.2, 1.15), (2.8, 1.2), (3.4, 1.25))
            for sp, line in (steps if n == 1 else steps[:1]):  # multi-page: only a light touch
                if _fill(pdf, n) >= 0.80:
                    break
                _render_cv(data, lang, size, path, sp, line)
                p2 = _to_pdf(path, out_dir)
                n2 = _pages(p2) if p2 else 99
                if n2 > n:  # overflowed: step back
                    sp, line = {1.6: (1.0, 1.0), 2.2: (1.6, 1.08), 2.8: (2.2, 1.15), 3.4: (2.8, 1.2)}[sp]
                    _render_cv(data, lang, size, path, sp, line); pdf = _to_pdf(path, out_dir)
                    break
                pdf = p2
        if progress: progress("@w 2/3")
        n = _pages(pdf) if pdf else 0
        if pdf and n > pages:
            notes.append(f"content needs {n} pages at the smallest font; shorten some entries to fit {pages}")
        if not pdf:
            notes.append("PDF conversion unavailable; Word file only")
        if size != base_size:
            notes.append(f"font reduced to {size}pt to fit {pages} page(s)")
        if pdf and n == 1 and _fill(pdf, 1) < 0.5:
            notes.append("page is fairly empty because few details were given; add the optional answers to strengthen it")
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
        _page_border(s)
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
        doc.core_properties.keywords = "officemaster-formatted-v1"
        doc.save(path)
        pdf = _to_pdf(path, out_dir)
        if not pdf: notes.append("PDF conversion unavailable; Word file only")
        if progress: progress("@w 3/3")
        return {"files": [path] + ([pdf] if pdf else []), "text": txt, "notes": notes}
    except Exception as e:
        return {"files": [], "text": f"error: {e}", "notes": notes}


def _walk_strings(v, out):
    if isinstance(v, str): out.append(v)
    elif isinstance(v, list):
        for x in v: _walk_strings(x, out)
    elif isinstance(v, dict):
        for k, x in v.items():
            if not str(k).startswith("_"): _walk_strings(x, out)
def _shape(v):
    if isinstance(v, str): return "s"
    if isinstance(v, list): return [_shape(x) for x in v]
    if isinstance(v, dict): return {k: _shape(x) for k, x in v.items() if not str(k).startswith("_")}
    return type(v).__name__
def _digits(s):
    import re as _r
    return sorted(_r.findall(r"\d+", str(s).translate(str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "0123456789"))))
def translate_cv(data, to="en", ask=None):
    """Faithful translation of an already polished CV dict. Same structure, no added facts: the shape (keys, list lengths) and every number,
    e-mail and phone must be identical, otherwise returns None (caller keeps the original and says so)."""
    import json as _j
    ask = ask or _ask
    clean = {k: v for k, v in data.items() if not str(k).startswith("_")}
    langname = "English" if to == "en" else "Arabic"
    p = (f"Translate the values of this CV JSON into professional {langname}. Output ONLY the same JSON with identical keys, identical nesting and the same number of items in every list. "
         "STRICT: translate faithfully, add nothing, remove nothing, do not improve or embellish, keep every number, date, phone, e-mail, URL and proper name exactly "
         "(transliterate Arabic personal and place names consistently in standard Latin spelling, the same spelling everywhere). Do not change the 'lang' value.\n" + _j.dumps(clean, ensure_ascii=False))
    for _try in range(2):
        try:
            got = _json_from(ask(p))
            if not isinstance(got, dict) or _shape(got) != _shape(clean): continue
            a, b = [], []
            _walk_strings(clean, a); _walk_strings(got, b)
            if _digits(" ".join(a)) != _digits(" ".join(b)): continue
            import re as _r
            keep = lambda L: sorted(_r.findall(r"[\w.+-]+@[\w-]+\.[\w.]+|https?://\S+", " ".join(L)))
            if keep(a) != keep(b): continue
            got["lang"] = to
            return got
        except Exception:
            continue
    return None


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
