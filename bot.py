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
QUESTIONS = {"topic": "إيه موضوع البحث بالتحديد؟", "pages": "كام صفحة تريد؟", "field": "التخصص أو المجال؟", "language": "لغة الكتابة: عربي ولا إنجليزي؟"}
active = {}
def run_job(cid, job):
    try:
        def prog(m):
            active[cid]["last"] = m; send(cid, "⏳ " + m)
        res = pipeline.build(job["topic"], job["field"], job["type"], int(job["pages"]), job.get("language") or "ar",
                             {}, tempfile.mkdtemp(), prog)
        send(cid, f"جاهز. «{res['title']}»\nعدد الصفحات الفعلي بعد الإخراج: {res['pages']} (المطلوب {job['pages']}).\nالمراجع الموثقة: {res['refs']} (كل DOI اتفتح وتطابق العنوان والمؤلفين).")
        sendfile(cid, res["docx"], "Word"); sendfile(cid, res["pdf"], "PDF")
    except llm.LLMError as e:
        send(cid, f"وصلت لحد الاستخدام المجاني أو فيه خطأ في النموذج ({e}). جرّب بعد شوية.")
    except Exception as e:
        traceback.print_exc(); send(cid, "حصل خطأ أثناء التنفيذ: " + (type(e).__name__ + " " + str(e))[:300] + "\nابعت الطلب تاني.")
    finally:
        active.pop(cid, None)
def handle(msg):
    cid = msg["chat"]["id"]; uid = msg["from"]["id"]
    if uid != OWNER: return  # locked to owner
    text = msg.get("text") or msg.get("caption") or ""
    if text.startswith("/start"):
        return send(cid, "أهلاً. ابعتلي طلبك نص أو صوت أو صورة: بحث، رسالة ماجستير/دكتوراه، ترجمة، تنسيق، أو تفريغ. هسألك عن عدد الصفحات والتخصص واللغة لو ناقصين.")
    if cid in active:   # a job is running: any message gets a status reply, never re-parsed
        return send(cid, "الشغل شغال دلوقتي، آخر خطوة: " + active[cid].get("last", "بدأت") + ". هبعتلك الملفات أول ما تخلص، استنى من فضلك.")
    st = state.get(cid)
    media = None
    try:
        if msg.get("voice") or msg.get("audio"):
            v = msg.get("voice") or msg.get("audio"); media = (v.get("mime_type", "audio/ogg"), download(v["file_id"]))
        elif msg.get("photo"): media = ("image/jpeg", download(msg["photo"][-1]["file_id"]))
        elif msg.get("document") and msg["document"].get("mime_type", "").startswith(("image/", "audio/", "application/pdf")):
            d = msg["document"]; media = (d["mime_type"], download(d["file_id"]))
        if st and st.get("asking") and text and not media:   # answer to a clarifying question
            st["job"][st["asking"]] = text.strip()
            job = st["job"]
        else:
            job = pipeline.classify(text, media)
            job = {k: v for k, v in job.items() if v not in (None, "", [])}
            if job.get("type") == "other": return send(cid, "مش واضح عندي نوع الطلب. ابعتلي مثلاً: اكتب بحث 5 صفحات عن ... ")
        need = [k for k in ("topic", "pages", "field", "language") if not job.get(k)] if job.get("type") in ("research", "thesis") else []
        if need:
            state[cid] = {"job": job, "asking": need[0]}; return send(cid, QUESTIONS[need[0]])
        state.pop(cid, None)
        if job["type"] in ("research", "thesis"):
            send(cid, f"تمام. {job['type']} في «{job['topic']}»، {job['pages']} صفحة. هبدأ دلوقتي وأبلغك بالتقدم.")
            active[cid] = {"last": "بدأت"}
            threading.Thread(target=run_job, args=(cid, job), daemon=True).start()
        else:
            out = pipeline.llm.ask(f"نفّذ الطلب التالي ({job['type']}): {job.get('text') or job.get('topic')}", pipeline.SYS_AR)
            send(cid, out)
    except llm.LLMError as e: send(cid, f"حد الاستخدام المجاني أو خطأ في النموذج: {e}")
    except Exception: traceback.print_exc(); send(cid, "حصل خطأ، جرّب تبعت الطلب تاني.")
import hashlib
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:32]
seen = set()
def dispatch(u):
    if u.get("update_id") in seen: return
    seen.add(u.get("update_id"))
    if "message" in u: threading.Thread(target=handle, args=(u["message"],), daemon=True).start()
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
            r = requests.get(f"{API}/getUpdates", params={"offset": off, "timeout": 30}, timeout=40).json()
            for u in r.get("result", []): off = u["update_id"] + 1; dispatch(u)
        except Exception: time.sleep(3)
if __name__ == "__main__": main()
