import re, os, json, time
import llm, refs, docgen
SYS_AR = "أنت باحث أكاديمي محترف. تكتب بلغة عربية فصحى سليمة وأسلوب أكاديمي دقيق. لا تخترع مراجع ولا أرقام ولا اقتباسات. لا تستخدم الماركداون ولا النجوم ولا الرموز، فقط فقرات نثرية."
def classify(text, media=None):
    p = ("حلل طلب المستخدم وأعد JSON فقط بالمفاتيح: type (research|thesis|translation|formatting|transcription|rewrite|other), "
         "topic, pages (رقم أو null), field (التخصص أو null), language (ar|en|null), text (لو الطلب فيه نص للترجمة/التفريغ/التنسيق/إعادة الصياغة ضعه كاملاً، أو ملخص الصورة/الصوت)، "
         "missing (قائمة أسماء المفاتيح الناقصة من: pages, field, language). الطلب:\n" + (text or "(انظر الملف المرفق: لو صوت فرّغه، لو صورة استخرج نصها)"))
    return llm.ask(p, SYS_AR, json_mode=True, media=media, temperature=0.1)
def plan(topic, field, kind, pages, lang):
    nsec = max(2, min(6, pages // 4))
    p = (f"ضع خطة {'رسالة' if kind=='thesis' else 'بحث'} في موضوع: {topic}\nالتخصص: {field}\nعدد الصفحات المطلوب: {pages}\n"
         f"أعد JSON بالمفاتيح: title, sections (قائمة من {nsec} عناوين مباحث عربية مرقمة مثل 'المبحث الأول: ...'), "
         "queries (4 عبارات بحث إنجليزية قصيرة للعثور على دراسات سابقة), arabic_queries (2 عبارة بحث عربية).")
    return llm.ask(p, SYS_AR, json_mode=True, temperature=0.3)
def write_part(kind, title, topic, words, ref_list, prev_heads):
    cites = "\n".join(f"- {r['authors'][0][1]} ({r['year']}): {r['title']}" for r in ref_list[:12])
    p = (f"اكتب {kind} في بحث عنوانه «{title}» (الموضوع: {topic}) بطول حوالي {words} كلمة.\n"
         "استشهد داخل النص عند الحاجة بصيغة (اسم العائلة، السنة) فقط من هذه الدراسات الموثقة، ولا تذكر أي دراسة غيرها:\n" + cites +
         f"\nالأجزاء الأخرى في البحث: {', '.join(prev_heads)}. افصل الفقرات بسطر فارغ. بدون عناوين فرعية.")
    return llm.ask(p, SYS_AR, temperature=0.7).replace("*", "").replace("#", "").strip()
def pad_words(pages): return int(pages * 230)  # ~230 words/page at 14pt, 1.5 spacing, A4
def build(topic, field, kind, pages, lang, meta, workdir, progress=lambda m: None, cache=None):
    cache = {} if cache is None else cache
    def memo(key, fn):
        if key not in cache: cache[key] = fn()
        return cache[key]
    os.makedirs(workdir, exist_ok=True)
    progress("أضع الخطة...")
    pl = memo('plan', lambda: plan(topic, field, kind, pages, lang))
    progress("أبحث عن المراجع وأتحقق من كل DOI...")
    found = memo("refs", lambda: refs.find_references(pl["queries"] + pl.get("arabic_queries", []), want=max(8, pages)))
    ordered = refs.sort_refs(found)
    total = pad_words(max(pages - 3, 1))
    heads = pl["sections"]
    intro_w, concl_w = int(total * .12), int(total * .1)
    body_w = (total - intro_w - concl_w) // len(heads)
    from concurrent.futures import ThreadPoolExecutor
    progress(f"أكتب المقدمة و{len(heads)} مباحث والخاتمة بالتوازي...")
    with ThreadPoolExecutor(3) as ex:
        fi = ex.submit(memo, "intro", lambda: write_part("مقدمة", pl["title"], topic, intro_w, found, heads))
        fs = [ex.submit(memo, "sec:" + h, lambda h=h: write_part(f"المبحث: {h}", pl["title"], topic, body_w, found, heads)) for h in heads]
        fc = ex.submit(memo, "concl", lambda: write_part("خاتمة تتضمن النتائج والتوصيات", pl["title"], topic, concl_w, found, heads))
        secs = [(h, f.result()) for h, f in zip(heads, fs)]; concl = fc.result(); intro = fi.result()
    meta = dict(meta, title=pl["title"])
    path = os.path.join(workdir, "research.docx")
    docgen.build_docx(path, meta, intro, secs, concl, [refs.fmt_apa(r) for r in ordered])
    pdf = docgen.to_pdf(path); n = docgen.pdf_pages(pdf)
    for _ in range(4):
        if n == pages: break
        progress(f"أضبط عدد الصفحات ({n} -> {pages})...")
        if n < pages:
            need = (pages - n) * 230
            k = max(1, len(secs)); idx = len(secs) - 1
            extra = write_part("فقرات إضافية تعمّق المبحث ولا تكرر ما سبق", pl["title"], topic + " - " + secs[idx][0], need, found, heads)
            secs[idx] = (secs[idx][0], secs[idx][1] + "\n\n" + extra)
        else:
            for j in range(len(secs) - 1, -1, -1):
                ps = secs[j][1].split("\n\n")
                if len(ps) > 2: secs[j] = (secs[j][0], "\n\n".join(ps[:-1])); break
        docgen.build_docx(path, meta, intro, secs, concl, [refs.fmt_apa(r) for r in ordered])
        pdf = docgen.to_pdf(path); n = docgen.pdf_pages(pdf)
    return dict(docx=path, pdf=pdf, pages=n, refs=len(ordered), title=pl["title"])
