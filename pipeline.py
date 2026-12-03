import integrity, re, os, json, time
import llm, refs, docgen
SYS_AR = "أنت باحث أكاديمي محترف. تكتب بلغة عربية فصحى سليمة وأسلوب أكاديمي دقيق. لا تخترع مراجع ولا أرقام ولا اقتباسات. لا تستخدم الماركداون ولا النجوم ولا الرموز، فقط فقرات نثرية."
SYS_EN = "You are a professional academic researcher. You write in clear, precise academic English. Never invent references, numbers or quotations. No markdown, no asterisks or symbols, only plain prose paragraphs."
def classify(text, media=None):
    p = ("حلل طلب المستخدم وأعد JSON فقط بالمفاتيح: type (research|master|phd|translation|formatting|transcription|rewrite|other) - master لرسالة الماجستير و phd لرسالة الدكتوراه, "
         "topic, pages (رقم أو null), field (التخصص أو null), language (ar|en|null), text (لو الطلب فيه نص للترجمة/التفريغ/التنسيق/إعادة الصياغة ضعه كاملاً، أو ملخص الصورة/الصوت)، "
         "missing (قائمة أسماء المفاتيح الناقصة من: pages, field, language). الطلب:\n" + (text or "(انظر الملف المرفق: لو صوت فرّغه، لو صورة استخرج نصها)"))
    j = llm.ask(p, SYS_AR, json_mode=True, media=media, temperature=0.1)
    if isinstance(j, list): j = j[0] if j and isinstance(j[0], dict) else {}
    if not isinstance(j, dict): j = {}
    return j
KIND_AR = {"research": "بحث", "master": "رسالة ماجستير", "phd": "رسالة دكتوراه", "thesis": "رسالة"}
KIND_EN = {"research": "research paper", "master": "master's thesis", "phd": "PhD dissertation", "thesis": "thesis"}
STRUCT_AR = {"phd": " - يجب أن تتضمن المباحث: مراجعة الأدبيات، الإطار النظري، المنهجية، الإسهام العلمي الأصيل، وحدود الدراسة",
             "master": " - بالبنية المعتادة لرسائل الماجستير (الإطار العام، الدراسات السابقة، المنهجية، النتائج والمناقشة)"}
STRUCT_EN = {"phd": " - the chapters must include: a literature review, a theoretical framework, methodology, the original contribution, and limitations",
             "master": " - standard master's structure (background, literature, methodology, results and discussion)"}
_PREFIX_RE = re.compile(r"^(المبحث|المطلب|الفصل|القسم|chapter|section|part)\s+[\w\u0621-\u064a]{1,12}\s*[:：\-–.]?\s*", re.IGNORECASE)
def strip_prefix(h):
    return _PREFIX_RE.sub("", h).strip() or h
def plan(topic, field, kind, pages, lang):
    nsec = max(2, min(12, round((pages - 3) / (1.1 if kind == "phd" else 1.4))))
    if lang == "en":
        p = (f"Plan a {KIND_EN.get(kind, 'research paper')} on: {topic}\nField: {field}\nRequired pages: {pages}\n"
             f"Return JSON with keys: title (short main title only, no subtitle, no colon), sections (list of {nsec} plain English chapter headings{STRUCT_EN.get(kind, '')} - each heading is ONLY the chapter topic, no numbering, no 'Chapter One' or 'Section 1' style prefixes), "
             "queries (4 short English search phrases to find prior studies), arabic_queries ([]).")
        pl = llm.ask(p, SYS_EN, json_mode=True, temperature=0.3)
    else:
        p = (f"ضع خطة {KIND_AR.get(kind, 'بحث')} في موضوع: {topic}\nالتخصص: {field}\nعدد الصفحات المطلوب: {pages}\n"
             f"أعد JSON بالمفاتيح: title (عنوان رئيسي قصير فقط، بدون عنوان فرعي وبدون نقطتين), sections (قائمة من {nsec} عناوين مباحث عربية{STRUCT_AR.get(kind, '')} - كل عنوان هو موضوع المبحث فقط، بدون أي ترقيم وبدون كلمات مثل 'المبحث الأول' إطلاقاً), "
             "queries (4 عبارات بحث إنجليزية قصيرة للعثور على دراسات سابقة), arabic_queries (4 عبارات بحث عربية قصيرة).")
        pl = llm.ask(p, SYS_AR, json_mode=True, temperature=0.3)
    pl["sections"] = [strip_prefix(h) for h in pl["sections"]]
    return pl
def write_part(kind, title, topic, words, ref_list, prev_heads, paras=0, lang="ar"):
    def _cl(r):
        ab = integrity.abstract_of(r)[:450]
        note = (f"Abstract (the ONLY facts you may attribute to this study; paraphrase in your own words, never copy phrases): {ab}" if ab
                else "No abstract available: cite only for general topical relevance, attribute NO specific finding or number to it")
        return f"- {r['authors'][0][1][:1].upper() + r['authors'][0][1][1:]} ({r['year']}): {r['title']}. {note}"
    cites = "\n".join(_cl(r) for r in ref_list[:12]) if ref_list else "(none: write this part without any citation)"
    if lang == "en":
        p = (f"Write the {kind} of a research paper titled \"{title}\" (topic: {topic}), about {words} words.\n"
             "Cite EACH of these verified studies at least once, in-text as (Surname, year) with the surname in Latin letters exactly as given, and mention no other study. Everything must be original wording: never copy sentences or phrases from the abstracts, and attribute to a study only what its abstract states:\n" + cites +
             f"\nOther parts of the paper: {', '.join(prev_heads)}. Separate paragraphs with a blank line. No sub-headings. Start directly with the prose: do NOT write the heading itself, and no 'Chapter'/'Section' labels or numbering in the output." + (f" Write exactly {paras} paragraphs, each about {words // paras} words, no more." if paras else ""))
        return llm.ask(p, SYS_EN, temperature=0.7).replace("*", "").replace("#", "").strip()
    p = (f"اكتب {kind} في بحث عنوانه «{title}» (الموضوع: {topic}) بطول حوالي {words} كلمة.\n"
         "استشهد بكل دراسة من هذه الدراسات الموثقة مرة واحدة على الأقل داخل النص بصيغة (اسم العائلة، السنة) واكتب اسم العائلة بالحروف اللاتينية كما هو مذكور بالضبط، ولا تذكر أي دراسة غيرها. كل الصياغة لازم تكون أصلية: ممنوع نسخ جمل أو عبارات من الملخصات، ولا تنسب لأي دراسة إلا ما يذكره ملخصها صراحة:\n" + cites +
         f"\nالأجزاء الأخرى في البحث: {', '.join(prev_heads)}. افصل الفقرات بسطر فارغ. بدون عناوين فرعية. ابدأ بالنص مباشرة: لا تكتب العنوان نفسه ولا كلمة 'المبحث' ولا أي ترقيم في بداية النص أو داخله." + (f" اكتب {paras} فقرات بالضبط، كل فقرة حوالي {words // paras} كلمة، ولا تزد." if paras else ""))
    return llm.ask(p, SYS_AR, temperature=0.7).replace("*", "").replace("#", "").strip()
def pad_words(pages): return int(pages * 230)  # ~230 words/page at 14pt, 1.5 spacing, A4
def keep_relevant(topic, cands):
    """Drop sources whose subject is not the research topic (a DOI-valid paper can still be off-topic). Model-judged; never raises.
    Keeps at least 6 sources (or all if fewer) so a strict judge cannot starve the paper."""
    if len(cands) <= 6: return cands
    try:
        lines = "\n".join(f"{i}. {c['title']} | {(c.get('abstract') or '')[:220]}" for i, c in enumerate(cands))
        r = llm.ask(f"موضوع البحث: {topic}\nفيما يلي مصادر مرشحة. اختر أرقام المصادر التي يتناول موضوعها الرئيسي نفس موضوع البحث أو جزءاً مباشراً منه (متغيراته الأساسية)، واستبعد ما يتناول موضوعاً مختلفاً حتى لو تشابهت بعض الكلمات. استبعد أيضاً من يذكر متغيرات الموضوع عرضاً بينما تركيزه الرئيسي ظاهرة أو تقنية أو فئة مختلفة (مثال: دراسة عن ChatGPT تذكر وسائل التواصل عرضاً لا تصلح لبحث عن وسائل التواصل).\n{lines}\n"
                    'أعد JSON فقط: {"keep": [أرقام]}', json_mode=True, temperature=0.1, timeout=40)
        idx = [int(i) for i in (r.get("keep") or []) if isinstance(i, (int, float)) and 0 <= int(i) < len(cands)]
        kept = [cands[i] for i in dict.fromkeys(idx)]
        return kept if len(kept) >= 6 else cands
    except Exception:
        return cands
def safe_filename(title, maxlen=60, fallback="research"):
    """A filesystem-safe name from a topic title: Arabic kept, forbidden characters and control characters removed, spaces collapsed, length capped."""
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f\u202a-\u202e\u200e\u200f]+', " ", str(title or ""))
    t = re.sub(r"\s+", " ", t).strip(" .-_")
    if len(t) > maxlen: t = t[:maxlen].rsplit(" ", 1)[0].strip(" .-_") if " " in t[:maxlen] else t[:maxlen]
    if not t or t.upper() in {"CON", "PRN", "AUX", "NUL"}: t = fallback
    return t

def titled_paths(docx, pdf, title):
    """Rename the finished files to the topic title. Any failure keeps the original names, so delivery never depends on this."""
    try:
        d = os.path.dirname(docx); base = safe_filename(title); n = base; i = 2
        while os.path.exists(os.path.join(d, n + ".docx")) or os.path.exists(os.path.join(d, n + ".pdf")):
            n = f"{base} ({i})"; i += 1
        nd, npdf = os.path.join(d, n + ".docx"), os.path.join(d, n + ".pdf")
        os.replace(docx, nd)
        try: os.replace(pdf, npdf)
        except Exception: os.replace(nd, docx); return docx, pdf
        return nd, npdf
    except Exception:
        return docx, pdf

def build(topic, field, kind, pages, lang, meta, workdir, progress=lambda m: None, cache=None):
    cache = {} if cache is None else cache
    cnt = {"d": 0, "t": 0}
    def memo(key, fn):
        if key not in cache:
            cache[key] = fn()
            if key == "intro" or key == "concl" or key.startswith("sec:"):
                cnt["d"] += 1; progress(f"@w {cnt['d']}/{cnt['t']}")
        else:
            if key == "intro" or key == "concl" or key.startswith("sec:"): cnt["d"] += 1
        return cache[key]
    os.makedirs(workdir, exist_ok=True)
    progress("أضع الخطة...")
    pl = memo('plan', lambda: plan(topic, field, kind, pages, lang))
    progress("أبحث عن المراجع وأتحقق من كل DOI...")
    want = max(8, pages)
    def get_refs():
        from concurrent.futures import ThreadPoolExecutor as TP
        with TP(2) as ex:
            fa = ex.submit(refs.find_references, pl.get("arabic_queries", []), max(3, want // 2))
            fe = ex.submit(refs.find_references, pl["queries"], want)
            ar, en = fa.result(), fe.result()
        seen, out = set(), []
        for r in ar + en:
            if r["doi"] not in seen: seen.add(r["doi"]); out.append(r)
        out = out[:want + max(3, want // 3)]
        out = keep_relevant(topic, out)
        print(f"[refs] pool after relevance filter: {len(out)}", flush=True)
        if len(out) < 5:   # thin pool: broaden with the raw topic and title, then judge relevance again
            try:
                for r in refs.find_references([topic, pl["title"]], 8):
                    if r["doi"] not in seen: seen.add(r["doi"]); out.append(r)
                out = keep_relevant(topic, out)
            except Exception: pass
        if len(out) < 5:   # last resort: one angle per section heading plus the field name
            try:
                qs = [topic + " - " + h for h in pl.get("sections", [])[:3]] + [field]
                for r in refs.find_references(qs, 8):
                    if r["doi"] not in seen: seen.add(r["doi"]); out.append(r)
                out = keep_relevant(topic, out)
            except Exception: pass
        print(f"[refs] final pool: {len(out)}", flush=True)
        return out
    found = memo("refs", get_refs)
    cap = 6 if pages <= 6 else (12 if pages <= 12 else max(12, pages))
    ordered = refs.sort_refs(found)
    ordered = refs.sort_refs(sorted(found, key=lambda r: not r['ar'])[:cap]) if len(found) > cap else ordered
    n_ar = sum(1 for r in ordered if r["ar"]); n_en = len(ordered) - n_ar
    pl["title"] = re.split(r"[:：]", pl["title"])[0].strip() or pl["title"]
    heads = pl["sections"]
    refs_pages = max(1, -(-len(ordered) // 9))   # refs render at 1.15 spacing: ~9 entries per page
    avail = max(1.0, pages - 2 - refs_pages)             # pages left for topics + conclusion
    concl_w = int(230 * 0.45); intro_w = 300
    body_pages = max(0.6, avail - 0.45 - 0.12 * len(heads))
    body_w = int(230 * body_pages / len(heads))
    paras = 2 if body_w < 330 else 3
    from concurrent.futures import ThreadPoolExecutor
    stats = {}
    ordered_live = list(ordered)
    nS = max(1, len(heads))
    sub = {h: ordered_live[j::nS] for j, h in enumerate(heads)}      # every listed reference is assigned to one section
    intro_refs = ordered_live[:4]
    def wp(kind, title_, topic_, words_, rl, heads_, paras_, lang_):
        """write a part, then enforce originality (n-gram vs retrieved abstracts) and citation integrity on it."""
        t = write_part(kind, title_, topic_, words_, rl, heads_, paras_, lang_)
        try: return integrity.process(t, ordered_live, lang_, stats)
        except Exception: import traceback; traceback.print_exc(); return t
    cnt["t"] = len(heads) + 2; cnt["d"] = 0
    progress(f"أكتب المقدمة و{len(heads)} مباحث والخاتمة بالتوازي...")
    en = (lang == "en")
    K_INTRO = "introduction" if en else "مقدمة"
    K_SEC = ("the chapter on" if en else "مبحث بعنوان:")
    K_CONCL = ("conclusion with findings and recommendations" if en else "خاتمة تتضمن النتائج والتوصيات")
    K_GROW = ("a continuation of the last paragraph deepening the idea without repetition and without any citations or researcher names" if en else "امتداد لنفس الفقرة الأخيرة يعمّق الفكرة ولا يكرر ما سبق، دون أي توثيق أو أسماء باحثين")
    K_INTRO_GROW = ("a continuation of the last introduction paragraph introducing the importance of the topic without repetition" if en else "امتداد للفقرة الأخيرة من المقدمة يعرّف بأهمية الموضوع ولا يكرر")
    heads = [strip_prefix(h) for h in heads]
    with ThreadPoolExecutor(3) as ex:
        fi = ex.submit(memo, "intro", lambda: wp(K_INTRO, pl["title"], topic, intro_w, intro_refs, heads, 2, lang))
        fs = [ex.submit(memo, "sec:" + h, lambda h=h: wp(f"{K_SEC} {h}", pl["title"], topic, body_w, sub.get(h, []), heads, paras, lang)) for h in heads]
        fc = ex.submit(memo, "concl", lambda: wp(K_CONCL, pl["title"], topic, concl_w, [], heads, 2, lang))
        secs = [(h, f.result()) for h, f in zip(heads, fs)]; concl = fc.result(); intro = fi.result()
    def clean_body(h, t):
        """drop lines that repeat the heading or carry مبحث/Chapter-style prefixes (the model sometimes writes them into the text)."""
        lines = [ln for ln in t.split("\n") if not _PREFIX_RE.match(ln.strip())]
        while lines and not lines[0].strip(): lines.pop(0)
        if lines and strip_prefix(lines[0].strip()) != lines[0].strip(): lines.pop(0)
        if lines and h and (lines[0].strip().rstrip("：:") == h.rstrip("：:")): lines.pop(0)
        return "\n".join(lines)
    secs = [(h, clean_body(h, t)) for h, t in secs]; concl = clean_body("", concl); intro = clean_body("", intro)
    try:   # citation weaver: every listed reference must be cited at least once, or drop_refs would remove it
        K_WEAVE = ("two sentences tying these studies into the section's argument" if en else "جملتان تربطان هذه الدراسات بسياق الموضوع وتستشهدان بكل واحدة منها")
        def weave(h, t):
            ass = sub.get(h, [])
            if not ass or not t.strip(): return t
            unc = [r for i, r in enumerate(ass) if i not in integrity.used_indices(t, ass)]
            if not unc: return t
            add = wp(K_WEAVE, pl["title"], topic + " - " + h, 60 * len(unc), unc, heads, 1, lang).strip()
            if not add: return t
            ps = t.split("\n\n"); ps[-1] = ps[-1] + " " + add; return "\n\n".join(ps)
        with ThreadPoolExecutor(3) as exw:
            secs = list(exw.map(lambda ht: (ht[0], weave(*ht)), secs))
        unc = [r for i, r in enumerate(intro_refs) if i not in integrity.used_indices(intro, intro_refs)]
        if unc:
            add = wp(K_WEAVE, pl["title"], topic, 60 * len(unc), unc, heads, 1, lang).strip()
            if add:
                ps = intro.split("\n\n"); ps[-1] += " " + add; intro = "\n\n".join(ps)
    except Exception:
        import traceback; traceback.print_exc()
    LABEL_EN = {"research": "Research Paper", "master": "Master's Thesis", "phd": "PhD Dissertation", "thesis": "Thesis"}
    LABEL_AR = {"research": "بحث", "master": "رسالة مقدمة لنيل درجة الماجستير", "phd": "رسالة مقدمة لنيل درجة الدكتوراه", "thesis": "رسالة علمية"}
    kind_label = (LABEL_EN if en else LABEL_AR).get(kind, LABEL_EN["research"] if en else LABEL_AR["research"])
    meta = dict(meta, title=pl["title"], kind_label=kind_label)
    path = os.path.join(workdir, "research.docx")
    fmt = [refs.fmt_apa(r) for r in ordered_live]
    def _all_text(): return "\n\n".join([intro] + [t for _, t in secs] + [concl])
    def drop_refs(k):
        """remove up to k references that no in-text citation uses (never a cited one, so list and text stay consistent)."""
        nonlocal fmt, ordered_live
        used = integrity.used_indices(_all_text(), ordered_live)
        gone = [i for i in range(len(ordered_live) - 1, -1, -1) if i not in used][:k]
        if not gone: return False
        ordered_live = [r for i, r in enumerate(ordered_live) if i not in gone]
        fmt = [refs.fmt_apa(r) for r in ordered_live]
        return True
    drop_refs(len(ordered_live))      # the reference list holds only works actually cited in the text
    def render():
        def clean(t): return re.sub(r"[ \t]{2,}", " ", t).strip()
        nonlocal intro, secs, concl
        intro = clean(intro); secs = [(h, clean(t)) for h, t in secs]; concl = clean(concl)
        docgen.build_docx(path, meta, intro, secs, concl, fmt, logo=meta.get("logo"), lang=lang)
        pdf = docgen.to_pdf(path); return pdf, docgen.pdf_pages(pdf)
    def trim_last_sentence(t):
        parts = [s for s in re.split(r"(?<=[.。؟!])\s+", t.strip()) if s]
        return " ".join(parts[:-1]) if len(parts) > 2 else t
    pdf, n = render()
    def lines(k): return len(docgen.page_text(pdf, k).split())   # words on page k
    # intro: fill its own page (grow if clearly short, trim if it spills onto page 3)
    for _ in range(3):
        ref_lines = max([lines(k) for k in range(3, max(4, n - 1))] or [lines(2)])
        spill = not set(intro.split()[-3:]) <= set(docgen.page_text(pdf, 2).split())
        if spill:
            ps = intro.split("\n\n"); intro = "\n\n".join(ps[:-1] + [trim_last_sentence(ps[-1])])
        elif lines(2) < 0.92 * ref_lines:
            need = int(ref_lines - lines(2))
            more = wp(K_INTRO_GROW, pl["title"], topic, max(40, need), intro_refs, heads, 1, lang).strip()
            ps = intro.split("\n\n"); ps[-1] += " " + more; intro = "\n\n".join(ps)
        else: break
        pdf, n = render()
    refs_marker = "References" if en else "قائمة المراجع"
    def ref_start():
        for k in range(n, 1, -1):
            if refs_marker in docgen.page_text(pdf, k): return k
        return n
    def trim_units(total):
        """cut `total` words spread over all sections and the conclusion (sentence granularity, never below ~25 words per last paragraph)."""
        nonlocal secs, concl
        units = len(secs) + 1; per = max(15, int(total / units) + 1)
        def cut_text(t):
            ps = t.split("\n\n"); words = ps[-1].split()
            if len(words) <= 25: return t
            keep = max(25, len(words) - per); last = " ".join(words[:keep])
            if keep < len(words): last = trim_last_sentence(last) if len(last.split()) > 25 else last
            ps[-1] = last; return "\n\n".join(ps)
        before = sum(len(t.split()) for _, t in secs) + len(concl.split())
        secs = [(h, cut_text(t)) for h, t in secs]; concl = cut_text(concl)
        removed = before - (sum(len(t.split()) for _, t in secs) + len(concl.split()))
        if removed < 0.5 * total:      # text is already near its minimum: drop whole paragraphs from the longest parts
            left = total - removed
            for _ in range(len(secs) + 1):
                if left <= 0: break
                cand = [(len(t.split()), i) for i, (h, t) in enumerate(secs) if len(t.split("\n\n")) > 1]
                if not cand: break
                _, i = max(cand); ps = secs[i][1].split("\n\n"); left -= len(ps[-1].split())
                secs[i] = (secs[i][0], "\n\n".join(ps[:-1]))
    prev = None
    for it in range(7):
        rs0 = ref_start(); under = False
        if rs0 > 3:
            fw0 = max([lines(k) for k in range(3, max(4, rs0))] or [200])
            under = lines(rs0 - 1) < 0.55 * fw0   # page count matches but the last body page is nearly empty
        if n == pages and not under: break
        try:
            progress(f"أضبط عدد الصفحات وأجهّز الملف النهائي (محاولة {it + 1}: الحالي {n} والمطلوب {pages})...")
            rs = ref_start(); fullw = max([lines(k) for k in range(3, max(4, rs))] or [200]); lastw = lines(rs - 1) if rs > 3 else 0
            body_now = rs - 1; body_want = pages - (n - rs + 1)
            def grow_all(need):
                nonlocal secs
                src = [(h, t) for h, t in secs]
                per = max(30, int(need * 0.92 / len(src)))
                def grow(j, per=per):
                    h, t = src[j]
                    ex_t = wp(K_GROW, pl["title"], topic + " - " + h, per, sub.get(h, []), heads, 1, lang).strip()
                    ps = t.split("\n\n"); ps[-1] = ps[-1] + " " + ex_t; return (h, "\n\n".join(ps))
                with ThreadPoolExecutor(3) as ex2: secs = list(ex2.map(grow, range(len(src))))
                return secs
            if body_now > body_want:       # too long: cut the overflow
                spill = (body_now - body_want - 1) * fullw + lastw
                trim_units(spill * 1.1 + 10)
            elif body_now < body_want:     # too short: add what is missing (overshoot ~30%: the model underwrites, and trimming back is deterministic)
                need = ((body_want - body_now) * fullw - lastw) * 1.3
                secs = grow_all(need)
            elif rs > 3 and lastw < 0.55 * fullw:  # right page count but the last body page is half-empty: grow the conclusion only (growing every section just pushes the boundary around)
                need = int((0.8 * fullw - lastw) * 1.15)
                ex_t = wp(K_GROW, pl["title"], topic, need, [], heads, 1, lang).strip()
                ps = concl.split("\n\n"); ps[-1] = ps[-1] + " " + ex_t; concl = "\n\n".join(ps)
            else:                          # body right but refs page count differs: drop uncited refs to fit
                if len(fmt) > 6: drop_refs(min(3, len(fmt) - 6))
            pdf, n = render()
        except Exception:
            import traceback; traceback.print_exc(); break
    # deterministic fallback: still too long -> shorten references, then trim harder; never fail
    for _ in range(6):
        if n <= pages: break
        try:
            if len(fmt) > 6 and drop_refs(min(3, len(fmt) - 6)): pass
            else: trim_units(60)
            pdf, n = render()
        except Exception: break
    try:   # final guard: growth/trim text never re-entered citation checks, so re-check the assembled text
        def _guard(t):
            out = []
            for p in t.split("\n\n"):
                p2, _cs = integrity.check_citations(p, ordered_live)
                out.append(p2)
            return "\n\n".join(x for x in out if x.strip())
        intro = _guard(intro); secs = [(h, _guard(t)) for h, t in secs]; concl = _guard(concl)
        drop_refs(len(ordered_live))          # trimming may have orphaned a reference: list only what is cited
        if len(fmt) < 5:   # sources floor: re-cite dropped verified refs in the conclusion instead of going under 5
            back = [r for r in ordered if r not in ordered_live][: 5 - len(fmt)]
            for _try in range(2):
                if not back: break
                add = wp(K_WEAVE, pl["title"], topic, 60 * len(back), back, heads, 1, lang).strip()
                if not add: break
                ps = concl.split("\n\n"); ps[-1] += " " + add; concl = "\n\n".join(ps)
                got = [r for i, r in enumerate(back) if i in integrity.used_indices(add, back)]
                if got:
                    ordered_live = refs.sort_refs(ordered_live + got)
                    fmt = [refs.fmt_apa(r) for r in ordered_live]
                back = [r for r in back if r not in got]   # a ref the weaver could not cite stays dropped: the list holds only cited works
        pdf, n = render()
    except Exception:
        import traceback; traceback.print_exc()
    try:
        rep_i = integrity.final_report([intro] + [t for _, t in secs] + [concl], ordered_live, ordered_live)
        rep_i.update({k: v for k, v in stats.items() if k != "_lock"})
    except Exception:
        import traceback; traceback.print_exc(); rep_i = {}
    path, pdf = titled_paths(path, pdf, pl["title"])
    return dict(integrity=rep_i, docx=path, pdf=pdf, pages=n, refs=len(fmt), refs_ar=sum(1 for r in fmt if re.search(r'[\u0600-\u06FF]', r)), refs_en=sum(1 for r in fmt if not re.search(r'[\u0600-\u06FF]', r)), title=pl["title"])
