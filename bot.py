import os, time, json, threading, traceback, requests, tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
import llm, pipeline
TOKEN = os.environ["TELEGRAM_TOKEN"].strip(); OWNER = int(os.environ.get("OWNER_ID", "5550669288").strip())
API = f"https://api.telegram.org/bot{TOKEN}"; FILE = f"https://api.telegram.org/file/bot{TOKEN}"
state = {}
def tg(m, **k):
    try: return requests.post(f"{API}/{m}", data=k, timeout=60).json()
    except Exception: return {}
def send(cid, text): tg("sendMessage", chat_id=cid, text=text[:4000])
def sendfile(cid, path, cap=""):
    with open(path, "rb") as f: requests.post(f"{API}/sendDocument", data={"chat_id": cid, "caption": cap}, files={"document": f}, timeout=180)
def download(fid):
    p = tg("getFile", file_id=fid)["result"]["file_path"]
    return requests.get(f"{FILE}/{p}", timeout=60).content
TYPES = {"research": "📄 بحث", "thesis": "🎓 رسالة ماجستير/دكتوراه"}
FIELDS = {"sci": "علوم", "med": "طب وصيدلة", "eng": "هندسة", "law": "قانون", "biz": "تجارة وإدارة", "art": "آداب وإنسانيات", "edu": "تربية", "cs": "حاسبات ومعلومات", "agri": "زراعة", "rel": "شريعة ودراسات إسلامية"}
OTHER = {"trans": ("🌐 ترجمة", "ترجمة"), "rewrite": ("✍️ إعادة صياغة", "إعادة صياغة"), "format": ("🧾 تنسيق ملف", "تنسيق"), "transcribe": ("🎙 تفريغ صوت أو صورة", "تفريغ")}
def kb(rows): return json.dumps({"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in r] for r in rows]}, ensure_ascii=False)
def ask(cid, text, rows): tg("sendMessage", chat_id=cid, text=text, reply_markup=kb(rows))
def menu(cid):
    state.pop(cid, None)
    ask(cid, "مكتب الأستاذ — اختار نوع الشغل:", [[(TYPES["research"], "t:research")], [(TYPES["thesis"], "t:thesis")],
        [(OTHER["trans"][0], "o:trans"), (OTHER["rewrite"][0], "o:rewrite")], [(OTHER["format"][0], "o:format"), (OTHER["transcribe"][0], "o:transcribe")], [("ℹ️ مساعدة", "m:help")]])
active = {}
def run_job(cid, job):
    try:
        def prog(m):
            active[cid]["last"] = m; send(cid, "⏳ " + m)
        res = pipeline.build(job["topic"], job["field"], job["type"], int(job["pages"]), job.get("language") or "ar",
                             {}, tempfile.mkdtemp(), prog)
        send(cid, f"جاهز. «{res['title']}»\nعدد الصفحات الفعلي بعد الإخراج: {res['pages']} (المطلوب {job['pages']}).\nالمراجع الموثقة: {res['refs']} (كل DOI اتفتح وتطابق العنوان والمؤلفين).")
        sendfile(cid, res["docx"], "Word"); sendfile(cid, res["pdf"], "PDF")
        ask(cid, "تحب تعمل حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
    except llm.LLMError as e:
        send(cid, f"وصلت لحد الاستخدام المجاني أو فيه خطأ في النموذج ({e}). جرّب بعد شوية.")
    except Exception as e:
        traceback.print_exc(); send(cid, "حصل خطأ أثناء التنفيذ: " + (type(e).__name__ + " " + str(e))[:300] + "\nجرّب تاني من القائمة.")
    finally:
        active.pop(cid, None)
def step(cid):
    """Ask the next missing piece with buttons, or start the job."""
    st = state[cid]; job = st["job"]
    if not job.get("type"): return menu(cid)
    if not job.get("pages"):
        return ask(cid, "كام صفحة؟", [[(str(n), f"p:{n}") for n in (3, 5, 8, 10)], [(str(n), f"p:{n}") for n in (15, 20, 30, 50)], [("رقم تاني (اكتبه)", "x:pages")], [("🏠 القائمة", "m:menu")]])
    if not job.get("field"):
        ks = list(FIELDS.items()); rows = [[(v, f"f:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return ask(cid, "التخصص؟", rows + [[("تخصص تاني (اكتبه)", "x:field")], [("🏠 القائمة", "m:menu")]])
    if not job.get("language"):
        return ask(cid, "لغة الكتابة؟", [[("🇪🇬 عربي", "l:ar"), ("🇬🇧 English", "l:en")], [("🏠 القائمة", "m:menu")]])
    if not job.get("topic"):
        st["await"] = "topic"; return send(cid, "اكتب موضوع البحث بالتحديد (نص، أو ابعت صوت أو صورة).")
    if not st.get("confirmed"):
        lang = "عربي" if job["language"] == "ar" else "English"
        return ask(cid, f"تأكيد الطلب:\n{TYPES[job['type']]}\nالموضوع: {job['topic']}\nالصفحات: {job['pages']} | التخصص: {job['field']} | اللغة: {lang}",
                   [[("✅ ابدأ", "go:1"), ("❌ إلغاء", "m:menu")]])
    state.pop(cid, None); active[cid] = {"last": "بدأت"}
    send(cid, "تمام، بدأت. هبلغك بالتقدم.")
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
    tg("editMessageReplyMarkup", chat_id=cid, message_id=cq["message"]["message_id"], reply_markup=json.dumps({"inline_keyboard": []}))
    if cid in active: return busy(cid)
    k, _, v = data.partition(":")
    if k == "m":
        if v == "help": send(cid, "اختار نوع الشغل من القائمة وبعدها الأزرار. تقدر برضه تكتب طلبك عادي: «اكتب بحث 8 صفحات عن ...»."); return menu(cid)
        return menu(cid)
    st = state.setdefault(cid, {"job": {}})
    if k == "t": state[cid] = {"job": {"type": v}}
    elif k == "p": st["job"]["pages"] = v
    elif k == "f": st["job"]["field"] = FIELDS.get(v, v)
    elif k == "l": st["job"]["language"] = v
    elif k == "x": st["await"] = v; return send(cid, "اكتب عدد الصفحات (رقم):" if v == "pages" else "اكتب التخصص:")
    elif k == "go": st["confirmed"] = True
    elif k == "o":
        state[cid] = {"await": "other:" + v, "job": {}}
        return send(cid, f"{OTHER[v][0]}: ابعتلي النص أو الصوت أو الصورة (ممكن مع تعليمات في الكابشن).")
    if cid in state: step(cid)
def handle(msg):
    cid = msg["chat"]["id"]; uid = msg["from"]["id"]
    if uid != OWNER: return  # locked to owner
    text = (msg.get("text") or msg.get("caption") or "").strip()
    if text.startswith("/start") or text.startswith("/menu"): return menu(cid) if cid not in active else busy(cid)
    if cid in active: return busy(cid)
    st = state.get(cid)
    try:
        media = media_of(msg)
        aw = st.get("await") if st else None
        if aw and aw.startswith("other:"):
            kind = OTHER[aw.split(":", 1)[1]][1]; state.pop(cid, None)
            job = pipeline.classify(text, media) if media else {}
            body = job.get("text") or job.get("topic") or text
            send(cid, "⏳ شغال...")
            out = pipeline.llm.ask(f"نفّذ الطلب التالي ({kind}). التعليمات والنص: {body}", pipeline.SYS_AR)
            send(cid, out); return ask(cid, "تحب حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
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
    except llm.LLMError as e: send(cid, f"حد الاستخدام المجاني أو خطأ في النموذج: {e}")
    except Exception: traceback.print_exc(); send(cid, "حصل خطأ، جرّب من القائمة /menu.")
import hashlib
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:32]
seen = set()
def dispatch(u):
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
def main():
    base = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL")
    port = int(os.environ.get("PORT", 7860))
    if base:   # webhook mode: host may sleep when idle; Telegram wakes it
        tg("setWebhook", url=f"{base}/hook/{SECRET}", secret_token=SECRET, drop_pending_updates="false")
        HTTPServer(("0.0.0.0", port), H).serve_forever(); return
    threading.Thread(target=lambda: HTTPServer(("0.0.0.0", port), H).serve_forever(), daemon=True).start()
    tg("deleteWebhook"); off = 0
    while True:
        try:
            r = requests.get(f"{API}/getUpdates", params={"offset": off, "timeout": 30, "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=40).json()
            for u in r.get("result", []): off = u["update_id"] + 1; dispatch(u)
        except Exception: time.sleep(3)
if __name__ == "__main__": main()
