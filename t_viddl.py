# -*- coding: utf-8 -*-
"""خدمة تحميل الفيديو جوه البوت الأكاديمي: مخفية عن العملاء، وشغالة لصاحب الحساب بس.

What this suite protects:
  • Nobody but the owner can see or reach the download service: no button in a customer's keyboard, a typed copy of the
    button does nothing, and calling the handler directly lands in the menu instead of downloading.
  • The service reuses the tested logic in video_bot/ (it delegates to that media module, it does not re-implement it).
  • A file over Telegram's limit is one honest message with the real size: no cutting, no compressing, no 2 GB promise.
  • After a result the session stays open for the next link, and the downloaded files are cleaned up.
"""
import os, sys, tempfile, types

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, viddl

bot.RL_MAX = 10 ** 9
OWNER, OTHER = bot.OWNER, bot.OWNER + 7

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False
bot.CU.gate = lambda cid, fn, spec, label: False

def last_text(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid):
            return k.get("text", "")
    return ""

def flat(rows):
    return [x for row in rows for x in row]

def reset():
    OUT.clear(); bot.state.clear()

# ------------------------------------------------------------------ 1) مخفية عن العملاء
reset()
owner_keys = flat(bot._kb_rows(OWNER))
other_keys = flat(bot._kb_rows(OTHER))
chk("زر التحميل موجود في كيبورد صاحب الحساب", "🎬 تحميل فيديو" in owner_keys, owner_keys)
chk("زر التحميل مش موجود في كيبورد أي حد تاني", "🎬 تحميل فيديو" not in other_keys, other_keys)
chk("إصدار الكيبورد اتغيّر عشان يتبعت لصاحب الحساب مرة واحدة", bot._kb_ver(OWNER) != bot._kb_ver(OTHER),
    (bot._kb_ver(OWNER), bot._kb_ver(OTHER)))

reset()
pressed = bot.kb_press(OTHER, "🎬 تحميل فيديو")
chk("لو حد تاني كتب اسم الزر بإيده: مفيش حاجة بتحصل", pressed is False, pressed)
chk("ولو حد تاني كتبه: مفيش جلسة اتفتحت", OTHER not in bot.state, bot.state.get(OTHER))
chk("ولو حد تاني كتبه: مفيش أي رسالة اتبعتت", OUT == [], OUT[:2])

reset()
bot.viddl_step(OTHER, "https://www.tiktok.com/@x/video/123")
chk("ولو حد تاني نادى الهاندلر مباشرة: بيرجع للقائمة ومش بينزّل", bot.state.get(OTHER) is None and OUT, OUT[:2])
chk("ومفيش كلمة تنزيل في الرد", "بنزّل" not in last_text(OTHER), last_text(OTHER))

# ------------------------------------------------------------------ 2) صاحب الحساب: الشاشة
reset()
chk("صاحب الحساب: الزر بيفتح الخدمة", bot.kb_press(OWNER, "🎬 تحميل فيديو") is True)
chk("والجلسة بقت مستنية لينك", (bot.state.get(OWNER) or {}).get("await") == "other:viddl", bot.state.get(OWNER))
screen = last_text(OWNER)
chk("الشاشة بتقول إن الحد ٥٠ ميجا", "٥٠" in screen, screen)
chk("الشاشة بتقول إن مفيش قص ولا ضغط", "من غير" in screen, screen)

# ------------------------------------------------------------------ 3) من غير لينك
reset()
bot.state[OWNER] = {"await": "other:viddl", "job": {}}
bot.viddl_step(OWNER, "عايز أنزل فيديو")
chk("نص من غير لينك: بيطلب اللينك ومش بيحاول ينزّل", "http" in last_text(OWNER), last_text(OWNER))

# ------------------------------------------------------------------ 4) اللينك والمنصة
chk("بينزّل اللينك من جوه كلام عربي",
    viddl.find_url("خد ده https://www.tiktok.com/@u/video/42 وفيه كلام تاني") == "https://www.tiktok.com/@u/video/42",
    viddl.find_url("خد ده https://www.tiktok.com/@u/video/42 وفيه كلام تاني"))
chk("بيعرف المنصة", viddl.platform_name("https://www.tiktok.com/@u/video/42") != "",
    viddl.platform_name("https://www.tiktok.com/@u/video/42"))

# ------------------------------------------------------------------ 5) بينادي منطق video_bot مش بيكرره
called = {}
fake = types.SimpleNamespace()
class _TooLarge(Exception):
    def __init__(self, size, limit):
        self.size = size; self.limit = limit
class _MediaError(Exception):
    def __init__(self, msg):
        self.user_message = msg
fake.TooLarge = _TooLarge; fake.MediaError = _MediaError
def fake_download(url, settings, mode="auto"):
    called["url"] = url; called["max"] = settings.max_bytes
    return [types.SimpleNamespace(path="/tmp/x.mp4", kind="video", title="t", platform="تيك توك", size=10, caption=lambda: "cap")]
fake.download = fake_download
saved = sys.modules.get("media"); sys.modules["media"] = fake
try:
    items = viddl.fetch("https://www.tiktok.com/@u/video/42")
finally:
    if saved is not None: sys.modules["media"] = saved
    else: sys.modules.pop("media", None)
chk("الخدمة بتنادي media.download من video_bot (مفيش منطق مكرر)", called.get("url", "").endswith("/video/42"), called)
chk("وبتحط الحد ٤٩ ميجا قبل تيليجرام", called.get("max") == viddl.LIMIT_MB * 1024 * 1024, called.get("max"))
chk("وبترجع العناصر زي ما هي", len(items) == 1 and items[0].kind == "video", items)

# ------------------------------------------------------------------ 6) أكبر من الحد: رسالة بالحجم
def raise_big(url, settings, mode="auto"):
    raise _TooLarge(120 * 1048576, 49 * 1048576)
fake.download = raise_big
sys.modules["media"] = fake
try:
    try:
        viddl.fetch("https://youtu.be/abc")
        chk("الملف الكبير لازم يوقف", False)
    except viddl.TooBig as e:
        msg = e.user_message
        chk("الملف الكبير: رسالة فيها الحجم الحقيقي", "120.0" in msg, msg)
        chk("وفيها الحد المسموح", "49.0" in msg, msg)
        chk("وفيها إن مفيش قص ولا ضغط", "مش بقص ولا بضغط" in msg, msg)
        chk("ومفيش وعد بـ٢ جيجا", "2000" not in msg and "٢٠٠٠" not in msg, msg)
finally:
    if saved is not None: sys.modules["media"] = saved
    else: sys.modules.pop("media", None)

# ------------------------------------------------------------------ 7) فشل التنزيل: رسالة مفهومة
reset()
def boom(url):
    raise viddl.ViddlError("الموقع ده مش راضي يديني الملف.")
orig_fetch = viddl.fetch; viddl.fetch = boom
try:
    bot.state[OWNER] = {"await": "other:viddl", "job": {}}
    bot.viddl_step(OWNER, "https://youtu.be/abc")
finally:
    viddl.fetch = orig_fetch
chk("فشل التنزيل: بيوصل للمستخدم بالعربي", "مش راضي" in last_text(OWNER), last_text(OWNER))
chk("والجلسة فضلت مفتوحة للينك تاني", (bot.state.get(OWNER) or {}).get("await") == "other:viddl", bot.state.get(OWNER))

# ------------------------------------------------------------------ 8) نجاح: الإرسال والتنضيف
reset()
tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False); tmp.write(b"x" * 32); tmp.close()
sent = []
orig_send = viddl.send_media
viddl.send_media = lambda api, cid, path, kind, cap="", **k: sent.append((str(cid), str(kind), os.path.basename(path), cap)) or True
def ok_fetch(url):
    return [types.SimpleNamespace(path=tmp.name, kind="video", title="فيديو", platform="يوتيوب", size=32,
                                  caption=lambda: "فيديو · من يوتيوب · 0.0 ميجا")]
viddl.fetch = ok_fetch
try:
    bot.state[OWNER] = {"await": "other:viddl", "job": {}}
    bot.viddl_step(OWNER, "https://youtu.be/abc")
finally:
    viddl.fetch = orig_fetch; viddl.send_media = orig_send
chk("نجاح: الفيديو اتبعت بنوعه", sent and sent[0][1] == "video" and sent[0][0] == str(OWNER), sent)
chk("نجاح: الكابشن فيه المنصة والحجم", "يوتيوب" in (sent[0][3] if sent else ""), sent)
chk("نجاح: الملف اتمسح بعد الإرسال", not os.path.exists(tmp.name), tmp.name)
chk("نجاح: الجلسة فضلت مفتوحة", (bot.state.get(OWNER) or {}).get("await") == "other:viddl", bot.state.get(OWNER))
chk("نجاح: بيسأله لو عايز ينزّل تاني", "تاني" in last_text(OWNER), last_text(OWNER))

# ------------------------------------------------------------------ 9) لو تيليجرام رفض النوع: مستند
reset()
tmp2 = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False); tmp2.write(b"y" * 16); tmp2.close()
files = []
bot.sendfile = lambda cid, path, cap="": files.append((cid, os.path.basename(path), cap)) or True
viddl.send_media = lambda *a, **k: False
def ok_fetch2(url):
    return [types.SimpleNamespace(path=tmp2.name, kind="video", title="فيديو", platform="يوتيوب", size=16,
                                  caption=lambda: "cap")]
viddl.fetch = ok_fetch2
try:
    bot.state[OWNER] = {"await": "other:viddl", "job": {}}
    bot.viddl_step(OWNER, "https://youtu.be/abc")
finally:
    viddl.fetch = orig_fetch; viddl.send_media = orig_send
chk("لو تيليجرام رفض sendVideo: بيبعته مستند", files and files[0][0] == OWNER, files)

# ------------------------------------------------------------------ 10) الجلسة بتتقفل صح
chk("الجلسة دي في قايمة الجلسات اللي مش بتتعاد", "other:viddl" in bot._SKIP_PREFIX, bot._SKIP_PREFIX)

print()
print("checks: %d, failed: 0" % n)
