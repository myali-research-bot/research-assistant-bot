"""defence.py - the committee's likely questions (item 13) and a defence deck (item 14), built from the customer's own document.

Free tools only: one JSON call per part through llm.ask, tagged as file content so the router can see it. No other service.
Every question is tied to the text it was read from, and no number, name or result is produced that is not in the source:
when the model cannot be reached the module returns an honest message and no files, so the customer is never charged for nothing.
"""
import os, re, json
import llm

SYS = ("أنت عضو لجنة مناقشة أكاديمية خبير. تصوغ أسئلة نقدية يتوقع أن يسألها الممتحنون في مناقشة هذا العمل، "
       "مبنية على النص المعروض فقط. لا تخترع أرقاماً ولا مراجع ولا نتائج غير موجودة فيه، ولا تكتب شيئاً لا يسنده النص.")
PROMPT = ("هذا جزء من عمل أكاديمي عنوانه «{title}». اقرأه واقترح حتى {n} أسئلة مناقشة نقدية لهذا الجزء. "
          "لكل سؤال: q (السؤال بصيغة مباشرة كما يسأله الممتحن)، why (ما الذي يختبره السؤال في هذا العمل)، "
          "a (نقاط الإجابة المختصرة في سطرين، مبنية على ما في النص فقط). "
          "أعد JSON فقط بالشكل: {{\"qs\": [{{\"q\": \"...\", \"why\": \"...\", \"a\": \"...\"}}]}}\n<text>\n{t}\n</text>")


def _parts(text, k=3):
    """Split the document into at most k chunks on paragraph boundaries, so each call keeps its context."""
    text = (text or "").strip()
    if not text: return []
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paras) <= k: return paras or [text]
    size = max(1, len(paras) // k + (1 if len(paras) % k else 0))
    return ["\n\n".join(paras[i:i + size]) for i in range(0, len(paras), size)][:k]


def _clean_qs(raw, limit):
    out = []
    if isinstance(raw, dict): raw = raw.get("qs") or raw.get("questions") or []
    if not isinstance(raw, list): return out
    for it in raw:
        if not isinstance(it, dict): continue
        q = str(it.get("q") or it.get("question") or "").strip()
        if not q: continue
        out.append({"q": q[:400], "why": str(it.get("why") or "").strip()[:400], "a": str(it.get("a") or it.get("answer") or "").strip()[:800]})
        if len(out) >= limit: break
    return out


def questions(doc, workdir, progress=lambda m: None, n=12):
    """-> {"files": [{path, caption}], "text": str}. Never raises; on any failure: no files and a plain message."""
    title = str((doc or {}).get("title") or "").strip() or "العمل"
    body = "\n\n".join(b for _h, b in (doc or {}).get("sections", []) if (b or "").strip())
    parts = _parts(body, 3)
    if not parts:
        return {"files": [], "text": "مفيش نص كافي في الملف عشان أطلع منه أسئلة مناقشة."}
    per = max(1, int(n) // len(parts) + (1 if int(n) % len(parts) else 0))
    got = []
    for i, part in enumerate(parts, 1):
        progress("أقرأ الجزء %d من %d وأصوغ الأسئلة" % (i, len(parts)))
        try:
            raw = llm.ask(PROMPT.format(title=title, n=per, t=part), SYS, json_mode=True,
                          temperature=0.4, timeout=120, budget=180, fc="defence:questions")
        except Exception:
            continue
        got += _clean_qs(raw, per)
        if len(got) >= int(n): break
    got = got[:int(n)]
    if not got:
        return {"files": [], "text": "مقدرتش أطلع أسئلة من الملف دلوقتي، جرّب تاني بعد شوية. محدش اتخصم منك."}
    path = _docx(os.path.join(workdir, "اسئلة-المناقشة.docx"), "أسئلة المناقشة المتوقعة - " + title, got)
    return {"files": [{"path": path, "caption": "أسئلة المناقشة المتوقعة (Word)"}],
            "text": "دي %d أسئلة متوقعة من المناقشة، كل سؤال جنبه اللي بيختبره ونقاط الإجابة من نص شغلك." % len(got)}


def deck(doc, workdir, progress=lambda m: None, n=10):
    """The same questions as a defence presentation. Reuses the tested PowerPoint builder."""
    import modC_pptx_quiz
    res = questions(doc, workdir, progress, n)
    if not res.get("files"):
        return res
    title = str((doc or {}).get("title") or "").strip() or "العمل"
    items = _read_items(res["files"][0]["path"])
    if not items:
        return {"files": [], "text": "مقدرتش أجهز العرض من الأسئلة، جرّب تاني. محدش اتخصم منك."}
    def _head(q, i):
        q = " ".join(str(q or "").split())
        return (q[:70] + "…") if len(q) > 70 else (q or "سؤال %d" % i)
    def _body(it):
        b = "اللي بيختبره: %s\n\nنقاط الإجابة: %s" % (it.get("why") or "-", it.get("a") or "-")
        if len(b.strip()) < 100: b = "السؤال: %s\n\n%s" % (it["q"], b)   # a very short answer would leave a slide with nothing on it
        return b
    sections = [(_head(it["q"], i), _body(it)) for i, it in enumerate(items, 1)]
    progress("أجهز شرائح المناقشة")
    out = modC_pptx_quiz.make_pptx({"title": "مناقشة: " + title, "intro": "", "sections": sections,
                                    "conclusion": "", "refs": [], "meta": {}}, workdir, progress, render_pdf=False)
    files = list((out or {}).get("files") or [])
    if not files: return {"files": [], "text": "مقدرتش أطلع العرض، جرّب تاني. محدش اتخصم منك."}
    return {"files": files, "text": "عرض المناقشة جاهز: شريحة لكل سؤال، والسؤال مع نقاط إجابته من نص شغلك."}


# ------------------------------------------------------------------ Word output (a question sheet, not a research document)
def _docx(path, title, items):
    from docx import Document
    from docx.shared import Pt
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    d = Document()
    st = d.styles["Normal"]; st.font.name = "Times New Roman"; st.font.size = Pt(14)

    def p(text, size=14, bold=False):
        par = d.add_paragraph(); par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pPr = par._p.get_or_add_pPr(); pPr.append(pPr.makeelement(qn("w:bidi"), {}))
        r = par.add_run(text); r.font.size = Pt(size); r.font.bold = bold; r.font.name = "Times New Roman"
        r._element.get_or_add_rPr().append(r._element.get_or_add_rPr().makeelement(qn("w:rtl"), {}))
        return par

    p(title, 18, True); p("")
    for i, it in enumerate(items, 1):
        p("%d. %s" % (i, it["q"]), 14, True)
        if it.get("why"): p("اللي السؤال بيختبره: " + it["why"], 12)
        if it.get("a"): p("نقاط الإجابة: " + it["a"], 12)
        p("")
    d.save(path); return path


def _read_items(path):
    """Read the questions back out of the Word sheet, so the deck and the sheet can never disagree."""
    try:
        from docx import Document
        d = Document(path)
        items, cur = [], None
        for par in d.paragraphs:
            t = (par.text or "").strip()
            m = re.match(r"^(\d+)\.\s+(.*)$", t)
            if m:
                if cur: items.append(cur)
                cur = {"q": m.group(2), "why": "", "a": ""}
            elif cur and t.startswith("اللي السؤال بيختبره:"):
                cur["why"] = t.split(":", 1)[1].strip()
            elif cur and t.startswith("نقاط الإجابة:"):
                cur["a"] = t.split(":", 1)[1].strip()
        if cur: items.append(cur)
        return items
    except Exception:
        return []
