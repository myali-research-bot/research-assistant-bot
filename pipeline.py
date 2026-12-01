import re, os, json, time
import llm, refs, docgen
SYS_AR = "أنت باحث أكاديمي محترف. تكتب بلغة عربية فصحى سليمة وأسلوب أكاديمي دقيق. لا تخترع مراجع ولا أرقام ولا اقتباسات. لا تستخدم الماركداون ولا النجوم ولا الرموز، فقط فقرات نثرية."
def classify(text, media=None):
    p = ("حلل طلب المستخدم وأعد JSON فقط بالمفاتيح: type (research|thesis|translation|formatting|transcription|rewrite|other), "
         "topic, pages (رقم أو null), field (التخصص أو null), language (ar|en|null), text (لو الطلب فيه نص للترجمة/التفريغ/التنسيق/إعادة الصياغة ضعه كاملاً، أو ملخص الصورة/الصوت)، "
         "missing (قائمة أسماء المفاتيح الناقصة من: pages, field, language). الطلب:\n" + (text or "(انظر الملف المرفق: لو صوت فرّغه، لو صورة استخرج نصها)"))
    return llm.ask(p, SYS_AR, json_mode=True, media=media, temperature=0.1)
def plan(topic, field, kind, pages, lang):
    nsec = max(2, min(12, round((pages - 3) / 1.4)))
    p = (f"ضع خطة {'رسالة' if kind=='thesis' else 'بحث'} في موضوع: {topic}\nالتخصص: {field}\nعدد الصفحات المطلوب: {pages}\n"
         f"أعد JSON بالمفاتيح: title (عنوان رئيسي قصير فقط، بدون عنوان فرعي وبدون نقطتين), sections (قائمة من {nsec} عناوين مباحث عربية مرقمة مثل 'المبحث الأول: ...'), "
         "queries (4 عبارات بحث إنجليزية قصيرة للعثور على دراسات سابقة), arabic_queries (4 عبارات بحث عربية قصيرة).")
    return llm.ask(p, SYS_AR, json_mode=True, temperature=0.3)
def write_part(kind, title, topic, words, ref_list, prev_heads, paras=0):
    cites = "\n".join(f"- {r['authors'][0][1]} ({r['year']}): {r['title']}" for r in ref_list[:12])
    p = (f"اكتب {kind} في بحث عنوانه «{title}» (الموضوع: {topic}) بطول حوالي {words} كلمة.\n"
         "استشهد داخل النص عند الحاجة بصيغة (اسم العائلة، السنة) فقط من هذه الدراسات الموثقة، ولا تذكر أي دراسة غيرها:\n" + cites +
         f"\nالأجزاء الأخرى في البحث: {', '.join(prev_heads)}. افصل الفقرات بسطر فارغ. بدون عناوين فرعية." + (f" اكتب {paras} فقرات بالضبط، كل فقرة حوالي {words // paras} كلمة، ولا تزد." if paras else ""))
    return llm.ask(p, SYS_AR, temperature=0.7).replace("*", "").replace("#", "").strip()
def pad_words(pages): return int(pages * 230)  # ~230 words/page at 14pt, 1.5 spacing, A4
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
        return out[:want + max(3, want // 3)]
    found = memo("refs", get_refs)
    ordered = refs.sort_refs(found)
    n_ar = sum(1 for r in ordered if r["ar"]); n_en = len(ordered) - n_ar
    pl["title"] = re.split(r"[:：]", pl["title"])[0].strip() or pl["title"]
    heads = pl["sections"]
    refs_pages = max(1, -(-len(ordered) // 6))
    avail = max(1.0, pages - 2 - refs_pages)             # pages left for topics + conclusion
    concl_w = int(230 * 0.45); intro_w = 300
    body_pages = max(0.6, avail - 0.45 - 0.12 * len(heads))
    body_w = int(230 * body_pages / len(heads))
    paras = 2 if body_w < 330 else 3
    from concurrent.futures import ThreadPoolExecutor
    cnt["t"] = len(heads) + 2; cnt["d"] = 0
    progress(f"أكتب المقدمة و{len(heads)} مباحث والخاتمة بالتوازي...")
    with ThreadPoolExecutor(3) as ex:
        fi = ex.submit(memo, "intro", lambda: write_part("مقدمة", pl["title"], topic, intro_w, found, heads, 2))
        fs = [ex.submit(memo, "sec:" + h, lambda h=h: write_part(f"المبحث: {h}", pl["title"], topic, body_w, found, heads, paras)) for h in heads]
        fc = ex.submit(memo, "concl", lambda: write_part("خاتمة تتضمن النتائج والتوصيات", pl["title"], topic, concl_w, found, heads, 2))
        secs = [(h, f.result()) for h, f in zip(heads, fs)]; concl = fc.result(); intro = fi.result()
    meta = dict(meta, title=pl["title"], kind_label="رسالة علمية" if kind == "thesis" else "بحث")
    path = os.path.join(workdir, "research.docx")
    fmt = [refs.fmt_apa(r) for r in ordered]
    def render():
        docgen.build_docx(path, meta, intro, secs, concl, fmt, logo=meta.get("logo"))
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
            more = write_part("امتداد للفقرة الأخيرة من المقدمة يعرّف بأهمية الموضوع ولا يكرر", pl["title"], topic, max(40, need), found, heads, 1).strip()
            ps = intro.split("\n\n"); ps[-1] += " " + more; intro = "\n\n".join(ps)
        else: break
        pdf, n = render()
    for it in range(8):
        if n == pages: break
        progress(f"أضبط عدد الصفحات وأجهّز الملف النهائي (محاولة {it + 1}: الحالي {n} والمطلوب {pages})...")
        d = pages - n
        if d > 0:
            per = max(40, int(d * 215 / len(secs)))
            def grow(j):
                ex_t = write_part("امتداد لنفس الفقرة الأخيرة يعمّق الفكرة ولا يكرر ما سبق", pl["title"], topic + " - " + secs[j][0], per, found, heads, 1).strip()
                ps = secs[j][1].split("\n\n"); ps[-1] = ps[-1] + " " + ex_t; return (secs[j][0], "\n\n".join(ps))
            with ThreadPoolExecutor(3) as ex2: secs = list(ex2.map(grow, range(len(secs))))
        else:
            cut = int(-d * 215 / len(secs)) if d < -1 else 25
            def shrink(sec):
                ps = sec[1].split("\n\n"); words = ps[-1].split(); keep = max(25, len(words) - cut)
                ps[-1] = trim_last_sentence(" ".join(words[:keep])) if keep < len(words) else trim_last_sentence(ps[-1]); return (sec[0], "\n\n".join(ps))
            secs = [shrink(s) for s in secs]
        pdf, n = render()
    return dict(docx=path, pdf=pdf, pages=n, refs=len(ordered), refs_ar=n_ar, refs_en=n_en, title=pl["title"])
