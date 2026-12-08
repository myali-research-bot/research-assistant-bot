# -*- coding: utf-8 -*-
"""مرفق في رسالة حرّة: لما مفيش مزوّد للنوع ده، العميل ياخد الحقيقة مش «في تأخير بسيط» للأبد.

What this suite protects:
  • A free message with a photo/PDF/voice was classified WITH the file, and router.py allows no provider at all for
    images or for media sent to ask() ("files.image": [], "files.other": []). So llm raised NoRouteError — permanent,
    with no network call — and bot.handle caught it as LLMError and sent "⏳ في تأخير بسيط دلوقتي، جرّب تاني بعد
    دقيقة" on every such message, forever. Nothing ever retried, so the delay never passed.
  • The fix: read the file locally first (pymupdf for documents, the local OCR for a photo) so the request is
    understood with no provider call, and answer a kind with no route at all plainly (_noroute_text).
  • Driven through the real bot.handle with the real dispatch, a fake store and no network.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["TELEGRAM_TOKEN"] = "123:abc"
os.environ["OWNER_ID"] = "100000001"
os.environ["NO_SELF_UPDATE"] = "1"

import bot, llm, chatintake, intent, commerce as C, commerce_ui as CU

chatintake.read = lambda *a, **k: {}          # مفيش نداء مزوّد في السويت دي
intent.gate = lambda text: False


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
    SENT.append((method, kw))
    return {"ok": True, "result": {"message_id": len(SENT)}}
bot.tg = tg

UID = 100000001
MID = [0]
def say(text, msg_extra=None):
    SENT.clear()
    MID[0] += 1
    m = {"chat": {"id": UID}, "from": {"id": UID, "first_name": "x"}, "message_id": MID[0], "text": text}
    m.update(msg_extra or {})
    bot.handle(m)
    return [kw.get("text", "") for method, kw in SENT if method in ("sendMessage", "editMessageText")]

def joined(texts): return "\n".join(texts)

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)

DELAY = "في تأخير بسيط"
NO_ROUTE_IMAGE = bot._noroute_text("image")
NO_ROUTE_OTHER = bot._noroute_text("other")

# the classifier: no provider may take a file here, exactly like router.py's empty image/other lists
SEEN = []
def classify(text, media=None, budget=None, light=False):
    SEEN.append({"text": (text or "")[:200], "media": media})
    if media is not None:
        kind = "image" if str(media[0]).startswith("image/") else "other"
        raise llm.NoRouteError("no provider is allowed for this kind of content", kind=kind)
    return {"type": "other"}
bot.pipeline.classify = classify

# local read of a photo: the OCR engine the bot already ships
fake_ocr = type(sys)("ocr_layout")
fake_ocr.extract = lambda path, mime: {"blocks": [{"t": "نص الصورة"}]}
fake_ocr.to_text = lambda doc, handwriting_marks=True: "نص الصورة اللي في المرفق"
fake_ocr.reading_notes = lambda doc: []
fake_ocr.parse_doc = lambda text: {"blocks": [{"t": text}]}
sys.modules["ocr_layout"] = fake_ocr

# ------------------------------------------------------------------ 1) صورة: بتتقرا محليًا، فمفيش مزوّد بيتنده
real_get_file, real_media_of = bot.get_file, bot.media_of
bot.get_file = lambda msg: ("/tmp/does-not-exist.jpg", "image/jpeg")
bot.media_of = lambda msg: ("image/jpeg", "/tmp/does-not-exist.jpg")
SEEN.clear()
texts = say("لخصلي اللي في الصورة دي", {"photo": [{"file_id": "p1"}]})
chk("صورة: مفيش رسالة «تأخير»", DELAY not in joined(texts), texts)
chk("صورة: مفيش ادعاء إن الصور مش مدعومة وهي اتقرت", NO_ROUTE_IMAGE not in joined(texts), texts)
chk("صورة: الملف اتقرا محليًا والكلاسيفاير اتبعت بالنص من غير الملف",
    SEEN and SEEN[-1]["media"] is None and "نص الصورة" in SEEN[-1]["text"], SEEN)

# ------------------------------------------------------------------ 2) فويس: مفيش قراءة محلية => الحقيقة
bot.get_file = lambda msg: (None, None)
bot.media_of = lambda msg: ("audio/ogg", "/tmp/does-not-exist.ogg")
SEEN.clear()
texts = say("فرغلي الرسالة الصوتية دي", {"voice": {"file_id": "v1", "mime_type": "audio/ogg"}})
chk("فويس: مفيش «تأخير» للأبد", DELAY not in joined(texts), texts)
chk("فويس: العميل عرف الحقيقة", NO_ROUTE_OTHER in joined(texts), texts)

# ------------------------------------------------------------------ 3) نص عادي: زي ما هو
bot.get_file, bot.media_of = real_get_file, real_media_of
SEEN.clear()
texts = say("عايز أعرف أسعار الترجمة")
chk("نص عادي: الكلاسيفاير اتبعت من غير ملف", SEEN and SEEN[-1]["media"] is None, SEEN)

# ------------------------------------------------------------------ 4) الحقيقة موجودة في الكود: المسار ده مكانش بيوصل للـNoRoute
import inspect
src = inspect.getsource(bot.handle)
chk("handle بيمسك NoRouteError قبل LLMError",
    src.index("llm.NoRouteError") < src.index("except llm.LLMError"), src[-800:])

bot.get_file, bot.media_of = real_get_file, real_media_of
print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
