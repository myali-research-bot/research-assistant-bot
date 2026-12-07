"""Conversational front: one AI call turns a free message (typed or transcribed voice) into
{service, slots, say, ask} against the services that already exist.

Rules this module enforces:
- No invention: a slot value is kept only when the user's own words support it. Pages must be a
  number he wrote; a language must be a language word he wrote; every other value must appear in
  his text. Anything else is dropped, never guessed.
- One question: "ask" is a single short question about the single most important missing detail.
- Never money: this module never produces a price, a balance, a code, an order number or a payment
  decision. Those stay on the fixed templates in bot.py / commerce_ui.py.
"""
import json, re

import llm

SERVICES = {
    "research": "t:research", "master": "t:master", "phd": "t:phd",
    "cv": "o:cv", "translate": "o:trans", "rewrite": "o:rewrite", "format": "o:format",
    "transcribe": "o:transcribe", "summarize": "o:sum", "cite": "o:cite", "grammar": "o:grammar",
    "pptx": "o:pptx", "quiz": "o:quiz", "similarity": "o:sim", "convert": "o:convert",
}
MULTI = ("research", "master", "phd")
SLOTS = ("topic", "pages", "language", "university", "faculty", "college", "field",
         "student_name", "section", "department", "supervisor")

# the model sometimes invents a near-synonym key; fold it onto the slot the flow actually uses
_ALIAS = {"college": "faculty", "كلية": "faculty", "كليه": "faculty", "name": "student_name",
          "student": "student_name", "subject": "topic", "title": "topic", "page_count": "pages",
          "pages_count": "pages", "uni": "university", "dept": "department", "super": "supervisor",
          "section_no": "section", "section_number": "section", "lang": "language"}

# an information question must never be read as an order
_QUESTION_RE = re.compile(r"(?:الفرق\s+بين|ايه\s+الفرق|إيه\s+الفرق|يعني\s+ايه|يعني\s+إيه|بتعملوا\s+ايه|بتعملو\s+ايه|"
                          r"بتقدروا\s+تعملوا\s+ايه|بتعرف\s+تعمل|بتعرفوا\s+تعملوا|تعمل\s+ايه|تعملوا\s+ايه|ايه\s+الخدمات|إيه\s+الخدمات|عندكم\s+ايه|عندكو\s+ايه|"
                          r"ازاي\s+بتشتغلوا|إزاي\s+بتشتغلوا)", re.I)

_ASK_GENERIC = re.compile(r"(?:توضح|مش\s+واضح|مش\s+فاهم\s+طلبك|وضحلي)", re.I)

SYS = ("أنت مساعد مصري ودود في مكتب أبحاث أكاديمي. تكتب بلهجة مصرية بسيطة، جملة واحدة قصيرة، بدون أي ألقاب أو مهن أو تخمين لجنس المستخدم أو درجته العلمية (ممنوع: يا باشمهندس، يا أستاذ، يا دكتور، يا باشا، يا غالي، من عيوني، من عنيا). وممنوع ترد بتحية إلا لو المستخدم سلّم أولاً. تفهم كلام المستخدم العادي وتستخرج منه ما ذكره فقط. "
       "لا تخترع أي معلومة. لا تحسب أسعاراً ولا أرصدة ولا أكواد ولا أرقام طلبات. ردّك JSON فقط.")

PROMPT = """رسالة المستخدم الآن:
{text}

الطلب المفتوح حالياً (لو موجود): {job}
آخر الرسائل (الأقدم أولاً): {recent}

أعد JSON فقط بالمفاتيح:
- service: واحدة من {services} أو "menu" أو "chat" (كلام عادي أو شكر) أو "offtopic" (طلب خارج خدماتنا تماماً مثل وصفات أكل ونتايج ماتشات ونصايح طبية) أو "unclear". لو الكلام يخص خدمة من الخدمات بصياغة عامة، اختار الخدمة الأقرب.
- slots: كائن فيه فقط ما ذكره المستخدم صراحة من: {slots}. لا تخترع ولا تخمّن ولا تكمل ناقص. لو لم يذكر الشيء اتركه غائباً.
- say: سطر قصير بلهجته يرد على اللي قاله ويبني عليه، من غير ما تكرر كلامه. نوّع البداية (تمام / ماشي / خلاص / تحت أمرك) وابعد عن «فهمت إنك» في كل مرة (بدون أسعار ولا وعود).
- ask: سؤال واحد قصير عن أهم معلومة ناقصة فقط، أو "" لو مفيش ناقص.
- explain: لو طلبه صعب أو مش واضح، جملة واحدة بسيطة تشرحله الخيارات المتاحة بلغته.
"""


_NUM_WORDS = {"واحد": 1, "اتنين": 2, "اثنين": 2, "تلاتة": 3, "ثلاثة": 3, "تلاته": 3, "اربعة": 4, "أربعة": 4, "اربعه": 4,
              "خمسة": 5, "خمسه": 5, "خمس": 5, "ستة": 6, "سته": 6, "سبعة": 7, "سبعه": 7, "تمانية": 8, "تمانيه": 8, "تمن": 8,
              "تسعة": 9, "تسعه": 9, "عشرة": 10, "عشره": 10, "عشر": 10, "حداشر": 11, "اتناشر": 12, "عشرين": 20,
              "تلاتين": 30, "ثلاثين": 30, "اربعين": 40, "خمسين": 50, "ستين": 60, "سبعين": 70, "تمانين": 80, "تسعين": 90,
              "مية": 100, "مائة": 100, "ميه": 100}
_TITLE_RE = re.compile(r"(?:يا\s+)?(?:باشمهندس|بشمهندس|مهندس|أستاذ|استاذ|دكتور|دكتورة|باشا|غالي|حبيبي)\s*(?:[\w\u0600-\u06FF]{2,15})?\s*[،,]?\s*|(?:من\s+عيوني|من\s+عنيا|عينيا\s+الاتنين|عينيا|عنيا|وعليكم\s+السلام)\s*", re.I)
_GREET_RE = re.compile(r"^(?:يا\s+)?(?:أهلاً?(?:\s+بك)?|أهلا(?:\s+وسهلا)?|مرحباً?|مرحبا|هاي|هلا|هالو)\s*(?:[\w\u0600-\u06FF]{2,15})?\s*[،,]?\s*", re.I)


_TENS = {"عشرين": 20, "تلاتين": 30, "ثلاثين": 30, "اربعين": 40, "خمسين": 50, "ستين": 60, "سبعين": 70,
         "تمانين": 80, "تسعين": 90, "مية": 100, "مائة": 100, "ميه": 100}


def _pages_digits(text):
    """A page count written in digits: '8 صفحات', '8 صفحة', '٨ صفح'. Empty when there is none."""
    t = _norm(text or "")
    m = re.search(r"(?<!\d)(\d{1,3})\s*(?:صفحة|صفحه|صفحات|صفح|pages?|pgs?)(?!\w)", t)
    return m.group(1) if m else ""


def _pages_words(text):
    """A page count written as an Arabic number word. Empty when there is none, or when it is a compound we cannot read for sure."""
    t = _norm(text or "")
    if not t: return ""
    units = "|".join(re.escape(w) for w in _NUM_WORDS)
    tens = "|".join(re.escape(w) for w in _TENS)
    mc = re.search(r"(?:^|\s)(" + units + r")\s+و\s*(" + tens + r")(?:\s|$)", t)
    if mc: return str(_NUM_WORDS[mc.group(1)] + _TENS[mc.group(2)])
    if re.search(r"(?:^|\s)و(?:عشرين|تلاتين|ثلاثين|اربعين|خمسين|ستين|سبعين|تمانين|تسعين)(?:\s|$)", t):
        return ""
    for w, n in _NUM_WORDS.items():
        if re.search(r"(?:^|\s)" + re.escape(w) + r"(?:\s|$)", t):
            return str(n)
    return ""


def _pages_of(value, text):
    """A page count the user really wrote: digits, or an Arabic number word he used."""
    v = _norm(str(value or ""))
    m = re.search(r"(?<!\d)(\d{1,3})(?!\d)", v)
    if m and 1 <= int(m.group(1)) <= 300 and re.search(r"(?<!\d)" + m.group(1) + r"(?!\d)", _norm(text)):
        return m.group(1)
    return _pages_words(v)


def _strip_questions(t):
    """Drop any question sentence: the flow itself asks the next question, and two questions at once confuse him."""
    parts = re.split(r"(?<=[؟?])\s*", t or "")
    kept = [p for p in parts if p.strip() and not re.search(r"[؟?]\s*$", p.strip())]
    out = " ".join(p.strip() for p in kept).strip(" .،,:؛-")
    return out if len(out) >= 8 else ""


def _clean_say(t, user_text=""):
    """Drop titles, guessed professions, the name after a title, and invented greetings."""
    t = _TITLE_RE.sub(" ", str(t or ""))
    if not re.search(r"(?:السلام\s*عليكم|أهلاً|أهلا|مرحبا|هاي|هلا|صباح|مساء)", user_text or ""):
        t = _GREET_RE.sub("", t)
    t = re.sub(r"^(?:أنا\s+)?(?:فهمت|فاهم)\s+إنك\s+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" .،,:؛-")
    _tw = [w for w in _norm(t).split() if len(w) > 2]
    _uw = _norm(user_text or "")
    if _tw and all(w in _uw for w in _tw):
        return ""                    # pure echo of his own words: let the bot phrase its own line
    t = re.sub(r"\s+و\s+\S{1,6}$", "", t).strip(" .،,:؛-")
    return t if len(t) >= 10 else ""


def _norm(t):
    t = re.sub(r"[إأآ]", "ا", (t or "").lower())
    t = re.sub(r"[ًٌٍَُِّْـ]", "", t)
    return t.replace("ة", "ه").replace("ى", "ي")   # صيدلة/صيدله and مصطفى/مصطفي must match


# a message that ASKS something is never a field value (Mohamed 7:48 PM: "انت هتعملو بطريقه اي" became the university)
_QWORD = {"اي", "ايه", "ازاي", "كام", "ليه", "ليش", "مين", "فين", "امتي", "هل", "كيف", "شو", "ايش", "هو", "هي", "لي"}
_QSTART = re.compile(r"^(?:و\s*)?(?:انت|انتو|هو|هي|هما|هل|ايه|اي|ازاي|كام|ليه|ليش|مين|فين|امتي|كيف|شو|ايش|"
                     r"بتعمل|بتعملو|بتعملوا|هتعمل|هتعملو|هتعملوا|تعرف|بتعرف|بتعرفو|بتعرفوا|هتعرف|هتعرفو|هتعرفوا|"
                     r"تقدر|بتقدر|هتقدر|ينفع|ممكن|عايز\s+اعرف|عاوز\s+اعرف|عايزه\s+اعرف|قوللي|اشرحلي|وضحلي|بتشتغل|هتشتغل)\b")


def is_question(text):
    """True when the message asks something rather than stating a value: it ends with ؟, starts with a question word or
    a question verb, or is a short line whose first or last word is a question word ("هو بحث عن اي" carries no ؟)."""
    t = (text or "").strip()
    if not t: return False
    if re.search(r"[؟?]\s*$", t): return True
    n = _norm(t).strip(" .،,:-\u200f")
    if not n: return False
    if _QSTART.match(n): return True
    w = n.split()
    if len(w) <= 10 and (w[0] in _QWORD or w[-1] in _QWORD): return True
    return False


def _said(value, text):
    """True when the user's own words support this value."""
    v = _norm(str(value)).strip(" .،,:-")
    t = _norm(text)
    if not v or not t:
        return False
    if v.isdigit():
        return re.search(r"(?<!\d)" + re.escape(v) + r"(?!\d)", t) is not None
    if v in t:
        return True
    words = [w for w in v.split() if len(w) > 2]
    return bool(words) and all(w in t for w in words)


def _lang_of(text):
    n = _norm(text)
    if re.search(r"(?:عربي|عربى|بالعربي|للعربي|عربية|arabic|\bar\b)", n): return "ar"
    if re.search(r"(?:انجليزي|انجليزى|بالانجليزي|للانجليزي|english|\ben\b)", n): return "en"
    return ""


def _validate(j, text):
    """Keep only what the user actually said. Returns a clean dict or None."""
    if not isinstance(j, dict):
        return None
    service = str(j.get("service") or "").strip().lower()
    if service not in SERVICES and service not in ("menu", "chat", "unclear", "offtopic"):
        service = "unclear"
    slots_in = j.get("slots") if isinstance(j.get("slots"), dict) else {}
    if slots_in:
        _fixed = {}
        for _k, _v in slots_in.items():
            _k = _ALIAS.get(str(_k).strip().lower(), _k)
            if _k not in _fixed or not _fixed.get(_k):
                _fixed[_k] = _v
        slots_in = _fixed
    slots = {}
    for k, v in slots_in.items():
        if k not in SLOTS or v in (None, "", [], {}):
            continue
        if k == "language":
            lg = _lang_of(text)          # the language comes from his words, never from the model alone
            if lg:
                slots["language"] = lg
            continue
        if k == "pages":
            pg = _pages_of(v, text)
            if pg: slots["pages"] = pg
            continue
        if _said(v, text):
            slots[k] = str(v).strip()[:200]
    # a topic plus any student detail is a research request, even when the model says "unclear"
    if service in ("unclear", "chat") and slots.get("topic") and any(
            slots.get(k) for k in ("student_name", "section", "faculty", "college", "university", "department", "pages")):
        service = "research"
    if not slots.get("department") and slots.get("field") and re.search(r"(?:ال)?قسم", _norm(text)):
        slots["department"] = slots["field"]
    if not slots.get("pages"):
        _pg = _pages_words(text) or _pages_digits(text)
        if _pg:
            slots["pages"] = _pg
    _ask_raw = str(j.get("ask") or "")
    if service == "research" and (not _ask_raw.strip() or _ASK_GENERIC.search(_ask_raw)):
        _missing = [("pages", "الطلب ده كام صفحة؟"), ("topic", "الموضوع إيه بالظبط؟")]
        for _k, _q in _missing:
            if not slots.get(_k):
                j = dict(j); j["ask"] = _q
                break
    say = _clean_say(j.get("say"), text)[:300]
    if service == "offtopic":      # the decline is fixed text built from what the bot really does: the model never invents capabilities
        _d = offtopic_reply(text, force=True)
        return {"service": "chat", "slots": {}, "say": _d["say"], "ask": _d["ask"], "explain": ""}
    if service in SERVICES:
        # the service flow asks its own question next, so the line we send before it must not carry one
        say = _strip_questions(say) or _ACK
    ask = _clean_say(j.get("ask"), text)[:220]
    explain = _clean_say(j.get("explain"), text)[:300]
    if re.search(r"\d{2,}\s*(?:جنيه|ج\.?م|egp|ريال|دولار)", say + " " + ask):
        say = ask = explain = ""      # never let the model phrase money
    return {"service": service, "slots": slots, "say": say, "ask": ask, "explain": explain}


_Q_TEXT = {
    "diff": "الفرق بسيط: البحث ورقة أكاديمية بمقدمة وأقسام وخاتمة وقائمة مراجع، بنسلّمها ملف Word و PDF. "
            "رسالة الماجستير أو الدكتوراه شغل أكبر وطويل، وبتتفق على تفاصيله وسعره مع الأستاذ على واتساب.",
    "how": "بشتغل بالخطوات: تبعتلي الطلب (بحث، تلخيص، ترجمة، تفريغ صوت أو صورة، تنسيق، عرض تقديمي)، أقولك السعر قبل ما أبدأ، "
           "وبعد ما توافق أبدأ وأبعتلك النتيجة. تحب نبدأ بإيه؟",
    "services": "بقدر أعمل: بحث، رسالة ماجستير أو دكتوراه، تلخيص، ترجمة، تنسيق، عرض تقديمي، اختبار، فحص تشابه، تفريغ صوت وصورة، تحويل ملفات. وللتجار نفس الحاجات بخصم 40%.",
}


_GREET_ONLY = re.compile(r"^(?:\s*(?:يا\s+)?(?:السلام\s*عليكم|سلام\s*عليكم|أهلاً?|اهلا|هلا|مرحبا|هاي|هالو|صباح\s*الخير|مساء\s*الخير|"
                         r"إزيك|ازيك|إزاي\s*حضرتك|عامل\s*ايه|عاملة\s*ايه|أخبارك|اخبارك|كيفك|كيف\s*حالك|وحشتني)\s*[!،,.]?\s*)+$", re.I)

_MANY = re.compile(r"(?:حاجات\s*كتير|حاجات\s*كثير|أكتر\s*من\s*حاجة|اكتر\s*من\s*حاجة|كذا\s*حاجة|كذا\s*حاجه|"
                   r"حاجات\s*مختلفة|شغل\s*كتير)", re.I)

_ACK = "تمام، خلينا نظبط الطلب خطوة خطوة"
_GREET_REPLY = ["أهلاً بيك 🌟 نورتنا", "نورتنا 😊 منور والله", "أهلاً أهلاً، وحشتنا 🌟"]
_FILLER_ONLY = re.compile(r"^(?:\s*(?:الو+|ألو+|الوو|هاي|هالو|hi|hello|هلا|فاهميني|فاهمني|رد|يا بوت|بوت)\s*[؟?!.،,]*\s*)+$", re.I)
_FILLER_REPLY = ["معاك يا فندم 👋", "أيوه معاك 🙂", "تحت أمرك 👌", "معاك على طول 🌟"]
_MANY_REPLY = ("من عيني، بنعمل الحاجات واحدة ورا التانية مش مشكلة خالص. "
               "قوللي أول حاجة في دماغك وأنا أبدأ بيها، وبعدها نكمل اللي بعدها.")
_CAP_STUDENT = ("بقدر أعمل لك: بحث، تلخيص، ترجمة، تنسيق، عرض تقديمي، اختبار، فحص تشابه، تفريغ صوت أو صورة، تحويل ملفات، وCV. "
                "وللتجار في نفس الحاجات بخصم 40%. تحب نبدأ بإيه؟")


# ---- off-topic, chit-chat and loose in-scope phrasing: fixed, specific replies; nothing invented ----
_WHAT_WE_DO = "أنا بشتغل في الأبحاث والخدمات الأكاديمية: بحث، تلخيص، ترجمة، تنسيق، عرض تقديمي، اختبار، فحص تشابه، تفريغ صوت وصورة، تحويل ملفات، وسيرة ذاتية."
_IN_SCOPE = re.compile(r"(?:بحث|ابحاث|رساله|ماجستير|دكتوراه|تلخيص|لخص|ترجم|تفريغ|فرغ|تنسيق|عرض\s*تقديمي|بوربوينت|powerpoint|ppt|اختبار|كويز|تشابه|سرقه|مراجع|توثيق|صفحات|صفحه|سيره\s*ذاتيه|cv|وورد|word|pdf|تحويل|ملف|جامعه|كليه|واجب|تقرير|مشروع تخرج)", re.I)
_OFFTOPIC = (
    ("recipe", re.compile(r"(?:وصف[هة]\s*(?:اكل|أكل|طبخ|كيك|محشي|فراخ|لحم)|ازاي\s*(?:اعمل|أعمل|اطبخ|أطبخ)|اطبخ|اعمل\s*(?:كيك|محشي|فطير|رز|مكرونه|مكرونة)|طريقه\s*(?:عمل|تحضير)\s*(?:ال)?(?:اكل|كيك|محشي|شوربه|فطير|رز|مكرونه|فراخ|لحمه)|recipe)", re.I),
     "الوصفات والأكل خارج شغلي"),
    ("football", re.compile(r"(?:ماتش|مباراه|نتيجه\s*(?:ال)?(?:ماتش|مباراه)|الدوري|كوره|الاهلي|الزمالك|ريال\s*مدريد|برشلونه|ليفربول|محمد\s*صلاح|كاس\s*العالم|football|score)", re.I),
     "نتايج الماتشات والكورة خارج شغلي"),
    ("medical", re.compile(r"(?:صداع|اعراض|دواء|علاج\s*(?:ل|من)|مضاد\s*حيوي|وجع|الم\s*في|ضغط\s*(?:عالي|الدم)|سكر\s*(?:عالي|الدم)|اخد\s*(?:ايه|إيه)\s*(?:دوا|دواء)|دوا\s*ل|حرق\s*في|حمل\s*و|medical|symptom)", re.I),
     "النصايح الطبية خارج شغلي، ومينفعش أنصحك بدوا أو تشخيص"),
)


def _inscope(n): return bool(_IN_SCOPE.search(n))


def offtopic_reply(text, force=False):
    """Short, specific decline in Egyptian dialect + what the bot really does. None when the text is not off-topic."""
    n = _norm(text or "")
    for _k, rx, why in _OFFTOPIC:
        if rx.search(n) and (force or not _inscope(n)):
            return {"service": "chat", "slots": {}, "say": "للأسف %s. %s" % (why, _WHAT_WE_DO), "ask": "تحب نبدأ بإيه؟", "explain": "", "kind": _k}
    if force:
        return {"service": "chat", "slots": {}, "say": "الطلب ده خارج شغلي للأسف. " + _WHAT_WE_DO, "ask": "تحب نبدأ بإيه؟", "explain": "", "kind": "other"}
    return None


_THANKS = re.compile(r"^\s*(?:شكرا|شكراً|متشكر|تسلم|تسلمي|الله\s*يخليك|جزاك\s*الله\s*خير|ميرسي|thanks?|thx)\s*[!،,.\w\u0600-\u06FF ]{0,25}$", re.I)
_BYE = re.compile(r"^\s*(?:مع\s*السلامه|سلام|باي|تصبح\s*على\s*خير|bye)\s*[!.]*\s*$", re.I)
_HOWRU = re.compile(r"^\s*(?:(?:ا|إ)زيك|عامل\s*(?:ايه|إيه)|اخبارك|أخبارك|ايه\s*الاخبار)\s*(?:يا\s*\S+)?\s*[؟?!]*\s*$", re.I)
_WHO = re.compile(r"(?:انت\s*مين|إنت\s*مين|مين\s*انت|انت\s*ايه|إنت\s*إيه)", re.I)


def chitchat_reply(text):
    n = _norm(text or "")
    if _THANKS.match(n): return {"service": "chat", "slots": {}, "say": "العفو، في أي وقت.", "ask": "", "explain": ""}
    if _BYE.match(n): return {"service": "chat", "slots": {}, "say": "في رعاية الله، أنا موجود لما تحتاجني.", "ask": "", "explain": ""}
    if _HOWRU.match(n): return {"service": "chat", "slots": {}, "say": "الحمد لله تمام، وانت؟", "ask": "محتاج مساعدة في أي شغل أكاديمي؟", "explain": ""}
    if _WHO.search(n) and len(n) < 30: return {"service": "chat", "slots": {}, "say": "أنا مساعد أكاديمي بيشتغل على الأبحاث والخدمات الأكاديمية، مش إنسان.", "ask": "تحب أساعدك في إيه؟", "explain": ""}
    return None


# loose in-scope phrasing: the real service is inferred, confirmed in a few words, then the normal flow takes over
_LOOSE = (
    ("translate", re.compile(r"(?:^|\s)و?(?:ترجم|ترجملي|ترجمي|عايز\s*(?:ا|أ)ترجم|عاوز\s*(?:ا|أ)ترجم|محتاج\s*ترجمه|ترجمه\s*(?:ملف|ورقه|ورق))"), "ترجمة"),
    ("summarize", re.compile(r"(?:^|\s)و?(?:لخص|لخصلي|لخصي|تلخيص|محتاج\s*ملخص|عايز\s*ملخص|عاوز\s*ملخص)"), "تلخيص"),
    ("transcribe", re.compile(r"(?:^|\s)و?(?:فرغ|فرغلي|تفريغ|حول\s*(?:الصوت|التسجيل)\s*(?:ل|الي|إلى)\s*(?:نص|كتابه))"), "تفريغ"),
    ("pptx", re.compile(r"(?:بوربوينت|powerpoint|\bppt\b|عرض\s*تقديمي|سلايدات|برزنتيشن)"), "عرض تقديمي"),
    ("cv", re.compile(r"(?:سيره\s*ذاتيه|\bcv\b|resume)"), "سيرة ذاتية"),
    ("similarity", re.compile(r"(?:فحص\s*(?:التشابه|الاقتباس|السرقه)|نسبه\s*(?:التشابه|الاقتباس)|turnitin|سرقه\s*علميه)"), "فحص تشابه"),
    ("quiz", re.compile(r"(?:اعملي?\s*(?:لي)?\s*(?:اختبار|كويز)|اسئله\s*(?:اختيار|امتحان)|كويز\s*(?:من|على))"), "اختبار"),
    ("convert", re.compile(r"(?:حول(?:لي)?\s*(?:الملف|ملف)?\s*(?:من\s*)?(?:pdf|بي\s*دي\s*اف|وورد|word)\s*(?:ل|الي|إلى|ل)?\s*(?:pdf|بي\s*دي\s*اف|وورد|word)?)"), "تحويل ملف"),
    ("grammar", re.compile(r"(?:صحح(?:لي)?\s*(?:النص|الاملاء|اللغه|القواعد)|تدقيق\s*(?:لغوي|املائي))"), "تدقيق لغوي"),
    ("cite", re.compile(r"(?:توثيق\s*(?:مراجع|المراجع)?|نسق\s*(?:المراجع)|apa|mla)"), "توثيق المراجع"),
)
_LOOSE_BLOCK = re.compile(r"(?:بحث\s*(?:عن|في|ل)|ابحاث|رساله\s*(?:ماجستير|دكتوراه)|\d+\s*صفح)")


def loose_service(text):
    """-> {'service','say'} when one in-scope service is clearly meant, else None. Never invents a service."""
    n = _norm(text or "")
    if not n or _LOOSE_BLOCK.search(n) or is_question(text): return None
    hits = [(k, lab) for k, rx, lab in _LOOSE if rx.search(n)]
    if len(hits) != 1: return None
    k, lab = hits[0]
    return {"service": k, "slots": {}, "say": "تمام، ده %s. هنظبطه خطوة خطوة." % lab, "ask": "", "explain": ""}


def _front_answer(text):
    """Greetings, 'what can you do' and 'I have many things' get a short real answer, never silence and never a stiff list."""
    t = _TITLE_RE.sub(" ", (text or "")).strip()
    n = _norm(t)
    if not n:
        return None
    if _GREET_ONLY.match(t.strip()) and not _QUESTION_RE.search(n) and len(n) <= 30:
        import random
        return {"service": "chat", "slots": {}, "say": random.choice(_GREET_REPLY),
                "ask": "تحب أساعدك في إيه النهاردة؟", "explain": ""}
    if _FILLER_ONLY.match(t.strip()) and len(n) <= 20:
        import random
        return {"service": "chat", "slots": {}, "say": random.choice(_FILLER_REPLY), "ask": "تحب أساعدك في إيه النهاردة؟", "explain": ""}
    if _QUESTION_RE.search(n):
        return _question_answer(text)
    _o = offtopic_reply(text) or chitchat_reply(text)
    if _o:
        return _o
    if _MANY.search(n):
        return {"service": "chat", "slots": {}, "say": _MANY_REPLY, "ask": "نبدأ بأنهي حاجة؟", "explain": ""}
    return loose_service(text)


def _wa():
    """The WhatsApp number, from config/commerce.json only. Empty when the config has none."""
    try:
        import commerce as _C; return _C.pay_numbers()["whatsapp"]
    except Exception:
        return ""


def _question_answer(text):
    """A pure information question gets an answer, never an order."""
    t = _norm(text)
    if not _QUESTION_RE.search(t):
        return None
    if re.search(r"الفرق\s+بين|ايه\s+الفرق|إيه\s+الفرق", t):
        body = _Q_TEXT["diff"] + ((" رقم الواتساب: " + _wa()) if _wa() else "")
    elif re.search(r"بتعملوا|بتعملو|بتقدروا|بتعرف\s+تعمل|تعرف\s+تعمل|بتعرفوا|تعمل\s+(?:ايه|اي|إيه)|بتعمل\s+(?:ايه|اي|إيه)|تعملوا\s+ايه|بتشتغل|بتقدم|عندكم|عندكو|الخدمات|help|مساعدة", t):
        body = _Q_TEXT["services"]
    else:
        body = _Q_TEXT["how"]
    return {"service": "chat", "slots": {}, "say": body, "ask": "تحب نبدأ بإيه؟", "explain": ""}


def read(text, job=None, recent=None, budget=25, where=None):
    """One AI call. Returns {"service","slots","say","ask","explain"} or None when the model is unavailable.
    `where` is the section he is standing in (student / merchant / main menu); the model answers inside it."""
    if not (text or "").strip():
        return None
    q = _front_answer(text)
    if q:
        return q
    p = PROMPT.format(text=text.strip()[:800], job=json.dumps(job or {}, ensure_ascii=False)[:400],
                      recent="\n".join(recent or [])[-600:], services=", ".join(list(SERVICES) + ["menu", "chat", "unclear"]),
                      slots=", ".join(SLOTS))
    if where:
        p = "المستخدم دلوقتي في: %s. رد في نفس السياق اللي هو فيه، وممنوع ترحب من جديد أو تعرض القائمة إلا لو هو طلب القائمة صريح.\n\n" % where + p
    j = llm.ask(p, SYS, json_mode=True, temperature=0.2, budget=budget)
    return _validate(j, text)
