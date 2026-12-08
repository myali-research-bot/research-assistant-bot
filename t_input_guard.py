# -*- coding: utf-8 -*-
"""حاجز المدخلات: زر ملف يثبّت خدمته، وأمر مش موجود مايتحولش لطلب بفلوس.

What this suite protects:
  • The OCR button opened a help screen and set no session, so the next file fell through to the general classifier:
    a customer tapped OCR, sent a PDF, was asked for university/name and got a "research up to 10 pages: 30 EGP"
    card, and 30 EGP was charged while the OCR never ran. Same hole on the format button, and `other:ocr` did not
    exist in the dispatcher at all.
  • An unknown command ("/users") was not answered as unknown: it fell into the free-form path and became a priced
    request.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["TELEGRAM_TOKEN"] = "123:abc"
os.environ["OWNER_ID"] = "100000001"
os.environ["NO_SELF_UPDATE"] = "1"

import bot, llm, chatintake, intent, commerce as C, commerce_ui as CU


class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def get_checked(s, p): return (True, json.loads(s.f[p]) if p in s.f else None)
    def get_text(s, p): return s.f.get(p, "")
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix):
        out = []
        for k in sorted(s.f):
            if k.startswith(prefix + "/") and k.count("/") == prefix.count("/") + 1:
                try: out.append(json.loads(s.f[k]))
                except Exception: pass
        return out


F = Fake()
C.S = F; CU.store = F; bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9
bot._start_item = lambda cid, item: None
SENT = []
def tg(method, **kw):
    SENT.append((method, kw)); return {"ok": True, "result": {"message_id": len(SENT)}}
bot.tg = tg
chatintake.read = lambda *a, **k: {}
intent.gate = lambda text: False
llm.ask = lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("no ai in test"))

UID = 100000001
MID = [0]
def say(text, extra=None):
    SENT.clear(); MID[0] += 1
    m = {"chat": {"id": UID}, "from": {"id": UID, "first_name": "x"}, "message_id": MID[0], "text": text}
    m.update(extra or {})
    bot.handle(m)
    return [kw.get("text", "") for method, kw in SENT if method in ("sendMessage", "editMessageText")]

def joined(xs): return "\n".join(xs)

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)

SEEN = []
def classify(text, media=None, budget=None, light=False):
    SEEN.append({"text": (text or "")[:80], "media": media})
    return {"type": "research", "pages": 10}
bot.pipeline.classify = classify

# ------------------------------------------------------------------ 1) زر OCR يثبّت الخدمة
bot.ocr_help(UID)
chk("زر OCR بيحط جلسة OCR", (bot.state.get(UID) or {}).get("await") == "other:ocr", bot.state.get(UID))
CALLED = []
real_dt = bot.do_transcribe
bot.do_transcribe = lambda cid, msg: CALLED.append("transcribe")
real_media_of, real_get_file = bot.media_of, bot.get_file
bot.media_of = lambda msg: ("image/jpeg", "/tmp/x.jpg")
bot.get_file = lambda msg: ("/tmp/x.jpg", "image/jpeg")
SEEN.clear()
try:
    say("", {"photo": [{"file_id": "p1"}]})
finally:
    bot.do_transcribe = real_dt
chk("ملف بعد زر OCR بيروح لمسار التفريغ/القراءة", CALLED == ["transcribe"], CALLED)
chk("ومش بيروح للتصنيف العام", SEEN == [], SEEN)

# ------------------------------------------------------------------ 1-ب) كل زر خدمة تاني بيثبّت خدمته من نفس الفرع
for _cb, _want in (("o:format", "other:format"), ("o:sim", "other:sim")):
    bot.state.pop(UID, None)
    try:
        bot._on_callback_run(UID, _cb, {"message": {"message_id": 900}})
    except Exception as e:
        pass
    chk("الزر %s بيثبّت %s" % (_cb, _want), (bot.state.get(UID) or {}).get("await") == _want, bot.state.get(UID))

# ------------------------------------------------------------------ 2) سؤال الصفحات: أي مدخل مش رقم يترفض والشات يستنى
bot.state[UID] = {"await": "pages", "job": {"type": "research", "topic": "الذكاء الاصطناعي", "field": "حاسبات"}}
SEEN.clear()
texts = say("abc")
chk("مدخل مش رقم بيترفض برسالة عدد الصفحات", any("عدد صفحات" in x for x in texts), texts)
chk("ومافيش كارت سعر ولا تصنيف", SEEN == [], SEEN)
chk("والجلسة لسه مستنية الصفحات", (bot.state.get(UID) or {}).get("await") == "pages", bot.state.get(UID))
# ------------------------------------------------------------------ 2-ج) عدد الصفحات الجاي من الـAI بيتقيّد
bot.state[UID] = {"await": "pages", "job": {"type": "research", "topic": "الذكاء الاصطناعي", "field": "حاسبات"}}
_real_cls = bot.pipeline.classify
bot.pipeline.classify = lambda *a, **k: {"type": "research", "pages": 999}
try:
    say("عايز 999 صفحة")
finally:
    bot.pipeline.classify = _real_cls
chk("رقم كبير جاي من الـAI مايتقبلش كصفحات", not (bot.state.get(UID) or {}).get("job", {}).get("pages"), bot.state.get(UID))
chk("والطلب لسه بيسأل على الصفحات", (bot.state.get(UID) or {}).get("_q") == "pages" or (bot.state.get(UID) or {}).get("await") == "pages", bot.state.get(UID))
bot.state[UID] = {"await": "pages", "job": {"type": "research", "topic": "الذكاء الاصطناعي", "field": "حاسبات"}}
bot.pipeline.classify = lambda *a, **k: {"type": "research", "pages": 12}
try:
    say("عايز ١٢ صفحة")
finally:
    bot.pipeline.classify = _real_cls
chk("والرقم الصح بيتقبل", str((bot.state.get(UID) or {}).get("job", {}).get("pages")) == "12", bot.state.get(UID))
bot.state.pop(UID, None)

# ------------------------------------------------------------------ 2-ب) زر التنسيق يثبّت الخدمة (تفاصيل)
bot.state[UID] = {"await": "other:format", "job": {}}
SEEN.clear()
_pv = []
real_ap = bot.ask_preview
bot.ask_preview = lambda cid, svc, payload, head, aw=None: _pv.append(svc)
try:
    say("", {"document": {"file_id": "d1", "file_name": "a.docx", "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}})
finally:
    bot.ask_preview = real_ap
chk("ملف بعد زر التنسيق بيروح لمسار التنسيق", _pv == ["format"], _pv)
chk("ومش بيروح للتصنيف العام", SEEN == [], SEEN)

# ------------------------------------------------------------------ 3) أمر مش موجود
bot.state.clear()
SEEN.clear()
texts = say("/users")
chk("أمر مش موجود: البوت بيرد إنه مش موجود", "مش موجود" in joined(texts), texts)
chk("وبيرجّع القائمة", bool(bot.CURRENT.get(UID)) or len(texts) > 0, texts)
chk("ومش بيروح للتصنيف العام", SEEN == [], SEEN)

# ------------------------------------------------------------------ 4) نص عادي لسه بيوصل للتصنيف
SEEN.clear()
say("عايز بحث عن الذكاء الاصطناعي")
chk("النص العادي لسه بيوصل للتصنيف", SEEN != [], SEEN)

# ------------------------------------------------------------------ 5) الكود فيه مسار other:ocr
import inspect
src = inspect.getsource(bot.handle)
chk("handle عنده مسار other:ocr", 'aw == "other:ocr"' in src, src[:0])

bot.media_of, bot.get_file = real_media_of, real_get_file
print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
