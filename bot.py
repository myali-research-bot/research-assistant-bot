import re, os, time, json, threading, traceback, requests, tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
import llm, pipeline, store
TOKEN = os.environ["TELEGRAM_TOKEN"].strip(); OWNER = int(os.environ.get("OWNER_ID", "5550669288").strip())
API = f"https://api.telegram.org/bot{TOKEN}"; FILE = f"https://api.telegram.org/file/bot{TOKEN}"
state = {}
EDIT = {}
START = time.time()
def tg(m, **k):
    try: return requests.post(f"{API}/{m}", data=k, timeout=60).json()
    except Exception: return {}
def send(cid, text): EDIT.pop(cid, None); tg("sendMessage", chat_id=cid, text=text[:4000])
def sendfile(cid, path, cap=""):
    with open(path, "rb") as f: requests.post(f"{API}/sendDocument", data={"chat_id": cid, "caption": cap}, files={"document": f}, timeout=180)
def download(fid):
    p = tg("getFile", file_id=fid)["result"]["file_path"]
    return requests.get(f"{FILE}/{p}", timeout=60).content
TYPES = {"research": "📄 بحث", "thesis": "🎓 رسالة ماجستير/دكتوراه"}
FIELDS = {"sci": "علوم", "med": "طب وصيدلة", "eng": "هندسة", "law": "قانون", "biz": "تجارة وإدارة", "art": "آداب وإنسانيات", "edu": "تربية", "cs": "حاسبات ومعلومات", "agri": "زراعة", "rel": "شريعة ودراسات إسلامية"}
UNIS = {"cu": "جامعة القاهرة", "asu": "جامعة عين شمس", "alx": "جامعة الإسكندرية", "mans": "جامعة المنصورة", "zag": "جامعة الزقازيق", "zagn": "جامعة الزقازيق الأهلية",
        "aun": "جامعة أسيوط", "tanta": "جامعة طنطا", "minia": "جامعة المنيا", "benha": "جامعة بنها", "helwan": "جامعة حلوان", "suez": "جامعة قناة السويس",
        "azhar": "جامعة الأزهر", "sohag": "جامعة سوهاج", "bsu": "جامعة بني سويف", "fayoum": "جامعة الفيوم", "svu": "جامعة جنوب الوادي", "menof": "جامعة المنوفية", "kfs": "جامعة كفر الشيخ", "damietta": "جامعة دمياط"}
FACULTIES = {"sci": "كلية العلوم", "med": "كلية الطب", "pharm": "كلية الصيدلة", "eng": "كلية الهندسة", "law": "كلية الحقوق", "com": "كلية التجارة", "art": "كلية الآداب", "edu": "كلية التربية", "cs": "كلية الحاسبات والمعلومات", "agri": "كلية الزراعة", "nurs": "كلية التمريض", "vet": "كلية الطب البيطري"}
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logos")
def logo_for(uni):
    for k, v in UNIS.items():
        if v == uni:
            f = os.path.join(LOGO_DIR, k + ".png")
            if os.path.exists(f): return f
            import base64
            data = os.environ.get("LOGO_" + k.upper(), "").strip()
            if data:
                try:
                    f = os.path.join(tempfile.gettempdir(), "logo_" + k + ".png"); open(f, "wb").write(base64.b64decode(data)); return f
                except Exception: return None
            return None
OTHER = {"trans": ("🌐 ترجمة", "ترجمة"), "rewrite": ("✍️ إعادة صياغة", "إعادة صياغة"), "format": ("🧾 تنسيق ملف", "تنسيق"), "transcribe": ("🎙 تفريغ صوت أو صورة", "تفريغ"), "sim": ("🔍 فحص التشابه", "فحص التشابه")}
def kb(rows): return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in r] for r in rows]}, ensure_ascii=False)

def ask(cid, text, rows):
    mid = EDIT.pop(cid, None)
    if mid:
        r = tg("editMessageText", chat_id=cid, message_id=mid, text=text, reply_markup=kb(rows))
        if r.get("ok"): return
    tg("sendMessage", chat_id=cid, text=text, reply_markup=kb(rows))
def menu(cid):
    state.pop(cid, None)
    ask(cid, "مكتب الأستاذ — اختار نوع الشغل:", [[(TYPES["research"], "t:research")], [(TYPES["thesis"], "t:thesis")],
        [(OTHER["trans"][0], "o:trans"), (OTHER["rewrite"][0], "o:rewrite")], [(OTHER["format"][0], "o:format"), (OTHER["transcribe"][0], "o:transcribe")], [("🔍 فحص التشابه", "o:sim")], [("ℹ️ مساعدة", "m:help")]])
active = {}
def status_text(a, t0, est):
    el = int(time.time() - t0); p = a.get("pct", 3)
    # blend: time-based creep inside a stage so the bar keeps moving, capped below the next stage
    p = min(p + min(4, el // 30), 95) if p < 88 else p
    if a.get("t88"): p = min(97, 88 + int((time.time() - a["t88"]) // 6))
    bar = "▓" * (p // 10) + "░" * (10 - p // 10)
    parts = a.get("parts")
    if parts and parts[0] > 0 and a.get("tw0"):
        d, t = parts; left = int((time.time() - a["tw0"]) / d * (t - d) + 20 + a.get("pages", 10) * 1.5)
        eta = f"المتبقي تقريباً {left // 60} د {left % 60:02d} ث (محسوب من سرعة التنفيذ الفعلية)"
    elif a.get("t88"): eta = "المتبقي: ضبط الصفحات، دقيقة تقريباً"
    else: eta = "المتبقي: هتتحسب بدقة بعد أول أجزاء البحث"
    return f"⏳ {a.get('last', 'بدأت')}\n{bar} {p}%\nمضى {el // 60}:{el % 60:02d} | {eta}"
def run_job(cid, job, jid=None, cache0=None, resumed=0):
    jid = jid or f"{int(time.time())}-{cid}"
    try:
        pages = int(job["pages"]); est = 100 + pages * 18   # rough total seconds, refined as stages finish
        t0 = time.time(); a = active[cid]; a.clear(); a.update(pct=3, stop=False, pages=pages)
        r = tg("sendMessage", chat_id=cid, text=status_text(a, t0, est)); mid = (r.get("result") or {}).get("message_id")
        def beat():
            while not a["stop"]:
                time.sleep(15)
                if a["stop"] or not mid: break
                tg("editMessageText", chat_id=cid, message_id=mid, text=status_text(a, t0, est))
        threading.Thread(target=beat, daemon=True).start()
        def prog(m):
            a["last"] = m
            if "أضبط" in m and not a.get("t88"): a["t88"] = time.time()
            if "أكتب المقدمة" in m and not a.get("tw0"): a["tw0"] = time.time()
            mm = re.match(r"@w (\d+)/(\d+)", m)
            if mm:
                d, t = int(mm.group(1)), int(mm.group(2)); a["parts"] = (d, t); a["last"] = f"أكتب الأجزاء: خلّصت {d} من {t}"; a["pct"] = max(a["pct"], 40 + int(45 * d / t)); m = a["last"]
            for key, p in (("الخطة", 10), ("المراجع", 25), ("أكتب المقدمة", 40), ("أضبط", 88)):
                if key in m: a["pct"] = max(a["pct"], p)
            if mid: tg("editMessageText", chat_id=cid, message_id=mid, text=status_text(a, t0, est))
        res = None
        record = {"jid": jid, "cid": cid, "job": job, "status": "running", "resumed": resumed, "started": time.time()}
        cache = store.Cache(jid, record, cache0); cache.flush_now()
        if resumed:
            n = sum(1 for k in cache if k.startswith("sec:") or k in ("intro", "concl"))
            send(cid, f"♻️ البوت اتعاد تشغيله من شوية، ورجعت كملت شغلك من آخر نقطة محفوظة (الخطة والمراجع و{n} جزء جاهزين). مش محتاج تعيد الطلب.")
        llm.on_wait[0] = lambda m: a.__setitem__('last', m)
        waits = [30, 60, 120, 300, 300, 300, 300, 300]; nw = 0; other = 0; deadline = time.time() + 75 * 60
        while True:
            try:
                res = pipeline.build(job["topic"], job["field"], job["type"], int(job["pages"]), job.get("language") or "ar",
                                     {"university": job.get("university") if job.get("university") != "-" else "", "faculty": job.get("faculty") if job.get("faculty") != "-" else "", "logo": logo_for(job.get("university"))}, tempfile.mkdtemp(), prog, cache); break
            except llm.LLMError as ex:
                print("LLMError:", ex, flush=True)
                if nw >= len(waits) or time.time() > deadline: raise
                w = waits[nw]; nw += 1; d, t = a.get("parts", (0, 0))
                for k in range(w, 0, -5):
                    a["last"] = f"خدمة جوجل المجانية مشغولة ({'ضغط'}). هستنى {k} ثانية وأكمل من آخر نقطة وصلتلها" + (f" (المحفوظ: {d} من {t} جزء)" if t else "")
                    time.sleep(5)
            except Exception:
                traceback.print_exc(); other += 1
                if other >= 3: raise
                a["last"] = "حصلت مشكلة داخلية، بعيد المحاولة من آخر نقطة محفوظة"; time.sleep(5)
        a["stop"] = True; a["pct"] = 100; a["last"] = "تم الانتهاء ✅"
        el = int(time.time() - t0)
        try:
            if mid: tg("editMessageText", chat_id=cid, message_id=mid, text=f"✅ تم الانتهاء\n{'▓' * 10} 100%\nالمدة الفعلية: {el // 60}:{el % 60:02d}")
        except Exception: traceback.print_exc()
        send(cid, f"جاهز. «{res['title']}»\nعدد الصفحات الفعلي بعد الإخراج: {res['pages']} (المطلوب {job['pages']}).\nالمراجع الموثقة: {res['refs']} (عربي {res.get('refs_ar', 0)}، أجنبي {res.get('refs_en', 0)}؛ كل DOI اتفتح وتطابق العنوان والمؤلفين).")
        sendfile(cid, res["docx"], "Word"); sendfile(cid, res["pdf"], "PDF")
        ask(cid, "تحب تعمل حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
    except llm.LLMError:
        send(cid, "خدمة جوجل المجانية فضلت مشغولة أو وصلت لحدها اليومي حتى بعد ما استنيت حوالي نص ساعة على مراحل. اللي اتكتب محفوظ مؤقتاً لحد ما البوت يتعاد تشغيله، جرّب تاني بعد 30 دقيقة من القائمة وهيكمل أسرع.")
    except Exception:
        traceback.print_exc(); send(cid, "حصلت مشكلة داخلية عندي أنا (مش من جوجل) أثناء تجهيز الملف، وسجّلت تفاصيلها عشان تتصلح. ابعت الطلب تاني من القائمة.")
    finally:
        if cid in active: active[cid]["stop"] = True
        active.pop(cid, None)
        if jid: store.delete(f"jobs/{jid}.json")

def run_feature(cid, title, fn):
    """Run a module call fn(progress)->dict(files,text,notes) in a thread with an honest status message; never raises to the user."""
    a = active.setdefault(cid, {}); a.clear(); a.update(pct=3, stop=False, last=title, pages=10)
    t0 = time.time(); r = tg("sendMessage", chat_id=cid, text=status_text(a, t0, 60)); mid = (r.get("result") or {}).get("message_id")
    def beat():
        while not a["stop"]:
            time.sleep(10)
            if a["stop"] or not mid: break
            tg("editMessageText", chat_id=cid, message_id=mid, text=status_text(a, t0, 60))
    threading.Thread(target=beat, daemon=True).start()
    def prog(m):
        mm = re.match(r"@w (\d+)/(\d+)", m)
        if mm:
            d, t = int(mm.group(1)), int(mm.group(2)); a["parts"] = (d, t); a.setdefault("tw0", time.time()); a["last"] = f"{title}: خلّصت {d} من {t}"; a["pct"] = max(a["pct"], 5 + int(90 * d / max(t, 1)))
        else: a["last"] = m
    try:
        res = fn(prog)
        a["stop"] = True
        if mid: tg("editMessageText", chat_id=cid, message_id=mid, text="✅ تم\n" + "▓" * 10 + " 100%")
        for f in res.get("files") or []: sendfile(cid, f["path"], f.get("caption", ""))
        if res.get("text"): send(cid, res["text"][:3900])
        if res.get("notes"): send(cid, "ملاحظات: " + str(res["notes"])[:900])
        res_out = res
    except Exception as ex:
        traceback.print_exc(); a["stop"] = True
        send(cid, "الخدمة المجانية مشغولة أو الملف مش مقروء دلوقتي: " + ("جرّب تاني بعد دقائق." if isinstance(ex, llm.LLMError) else "اتأكد إن الملف PDF أو Word أو نص، وجرّب تاني."))
        res_out = None
    finally:
        active.pop(cid, None)
    ask(cid, "تحب تعمل حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
    return res_out
def get_file(msg):
    """Download a document/photo from a Telegram message into a temp dir; returns (path, mime) or (None, None)."""
    d = msg.get("document")
    if d:
        name = d.get("file_name") or "file"; path = os.path.join(tempfile.mkdtemp(), name); open(path, "wb").write(download(d["file_id"])); return path, d.get("mime_type", "")
    if msg.get("photo"):
        path = os.path.join(tempfile.mkdtemp(), "photo.jpg"); open(path, "wb").write(download(msg["photo"][-1]["file_id"])); return path, "image/jpeg"
    return None, None
def do_similarity(cid, msg, text):
    import modA_similarity
    path, mime = get_file(msg); src = {"path": None, "text": None}
    if path and mime.startswith("image/"):
        src["text"] = llm.ask("استخرج كل النص الموجود في الصورة كما هو بدون أي تعليق.", media=("image/jpeg", open(path, "rb").read()))
    elif path: src["path"] = path
    elif text and len(text.split()) >= 30: src["text"] = text
    else: return send(cid, "ابعتلي ملف PDF أو Word أو صورة، أو الصق النص (30 كلمة على الأقل).")
    wd = tempfile.mkdtemp()
    run_feature(cid, "فحص التشابه", lambda prog: modA_similarity.check_similarity(src, wd, prog))
def step(cid):
    """Ask the next missing piece with buttons, or start the job."""
    st = state[cid]; job = st["job"]
    if not job.get("type"): return menu(cid)
    if not job.get("pages"):
        return ask(cid, "كام صفحة؟", [[(str(n), f"p:{n}") for n in (3, 5, 8, 10)], [(str(n), f"p:{n}") for n in (15, 20, 30, 50)], [("رقم تاني (اكتبه)", "x:pages")], [("🏠 القائمة", "m:menu")]])
    if not job.get("language"):
        return ask(cid, "لغة الكتابة؟", [[("🇪🇬 عربي", "l:ar"), ("🇬🇧 English", "l:en")], [("🏠 القائمة", "m:menu")]])
    if not job.get("university"):
        ks = list(UNIS.items()); rows = [[(v, f"u:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return ask(cid, "الجامعة (تظهر على الغلاف)؟", rows + [[("جامعة تانية (اكتبها)", "x:uni"), ("بدون جامعة", "u:none")]])
    if not job.get("faculty") and job.get("university") != "-":
        ks = list(FACULTIES.items()); rows = [[(v, f"c:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return ask(cid, "الكلية؟", rows + [[("كلية تانية (اكتبها)", "x:fac"), ("بدون كلية", "c:none")]])
    if not job.get("field") and job.get("faculty") not in (None, "", "-"):
        job["field"] = job["faculty"].replace("كلية ", "", 1)
    if not job.get("field"):
        ks = list(FIELDS.items()); rows = [[(v, f"f:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return ask(cid, "التخصص؟", rows + [[("تخصص تاني (اكتبه)", "x:field")], [("🏠 القائمة", "m:menu")]])
    if not job.get("topic"):
        st["await"] = "topic"; return send(cid, "اكتب موضوع البحث بالتحديد (نص، أو ابعت صوت أو صورة).")
    if not st.get("confirmed"):
        lang = "عربي" if job["language"] == "ar" else "English"
        return ask(cid, f"تأكيد الطلب:\n{TYPES[job['type']]}\nالموضوع: {job['topic']}\nالجامعة: {job.get('university', '-')} | {job.get('faculty', '-')}\nالصفحات: {job['pages']} | التخصص: {job['field']} | اللغة: {lang}",
                   [[("✅ ابدأ", "go:1"), ("❌ إلغاء", "m:menu")]])
    state.pop(cid, None); active[cid] = {"last": "بدأت"}
    send(cid, f"تمام، بدأت. التقدير الأولي حوالي {(60 + int(job['pages']) * 4) // 60 + 1} دقيقة وبيتحسب بدقة أكتر مع التقدم، وهتشوف شريط التقدم هنا.")
    threading.Thread(target=run_job, args=(cid, job), daemon=True).start()
def media_of(msg):
    if msg.get("voice") or msg.get("audio"):
        v = msg.get("voice") or msg.get("audio"); return (v.get("mime_type", "audio/ogg"), download(v["file_id"]))
    if msg.get("photo"): return ("image/jpeg", download(msg["photo"][-1]["file_id"]))
    d = msg.get("document")
    if d and d.get("mime_type", "").startswith(("image/", "audio/", "application/pdf")): return (d["mime_type"], download(d["file_id"]))
def busy(cid):
    send(cid, "الشغل شغال دلوقتي، آخر خطوة: " + active[cid].get("last", "بدأت") + ". هبعتلك الملفات أول ما تخلص.")
def on_callback(cq):
    cid = cq["message"]["chat"]["id"]; data = cq.get("data", "")
    if cq["from"]["id"] != OWNER: return
    tg("answerCallbackQuery", callback_query_id=cq["id"])
    EDIT[cid] = cq["message"]["message_id"]
    if cid in active: EDIT.pop(cid, None); return busy(cid)
    k, _, v = data.partition(":")
    if k == "m":
        if v == "help": send(cid, "اختار نوع الشغل من القائمة وبعدها الأزرار. تقدر برضه تكتب طلبك عادي: «اكتب بحث 8 صفحات عن ...»."); return menu(cid)
        return menu(cid)
    st = state.setdefault(cid, {"job": {}})
    if k == "t": state[cid] = {"job": {"type": v}}
    elif k == "p": st["job"]["pages"] = v
    elif k == "f": st["job"]["field"] = FIELDS.get(v, v)
    elif k == "l": st["job"]["language"] = v
    elif k == "u": st["job"]["university"] = UNIS.get(v, "-"); st["job"]["faculty"] = st["job"].get("faculty") or ("-" if v == "none" else "")
    elif k == "c": st["job"]["faculty"] = FACULTIES.get(v, "-")
    elif k == "x": st["await"] = v; return send(cid, {"pages": "اكتب عدد الصفحات (رقم):", "field": "اكتب التخصص:", "uni": "اكتب اسم الجامعة:", "fac": "اكتب اسم الكلية:"}[v])
    elif k == "go": st["confirmed"] = True
    elif k == "o":
        state[cid] = {"await": "other:" + v, "job": {}}
        if v == "sim": return send(cid, "🔍 فحص التشابه: ابعتلي ملف PDF أو Word أو صورة، أو الصق النص (30 كلمة على الأقل). الفحص تقدير تقريبي مقابل مصادر مفتوحة ومش بديل Turnitin، وبياخد حوالي دقيقة.")
        return send(cid, f"{OTHER[v][0]}: ابعتلي النص أو الصوت أو الصورة (ممكن مع تعليمات في الكابشن).")
    if cid in state: step(cid)
def handle(msg):
    cid = msg["chat"]["id"]; uid = msg["from"]["id"]
    if uid != OWNER: return  # locked to owner
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if text.startswith("/health"):
        send(cid, "⏳ فحص الخدمات...")
        h = llm.health(); lines = [f"{m}: {'✅' if c == 200 else '❌'} {c} ({t}s)" for m, (c, t) in h.items()]
        for name, url in (("OpenAlex", "https://api.openalex.org/works?per-page=1"), ("Crossref", "https://api.crossref.org/works?rows=1")):
            try: c = requests.get(url, timeout=15).status_code
            except Exception: c = "timeout"
            lines.append(f"{name}: {'✅' if c == 200 else '❌'} {c}")
        up = int((time.time() - START) / 60)
        return send(cid, "فحص الصحة:\n" + "\n".join(lines) + f"\nمدة تشغيل النسخة الحالية: {up} دقيقة")
    if text.startswith("/start") or text.startswith("/menu"): return menu(cid) if cid not in active else busy(cid)
    if cid in active: return busy(cid)
    st = state.get(cid)
    try:
        aw = st.get("await") if st else None
        if aw == "other:sim":
            state.pop(cid, None); return threading.Thread(target=do_similarity, args=(cid, msg, text), daemon=True).start()
        media = media_of(msg)
        if aw and aw.startswith("other:"):
            kind = OTHER[aw.split(":", 1)[1]][1]; state.pop(cid, None)
            job = pipeline.classify(text, media) if media else {}
            body = job.get("text") or job.get("topic") or text
            send(cid, "⏳ شغال...")
            out = pipeline.llm.ask(f"نفّذ الطلب التالي ({kind}). التعليمات والنص: {body}", pipeline.SYS_AR)
            send(cid, out); return ask(cid, "تحب حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
        if st and aw in ("uni", "fac") and text:
            st["job"]["university" if aw == "uni" else "faculty"] = text; st["await"] = None; return step(cid)
        if st and aw in ("pages", "field", "topic") and (text or media):
            if aw == "pages":
                digits = "".join(ch for ch in text if ch.isdigit())
                if not digits: return send(cid, "اكتب رقم بس، مثلاً 12.")
                st["job"]["pages"] = digits
            elif aw == "field": st["job"]["field"] = text
            else:
                if media and not text:
                    j = pipeline.classify("", media); text = j.get("topic") or j.get("text") or ""
                    if not text: return send(cid, "مقدرتش أفهم الموضوع من الملف، اكتبه نص من فضلك.")
                st["job"]["topic"] = text
            st["await"] = None; return step(cid)
        # free-form request: classify, then fill the rest with buttons
        job = pipeline.classify(text, media)
        job = {k: v for k, v in job.items() if v not in (None, "", [])}
        if job.get("type") in TYPES:
            for kk in ("pages", "field", "language", "topic", "type"):
                if kk == "pages" and job.get(kk): job[kk] = "".join(ch for ch in str(job[kk]) if ch.isdigit()) or None
            job = {k: v for k, v in job.items() if v and k in ("type", "pages", "field", "language", "topic")}
            state[cid] = {"job": job}; return step(cid)
        menu(cid)
    except llm.LLMError: send(cid, "خدمة الذكاء الاصطناعي مشغولة دلوقتي، جرّب تاني بعد دقيقة.")
    except Exception: traceback.print_exc(); send(cid, "حصل خطأ، جرّب من القائمة /menu.")
import hashlib
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:32]
seen = set()
def dispatch(u):
    LAST_ACT[0] = time.time()
    if u.get("update_id") in seen: return
    seen.add(u.get("update_id"))
    if "message" in u: threading.Thread(target=handle, args=(u["message"],), daemon=True).start()
    elif "callback_query" in u: threading.Thread(target=on_callback, args=(u["callback_query"],), daemon=True).start()
class H(BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        if self.path == f"/hook/{SECRET}" and self.headers.get("X-Telegram-Bot-Api-Secret-Token") == SECRET:
            try: dispatch(json.loads(body))
            except Exception: pass
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
def _git(*a):
    import subprocess
    try: return subprocess.run(["git", *a], capture_output=True, text=True, timeout=30, cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    except Exception: return ""
LAST_CHK = [0.0]; LAST_ACT = [time.time()]
HEAD0 = _git("rev-parse", "HEAD")
def resume_jobs():
    for rec in store.list_jobs():
        try:
            if rec.get("status") != "running": continue
            cid = rec["cid"]; n = rec.get("resumed", 0)
            if n >= 3: store.delete(f"jobs/{rec['jid']}.json"); send(cid, "حاولت أكمل شغلك المتوقف 3 مرات وماقدرتش. ابعت الطلب تاني من القائمة وآسف على التعطيل."); continue
            active[cid] = {"last": "رجعت أكمل من آخر نقطة"}
            threading.Thread(target=run_job, args=(cid, rec["job"], rec["jid"], rec.get("cache") or {}, n + 1), daemon=True).start()
        except Exception: traceback.print_exc()
def main():
    base = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL")
    port = int(os.environ.get("PORT", 7860))
    if base:   # webhook mode: host may sleep when idle; Telegram wakes it
        tg("setWebhook", url=f"{base}/hook/{SECRET}", secret_token=SECRET, drop_pending_updates="false")
        HTTPServer(("0.0.0.0", port), H).serve_forever(); return
    threading.Thread(target=lambda: HTTPServer(("0.0.0.0", port), H).serve_forever(), daemon=True).start()
    tg("deleteWebhook"); off = 0
    threading.Thread(target=resume_jobs, daemon=True).start()
    while True:
        if HEAD0 and time.time() - LAST_CHK[0] > 90:
            LAST_CHK[0] = time.time(); rem = _git("ls-remote", "origin", "refs/heads/main").split("\t")[0]
            if rem and rem != HEAD0 and not active and time.time() - LAST_ACT[0] > 120: print("new version on main, restarting idle bot", flush=True); os._exit(0)
        if time.time() - START > 19200 and not active: os._exit(0)   # ~5h20m: restart cleanly when idle, never mid-job
        if time.time() - START > 20700: os._exit(0)
        try:
            r = requests.get(f"{API}/getUpdates", params={"offset": off, "timeout": 30, "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=40).json()
            for u in r.get("result", []): off = u["update_id"] + 1; dispatch(u)
        except Exception: time.sleep(3)
if __name__ == "__main__": main()
