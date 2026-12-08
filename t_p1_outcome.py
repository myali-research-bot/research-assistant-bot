# -*- coding: utf-8 -*-
"""الترجمة والتفريغ: الشغل بيوصل => الحجز بيتسدد، ومفيش رسالة «ماخلصش» كذب.

What this suite protects:
  • do_translate (text path) and do_transcribe (audio, and a photo whose text is delivered) are builders that run
    inside _exec_item. _exec_item settles the hold only when CU.OUTCOME says the result was delivered, so a builder
    that never sets it gets the customer "the request did not finish, nothing was charged" AFTER the work arrived.
  • The paid flow is driven for real: the same _exec_item, the same builders, a fake hold. What is asserted is the
    settle/release call and the words the customer sees.
  • A failed delivery still must NOT charge: the fix must not turn a failure into a charge.
"""
import os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp())

import bot, commerce_ui as CU, llm

OWNER = bot.OWNER
PAID = ("m", 42, 12, "hold-1")          # kind, account, points, hold id
NOT_CHARGED = "ماخلصش"

SENT = []
def tg(method, **kw):
    SENT.append((method, kw))
    return {"ok": True, "result": {"message_id": len(SENT)}}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False
# التاريخ والتقييم والتخزين مش موضوع السويت: بيتستبدلوا عشان السويت تفضل سريعة ومحلّية بالكامل
bot.hist_begin = lambda cid: None
bot.hist_commit = lambda *a, **k: None
bot.tr_save = lambda cid, text: None
bot.tr_buttons = lambda cid, tid: None
bot.rate_ask = lambda cid, kind: None
bot._note_bot = lambda cid, text: None

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:500])
    if not cond:
        sys.exit(1)

def texts():
    out = []
    for method, kw in SENT:
        if method in ("sendMessage", "editMessageText") and kw.get("text"):
            out.append(kw["text"])
    return out

def run(fn, spec):
    """Run one paid request through the real queue step; returns the settle/release decisions it made."""
    calls = []
    real_finish, real_before = CU.finish, CU.before
    CU.finish = lambda cid, paid, ok: calls.append(bool(ok))
    CU.before = lambda cid, paid: True
    try:
        bot._exec_item(OWNER, {"fn": fn, "spec": spec, "label": "طلب", "_paid": spec.get("_paid")})
    finally:
        CU.finish, CU.before = real_finish, real_before
    return calls

# ------------------------------------------------------------------ 1) ترجمة نص: وصلت => اتخصمت
SENT.clear()
real_ask = llm.ask
llm.ask = lambda prompt, **kw: "This is the translated text."
try:
    calls = run("translate", {"_paid": PAID, "text": "مرحبا بكم في الامتحان", "msg": {}})
finally:
    llm.ask = real_ask
chk("ترجمة: الحجز اتسدد (finish بـTrue)", calls == [True], calls)
chk("ترجمة: مفيش release", calls.count(False) == 0, calls)
chk("ترجمة: العميل شاف النص المترجم", any("translated text" in t for t in texts()), texts())
chk("ترجمة: مفيش رسالة «ماخلصش»", not any(NOT_CHARGED in t for t in texts()), texts())

# ------------------------------------------------------------------ 2) تفريغ صوت: وصل => اتخصمت
SENT.clear()
real_media_of = bot.media_of
real_transcribe = bot._transcribe_audio
bot.media_of = lambda msg: ("audio/ogg", os.path.join(tempfile.gettempdir(), "fake.ogg"))

def fake_transcribe(cid, raw, mime, prog=None):
    bot._TRALL[cid] = ["النص المفرغ كامل"]
    return 2
bot._transcribe_audio = fake_transcribe
try:
    calls = run("transcribe", {"_paid": PAID, "msg": {"voice": {"file_id": "f", "mime_type": "audio/ogg"}}})
finally:
    bot.media_of = real_media_of
    bot._transcribe_audio = real_transcribe
    bot._TRALL.pop(OWNER, None)
chk("تفريغ صوت: الحجز اتسدد (finish بـTrue)", calls == [True], calls)
chk("تفريغ صوت: مفيش release", calls.count(False) == 0, calls)
chk("تفريغ صوت: مفيش رسالة «ماخلصش»", not any(NOT_CHARGED in t for t in texts()), texts())

# ------------------------------------------------------------------ 3) صورة اتقرت ونصها اتبعت => اتخصمت
SENT.clear()
def fake_transcribe_zero(cid, raw, mime, prog=None):
    return 0
class _Doc:
    def get(self, k, d=None):
        return {"blocks": [{"t": "نص الصورة"}]}.get(k, d)
bot.media_of = lambda msg: ("image/jpeg", os.path.join(tempfile.gettempdir(), "fake.jpg"))
bot._transcribe_audio = fake_transcribe_zero
real_ocr = getattr(bot, "ocr_layout", None)
sys.modules.setdefault("ocr_layout", type(sys)("ocr_layout"))
sys.modules["ocr_layout"].extract = lambda path, mime: _Doc()
sys.modules["ocr_layout"].to_text = lambda doc, handwriting_marks=True: "نص الصورة"
sys.modules["ocr_layout"].reading_notes = lambda doc: []
sys.modules["ocr_layout"].parse_doc = lambda text: _Doc()
try:
    calls = run("transcribe", {"_paid": PAID, "msg": {"photo": [{"file_id": "p"}]}})
finally:
    bot.media_of = real_media_of
    bot._transcribe_audio = real_transcribe
chk("صورة: الحجز اتسدد لأن النتيجة اتقرت ووصلت", calls == [True], calls)
chk("صورة: مفيش رسالة «ماخلصش»", not any(NOT_CHARGED in t for t in texts()), texts())

# ------------------------------------------------------------------ 4) فشل حقيقي: مفيش خصم
SENT.clear()
def boom(prompt, **kw):
    raise llm.LLMError("no capacity")
llm.ask = boom
try:
    calls = run("translate", {"_paid": PAID, "text": "مرحبا", "msg": {}})
finally:
    llm.ask = real_ask
chk("ترجمة فشلت: مفيش خصم", calls == [False], calls)
chk("ترجمة فشلت: العميل اتعذر", any("تأخير" in t for t in texts()), texts())

SENT.clear()
bot.media_of = lambda msg: ("audio/ogg", os.path.join(tempfile.gettempdir(), "fake.ogg"))
bot._transcribe_audio = lambda cid, raw, mime, prog=None: 0
try:
    calls = run("transcribe", {"_paid": PAID, "msg": {"voice": {"file_id": "f", "mime_type": "audio/ogg"}}})
finally:
    bot.media_of = real_media_of
    bot._transcribe_audio = real_transcribe
chk("تفريغ فاضي: مفيش خصم", calls == [False], calls)

# ------------------------------------------------------------------ 5) من غير دفع: مفيش أي نداء تسوية
SENT.clear()
llm.ask = lambda prompt, **kw: "نص مترجم"
try:
    calls = run("translate", {"text": "مرحبا", "msg": {}})
finally:
    llm.ask = real_ask
chk("طلب مجاني: مفيش تسوية ولا خصم", calls == [], calls)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)   # watchdog threads are not daemon: exit without waiting for them
