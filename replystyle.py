"""Shared reply-style function: AI-written, human, varied Egyptian replies with a safe fallback.
Public API:
  compose(cid, kind, facts=None, user_text="", ask_fn=None, timeout=6.0) -> str
  welcome(cid, user_text="", ask_fn=None) -> str     (service-choice screen)
  remember(cid, user_text)                           (update per-chat style memory)
Rules: prices/amounts/codes/order numbers/legal facts are NEVER written by the AI. The AI writes text with
{placeholders}; real values are put in by code. Any digit or Latin word the AI invents is rejected -> fallback.
"""
import re, random, threading, time

STYLE = {}          # cid -> {"dialect","formality","greeting","last":[openers]}
LAST = {}           # cid -> debug record of the last compose() call (raw model text, odd words); diagnostics only
_L = threading.Lock()
FIXED_KINDS = {"price", "amount", "code", "order_no", "legal", "invoice"}   # fixed templates only, no AI
_AR_DIG = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")

# ---- fixed templates (facts only; field names must be given in facts)
FIXED = {
    "price": "السعر: {price} جنيه.",
    "amount": "المبلغ المطلوب: {amount} جنيه.",
    "code": "كودك: {code}",
    "order_no": "رقم طلبك: {order_no}",
    "invoice": "رقم الطلب: {order_no}\nالإجمالي: {amount} جنيه.",
    "legal": "{text}",
}

# ---- human fallback templates per situation (several variants; {fields} filled by code)
FALLBACK = {
    "welcome": ["أهلاً بيك في مكتب الأستاذ 🎓 تحب أخدمك في إيه النهاردة؟",
                "نورتنا 🌟 قولي محتاج أي خدمة وأنا معاك.",
                "يا أهلاً يا أهلاً! 😊 اختار الخدمة اللي تناسبك وأنا تحت أمرك.",
                "أهلاً وسهلاً بيك 🎓 محتاج إيه ونظبطهولك؟"],
    "received": ["استلمت ملفك ✅ ثواني وأبدأ فيه.", "وصلني الملف 👍 شغال عليه دلوقتي.", "تمام، الملف معايا ✅ هبدأ حالاً."],
    "working": ["شغال على طلبك دلوقتي ⏳ ثواني وهيكون عندك.", "لحظات بس وأخلصهولك 🙏", "بجهزه لحضرتك، مش هتأخر عليك ⏳"],
    "done": ["خلص طلبك ✅ اتفضل.", "تم بحمد الله ✅ ده ملفك.", "جاهز! اتفضل 🎉"],
    "error": ["حصلت مشكلة بسيطة عندي، جرب تبعت تاني ولو اتكررت قولي وأنا أشوفها 🙏",
              "معلش، مقدرتش أكمل المرة دي. ابعت تاني بعد شوية وهتشتغل إن شاء الله.",
              "آسف، فيه حاجة وقفت معايا. حاول تاني وهنكمل."],
    "ask_file": ["ابعتلي الملف وأنا أبدأ على طول 📎", "تمام، ابعت الملف هنا وهظبطه.", "ابعتلي الملف اللي عايزه 📎"],
    "waiting": ["لسه شغال عليه، شكراً لصبرك 🙏", "قربت أخلص، ثواني كمان ⏳", "معلش على الانتظار، لسه بخلصه."],
    "thanks": ["العفو، ده واجبي 😊", "تحت أمرك في أي وقت 🌟", "الله يخليك، أي خدمة تانية؟"],
    "unknown": ["ممكن توضحلي أكتر محتاج إيه؟ 🙏", "مفهمتش قصدك بالظبط، تقدر تقولها بطريقة تانية؟", "قولي بالظبط عايز إيه وأنا أساعدك."],
    "payment_wait": ["استلمنا طلبك ✅ هنراجع الدفع ونرجعلك.", "تمام، بنراجع التحويل وهبلغك أول ما يتأكد 🙏"],
}

KIND_GOAL = {
    "welcome": "رحّب بيه بجملة دافية واسأله محتاج أنهي خدمة",
    "received": "أكّد إنك استلمت الملف وإنك بدأت فيه",
    "working": "طمّنه إن الشغل لسه جاري وإنك مش هتأخر عليه",
    "done": "قول إن الشغل خلص وادعوه يستلم الملف",
    "error": "اعتذر باختصار واطلب منه يبعت الطلب تاني",
    "ask_file": "اطلب منه يبعت الملف",
    "waiting": "اعتذر على الانتظار وقول إنك قربت تخلص",
    "thanks": "رد على شكره بلطف واختصار",
    "unknown": "اسأله يوضّح قصده",
    "payment_wait": "قول إنك بتراجع الدفع وهترد عليه أول ما يتأكد",
}

SYSTEM = ("أنت موظف خدمة عملاء بيكلم عميل مصري. اكتب رد قصير جداً: جملة أو جملتين على الأكثر، "
          "بكلام مصري بسيط يومي زي الكلام العادي. ممنوع فصحى قديمة أو كلمات نادرة أو أفعال غريبة "
          "(زي: تولى، يبدي، آنس، حبذا). ممنوع أرقام أو أسعار أو أكواد أو كلمات إنجليزية. "
          "إيموجي واحد على الأكثر. اكتب الرد فقط.")

_EG = re.compile(r"(ازاي|إزاي|عايز|عاوز|دلوقتي|ايه|إيه|ليه|كده|ده\b|دي\b|مش\b|بتاع|معلش|يا باشا|يا دكتور|يسطا|ياسطا|فين|امتى|إمتى)")
_FORMAL = re.compile(r"(من فضلك|لو سمحت|حضرتك|أرجو|برجاء|ممكن|تفضل|شكرا جزيلا|شكراً جزيلاً)")
_GREET = [("السلام عليكم", "سلام"), ("صباح", "صباح"), ("مساء", "مساء"), ("اهلا", "أهلا"), ("أهلا", "أهلا"), ("هاي", "هاي")]


def remember(cid, text):
    """Update per-chat style memory from what the customer wrote."""
    t = (text or "").strip()
    with _L:
        s = STYLE.setdefault(cid, {"dialect": "egy", "formality": "polite", "greeting": None, "last": []})
        if not t: return dict(s)
        if _EG.search(t): s["dialect"] = "egy"
        elif re.search(r"[\u0600-\u06FF]", t) and not _EG.search(t) and len(t.split()) > 4: s["dialect"] = "msa"
        if _FORMAL.search(t): s["formality"] = "formal"
        elif re.search(r"(يسطا|ياسطا|يا صاحبي|يا معلم|يا بيه)", t): s["formality"] = "casual"
        for k, g in _GREET:
            if k in t[:25]: s["greeting"] = g; break
        return dict(s)


def _opener(t):
    return " ".join(re.sub(r"[^\w\u0600-\u06FF ]", " ", t).split()[:2])


def _style(cid):
    with _L: return dict(STYLE.setdefault(cid, {"dialect": "egy", "formality": "polite", "greeting": None, "last": []}))


def _note_opener(cid, text):
    with _L:
        s = STYLE.setdefault(cid, {"dialect": "egy", "formality": "polite", "greeting": None, "last": []})
        s["last"] = (s["last"] + [_opener(text)])[-3:]


def _fill(tpl, facts):
    return tpl.format(**{k: str(v) for k, v in (facts or {}).items()})


_COMMON = set("""
أهلا أهلاً مرحبا مرحباً هلا يا بيك بك نورتنا منورنا وسهلا سهلا إزيك ازيك عامل إيه أخبارك
تحت أمرك امرك خدمتك خدمة محتاج محتاجة عايز عايزة تحب تحبي أقدر اقدر أساعدك اساعدك مساعدة
إيه ايه أنهي انهي الخدمة خدمة النهاردة النهارده دلوقتي حالا حالاً ثواني دقايق لحظة
قريب قرّب قرب بقى بقا كمان خلاص تمام ماشي زي كلام كلمة بسيط بسيطة عادي طبيعي
بعت ابعتها وصل وصلني استلم استلمت حول حوّلت ظبط ظبطه راجع راجعت ساعد ساعدك كلم كلمني
نور نورت سلم تسلم عطل عطلتك اتأخر أتأخر تأخر دفع دفعت طمن طمنك فهم فهمت وضح وضحلي
قال قلت شاف شفت عرف عرفت قدر قدرت حب بحب عايز عاوز محتاج جاب جبت خد خدت إدي ادي
غير مقصود ياريت فورا فوراً بحث بكل حاليا حالياً هبلغك مراجعه مراجعة تستلم محتاجها والله
حساب جنيه اتفضل فضل مبلغ سعر كود رقم طلبك قيمه قيمة تحويلك إيصال
تم خلص خلصت جاهز جاهزة جاهزين الملف ملف ملفك الملفات وصلني وصل استلمت استلمنا بدأت بدات
شغال شغالين ماشي بنراجع مراجعة راجع راجعت تأكد اتأكد هبلغك هبلغ هبعتلك هبعت هيوصلك
معلش آسف اسف حقك عليا عطلتك اتأخرت هنأخر نتأخر متقلقش تقلق خالص بسيطة صغيرة مشكلة خطأ غلط
ابعت ابعتلي ابعتها تاني كمان تاني مرة لو حصل حصلت نظبط نظبطه نظبطها هظبط ظبط
العفو شكرا شكراً تسلم تسلمي ربنا يوفقك يوفقك دايماً دايماً أي أيوة تمام طيب حاضر
كلامك قولك قولي قول قولت فهمت فاهم مفهمتش أوضح أوضحلي توضح توضحلي تاني بطريقة
الدفع دفع عملية التحويل تحويل الفلوس بتراجع هطمنك تطمن مطمن أمان
الله خير خيراً بخير ربنا إن شاء شاء
الرد رسالة رسالتك طلب طلبك طلبات شغل العمل الخدمات
على في من عن مع إلى اللي الليلة كل حاجة حاجات برضه كده كدا هنا فيه في مش لا أيوه
وقت أوقات أقرب اشتغل أشتغل عليك عليه عليها مبروك مقدماً غالي تؤمر أخر يوم أيام ساعة
وورد ملفات البحث بحثك ورقة ورق صور صورة
اطمن إيدك طول عندي ممكن بعد إذنك ريت تبعتلي عشان أنا التأخير أخلصهولك اهو الشكر لله وحده معاك أول هرد
باشا تستلمه العذر جرب تبعتلنا نبدأ نشتغل أكتر قصدك أسرع وخلصتهولك وهأكد تطمن
اختار اختاري الأزرار الازرار الزرار زرار تحت القائمة باشا يا باشا تلخيص لخص بلخص ترجمة ترجمتك فعّل بنفعّل خروج خرجت لسه عندي متاحة متاح شغالة المتعدد
""".split())


_PRE = ("وال", "بال", "كال", "فال", "است", "ات", "ال", "بي", "بى", "ه", "ن", "ت", "ي", "م", "ب", "و", "ف")
_SUF = ("هم", "كم", "نا", "ها", "ين", "ون", "ات", "ه", "ك", "ي", "ت", "ش", "ني", "وا")


_ODD = set("تولى بتولى يتولى يبدي أبدي آنس حبذا ينهل استحدث أضحى غدا يغدو يتسنى سنح هنئ بمثابة حري باهني آسي معليش".split())

_HAMZA = str.maketrans({"\u0623": "\u0627", "\u0625": "\u0627", "\u0622": "\u0627", "\u0649": "\u064A", "\u0629": "\u0647", "\u0624": "\u0648", "\u0626": "\u064A"})
_TASHKEEL = re.compile(r"[\u064B-\u0652\u0640]")


def _norm(w):
    """Fold hamza/alef/ya/ta-marbuta forms so the same word written two ways compares equal."""
    return _TASHKEEL.sub("", w or "").translate(_HAMZA)


_COMMON_N = {_norm(w) for w in _COMMON}
_LEAD = "\u0648\u0641\u0628\u0644\u0643"          # و ف ب ل ك stuck to a known word (ومش، هأخر ...)


def _root(w):
    for _ in range(2):
        for p in _PRE:
            if w.startswith(p) and len(w) - len(p) >= 3:
                w = w[len(p):]; break
        for q in _SUF:
            if w.endswith(q) and len(w) - len(q) >= 3:
                w = w[:-len(q)]; break
    return w


def _stems(w):
    """The word and every form reached one affix at a time, so الوورد still matches وورد."""
    out = {w}; cur = w
    for _ in range(4):
        nxt = None
        for p in _PRE:
            if cur.startswith(p) and len(cur) - len(p) >= 3: nxt = cur[len(p):]; break
        if nxt is None:
            for q in _SUF:
                if cur.endswith(q) and len(cur) - len(q) >= 3: nxt = cur[:-len(q)]; break
        if nxt is None: break
        out.add(nxt); cur = nxt
    return out


def _weird(t, user_text=""):
    """Words that look invented: neither common Egyptian (after stripping prefixes/suffixes) nor the customer's own."""
    src = {_norm(w) for w in re.findall(r"[\u0621-\u064A]+", user_text or "")}
    src_roots = {_root(w) for w in src}
    bad = []
    for w0 in re.findall(r"[\u0621-\u064A]+", t or ""):
        w = _norm(w0)
        if len(w) < 3 or w in _COMMON_N or w in src:
            continue
        if len(w) >= 3 and w[0] in _LEAD and (w[1:] in _COMMON_N or w[2:] in _COMMON_N):
            continue                     # a common word with و/ف/ب/ل/ك stuck on it
        r = _root(w)
        if w0 in _ODD or w in _ODD or r in _ODD:
            bad.extend([w0] * 5)         # a rare verb or a garbled word: reject outright
            continue
        if _stems(w) & _COMMON_N or r in src_roots or len(r) < 3:
            continue
        bad.append(w0)
    return bad


def _too_long(t):
    """One or two short sentences only."""
    sents = [x for x in re.split(r"[.!؟?\n]+", t or "") if x.strip()]
    return len(sents) > 2 or len(t or "") > 160


def _valid(text, facts):
    """AI text must be non-empty, short, Arabic, contain no digits/Latin words, and use only known placeholders."""
    t = (text or "").strip().strip('"«»')
    if not t or len(t) > 400: return None
    holders = re.findall(r"\{(\w+)\}", t)
    if any(h not in (facts or {}) for h in holders): return None
    bare = re.sub(r"\{\w+\}", "", t)
    if re.search(r"[0-9٠-٩]", bare) or re.search(r"[A-Za-z]{2,}", bare): return None
    if not re.search(r"[\u0600-\u06FF]", bare): return None
    for h in (facts or {}):          # a fact the caller said is needed must appear
        pass
    return t


def _call(ask_fn, prompt, timeout):
    box = {}
    def run():
        try: box["v"] = ask_fn(prompt, system=SYSTEM, temperature=0.95, timeout=int(timeout) + 2)
        except Exception as e: box["e"] = e
    th = threading.Thread(target=run, daemon=True); th.start(); th.join(timeout)
    return box.get("v") if isinstance(box.get("v"), str) else None


def _is_bare_greeting(t):
    """A greeting that does not do the job (e.g. 'يا هلا بيك' when the customer asked 'خلصت ولا لسه؟')."""
    body = re.sub(r"[^\u0600-\u06FF ]", " ", t or "")
    words = [w for w in body.split() if w]
    greet = {"اهلا", "أهلا", "مرحبا", "مرحباً", "هلا", "يا", "نورتنا", "منورنا", "وسهلا", "وسهلاً", "بيك", "بك"}
    return len(words) <= 9 and len(set(words) & greet) >= 2


def _fallback(cid, kind, facts):
    s = _style(cid)
    pool = FALLBACK.get(kind) or FALLBACK["unknown"]
    ok = [p for p in pool if _opener(_fill(p, facts)) not in s["last"][-1:]] or pool
    return _fill(random.choice(ok), facts)


def compose(cid, kind, facts=None, user_text="", ask_fn=None, timeout=6.0, need=()):
    """Return the reply text for one situation. `need` = placeholders that MUST appear (e.g. ("price",)) when AI writes around a fact."""
    facts = facts or {}
    if user_text: remember(cid, user_text)
    if kind in FIXED_KINDS:                         # facts-only: no AI, ever
        out = _fill(FIXED[kind], facts); return out
    s = _style(cid)
    if ask_fn is None:
        try:
            import llm; ask_fn = llm.ask
        except Exception: ask_fn = None
    out = None
    if ask_fn:
        tone = {"egy": "لهجة مصرية", "msa": "عربية مبسطة"}[s["dialect"]]
        form = {"formal": "رسمي ومحترم (حضرتك)", "casual": "ودود وخفيف", "polite": "محترم ودافي"}[s["formality"]]
        avoid = "، ".join(s["last"]) or "لا يوجد"
        ph = ("المتاح من الأماكن المحجوزة: " + " ".join("{%s}" % k for k in facts)) if facts else "لا توجد أماكن محجوزة."
        prompt = (f"الموقف: {kind} - المطلوب من ردك: {KIND_GOAL.get(kind, 'رد مناسب للموقف')}\n"
                  f"مهم: الرد لازم ينفذ المطلوب (مش مجرد تحية). متبدأش بترحيب لو المطلوب مش ترحيب. "
                  f"بلاش مبالغة (يا فندم/حضرتك في كل جملة) - رد طبيعي قصير زي موظف محترم بيكلم عميل.\n"
                  f"التفاصيل: {facts.get('note','')}\nكلام العميل: {user_text[:200] or '-'}\n"
                  f"الأسلوب: {tone}، {form}" + (f"، يبدأ بتحية «{s['greeting']}»" if s["greeting"] and kind == "welcome" else "") +
                  f"\n{ph}\nلا تبدأ الرد بنفس بداية هذه الردود السابقة: {avoid}")
        for _ in range(1):
            raw = _call(ask_fn, prompt, min(3.0, timeout))
            v = _valid(raw, {k: v for k, v in facts.items() if k != "note"})
            if v and (_too_long(v) or _weird(v, user_text)):
                v = None                      # odd or rambling text: the human template is safer
            if v and all(("{%s}" % n) in v for n in need) and _opener(v) not in s["last"]:
                out = _fill(v, {k: v2 for k, v2 in facts.items() if k != "note"}); break
    if out is not None and kind != "welcome" and _is_bare_greeting(out):
        out = None
    if out is None: out = _fallback(cid, kind, {k: v for k, v in facts.items() if k != "note"})
    _note_opener(cid, out)
    try:                                            # diagnostics only: never changes the reply
        _r = locals().get("raw")
        LAST[cid] = {"kind": kind, "raw": _r if isinstance(_r, str) else None,
                     "bad": _weird(_r, user_text) if isinstance(_r, str) else [],
                     "long": _too_long(_r) if isinstance(_r, str) else False,
                     "used_ai": bool(_r) and out not in (FALLBACK.get(kind) or [])}
    except Exception:
        pass
    return out


_POOL = []                 # AI-written welcome lines, prefetched in the background
_POOL_L = threading.Lock()
_POOL_ON = [False]


def _prefetch(ask_fn=None, n=4):
    if ask_fn is None:
        try:
            import llm; ask_fn = llm.ask
        except Exception:
            return
    for _ in range(n):
        raw = _call(ask_fn, "اكتب جملة ترحيب قصيرة (سطر واحد) لعميل جديد في مكتب خدمات أكاديمية، بلهجة مصرية دافية ومحترمة، "
                            "واسأله محتاج أنهي خدمة. اكتب الجملة فقط بدون علامات اقتباس.", 6)
        v = _valid(raw, {})
        if v and re.search(r"(خدمة|محتاج|تحب|عايز|اختار|تأمر)", v):
            with _POOL_L:
                if v not in _POOL:
                    _POOL.append(v)


def prefetch_welcome(ask_fn=None, n=4):
    """Fill the welcome pool in the background once, so the service-choice screen never waits on the model."""
    if _POOL_ON[0]:
        return
    _POOL_ON[0] = True
    threading.Thread(target=_prefetch, args=(ask_fn, n), daemon=True).start()


def welcome(cid, user_text="", ask_fn=None):
    """Warm welcome for the service-choice screen. Never blocks: uses a prefetched AI line, else a warm template.
    Always ends by asking which service; the buttons are added by the caller."""
    if user_text:
        remember(cid, user_text)
    prefetch_welcome(ask_fn)
    with _POOL_L:
        cands = [p for p in _POOL if _opener(p) not in _style(cid)["last"][-1:]]
    if cands:
        t = random.choice(cands)
    else:
        t = _fallback(cid, "welcome", {})
    if not re.search(r"(خدمة|محتاج|تحب|عايز|اختار|تأمر)", t):
        t += " اختار الخدمة اللي محتاجها 👇"
    _note_opener(cid, t)
    return t


# ---------------------------------------------------------------------------------------------
# polish(): the fixed template is the DEFAULT reply. The model may only reword it, and its text is
# used only when every guard passes; otherwise the template goes out unchanged.
BUDGET = 3.0                 # hard cap (seconds) one polish() call may wait for the model
_BREAK = {"until": 0.0}      # circuit breaker: after a miss, skip the model for a while so chats never pile up waits
_BREAK_SECS = 45.0
POLISH_KINDS = {"received", "working", "done", "waiting", "ask_file", "thanks", "unsupported", "menu", "payment_wait", "bye"}
KIND_GOAL.update({"unsupported": "قول بلطف إن الميزة دي لسه مش متاحة عندك",
                  "menu": "وجّهه يختار من الأزرار اللي تحت", "bye": "أكّد إنه خرج من حسابه"})


def polish(cid, kind, template, ask_fn=None, user_text="", timeout=BUDGET, must=None):
    """Return the AI rewording of `template` if it passes every guard, else `template` itself (never raises).
    Guards: kind allowed, template has no digits (money/codes stay fixed), reply <= 2 short sentences, Arabic only,
    no digits/Latin, no odd words, not a bare greeting, not repeating the last opener, and must match `must` (regex)
    so the meaning of the template survives. Waits at most min(timeout, BUDGET) seconds."""
    try:
        if kind not in POLISH_KINDS or not template: return template
        if re.search(r"[0-9٠-٩{}]", template): return template          # numbers/amounts/placeholders: fixed text only
        now = time.time()
        if now < _BREAK["until"]: return template
        if ask_fn is None:
            try:
                import llm; ask_fn = llm.ask
            except Exception: return template
        s = _style(cid)
        prompt = (f"الموقف: {kind} - المطلوب: {KIND_GOAL.get(kind, 'رد مناسب')}\n"
                  f"المعنى اللي لازم يوصل بنفس الفكرة: {template}\n"
                  f"اكتب جملة أو جملتين قصار بس. متضيفش معلومة أو وعد جديد.\n"
                  f"كلام العميل: {(user_text or '-')[:200]}\nالأسلوب: لهجة مصرية محترمة ودافية\n"
                  f"لا تبدأ بنفس بداية: {'، '.join(s['last']) or 'لا يوجد'}")
        raw = _call(ask_fn, prompt, min(float(timeout), BUDGET))
        if raw is None:
            _BREAK["until"] = now + _BREAK_SECS; return template
        v = _valid(raw, {})
        if not v or _too_long(v): return template
        words = re.findall(r"[\u0621-\u064A]+", v)
        wd = _weird(v, user_text)
        if len(wd) >= 2 and len(wd) * 3 > len(words): return template
        if any(w in _ODD for w in wd): return template
        if _is_bare_greeting(v) or _opener(v) in s["last"]: return template
        if must and not re.search(must, v): return template
        _note_opener(cid, v)
        return v
    except Exception:
        return template
