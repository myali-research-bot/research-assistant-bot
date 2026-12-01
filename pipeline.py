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
    cap = 6 if pages <= 6 else (12 if pages <= 12 else max(12, pages))
    ordered = refs.sort_refs(found)
    ordered = refs.sort_refs(sorted(found, key=lambda r: not r['ar'])[:cap]) if len(found) > cap else ordered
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
    def ref_start():
        for k in range(n, 1, -1):
            if "قائمة المراجع" in docgen.page_text(pdf, k): return k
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
    for it in range(5):
        if n == pages: break
        try:
            progress(f"أضبط عدد الصفحات وأجهّز الملف النهائي (محاولة {it + 1}: الحالي {n} والمطلوب {pages})...")
            rs = ref_start(); fullw = max([lines(k) for k in range(3, max(4, rs))] or [200]); lastw = lines(rs - 1) if rs > 3 else 0
            body_now = rs - 1; body_want = pages - (n - rs + 1)
            if body_now > body_want:       # too long: cut the overflow
                spill = (body_now - body_want - 1) * fullw + lastw
                trim_units(spill * 1.1 + 10)
            elif body_now < body_want:     # too short: add what is missing (slightly under, then fine-tune)
                need = (body_want - body_now) * fullw - lastw
                per = max(30, int(need * 0.92 / len(secs)))
                def grow(j, per=per):
                    ex_t = write_part("امتداد لنفس الفقرة الأخيرة يعمّق الفكرة ولا يكرر ما سبق", pl["title"], topic + " - " + secs[j][0], per, found, heads, 1).strip()
                    ps = secs[j][1].split("\n\n"); ps[-1] = ps[-1] + " " + ex_t; return (secs[j][0], "\n\n".join(ps))
                with ThreadPoolExecutor(3) as ex2: secs = list(ex2.map(grow, range(len(secs))))
            else:                          # body right but refs page count differs: drop refs to fit
                if len(fmt) > 6: fmt = fmt[:-min(3, len(fmt) - 6)]
            pdf, n = render()
        except Exception:
            import traceback; traceback.print_exc(); break
    # deterministic fallback: still too long -> shorten references, then trim harder; never fail
    for _ in range(6):
        if n <= pages: break
        try:
            if len(fmt) > 6: fmt = fmt[:-min(3, len(fmt) - 6)]
            else: trim_units(60)
            pdf, n = render()
        except Exception: break
    return dict(docx=path, pdf=pdf, pages=n, refs=len(fmt), refs_ar=sum(1 for r in fmt if re.search(r'[\u0600-\u06FF]', r)), refs_en=sum(1 for r in fmt if not re.search(r'[\u0600-\u06FF]', r)), title=pl["title"])
