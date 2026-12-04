# -*- coding: utf-8 -*-
"""Multi-job in ONE message (feat-multijob).

A user can write e.g. "three researches: one on A under name X, one on B under name Y, one on C under name Z".
Flow: gate() (cheap, no AI) -> parse() (one AI JSON call) -> the normal step() questions fill ONLY what is missing
per job (skippable cover fields, nothing re-asked) -> one review screen with ONE confirm button -> run_batch()
executes the jobs IN PARALLEL (per-user cap PAR_CAP), spread across the free AI providers/models via llm.set_pref,
each job delivered as its own topic-named file. One failed job never stops the others; failed jobs can be retried
alone (mjr callback). Payment (owner-test mode): one hold for the batch total, split per job by pages; each
delivered job settles its part, each failed job releases its part (the user pays only for files received).

Never raises into bot.handle: any parse failure returns None and the caller keeps the single-job path.
"""
import os, re, time, threading, tempfile
import llm, store, pipeline

PAR_CAP = max(1, min(5, int(os.environ.get("BATCH_PAR", "3") or "3")))   # parallel builds per user (shared free AI capacity)
MAX_JOBS = 5                                                            # one message carries at most this many jobs
RETRY_TTL = 6 * 3600                                                    # a retry button lives this long (in-memory only)
RETRY_WAITS = [60, 180]                                                 # short per-job retries on AI congestion; the cache resumes from the last written part
_RETRY = {}                                                             # cid -> {"ts":..., "jobs": [...]}

_PLURAL = re.compile(r"(أبحاث|ابحاث|بحوث|بحثين|رسائل|رسالتين|researches|papers)", re.I)
_MARK = re.compile(r"(بحث|research|رسالة|paper|ماجستير|دكتوراه)", re.I)
_COUNT = re.compile(r"(واحد|واحدة|اتنين|تنين|اثنين|إثنين|تلاتة|ثلاثة|ثلاث|اربعة|أربعة|اربع|خمسة|خمس|one|two|three|four|five|\d+)\s+(أبحاث|ابحاث|بحوث|بحث|رسائل|رسالة|researches|papers|research)", re.I)
_LIST = re.compile(r"(الأول|الاول|الثاني|التاني|الثالث|التالت|تحت اسم|باسم|under the name)", re.I)


_SVC_WORDS = (
    ("translate", "ترجمة", "o:trans", ("ترجم", "ترجمة", "translate")),
    ("summarize", "تلخيص", "o:sum", ("لخص", "تلخيص", "ملخص", "summar")),
    ("rewrite", "إعادة صياغة", "o:rewrite", ("إعادة صياغة", "اعادة صياغة", "rewrite")),
    ("cv", "سيرة ذاتية", "o:cv", ("سيرة ذاتية", "cv")),
    ("pptx", "عرض تقديمي", "o:pptx", ("عرض تقديمي", "بوربوينت", "pptx", "presentation")),
    ("quiz", "أسئلة مراجعة", "o:quiz", ("أسئلة مراجعة", "اسئلة مراجعة", "كويز", "quiz")),
    ("cite", "توثيق مراجع", "o:cite", ("توثيق", "cite")),
    ("format", "تنسيق", "o:format", ("تنسيق", "format")),
    ("similarity", "فحص تشابه", "o:sim", ("تشابه", "similarity")),
    ("convert", "تحويل ملف", "o:convert", ("تحويل ملف", "convert")),
    ("transcribe", "تفريغ صوتي", "o:transcribe", ("تفريغ", "transcribe")),
)
def services_in(text):
    """The distinct services a message names, in a stable order. A question about a service is not a request for it."""
    t = (text or "").lower()
    if re.search(r"[؟?]\s*$", t) or re.search(r"(بتعملوا|بتعملو|يعني|ايه|إيه|ازاي|إزاي)", t): return []
    out = []
    for svc, label, cb, words in _SVC_WORDS:
        if any(w in t for w in words) and svc not in [o[0] for o in out]: out.append((svc, label, cb))
    return out


def gate(text):
    """True only when the text plausibly carries MORE THAN ONE job. No AI: plural forms, a count near a job word, or ordering words."""
    t = (text or "").strip()
    if not t or len(t) > 1500: return False
    if _PLURAL.search(t): return True
    if _COUNT.search(t): return True
    if len(_MARK.findall(t)) >= 2: return True
    if _LIST.search(t) and _MARK.search(t): return True
    return False


_SYS = ("أنت محلل طلبات في بوت خدمات أكاديمية عربي. المستخدم كتب رسالة واحدة فيها عدة طلبات أبحاث أو رسائل مستقلة. "
        "افهم أي لهجة عربية (مصري، خليجي، شامي، مغربي، فصحى) أو الإنجليزية. أعد JSON صالح فقط، بدون أي شرح.")
_PROMPT = (
    "الرسالة التالية طلب فيها أكثر من بحث/رسالة مستقلة. استخرجها في JSON بالمفتاح jobs: قائمة، كل عنصر بحث مستقل بالمفاتيح:\n"
    "type (research|master|phd؛ الافتراضي research؛ master لرسالة الماجستير و phd للدكتوراه), topic (موضوع هذا البحث بالتحديد، لا تتركه فارغاً لو ذُكر ولو بإيجاز), "
    "pages (عدد الصفحات رقماً أو null), field (التخصص أو null), language (ar|en|null), university, faculty (الجامعة والكلية لو ذُكرتا وإلا null), "
    "student_name, section, department, supervisor (بيانات الغلاف الخاصة بهذا البحث فقط لو ذُكرت صراحة وإلا null؛ "
    "«تحت اسم فلان» أو «باسم فلان» تعني student_name).\n"
    "القيم المشتركة المعلنة لكل الأبحاث (مثل: كلهم عربي، كل واحد 5 صفحات، نفس الجامعة، نفس اسم الطالب) انسخها في كل عنصر. "
    "القيمة الخاصة ببحث معين لا تنسخها لغيره. لو تبين أن الرسالة طلب واحد فقط، أعد jobs فيها عنصر واحد.\n"
    "النص:\n")


def parse(text):
    """One AI call -> list of normalized job dicts (same shape as the single-job flow), or None on any failure."""
    try:
        j = llm.ask(_PROMPT + (text or "")[:1200], _SYS, json_mode=True, temperature=0.1, timeout=60)
        if isinstance(j, list): j = {"jobs": j}
        jobs = j.get("jobs") if isinstance(j, dict) else None
        if not isinstance(jobs, list): return None
        out = [normalize(x) for x in jobs if isinstance(x, dict)]
        out = [x for x in out if x]
        return out[:MAX_JOBS] if len(out) >= 1 else None
    except Exception:
        return None


def _clip(v, n):
    v = " ".join(str(v or "").split())
    return v[:n] if v and v.lower() not in ("null", "none", "-") else ""


def normalize(j):
    """Map one parsed job to the bot's job dict shape. Empty dict = unusable entry."""
    t = str(j.get("type") or "research").strip().lower()
    typ = t if t in ("research", "master", "phd") else "research"
    job = {"type": typ}
    pages = "".join(ch for ch in str(j.get("pages") or "") if ch.isdigit())
    if pages:
        p = int(pages)
        if 1 <= p <= 80: job["pages"] = str(p)
    lang = str(j.get("language") or "").strip().lower()
    if lang in ("ar", "en"): job["language"] = lang
    for src, dst, n in (("topic", "topic", 200), ("field", "field", 80), ("university", "university", 80), ("faculty", "faculty", 80),
                        ("student_name", "c_student", 60), ("section", "c_section", 60), ("department", "c_dept", 60), ("supervisor", "c_sup", 60)):
        v = _clip(j.get(src), n)
        if v: job[dst] = v
    return job if (job.get("topic") or len(job) > 1) else {}


def missing(job):
    """What step() would still ask for this job, in the same order. [] = ready to build."""
    import bot as B
    m = []
    if not job.get("pages"): m.append("pages")
    if not job.get("language"): m.append("language")
    if not job.get("university"): m.append("university")
    if not job.get("faculty") and job.get("university") != "-": m.append("faculty")
    if not job.get("field") and job.get("faculty") in (None, "", "-"): m.append("field")
    if not job.get("topic"): m.append("topic")
    if job.get("type") == "research":
        for key, _l, _mm in B.COVER_FIELDS:
            if key not in job: m.append(key)
    return m


def announce(cid, jobs):
    """Tell the user what the parse understood before asking anything."""
    import bot as B
    lines = [f"📚 فهمت إنك عايز {len(jobs)} أبحاث في رسالة واحدة:"]
    for i, job in enumerate(jobs):
        d = f"{i + 1}. {B.TYPES.get(job.get('type'), 'بحث')}"
        if job.get("topic"): d += f": «{job['topic'][:60]}»"
        bits = []
        if job.get("pages"): bits.append(f"{job['pages']} ص")
        if job.get("language"): bits.append("عربي" if job["language"] == "ar" else "English")
        if job.get("c_student"): bits.append("باسم " + job["c_student"])
        if bits: d += " (" + "، ".join(bits) + ")"
        lines.append(d)
    miss = [i + 1 for i, job in enumerate(jobs) if missing(job)]
    lines.append("" if not miss else "\nهرتب معاك الناقص في كل بحث بسرعة، وبعدين تأكيد واحد يشغّلهم كلهم بالتوازي.")
    B.send(cid, "\n".join(lines))


def next_step(cid):
    """Drive the batch intake: first job with missing fields goes through the normal step() questions; when all are complete, show the one-button review."""
    import bot as B
    st = B.state.get(cid) or {}
    batch = st.get("batch") or {}
    jobs = batch.get("jobs") or []
    try: B._tr("batch.next_step", c=B._ct(cid), jobs=len(jobs), cur=batch.get("cur"), missing=";".join(",".join(missing(j)) for j in jobs)[:120])
    except Exception: pass
    for i, job in enumerate(jobs):
        if missing(job):
            st["job"] = job
            if batch.get("cur") != i and len(jobs) > 1:
                batch["cur"] = i
                B.send(cid, f"✏️ الناقص في البحث {i + 1} من {len(jobs)}:")
            return B.step(cid)
    return review(cid)


def review(cid):
    """One screen listing the whole parsed batch with ONE confirm button."""
    import bot as B, commerce_ui as CU
    st = B.state.get(cid) or {}
    jobs = (st.get("batch") or {}).get("jobs") or []
    if not jobs: return B.menu(cid)
    lines = [f"📚 تأكيد الدفعة: {len(jobs)} أبحاث هتتنفذ بالتوازي وكل واحد هيوصلك بملفه لوحده.\n"]
    for i, job in enumerate(jobs):
        lang = "عربي" if job.get("language") == "ar" else "English"
        lines.append(f"{i + 1}. {B.TYPES.get(job.get('type'), 'بحث')}: «{str(job.get('topic') or '')[:70]}»")
        lines.append(f"    {job.get('pages', '?')} ص | {lang} | {job.get('university', '-')} / {job.get('faculty', '-')}" + B.cover_lines(job))
    txt = "\n".join(lines) + CU.price_line(cid, "job", {"jobs": jobs})
    B.ask(cid, txt[:3900], [[(f"✅ ابدأ الكل ({len(jobs)} أبحاث)", "go:batch")], [("❌ إلغاء", "m:menu")]])


def retry(cid, v):
    """Re-run only the failed jobs of the last batch (a fresh paid/free request through the normal gate)."""
    import bot as B
    r = _RETRY.pop(cid, None)
    if not r or time.time() - r.get("ts", 0) > RETRY_TTL or not r.get("jobs"):
        return B.send(cid, "زر إعادة الدفعة ده خلصت صلاحيته. ابعت الطلب تاني من القائمة من فضلك.")
    jobs = r["jobs"]
    B.start_or_queue(cid, "job", {"jobs": jobs}, f"📚 إعادة {len(jobs)} بحث فشلوا من الدفعة")
    return B.send(cid, f"🔁 تمام، هرجع أنفذ {len(jobs)} بحث فشلوا بس. هتلاقيهم في رسالة التقدم.")


# ------------------------------------------------------------------ parallel execution
def _short(t, n=42):
    t = " ".join(str(t or "").split())
    return t if len(t) <= n else t[:n - 1] + "…"


def _batch_text(S, t0, final=None):
    n = len(S)
    done = sum(1 for s in S if s["st"] == "done"); fail = sum(1 for s in S if s["st"] == "fail")
    p = int(100 * (done + fail) / n)
    bar = "▓" * (p // 10) + "░" * (10 - p // 10)
    el = int(time.time() - t0)
    head = final or f"📚 دفعة {n} أبحاث بالتوازي"
    ico = {"wait": "🕐", "run": "⏳", "done": "✅", "fail": "❌"}
    lines = [head, f"{bar} {p}% · خلص {done} من {n}" + (f" · فشل {fail}" if fail else "") + f" · مضى {el // 60}:{el % 60:02d}"]
    for i, s in enumerate(S):
        lines.append(f"{i + 1}. {ico[s['st']]} «{_short(s['job'].get('topic') or 'بحث')}» — {s['last']}")
    return "\n".join(lines)[:3900]


def run_batch(cid, spec):
    """Run spec['jobs'] in parallel (cap PAR_CAP). Builder for fn 'job' when the spec carries a batch. Never raises."""
    import bot as B, commerce_ui as CU
    jobs = [dict(j) for j in (spec.get("jobs") or [])][:MAX_JOBS]
    paid = spec.get("_paid")
    parts = paid[4] if paid and len(paid) > 4 else None

    def _job_paid(i, job):
        """The per-job hold tuple: injected by commerce at start, or rebuilt from the batch parts."""
        pt = job.get("_paid")
        if pt: return pt
        if parts: return [paid[0], paid[1], parts[i], f"{paid[3]}-{i}"]
        return None

    if not jobs:
        if paid: CU.finish(cid, paid[:4], False)
        return B.send(cid, "معلش، مقدرتش أقرأ قائمة الأبحاث دي. ابعتها تاني من فضلك.")
    if len(jobs) == 1:   # degenerate batch: run exactly like a single job
        j = jobs[0]
        if paid and not j.get("_paid"):
            j["_paid"] = [paid[0], paid[1], parts[0], f"{paid[3]}-0"] if parts else paid[:4]
        return B.run_job(cid, j)
    n = len(jobs)
    B.hist_begin(cid)
    a = B.active[cid]; a.clear(); a.update(pct=3, stop=False)
    t0 = time.time(); bjid = f"{int(time.time())}-{cid}"
    S = [{"job": j, "st": "wait", "last": "مستني دوره في الدفعة", "res": None, "why": "", "secs": 0.0} for j in jobs]
    r = B.tg("sendMessage", chat_id=cid, text=_batch_text(S, t0)); mid = (r.get("result") or {}).get("message_id")
    lock = threading.Lock(); last_edit = [0.0]

    def edit(force=False):
        if not mid: return
        with lock:
            now = time.time()
            if not force and now - last_edit[0] < 4: return
            last_edit[0] = now
        try: B.tg("editMessageText", chat_id=cid, message_id=mid, text=_batch_text(S, t0))
        except Exception: pass

    def beat():
        while not a.get("stop"):
            time.sleep(12)
            if a.get("stop"): break
            edit(True)

    threading.Thread(target=beat, daemon=True).start()
    sem = threading.Semaphore(max(1, min(PAR_CAP, n)))
    waits = list(RETRY_WAITS)   # short per-job retries on AI congestion; the cache resumes from the last written part

    def worker(i):
        s = S[i]; job = s["job"]
        with sem:
            s["st"] = "run"; s["last"] = "بدأت"; st0 = time.time(); edit(True)
            llm.set_pref(i)      # spread parallel jobs over different models/providers
            jid = f"{bjid}-{i}"
            try:
                record = {"jid": jid, "cid": cid, "job": job, "status": "running", "resumed": 0, "started": time.time(), "batch": bjid}
                cache = store.Cache(jid, record, {})
                cache.flush_now()

                def prog(m):
                    mm = re.match(r"@w (\d+)/(\d+)", str(m))
                    s["last"] = (f"أكتب الأجزاء: خلّصت {mm.group(1)} من {mm.group(2)}" if mm else str(m))[:90]
                    edit()

                meta = {"university": job.get("university") if job.get("university") != "-" else "",
                        "faculty": job.get("faculty") if job.get("faculty") != "-" else "",
                        "logo": B.logo_for(job.get("university")), **B.cover_meta(job)}
                res = None; last_ex = None
                for attempt in range(len(waits) + 1):
                    try:
                        res = pipeline.build(job["topic"], job["field"], job["type"], int(job["pages"]), job.get("language") or "ar",
                                             meta, tempfile.mkdtemp(), prog, cache, custom=job.get("custom"))
                        break
                    except llm.LLMError as ex:
                        last_ex = ex
                        if attempt >= len(waits): break
                        s["last"] = "⏳ ضغط على خدمة الذكاء الاصطناعي، هرجع أحاول من آخر نقطة محفوظة"; edit(True)
                        time.sleep(waits[attempt])
                if res is None: raise (last_ex or llm.LLMError("no result"))
                s["res"] = res; s["st"] = "done"; s["last"] = "تم ✅"
            except llm.LLMError as ex:
                s["st"] = "fail"; s["why"] = "llm"; s["last"] = "فشل مؤقت: خدمة الذكاء الاصطناعي مشغولة"
                print("batch job failed (llm)", i, ex, flush=True)
            except Exception:
                s["st"] = "fail"; s["why"] = "internal"; s["last"] = "فشل: خطأ داخلي اتسجّل"
                B._elog()
            finally:
                s["secs"] = time.time() - st0
                llm.set_pref(0)
                try: store.delete(f"jobs/{jid}.json")
                except Exception: pass
                edit(True)

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(n)]
    for t in threads: t.start()
    for t in threads: t.join()
    for i, s in enumerate(S):
        s["_pt"] = _job_paid(i, s["job"])

    # ---- delivery, per job, in the user's original order; a failed delivery counts as a failed job for payment
    for i, s in enumerate(S):
        if s["st"] != "done": continue
        res, job = s["res"], s["job"]
        try:
            el = int(s["secs"])
            B.send(cid, f"✅ البحث {i + 1} من {n} جاهز. «{res['title']}»\nعدد الصفحات الفعلي بعد الإخراج: {res['pages']} (المطلوب {job['pages']}).\n"
                        f"المراجع الموثقة: {res['refs']} (عربي {res.get('refs_ar', 0)}، أجنبي {res.get('refs_en', 0)}؛ كل مرجع اتطابق رقم DOI وعنوانه ومؤلفينه مع سجل Crossref).\n"
                        f"مدة التنفيذ: {el // 60}:{el % 60:02d}\n" + B.integrity_note(res.get("integrity") or {}) + B._refs_note(res))
            B.hist_begin(cid)
            ok = B.sendfile(cid, res["docx"], "Word")
            ok = B.sendfile(cid, res["pdf"], "PDF") and ok
            if not ok: s["st"], s["why"] = "undelivered", "sendfile"
            if ok:
                B.hist_commit(cid, job.get("type", "research"), res.get("title", ""))
                B._record_job(cid, job, res["title"], res["pages"])
            else: B._HOUT.pop(cid, None)
        except Exception:
            s["st"], s["why"] = "undelivered", "internal"; B._elog()

    done = [s for s in S if s["st"] == "done"]
    bad = [s for s in S if s["st"] != "done"]

    # ---- payment: settle each delivered job's part, release each failed one (user pays only for files received)
    for s in S:
        pt = s.get("_pt")
        if pt and pt[2]:
            try: CU.finish(cid, pt, s["st"] == "done")
            except Exception: B._elog()

    a["stop"] = True
    el = int(time.time() - t0)
    try:
        if mid:
            B.tg("editMessageText", chat_id=cid, message_id=mid,
                 text=_batch_text(S, t0, final=("✅ الدفعة خلصت" if not bad else "⚠️ الدفعة خلصت مع تعثر بعض الأبحاث")))
    except Exception: pass
    if not bad:
        B.send(cid, f"🎉 الدفعة كاملة اتسلمت: {n} من {n} أبحاث في {el // 60}:{el % 60:02d}. كل ملف باسم موضوعه.")
    else:
        keep = []
        for s in bad:
            j = {k: v for k, v in s["job"].items() if k != "_paid"}   # failed parts were released: a retry prices them fresh
            keep.append(j)
        for c in [c for c, r in _RETRY.items() if time.time() - r.get("ts", 0) > RETRY_TTL]: _RETRY.pop(c, None)
        _RETRY[cid] = {"ts": time.time(), "jobs": keep}
        lines = "\n".join(f"• «{_short(s['job'].get('topic') or 'بحث')}» — {s['last']}" for s in bad)
        B.ask(cid, f"⚠️ {len(bad)} من {n} أبحاث مكملتش:\n{lines}\nباقي الأبحاث اتسلّمت عادي، واللي فشل ماتحسبش عليك."
                   f" تحب أعيد اللي فشل بس؟",
              [[(f"🔁 أعيد {len(bad)} بحث فاشل", "mjr:1")], [("🏠 القائمة", "m:menu")]])
    if done:
        B.CU.OUTCOME[cid] = True
        B.rate_ask(cid, "job")
    B.active.pop(cid, None)
    B._pump_queue(cid)
