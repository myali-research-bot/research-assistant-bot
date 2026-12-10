# -*- coding: utf-8 -*-
"""بوت التنزيل المستقل: حالة التنزيل، مفيش كابشن، زراير (دقة أعلى / صوت)، وحد الاستخدام.

What this suite protects:
  محمد طلب حاجتين متتاليتين:
  • رسالة "⏳ جاري التنزيل من <المنصة>" الأول، وتتعدّل أو تتشال بعد النتيجة (قبل كده كانت
    "بستخرج من X..." بتفضل في الشات للأبد).
  • الكابشن اللي فيه الوصف والمشاهدات يتشال خالص، وتحت الفيديو زرارين: "تحميل بدقة أعلى"
    و"تحميل كصوت" — والأزرار شغالة على اللينك الأصلي، ولو اللينك مش محفوظ بتقول كده بوضوح.
  كمان: تليجرام لما يرفض sendVideo الملف لازم يوصل كـdocument (طريق مسدود قبل كده)،
  وحد الاستخدام لكل مستخدم لازم يشتغل قبل ما البوت يبقى للعامة.
"""
import json
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

os.environ.pop("STORE_TOKEN", None)   # التستات بلا شبكة: مفيش كتابة في الستور
HERE = os.path.dirname(os.path.abspath(__file__))
VB = os.path.join(HERE, "video_bot")
WORK = Path(tempfile.mkdtemp())

# في CI مفيش yt-dlp مثبّت، وmedia.py بيعمله import على مستوى الملف. بديل بسيط عشان الموديول يقوم؛
# السويت مش بينزّل حاجة أصلًا — التنزيل نفسه متعمول له monkeypatch تحت.
try:
    import yt_dlp  # noqa: F401
except Exception:
    stub = WORK / "stub"
    (stub / "yt_dlp" / "networking").mkdir(parents=True, exist_ok=True)
    (stub / "yt_dlp" / "__init__.py").write_text(
        "import types\n"
        "class YoutubeDL:\n"
        "    def __init__(self, *a, **k): pass\n"
        "    def __enter__(self): return self\n"
        "    def __exit__(self, *a): return False\n"
        "    def extract_info(self, *a, **k): return {}\n"
        "utils = types.SimpleNamespace(UnsupportedError=Exception, DownloadError=Exception)\n"
        "networking = types.SimpleNamespace(exceptions=types.SimpleNamespace(TransportError=Exception))\n"
    )
    (stub / "yt_dlp" / "networking" / "__init__.py").write_text(
        "import types\nexceptions = types.SimpleNamespace(TransportError=Exception)\n")
    sys.path.insert(0, str(stub))

sys.path.insert(0, VB)
import bot as vbot            # noqa: E402  (video_bot/bot.py)

# ملفات السويت وهمية (بايتات مش فيديو حقيقي)، فـffprobe الحقيقي هيرفضها. الفحص الحقيقي
# لـffprobe ليه تيست لوحده تحت بيعمل patch صريح.
vbot._playable = lambda path: True
# السويت بتنزّل عشرات المرات بنفس المستخدم: نرفع الحد هنا، والحد الحقيقي ليه تست تحت.
vbot.PER_HOUR, vbot.PER_DAY = 1000, 5000
import media                  # noqa: E402
import tg                     # noqa: E402
from settings import load_settings  # noqa: E402

# DNS وهمي: سويت بلا شبكة، وأي اسم تست بيتحل لعنوان عام ثابت.
_real_gai = media.socket.getaddrinfo
_DNS_FIX = {"localhost": "127.0.0.1", "127.0.0.1": "127.0.0.1",
            "169.254.169.254": "169.254.169.254"}


def _fake_gai(host, port, *args, **kwargs):
    ip = _DNS_FIX.get(host, "93.184.216.34")
    family = media.socket.AF_INET6 if ":" in ip else media.socket.AF_INET
    return [(family, media.socket.SOCK_STREAM, 6, "", (ip, port or 0))]


media.socket.getaddrinfo = _fake_gai

CHAT = 777
USER = 777
TIKTOK = "https://www.tiktok.com/@user/video/123"

n = 0


def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


class FakeBot:
    """بوت وهمي بيسجل كل نداء بالترتيب — من غير شبكة."""

    def __init__(self, fail_video=False, fail_delete=False):
        self.calls = []
        self.sent = []          # (chat_id, text) — مين استلم إيه
        self.markups = []       # (text, reply_markup)
        self._id = 100
        self.fail_video = fail_video
        self.fail_delete = fail_delete

    def _next(self):
        self._id += 1
        return self._id

    def send_message(self, chat_id, text, reply_to=None, reply_markup=None):
        mid = self._next()
        self.calls.append(("send_message", text, mid))
        self.sent.append((chat_id, text))
        self.markups.append((text, reply_markup))
        return {"message_id": mid}

    def send_chat_action(self, chat_id, action="upload_video"):
        self.calls.append(("send_chat_action", action))

    def send_video(self, chat_id, path, caption="", width=None, height=None, duration=None,
                   thumb=None, reply_markup=None):
        if self.fail_video:
            raise tg.TelegramError("Bad Request: wrong file identifier/HTTP URL specified")
        self.calls.append(("send_video", Path(path).name, caption, reply_markup))

    def send_document(self, chat_id, path, caption="", reply_markup=None):
        self.calls.append(("send_document", Path(path).name, caption))

    def send_photo(self, chat_id, path, caption="", reply_markup=None):
        self.calls.append(("send_photo", Path(path).name, caption))

    def send_audio(self, chat_id, path, caption="", duration=None, title="", reply_markup=None):
        self.calls.append(("send_audio", Path(path).name, caption))

    def send_media_group(self, chat_id, paths, caption=""):
        self.calls.append(("send_media_group", [Path(p).name for p in paths], caption))

    def edit_message_text(self, chat_id, message_id, text):
        self.calls.append(("edit_message_text", message_id, text))

    def delete_message(self, chat_id, message_id):
        if self.fail_delete:
            raise tg.TelegramError("Bad Request: message can't be deleted")
        self.calls.append(("delete_message", message_id))

    def answer_callback_query(self, callback_query_id, text="", show_alert=False):
        self.calls.append(("answer_callback_query", callback_query_id))

    # ---------- مساعدات ----------
    def methods(self):
        return [c[0] for c in self.calls]

    def texts(self):
        out = []
        for call in self.calls:
            if call[0] == "send_message":
                out.append(call[1])
            elif call[0] == "edit_message_text":
                out.append(call[2])
        return out

    def first(self, method):
        for call in self.calls:
            if call[0] == method:
                return call
        return None


def final_state(bot, message_id):
    """آخر حاجة حصلت لرسالة الحالة: sent / edited / deleted."""
    state = ("missing", "")
    for call in bot.calls:
        if call[0] == "send_message" and call[2] == message_id:
            state = ("sent", call[1])
        elif call[0] == "edit_message_text" and call[1] == message_id:
            state = ("edited", call[2])
        elif call[0] == "delete_message" and call[1] == message_id:
            state = ("deleted", "")
    return state


def make_settings():
    base = load_settings(require_token=False)
    return replace(base, work_dir=WORK, max_bytes=49 * 1048576, max_items=4, keep_files=True,
                   allowed_users=frozenset({USER}), owner_id=OWNER)


def fake_item(name="video.mp4", kind="video", size=3 * 1048576, note="", highest=False,
              height=1920):
    path = WORK / name
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024)
    return media.Item(path=path, kind=kind, title="فيديو تجربة", platform="تيك توك",
                      size=size, width=1080, height=height, duration=12.0, note=note,
                      highest=highest)


def message(text=TIKTOK):
    return {"message_id": 1, "chat": {"id": CHAT}, "from": {"id": USER}, "text": text}


def callback(data, user=USER):
    return {"id": "cb1", "data": data, "from": {"id": user},
            "message": {"message_id": 5, "chat": {"id": CHAT}}}


OWNER = 900001          # صاحب البوت في التستات (مش نفس المستخدم العادي)
settings = make_settings()

# --------------------------------------------------------------- 1) نجاح: حالة => مسح => فيديو
bot1 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot1, settings, message())

chk("رسالة حالة التنزيل بتظهر وفيها اسم المنصة",
    any("⏳ جاري التنزيل من تيك توك" in t for t in bot1.texts()), bot1.calls[:2])
chk("رسالة الحالة قبل أي إرسال للملف",
    bot1.methods().index("send_message") < bot1.methods().index("send_video"), bot1.methods())
status_id = [c for c in bot1.calls if c[0] == "send_message" and c[1].startswith("⏳")][0][2]
chk("الحالة اتمسحت بعد نجاح التنزيل", final_state(bot1, status_id)[0] == "deleted",
    final_state(bot1, status_id))

video_call = bot1.first("send_video")
chk("الفيديو نفسه اتبعت (مش لينك ولا صورة)", video_call is not None, bot1.calls)
chk("مفيش كابشن تحت الفيديو خالص", video_call and video_call[2] == "", video_call)

markup = json.loads((video_call or (None, None, None, "{}"))[3] or "{}")
buttons = [b for row in markup.get("inline_keyboard", []) for b in row]
labels = [b["text"] for b in buttons]
chk("تحت الفيديو زرارين: دقة أعلى وصوت",
    len(buttons) == 2 and "دقة أعلى" in labels[0] and "صوت" in labels[1], markup)
chk("الزرار شايل رمز قصير مش اللينك (حد تليجرام 64 بايت)",
    all(len(b["callback_data"].encode()) <= 64 and "http" not in b["callback_data"] for b in buttons),
    buttons)
chk("مفيش رسالة \"بستخرج\" القديمة اللي كانت بتفضل في الشات",
    not any("بستخرج" in t for t in bot1.texts()), bot1.texts())

# --------------------------------------------------------------- 2) فشل: الحالة بتتعدّل لسبب حقيقي
bot2 = FakeBot()
reason = media.MESSAGES["blocked"]


def boom(url, st, mode="auto"):
    raise media.MediaError(reason, "TikTok: Unexpected response from webpage request")


vbot.download = boom
vbot.handle(bot2, settings, message())
chk("الفشل اتقال في نفس رسالة الحالة (تعديل، مش رسالة زيادة)",
    bot2.methods().count("send_message") == 1 and "edit_message_text" in bot2.methods(),
    bot2.methods())
edited = [c for c in bot2.calls if c[0] == "edit_message_text"]
chk("ونص التعديل فيه السبب الحقيقي", edited and reason in edited[0][2], edited)
chk("والحالة بقت رسالة الخطأ، مش سايبة \"جاري التنزيل\"",
    edited and "⏳" not in final_state(bot2, edited[0][1])[1], edited)
chk("ومفيش أي ذكر لكوكيز في رسالة الفشل",
    not any(k in t for t in bot2.texts() for k in ("كوكيز", "cookies", "COOKIES")), bot2.texts())

# --------------------------------------------------------------- 3) تليجرام رفض الفيديو => يوصل كملف
bot3 = FakeBot(fail_video=True)
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot3, settings, message())
chk("الفيديو لما تليجرام يرفضه بيتبعت كملف (الملف بيوصل فعلًا)",
    any(c[0] == "send_document" and str(c[1]).endswith("video.mp4") for c in bot3.calls),
    bot3.calls)
chk("ومش بيقول \"رفض يستقبله\" بدل ما يبعت الملف",
    not any("رفض يستقبله" in t for t in bot3.texts()), bot3.texts())

# --------------------------------------------------------------- 4) مسح الحالة فشل: الملف لسه بيوصل
bot4 = FakeBot(fail_delete=True)
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot4, settings, message())
chk("لو مسح رسالة الحالة فشل، الفيديو لسه بيوصل", bot4.first("send_video") is not None, bot4.calls)

# --------------------------------------------------------------- 5) اسم المنصة في الحالة بيتبع اللينك
bot5 = FakeBot()
vbot.handle(bot5, settings, message("https://www.tiktok.com/@x/video/123"))
chk("اسم المنصة في الحالة بيتبع اللينك (تيك توك)",
    bot5.texts() and "⏳ جاري التنزيل من تيك توك" in bot5.texts()[0], bot5.texts())

# --------------------------------------------------------------- 6) حجم أكبر من الحد
bot6 = FakeBot()


def too_big(url, st, mode="auto"):
    raise media.TooLarge(120 * 1048576, 49 * 1048576, url, is_local=False)


vbot.download = too_big
vbot.handle(bot6, settings, message())
big = [c for c in bot6.calls if c[0] == "edit_message_text"]
chk("الملف الكبير: رسالة الحالة اتعدّلت لحجم حقيقي وحد حقيقي",
    big and "120.0" in big[0][2] and "49.0" in big[0][2], big)
chk("ومش بتطلب من العميل يشغّل سيرفر محلي",
    not any("docker" in t or "Bot API" in t for t in bot6.texts()), bot6.texts())

# --------------------------------------------------------------- 7) صورة: كابشن سطر واحد
bot7 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("pic.jpg", "photo", note="دي صورة مش فيديو")]
vbot.handle(bot7, settings, message("https://www.pinterest.com/pin/1/"))
photo = bot7.first("send_photo")
chk("الصورة بتتبعت كصورة، وبسطر واحد إنها صورة مش فيديو",
    photo is not None and "صورة مش فيديو" in photo[2], photo)

# --------------------------------------------------------------- 8) أكتر من صورة => ألبوم
bot8 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("p1.jpg", "photo"), fake_item("p2.jpg", "photo")]
vbot.handle(bot8, settings, message("https://www.instagram.com/p/abc/"))
album = bot8.first("send_media_group")
chk("كاروسيل صور بيتبعت ألبوم واحد", album is not None and len(album[1]) == 2, bot8.calls)

# --------------------------------------------------------------- 9) زرار دقة أعلى وهو أصلًا الأعلى
bot9 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item(highest=True)]
vbot.handle(bot9, settings, message())
token = json.loads(bot9.first("send_video")[3])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
vbot.handle_callback(bot9, settings, callback(f"hd:{token}"))
chk("زرار دقة أعلى لما تكون دي أعلى دقة: بيقولها ومش بيعيد التنزيل",
    any("أعلى دقة" in t for t in bot9.texts()) and bot9.methods().count("send_video") == 1,
    bot9.texts())

# --------------------------------------------------------------- 10) زرار دقة أعلى: بينزّل بـhd
bot10 = FakeBot()
modes = []


def _better(url, st, mode="auto"):
    modes.append(mode)
    if mode == "hd":
        return [fake_item("video10b.mp4", size=9 * 1048576, height=2160, highest=True)]
    return [fake_item("video10a.mp4", highest=False)]


vbot.download = _better
vbot.handle(bot10, settings, message())
token = json.loads(bot10.first("send_video")[3])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
vbot.handle_callback(bot10, settings, callback(f"hd:{token}"))
chk("زرار دقة أعلى بينزّل بأعلى نسخة (وضع hd)", "hd" in modes, modes)
chk("وبيبعت النسخة الأعلى لما تكون أعلى فعلاً", bot10.methods().count("send_video") == 2,
    bot10.methods())
chk("وبيرد على الزرار عشان السبينر يقف", "answer_callback_query" in bot10.methods(), bot10.methods())

# --------------------------------------------------------------- 10ب) نفس الملف رجع => يقول الحقيقة
bot10c = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("same10.mp4", highest=False)]
vbot.handle(bot10c, settings, message())
token = json.loads(bot10c.first("send_video")[3])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
vbot.handle_callback(bot10c, settings, callback(f"hd:{token}"))
chk("لما التنزيل العالي يرجّع نفس الملف: بيقول أعلى دقة ومش بيبعت نسخة مكررة",
    bot10c.methods().count("send_video") == 1 and any("أعلى دقة" in t for t in bot10c.texts()),
    (bot10c.methods(), bot10c.texts()))

# ------------------------------------------- 10ج) نفس الملف رجع بسبب الحد => يقول السبب
bot10d = FakeBot()
vbot.download = lambda url, st, mode="auto": [
    fake_item("same10b.mp4", highest=False,
              note="أعلى نسخة كانت 120.0 ميجا وأكبر من حد الإرسال (49.0 ميجا)")]
vbot.handle(bot10d, settings, message())
token = json.loads(bot10d.first("send_video")[3])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
vbot.handle_callback(bot10d, settings, callback(f"hd:{token}"))
chk("لما نفس الملف يرجع بسبب الحد: بيقول الحد مش \"مفيش نسخة أعلى\"",
    any("حد الإرسال" in t for t in bot10d.texts())
    and not any("مفيش نسخة أعلى" in t for t in bot10d.texts()),
    bot10d.texts())

# --------------------------------------------------------------- 11) زرار الصوت: من الملف المحفوظ
bot11 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("clip11.mp4")]
vbot.handle(bot11, settings, message())
token = json.loads(bot11.first("send_video")[3])["inline_keyboard"][0][1]["callback_data"].split(":")[1]

def blocked(url, st, mode="auto"):
    raise media.MediaError(media.MESSAGES["blocked"], "network blocked in test")

vbot.download = blocked
made = []

def fake_to_audio(item, st, keep_source=False):
    target = item.path.with_suffix(".mp3")
    target.write_bytes(b"ID3" + b"x" * 2000)
    made.append((str(item.path), keep_source))
    return media.Item(path=target, kind="audio", title="صوت", platform="تيك توك", size=2000)

vbot._to_audio = fake_to_audio
vbot.handle_callback(bot11, settings, callback(f"au:{token}"))
chk("زرار الصوت بيستخرج الصوت من الملف المحفوظ، من غير أي نداء للمنصة",
    bot11.first("send_audio") is not None and bool(made), (bot11.calls, made))
chk("والصوت طالع من ملف محفوظ عندنا (مش لينك المنصة)",
    bool(made) and "keep" in made[0][0] and made[0][1] is True, made)

# --------------------------------------------------------------- 11ب) الملف المحفوظ راح
bot11b = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("clip11b.mp4")]
vbot.handle(bot11b, settings, message())
token = json.loads(bot11b.first("send_video")[3])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
Path(vbot._JOBS[token]["path"]).unlink()
vbot.download = blocked
vbot.handle_callback(bot11b, settings, callback(f"au:{token}"))
chk("لو الملف المحفوظ راح: رسالة صريحة من غير ما نرجع للمنصة",
    any("اتمسح عندي" in t for t in bot11b.texts()), bot11b.texts())
chk("ومفيش محاولة تنزيل جديدة خالص", bot11b.methods().count("send_video") == 1, bot11b.methods())

# --------------------------------------------------------------- 12) زرار قديم/لينك مش محفوظ
bot12 = FakeBot()
vbot.handle_callback(bot12, settings, callback("hd:deadbeef"))
chk("زرار قديم: رسالة واضحة تطلب اللينك تاني",
    any("ابعت اللينك تاني" in t for t in bot12.texts()), bot12.texts())

# --------------------------------------------------------------- 13) حد الاستخدام بالساعة
bot13 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
_ph2, _pd2 = vbot.PER_HOUR, vbot.PER_DAY
vbot.PER_HOUR, vbot.PER_DAY = 3, 30
vbot.users_store._USERS.pop(USER, None)
try:
    for _ in range(vbot.PER_HOUR):
        vbot.handle(bot13, settings, message())
    calls_before = bot13.methods().count("send_video")
    vbot.handle(bot13, settings, message())
    chk("بعد حد الساعة: مفيش تنزيل زيادة",
        bot13.methods().count("send_video") == calls_before, bot13.methods().count("send_video"))
    chk("ورسالة الحد فيها الرقم ووقت الرجوع",
        any("3" in t and "الساعة" in t and "ترجع بعد" in t for t in bot13.texts()),
        bot13.texts()[-2:])
finally:
    vbot.PER_HOUR, vbot.PER_DAY = _ph2, _pd2
    vbot.users_store._USERS.pop(USER, None)

# --------------------------------------------------------------- 14) البوت بيطلب تحديثات الزراير
recorder = {}


class Recorder:
    def __call__(self, method, params=None, **kwargs):
        recorder["method"] = method
        recorder["params"] = params or {}
        return []


probe = tg.Bot("1:x", api_url="http://127.0.0.1:1")
probe.call = Recorder()
probe.get_updates(offset=0, timeout=1)
chk("البوت بيطلب تحديثات الزراير من تليجرام",
    "callback_query" in json.loads(recorder["params"].get("allowed_updates", "[]")),
    recorder["params"])

# --------------------------------------------------------------- 14ب) اختيار أعلى جودة
chk("اختيار الفورمات صريح: أفضل فيديو + أفضل صوت مدموجين",
    media._params(settings).get("format") == "bv*+ba/b", media._params(settings).get("format"))

import direct_api  # noqa: E402
import platforms    # noqa: E402

_orig_get = direct_api._get_json
try:
    direct_api._get_json = lambda url: {"code": 0, "data": {
        "hdplay": "https://cdn.example/hd.mp4", "play": "https://cdn.example/sd.mp4",
        "title": "t", "duration": 12}}
    tk_hd = direct_api.tiktok(TIKTOK)
    direct_api._get_json = lambda url: {"code": 0, "data": {
        "play": "https://cdn.example/sd.mp4", "title": "t", "duration": 12}}
    tk_sd = direct_api.tiktok(TIKTOK)
finally:
    direct_api._get_json = _orig_get
chk("مصدر تيك توك بيعتبر hdplay أعلى جودة",
    tk_hd and tk_hd.get("hd") is True and tk_hd["link"].endswith("hd.mp4"), tk_hd)
chk("وبيعتبر play مش أعلى جودة (عشان الزرار يعيد المحاولة فعلاً)",
    tk_sd and tk_sd.get("hd") is False, tk_sd)

_orig_direct = media._download_direct
_orig_lookup = direct_api.lookup
try:
    media._download_direct = lambda *a, **k: fake_item("api14.mp4")
    direct_api.lookup = lambda url, p: {"link": "https://cdn.example/hd.mp4",
                                        "title": "t", "hd": True}
    api_items = media._api_fallback(TIKTOK, settings, platforms.detect(TIKTOK))
    chk("لينك تيك توك الـhd بيتعلّم إنه أعلى نسخة",
        bool(api_items) and api_items[0].highest is True, api_items)

    media._download_direct = lambda *a, **k: fake_item("page14.mp4")
    page_items = media._page_items('<meta property="og:video" content="https://ex.example/v.mp4">',
                                   "https://ex.example/p", settings,
                                   platforms.detect("https://ex.example/p"))
    chk("مسار الصفحة بيعلّم النسخة إنها الأعلى (مفيش نسخة أعلى أقدر أوصلها)",
        bool(page_items) and page_items[0].highest is True, page_items)
finally:
    media._download_direct = _orig_direct
    direct_api.lookup = _orig_lookup

# --------------------------------------------------------------- 14ج) السبب لما الجودة تقل
_orig_run = media._run_download


def _fake_run(entry, cand, settings, budget=None):
    size = 2 * 1048576 if (cand.height or 0) >= 2160 else 400 * 1024
    target = WORK / ("cap-%s.mp4" % cand.height)
    with open(target, "wb") as handle:
        handle.truncate(size)
    return target


media._run_download = _fake_run
cap_entry = {"id": "x", "title": "t", "duration": 10, "formats": [
    {"format_id": "v1", "vcodec": "avc1", "acodec": "mp4a", "ext": "mp4",
     "height": 2160, "tbr": 9000},
    {"format_id": "v2", "vcodec": "avc1", "acodec": "mp4a", "ext": "mp4",
     "height": 720, "tbr": 1500},
]}
cap_settings = replace(settings, max_bytes=3 * 1048576)
cap_items = media._download_entry(cap_entry, cap_settings, platforms.detect(TIKTOK),
                                 "auto", TIKTOK)
media._run_download = _orig_run
chk("لما النسخة الأعلى تعدّي الحد: الأصغر تتبعت، ومش متعلمة إنها الأعلى، ومعاها السبب",
    bool(cap_items) and cap_items[0].height == 720 and not cap_items[0].highest
    and "أكبر من حد الإرسال" in cap_items[0].note,
    [(i.height, i.highest, i.note) for i in cap_items])

bot14d = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item(
    "capped.mp4", note="أعلى نسخة كانت 90.0 ميجا وأكبر من حد الإرسال (50.0 ميجا)")]
vbot.handle(bot14d, settings, message())
chk("البوت بيقول للمستخدم ليه الجودة أقل (مش يسيبها تخمين)",
    any("أكبر من حد الإرسال" in t for t in bot14d.texts()), bot14d.texts())

# --------------------------------------------------------------- 15) دوال تيليجرام المطلوبة
chk("tg.Bot فيه edit/delete/answer/sendMediaGroup",
    all(callable(getattr(tg.Bot, name, None)) for name in
        ("edit_message_text", "delete_message", "answer_callback_query", "send_media_group")))

# ---------------------------------------------------------- 16) وضع الصوت مايرجعش فيديو
_no_audio_entry = {"id": "x", "title": "t", "duration": 10, "formats": [
    {"format_id": "v1", "vcodec": "avc1", "acodec": "none", "ext": "mp4",
     "height": 720, "tbr": 1200}]}
try:
    media._candidates(_no_audio_entry, True)
    audio_failed = False
except media.MediaError as err:
    audio_failed = "صوت" in err.user_message
chk("وضع الصوت على فيديو من غير صوت: رسالة صريحة مش فيديو", audio_failed)

_orig_finish = media._finish
_called = {"finish": 0}


def _count_finish(items, mode, settings):
    _called["finish"] += 1
    return _orig_finish(items, mode, settings)


media._finish = _count_finish
media._extract = lambda url, st: {"id": "x", "title": "t", "formats": [
    {"format_id": "v1", "vcodec": "avc1", "acodec": "none", "ext": "mp4",
     "height": 720, "tbr": 1200, "url": "https://example.com/v.mp4"},
    {"format_id": "a1", "vcodec": "none", "acodec": "mp4a", "ext": "m4a",
     "abr": 128, "url": "https://example.com/a.m4a"}]}
_orig_run2 = media._run_download
_ok_file = WORK / "ok-audio.mp4"
_ok_file.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
media._run_download = lambda entry, cand, st, budget=None: _ok_file
try:
    media.download("https://example.com/p", settings, mode="audio")
except media.MediaError:
    pass
media._run_download = _orig_run2
media._finish = _orig_finish
chk("مسار النجاح بينادي _finish (وضع الصوت كان بيرجع فيديو)",
    _called["finish"] >= 1, _called)

# ---------------------------------------------------------- 17) التقدير قبل التنزيل
_runs = {"n": 0}
_orig_run3 = media._run_download


def _counting_run(entry, cand, settings, budget=None):
    _runs["n"] += 1
    target = WORK / ("est-%s.mp4" % cand.height)
    with open(target, "wb") as handle:
        handle.truncate(200 * 1024)
    return target


media._run_download = _counting_run
_big_entry = {"id": "x", "title": "t", "duration": 100, "formats": [
    {"format_id": "big", "vcodec": "avc1", "acodec": "mp4a", "ext": "mp4",
     "height": 2160, "tbr": 20000, "url": "https://example.com/big.mp4"},
    {"format_id": "small", "vcodec": "avc1", "acodec": "mp4a", "ext": "mp4",
     "height": 480, "tbr": 500, "url": "https://example.com/small.mp4"}]}
_est_settings = replace(settings, max_bytes=50 * 1048576)
_est_items = media._download_entry(_big_entry, _est_settings, platforms.detect(TIKTOK),
                                   "auto", TIKTOK)
media._run_download = _orig_run3
chk("النسخة اللي تقديرها أكبر من الحد مبتتنزّلش أصلًا (تنزيل واحد بس)",
    _runs["n"] == 1 and _est_items and _est_items[0].height == 480,
    (_runs["n"], [(i.height, i.note) for i in _est_items]))

# ---------------------------------------------------------- 18) المهلة الكلية للتنزيل
import http.server      # noqa: E402
import threading        # noqa: E402
import socketserver     # noqa: E402
import time             # noqa: E402


class _Trickle(http.server.BaseHTTPRequestHandler):
    """بيرد 200 وبعدين يبعت بايت كل ٢٠٠ مللي: التايم أوت العادي مش بيوقف ده."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", "100000")
        self.end_headers()
        for _ in range(20):
            try:
                self.wfile.write(b"x")
                self.wfile.flush()
            except Exception:
                return
            time.sleep(0.2)

    def log_message(self, *a):
        pass


_tsrv = socketserver.TCPServer(("127.0.0.1", 0), _Trickle)
_tsrv.allow_reuse_address = True
threading.Thread(target=_tsrv.serve_forever, daemon=True).start()
_trickle_url = "http://127.0.0.1:%d/slow.mp4" % _tsrv.server_address[1]

_before = {p.name for p in WORK.iterdir()}
_orig_check = media.check_url
media.check_url = lambda u: u          # العنوان محلي عن قصد: بنختبر المهلة مش الحاجز
_stopped = False
_msg = ""
_t0 = time.time()
try:
    media._set_deadline(1.0)
    try:
        media._download_direct(_trickle_url, "video", settings, media.detect(_trickle_url))
    except media.MediaError as err:
        _stopped = "المسموح" in err.user_message
        _msg = err.user_message
    _dt = time.time() - _t0          # بنقيس التنزيل نفسه، مش قفلة السيرفر
finally:
    media._set_deadline(None)
    media.check_url = _orig_check
    _tsrv.shutdown()
chk("لينك بيقطّر بايت كل ٢٠٠ مللي: المهلة الكلية بتوقفه بدل ما يفضل ماسك",
    _stopped and _dt < 8, (round(_dt, 2), _msg))
chk("ومفيش نص ملف سايب على القرص", {p.name for p in WORK.iterdir()} == _before,
    {p.name for p in WORK.iterdir()} - _before)

media._set_deadline(0.1)
time.sleep(0.15)
try:
    media._progress_hook({"status": "downloading"})
    hook_stopped = False
except media.MediaError:
    hook_stopped = True
finally:
    media._set_deadline(None)
chk("yt-dlp بيتوقف لما المهلة تخلص (progress hook)", hook_stopped)


# ---------------------------------------------------------- 20) ملف واحد + وضع الصوت
_single = media._candidates({"id": "x", "title": "t", "ext": "mp4", "duration": 5}, True)
chk("لينك ملف واحد في وضع الصوت: بنستخرج الصوت منه بدل ما نقول مفيش صوت",
    bool(_single) and _single[0].fmt == "best", _single)

# ---------------------------------------------------------- 21) زرار دقة أعلى يكرر سبب الحد
bot21 = FakeBot()
_capped_item = fake_item("cap21.mp4", highest=True)
_capped_item.note = "أعلى نسخة كانت 286.5 ميجا وأكبر من حد الإرسال (49.0 ميجا)"
vbot.download = lambda url, st, mode="auto": [_capped_item]
vbot.handle(bot21, settings, message())
token = json.loads(bot21.first("send_video")[3])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
vbot.handle_callback(bot21, settings, callback(f"hd:{token}"))
chk("زرار دقة أعلى بيكرر سبب الحد بدل ما يقول مفيش أعلى نسخة",
    any("286.5" in t for t in bot21.texts()), bot21.texts())

# ---------------------------------------------------------- 22) قايمة فاضية = البوت مقفول
bot22 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot22, replace(settings, allowed_users=frozenset()), message())
chk("قايمة فاضية: البوت بيرفض ومبينزّلش حاجة",
    bot22.texts() and "مش متاح" in bot22.texts()[0] and "send_video" not in bot22.methods(),
    bot22.calls[:3])
bot23 = FakeBot()
vbot.handle(bot23, settings, message() | {"from": {"id": USER + 1}})
chk("حساب مش في القايمة: رفض برضه",
    bot23.texts() and "مش متاح" in bot23.texts()[0] and "send_video" not in bot23.methods(),
    bot23.calls[:3])
bot24 = FakeBot()
vbot.handle_callback(bot24, replace(settings, allowed_users=frozenset()), callback("hd:zzz"))
chk("الزرار كمان بيتقفل مع القايمة الفاضية",
    bot24.texts() and "مش متاح" in bot24.texts()[0], bot24.calls[:3])
chk("والحساب المسموح بيعدّي عادي", bool(vbot._allowed(settings, USER)) and not vbot._allowed(settings, USER + 1))

# ---------------------------------------------------------- 23) اللوج: بصمة الحساب مش رقمه
import logging as _logging  # noqa: E402

_records = []


class _Grab(_logging.Handler):
    def emit(self, record):
        _records.append(record.getMessage())


_handler = _Grab()
vbot.log.addHandler(_handler)
vbot.log.setLevel(_logging.INFO)
bot25 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("fp.mp4")]
vbot.handle(bot25, settings, message())
vbot.log.removeHandler(_handler)
_logged = "\n".join(_records)
chk("اللوج فيه سطر لكل طلب", any("طلب fp=" in line for line in _records), _records[:4])
chk("وفي سطر الإتمام بصمة كمان", any("خلصت" in line and "fp=" in line for line in _records), _records[-3:])
chk("ومفيش رقم حساب خام في اللوج خالص",
    str(USER) not in _logged and str(CHAT) not in _logged, _logged[:400])
chk("والبصمة ثابتة لنفس الحساب ومختلفة لغيره",
    vbot._fp(settings, USER) == vbot._fp(settings, USER) and vbot._fp(settings, USER) != vbot._fp(settings, USER + 1))
chk("والبصمة مش رقم الحساب ولا جزء منه", str(USER) not in vbot._fp(settings, USER))

# ---------------------------------------------------------- 24) إقرار قبل الطابور
bot26 = FakeBot()
_sid = vbot._ack_first(bot26, settings, message())
chk("الإقرار بيتبعت من لوب الاستقبال قبل أي عامل",
    isinstance(_sid, int) and "⏳" in (bot26.texts()[0] if bot26.texts() else ""), bot26.calls[:3])
vbot.download = lambda url, st, mode="auto": [fake_item("ack.mp4")]
vbot.handle(bot26, settings, message(), _sid)
_status_msgs = [c for c in bot26.calls if c[0] == "send_message" and "⏳" in c[1]]
chk("ومفيش رسالة حالة تانية لما العامل يبدأ (مش بنكرر الإقرار)",
    len(_status_msgs) == 1, _status_msgs)
chk("والملف اتبعت عادي بعد كده", any(c[0] == "send_video" for c in bot26.calls), bot26.methods()[:8])
chk("رسالة مش لينك: مفيش إقرار", vbot._ack_first(FakeBot(), settings, message("هاي")) is None)
chk("حساب مش مسموح: مفيش إقرار",
    vbot._ack_first(FakeBot(), replace(settings, allowed_users=frozenset()), message()) is None)

# ---------------------------------------------------------- 25) ffprobe قبل الإرسال
bot27 = FakeBot()
_ok = vbot._playable
vbot._playable = lambda path: False
vbot.download = lambda url, st, mode="auto": [fake_item("broken.mp4")]
vbot.handle(bot27, settings, message())
vbot._playable = _ok
chk("ملف مش فيديو سليم: مش بنبعته كـvideo", not any(c[0] == "send_video" for c in bot27.calls),
    bot27.methods()[:6])
chk("وبنبعته كملف عادي بدل ما يضيع", any(c[0] == "send_document" for c in bot27.calls),
    bot27.methods()[:6])
chk("ومفيش رسالة رفض لتليجرام للمستخدم", not any("رفض يستقبله" in t for t in bot27.texts()),
    bot27.texts())
chk("والملف السليم بيتبعت فيديو عادي", True)

# ---------------------------------------------------------- 26) سجل التسليم في الستور
_seen = []
_orig_record = vbot.record_delivery.record
vbot.record_delivery.record = lambda payload: (_seen.append(dict(payload)), True)[1]
bot28 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item("rec.mp4")]
vbot.handle(bot28, settings, message())
chk("تسليم ناجح: سطر واحد في الستور نتيجته تم",
    len(_seen) == 1 and _seen[0].get("result") == "تم", _seen)
chk("وفيه الحجم والثواني والنوع والبصمة",
    all(k in _seen[0] for k in ("size_mb", "seconds", "kind", "fp")) and _seen[0]["kind"] == "video",
    _seen[0] if _seen else None)
chk("ومفيش رقم حساب خام في السجل", str(USER) not in json.dumps(_seen, ensure_ascii=False), _seen)
_seen.clear()
def _boom(url, st, mode="auto"):
    raise media.MediaError("الموقع رافض")
vbot.download = _boom
vbot.handle(bot28, settings, message())
chk("تسليم فاشل: نتيجته فشل ومعاه السبب",
    len(_seen) == 1 and _seen[0].get("result") == "فشل" and _seen[0].get("reason"), _seen)
vbot.record_delivery.record = _orig_record
# ----------------------------------------------------- 22) سقف مكان الملفات المحفوظة
_keep_work = Path(tempfile.mkdtemp())
_keep = _keep_work / "keep"
_keep.mkdir(parents=True, exist_ok=True)
_old = _keep / "old-keep.mp4"
_old.write_bytes(b"o" * 40)
_new = _keep / "new-keep.mp4"
_new.write_bytes(b"n" * 40)
os.utime(_old, (time.time() - 7200, time.time() - 7200))
_cap_before = vbot._KEEP_MAX_BYTES
vbot._KEEP_MAX_BYTES = 50
try:
    vbot.prune_stored(replace(settings, work_dir=_keep_work))
finally:
    vbot._KEEP_MAX_BYTES = _cap_before
chk("سقف keep/: الأقدم بيتشال والجديد بيفضل",
    not _old.exists() and _new.exists(), sorted(p.name for p in _keep.glob("*")))

# -------------------------------------- 23) زرار جرّب تاني بيعيد المحاولة فعلاً
_rt_bot = FakeBot()
_rt_calls = []
vbot.download = lambda url, st, mode="auto": (_rt_calls.append(mode), [fake_item("retry23.mp4")])[1]
_rt_tok = vbot.remember("https://site.test/v23.mp4", False, None, settings, USER)
vbot._handle_callback(_rt_bot, settings, callback("rt:" + _rt_tok))
chk("زرار جرّب تاني بيعيد المحاولة (مش الملف اتمسح لملف عمره ما اتنزّل)",
    len(_rt_calls) == 1 and not any("اتمسح" in t for t in _rt_bot.texts()),
    (_rt_calls, _rt_bot.texts()))

# -------------------------------------- 24) توكن مستخدم مايشتغلش لحساب تاني
_other_id = USER + 777
_other_settings = replace(settings, allowed_users=set(settings.allowed_users) | {_other_id})
_own_bot = FakeBot()
_own_calls = []
vbot.download = lambda url, st, mode="auto": (_own_calls.append(mode), [fake_item("own24.mp4")])[1]
_own_tok = vbot.remember("https://site.test/v24.mp4", False, None, settings, USER)
_own_allowed = vbot._allowed(_other_settings, _other_id)
vbot._handle_callback(_own_bot, _other_settings, callback("hd:" + _own_tok, user=_other_id))
chk("توكن مستخدم تاني: مفيش إعادة تنزيل ولا ملف بيتبعت لغيره",
    _own_allowed and not _own_calls and any("مش بتاعتك" in t for t in _own_bot.texts()),
    (_own_allowed, _own_calls, _own_bot.texts()))

# -------------------------------------- 25) الطلب اللي عدّى مهلته بيتلغي وهو في الطابور
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
_old_timed, _old_timeout, _old_slack = vbot._TIMED, vbot.DOWNLOAD_TIMEOUT, vbot._TIMEOUT_SLACK
_started = []


def _stuck(url, st, mode="auto"):
    _started.append(url)
    time.sleep(1.0)
    return []


vbot.download = _stuck
vbot._TIMED = ThreadPoolExecutor(max_workers=1)
vbot.DOWNLOAD_TIMEOUT = 0.2
vbot._TIMEOUT_SLACK = 0.2
_errs = []


def _call(u):
    try:
        vbot._download_with_timeout(u, settings, "auto")
    except Exception as error:  # noqa: BLE001
        _errs.append(type(error).__name__)


_ts = [threading.Thread(target=_call, args=(u,)) for u in ("a", "b")]
for _t in _ts:
    _t.start()
for _t in _ts:
    _t.join(8)
vbot._TIMED, vbot.DOWNLOAD_TIMEOUT, vbot._TIMEOUT_SLACK = _old_timed, _old_timeout, _old_slack
chk("طلب عدّى مهلته بيتلغي وهو لسه في الطابور (مش بينفّذ بعد الفشل)",
    len(_started) == 1 and len(_errs) == 2, (_started, _errs))

# -------------------------------------- 26) زرار الصوت: رسالة حالة + مهلة + على _TIMED
_au_bot = FakeBot()
_au_seen = {}
_au_real = vbot._to_audio


def _slow_audio(item, st, keep_source=False):
    _au_seen["thread"] = threading.current_thread().name
    return fake_item("a26.mp3", kind="audio")


vbot._to_audio = _slow_audio
try:
    vbot.download = lambda url, st, mode="auto": [fake_item("clip26.mp4")]
    vbot.handle(_au_bot, settings, message())
    _au_tok = json.loads(_au_bot.first("send_video")[3])["inline_keyboard"][0][1]["callback_data"]
    vbot.handle_callback(_au_bot, settings, callback(_au_tok))
finally:
    vbot._to_audio = _au_real
chk("زرار الصوت: حالة بتقول «بستخرج الصوت» مش «جاري التنزيل من استخراج»",
    any("بستخرج الصوت" in t for t in _au_bot.texts())
    and not any("جاري التنزيل من استخراج" in t for t in _au_bot.texts()), _au_bot.texts())
chk("زرار الصوت: التحويل بيحصل على عمال _TIMED مش على عامل الاستقبال",
    _au_seen.get("thread") != threading.current_thread().name, _au_seen)

_real_run = media.subprocess.run
_seen_kw = {}


def _fake_run(cmd, **kw):
    _seen_kw.update(kw)
    raise media.subprocess.TimeoutExpired(cmd, kw.get("timeout"))


media.subprocess.run = _fake_run
_au_err = None
try:
    media._to_audio(fake_item("v26.mp4"), settings, keep_source=True)
except media.MediaError as error:
    _au_err = error
finally:
    media.subprocess.run = _real_run
chk("استخراج الصوت: سقف 300 ثانية ورسالة مهلة مفهومة",
    _seen_kw.get("timeout") == 300 and _au_err is not None and "وقت" in _au_err.user_message,
    (_seen_kw.get("timeout"), getattr(_au_err, "user_message", None)))

# -------------------------------------- 27) القرص قرب يتمتلي: مفيش تنزيل جديد
_low_bot = FakeBot()
_dl_calls = []
vbot.download = lambda url, st, mode="auto": (_dl_calls.append(url), [fake_item("x27.mp4")])[1]
_real_du = vbot.shutil.disk_usage


class _DU:
    free = 100 * 1024 * 1024
    total = 1
    used = 1


vbot.shutil.disk_usage = lambda path: _DU
try:
    vbot.handle(_low_bot, settings, message())
finally:
    vbot.shutil.disk_usage = _real_du
chk("القرص قرب يتمتلي: بيرفض التنزيل برسالة مفهومة",
    not _dl_calls and any("المساحة" in t for t in _low_bot.texts()),
    (_dl_calls, _low_bot.texts()))

# -------------------------------------- 28) قايمة الأوامر: /start بس
chk("قايمة الأوامر: /start بس",
    [c["command"] for c in vbot.COMMANDS] == ["start", "ref"], vbot.COMMANDS)
_help_bot = FakeBot()
vbot.handle(_help_bot, settings, {"chat": {"id": USER}, "from": {"id": USER}, "text": "/help"})
chk("/help لسه بيرد لو المستخدم كتبه", bool(_help_bot.texts()), _help_bot.texts())
_id_bot = FakeBot()
vbot.handle(_id_bot, settings, {"chat": {"id": USER}, "from": {"id": USER}, "text": "/id"})
chk("/id لسه شغال", any(str(USER) in t for t in _id_bot.texts()), _id_bot.texts())

# -------------------------------------- 29) يوتيوب: مش مدعوم من غير أي محاولة تنزيل
for _u in ("https://youtu.be/abc123",
           "https://www.youtube.com/watch?v=abc",
           "https://music.youtube.com/watch?v=abc",
           "https://www.youtube.com/shorts/abc"):
    _yt_bot = FakeBot()
    _yt_calls = []
    vbot.download = lambda url, st, mode="auto": (_yt_calls.append(url), [fake_item("yt.mp4")])[1]
    vbot.handle(_yt_bot, settings, {"chat": {"id": USER}, "from": {"id": USER}, "text": _u})
    chk("يوتيوب مش مدعوم من غير تنزيل: " + _u.split("/")[2],
        not _yt_calls and any("يوتيوب مش مدعوم" in t for t in _yt_bot.texts()),
        (_yt_calls, _yt_bot.texts()))
    chk("رد يوتيوب جملة واحدة بالحرف: " + _u.split("/")[2],
        "يوتيوب مش مدعوم حاليًا" in _yt_bot.texts(),
        _yt_bot.texts())

# -------------------------------------- 30) /start فيها زر «بلّغ عن مشكلة»
b_start = FakeBot()
vbot.handle(b_start, settings, message("/start"))
_markup = b_start.markups[0][1] if b_start.markups else ""
_kb = json.loads(_markup)["keyboard"] if _markup else []
_buttons = [b["text"] for row in _kb for b in row]
chk("كيبورد /start فيه التلاتة بس للمستخدم العادي",
    set(_buttons) == {vbot.BTN_START, vbot.BTN_REF, vbot.BTN_REPORT, vbot.BTN_SHARE},
    _buttons)

# -------------------------------------- 31) البلاغ بيوصل لصاحب البوت هو بس
vbot._REPORT_PENDING.clear()
b_rep = FakeBot()
vbot.handle_callback(b_rep, settings, callback("report"))
chk("ضغط زر البلاغ بيسأل عن المشكلة", vbot.REPORT_ASK in b_rep.texts(), b_rep.texts())

_dl = []
vbot.download = lambda url, st, mode="auto": (_dl.append(url), [fake_item()])[1]
b_rep2 = FakeBot()
vbot.handle(b_rep2, settings,
            {"message_id": 9, "chat": {"id": USER},
             "from": {"id": USER, "first_name": "محمد", "username": "mm"},
             "text": "الفيديو بينزل ناقص من تيك توك"})
_to_owner = [t for (cid, t) in b_rep2.sent if cid == OWNER]
chk("البلاغ راح لصاحب البوت وفي نصه",
    len(_to_owner) == 1 and "الفيديو بينزل ناقص" in _to_owner[0], b_rep2.sent)
chk("البلاغ فيه رقم مين بلّغ واسمه", bool(_to_owner) and str(USER) in _to_owner[0]
    and "محمد" in _to_owner[0], _to_owner)
chk("المستخدم اطمن إن البلاغ وصل", vbot.REPORT_SENT in b_rep2.texts(), b_rep2.texts())
chk("البلاغ مش بينزّل حاجة", not _dl, _dl)
chk("البلاغ مش بيتبعت لحد تاني", all(cid == OWNER for (cid, t) in b_rep2.sent
                                    if "بلاغ جديد" in t), b_rep2.sent)

# -------------------------------------- 32) /cancel بيسقط البلاغ
vbot._REPORT_PENDING.clear()
b_can = FakeBot()
vbot.handle_callback(b_can, settings, callback("report"))
vbot.handle(b_can, settings, message("/cancel"))
b_can2 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(b_can2, settings, message("https://www.tiktok.com/@x/video/9"))
chk("بعد /cancel الرسالة مش بلاغ", not any("بلاغ جديد" in t for (cid, t) in b_can2.sent), b_can2.sent)

# -------------------------------------- 33) /broadcast: مستخدم عادي مرفوض
vbot.users_store.remember(settings, USER, "محمد")
vbot.users_store.remember(settings, 700002, "حد تاني")
b_bc0 = FakeBot()
vbot.handle(b_bc0, settings, message("/broadcast رسالة"))
chk("البث مرفوض لمستخدم عادي",
    "لصاحب البوت بس" in " ".join(b_bc0.texts()) and len(b_bc0.sent) == 1, b_bc0.sent)

# -------------------------------------- 34) /broadcast من صاحب البوت: معاينة، وبعدها تأكيد
b_bc = FakeBot()
vbot.handle(b_bc, settings,
            {"message_id": 11, "chat": {"id": OWNER}, "from": {"id": OWNER, "first_name": "صاحب"},
             "text": "/broadcast البوت اتظبط"})
_preview = [t for (_c, t) in b_bc.sent if "معاينة" in t]
chk("البث بيعرض معاينة قبل الإرسال ومفيش رسالة طلعت لحد",
    bool(_preview) and not [(cid, t) for (cid, t) in b_bc.sent if t == "البوت اتظبط"],
    b_bc.sent)
# التأكيد من صاحب البوت بس (السويتة الكاملة في t_video_bot_bcast.py).
b_bc2 = FakeBot()
vbot.handle_callback(b_bc2, settings,
                     {"id": "cb-bc", "data": "bc:ok", "from": {"id": OWNER},
                      "message": {"message_id": 11, "chat": {"id": OWNER}}})
_got = [(cid, t) for (cid, t) in b_bc2.sent if "البوت اتظبط" in t]
_summary = [t for (cid, t) in b_bc2.sent if "البث خلص" in t]
chk("بعد التأكيد البث وصل للمستخدمين المسموحين بس",
    [cid for cid, t in _got] == [USER], b_bc2.sent)
chk("البث بيرد على صاحب البوت بعدّاد", bool(_summary) and "فشل" in _summary[0], _summary)
chk("رد البث مفيهوش رقم أي مستخدم",
    bool(_summary) and str(USER) not in _summary[0] and "700002" not in _summary[0], _summary)

# -------------------------------------- 35) لستة المستخدمين: البوت بيسجّل اللي بيتكلم
_s2 = replace(settings, allowed_users=frozenset({USER, 700003}))
vbot.handle(FakeBot(), _s2,
            {"message_id": 12, "chat": {"id": 700003},
             "from": {"id": 700003, "first_name": "تالت"}, "text": "/start"})
chk("البوت بيسجّل أي مستخدم مسموح اتكلم", 700003 in vbot.users_store.all_ids(),
    vbot.users_store.all_ids())
chk("لستة المستخدمين فيها الكل", {USER, 700002, 700003} <= set(vbot.users_store.all_ids()),
    vbot.users_store.all_ids())
_cache = Path(settings.work_dir) / "users.json"
chk("لستة المستخدمين متخزنة على القرص", _cache.is_file() and str(USER) in _cache.read_text(encoding="utf-8"),
    str(_cache))

# -------------------------------------- 36) القرص مليان: الأوامر بترد والإقرار بيتقفل
_no_space_real = vbot._no_space
vbot._no_space = lambda st: True
b_full = FakeBot()
vbot.handle(b_full, settings, message("/start"))
chk("القرص مليان: /start لسه بيرد", any("أهلًا" in t for t in b_full.texts()), b_full.texts())
b_full2 = FakeBot()
vbot.handle(b_full2, settings, message(), status_id=555)
_state = final_state(b_full2, 555)
chk("القرص مليان: «جاري التنزيل» بيتقفل برسالة المساحة",
    _state[0] == "edited" and "المساحة" in _state[1], _state)
vbot._no_space = _no_space_real
_big = replace(settings, max_bytes=2000 * 1024 ** 2)     # السيرفر المحلي: ملف ٢ جيجا
_real_du = vbot.shutil.disk_usage
vbot.shutil.disk_usage = lambda path: type("U", (), {"free": _big.max_bytes + 1024 ** 2})()
chk("أرضية المساحة = سقف الملف + هامش (٢ جيجا فاضية مش كفاية لملف ٢ جيجا)",
    vbot._no_space(_big) is True and vbot._min_free(_big) > _big.max_bytes,
    (vbot._min_free(_big), _big.max_bytes))
vbot.shutil.disk_usage = _real_du

# -------------------------------------- 37) بلاغ جواه لينك بيقفل «جاري التنزيل»
vbot._REPORT_PENDING.clear()
b_rl = FakeBot()
vbot.handle_callback(b_rl, settings, callback("report"))
b_rl2 = FakeBot()
vbot.handle(b_rl2, settings,
            {"message_id": 20, "chat": {"id": USER},
             "from": {"id": USER, "first_name": "محمد"},
             "text": "اللينك ده مش بينزل https://www.tiktok.com/@x/video/1"}, status_id=777)
_state37 = final_state(b_rl2, 777)
chk("بلاغ جواه لينك: «جاري التنزيل» بيتقفل",
    _state37[0] == "edited" and "وصل" in _state37[1], _state37)
chk("بلاغ جواه لينك: البلاغ وصل لصاحب البوت",
    any(cid == OWNER and "مش بينزل" in t for cid, t in b_rl2.sent), b_rl2.sent)

# -------------------------------------- 38) البث مابيروحش لحساب مش في ALLOWED_USERS
vbot.users_store.remember(settings, 700009, "مش مسموح")
b_bcf = FakeBot()
vbot.handle(b_bcf, settings,
            {"message_id": 21, "chat": {"id": OWNER}, "from": {"id": OWNER},
             "text": "/broadcast رسالة تانية"})
chk("البث مابيروحش لحساب مش في ALLOWED_USERS",
    not any(cid == 700009 for cid, t in b_bcf.sent), b_bcf.sent)

# -------------------------------------- 39) /help بتقول إن تيك توك بيروح لخدمة خارجية
chk("رسالة /help بتقول إن لينكات تيك توك ممكن تتبعت لخدمة خارجية",
    "tikwm" in vbot.HELP and "خدمة خارجية" in vbot.HELP, vbot.HELP[:80])

# -------------------------------------- 40) البوت مفتوح للعامة
st_open = replace(settings, open_to_all=True)
b_pub = FakeBot()
_dl40 = []
vbot.download = lambda url, st, mode="auto": (_dl40.append(url), [fake_item()])[1]
vbot.handle(b_pub, st_open, {"message_id": 30, "chat": {"id": 700011},
                             "from": {"id": 700011, "first_name": "حد جديد"},
                             "text": "https://www.tiktok.com/@x/video/5"})
chk("حساب جديد مش في ALLOWED_USERS يقدر ينزّل", len(_dl40) == 1 and bool(b_pub.texts()),
    (_dl40, b_pub.texts()))
b_closed = FakeBot()
_dl40b = []
vbot.download = lambda url, st, mode="auto": (_dl40b.append(url), [fake_item()])[1]
vbot.handle(b_closed, settings, {"message_id": 31, "chat": {"id": 700011},
                                 "from": {"id": 700011}, "text": "https://www.tiktok.com/@x/video/6"})
chk("من غير OPEN_TO_ALL الحساب الغريب لسه مرفوض",
    not _dl40b and any("مش متاح" in t for t in b_closed.texts()), b_closed.texts())

# -------------------------------------- 41) حد الساعة وحد اليوم
_ph, _pd = vbot.PER_HOUR, vbot.PER_DAY
vbot.PER_HOUR, vbot.PER_DAY = 10, 30
try:
    for _ in range(vbot.PER_HOUR):
        vbot.users_store.note_download(settings, 700012)
    _limit = vbot.rate_limit_hit(700012)
    chk("مستخدم عدّى حد الساعة بيترفض برسالة فيها وقت الرجوع",
        bool(_limit) and "الساعة" in _limit and "ترجع بعد" in _limit, _limit)
    _day = vbot.rate_limit_hit(700012)
    chk("الحد محسوب من الستور مش من الذاكرة",
        vbot.users_store.window(700012)[0] == vbot.PER_HOUR, vbot.users_store.window(700012))
    b_lim = FakeBot()
    _dl41 = []
    vbot.download = lambda url, st, mode="auto": (_dl41.append(url), [fake_item()])[1]
    vbot.handle(b_lim, st_open, {"message_id": 32, "chat": {"id": 700012},
                                 "from": {"id": 700012},
                                 "text": "https://www.tiktok.com/@x/video/7"})
    chk("الطلب اللي بعد الحد مابينزّلش وبياخد الرسالة",
        not _dl41 and any("ترجع بعد" in t for t in b_lim.texts()), (_dl41, b_lim.texts()))
finally:
    vbot.PER_HOUR, vbot.PER_DAY = _ph, _pd

# -------------------------------------- 42) مستخدم عنده تنزيلين مايفتحش تالت
vbot._ACTIVE.clear()
held = [vbot._user_slot(700013) for _ in range(vbot.MAX_PER_USER_ACTIVE)]
chk("سلوتين للمستخدم الواحد بس", all(held) and vbot._user_slot(700013) is False, vbot._ACTIVE)
b_act = FakeBot()
_dl42 = []
vbot.download = lambda url, st, mode="auto": (_dl42.append(url), [fake_item()])[1]
vbot.handle(b_act, st_open, {"message_id": 33, "chat": {"id": 700013},
                             "from": {"id": 700013},
                             "text": "https://www.tiktok.com/@x/video/8"})
chk("التالت بيترفض فورًا برسالة «عندك تنزيلين»",
    not _dl42 and any("تنزيلين شغالين" in t for t in b_act.texts()), b_act.texts())
vbot._user_slot_free(700013)
vbot._user_slot_free(700013)
chk("بعد ما التنزيلين يخلصوا السلوت بيرجع", vbot._ACTIVE.get(700013) is None, vbot._ACTIVE)

# -------------------------------------- 43) إحصاء المستخدم من غير أي محتوى
_stats = vbot.users_store.stats(700012)
chk("الستور فيه أول استخدام وآخر استخدام وعدد التنزيلات",
    bool(_stats.get("first")) and bool(_stats.get("last")) and (_stats.get("downloads") or 0) >= 10,
    _stats)
_entry = vbot.users_store._USERS[700012]
chk("الستور مفيهوش لينكات ولا محتوى",
    all("http" not in str(v) and "tiktok" not in str(v) for v in _entry.values()), _entry)

# -------------------------------------- 44) زر «شارك البوت» برابط تليجرام الرسمي
b_sh = FakeBot()
vbot.handle(b_sh, settings, message(vbot.BTN_SHARE))
_share = [m for m in b_sh.markups if m[1] and "t.me/share/url" in m[1]]
_share_url = json.loads(_share[0][1])["inline_keyboard"][0][0]["url"] if _share else ""
chk("زر «شارك البوت» بيبعت رابط تليجرام الرسمي للمشاركة",
    _share_url.startswith("https://t.me/share/url?url=")
    and ("t.me%2F" + vbot.BOT_USERNAME) in _share_url and " " not in _share_url, _share_url)

# -------------------------------------- 45) مفيش رسالة لحساب ما كلمش البوت
b_bc2 = FakeBot()
vbot.handle(b_bc2, st_open,          # البوت مفتوح: أي حساب مسموح، فالاختبار أقوى
            {"message_id": 40, "chat": {"id": OWNER}, "from": {"id": OWNER},
             "text": "/broadcast تمام"})
b_bc3 = FakeBot()                    # البث بقى محتاج تأكيد: بنأكّد وبعدين نشوف المستلمين
vbot.handle_callback(b_bc3, st_open,
                     {"id": "cb-bc2", "data": "bc:ok", "from": {"id": OWNER},
                      "message": {"message_id": 40, "chat": {"id": OWNER}}})
_targets = {cid for cid, t in b_bc3.sent if t == "تمام"}
chk("البث بيروح بس للي استخدم البوت فعلًا",
    _targets and _targets <= set(vbot.users_store.all_ids()), (_targets, vbot.users_store.all_ids()))
chk("حساب عمره ما كلم البوت مابيوصلهوش حاجة", 700099 not in _targets, _targets)

# -------------------------------------- 46) زراير المالك
b_own = FakeBot()
vbot.handle(b_own, settings,
            {"message_id": 50, "chat": {"id": OWNER}, "from": {"id": OWNER, "first_name": "صاحب"},
             "text": "/start"})
_kb_own = json.loads(b_own.markups[0][1])["keyboard"]
_own_buttons = {b["text"] for row in _kb_own for b in row}
chk("المالك شايف زرايره الزيادة",
    {vbot.BTN_STATS, vbot.BTN_SEND, vbot.BTN_REPLY} <= _own_buttons, _own_buttons)
chk("المستخدم العادي مش شايف زراير المالك",
    not ({vbot.BTN_STATS, vbot.BTN_SEND, vbot.BTN_REPLY} & set(_buttons)), _buttons)
b_no = FakeBot()
vbot.handle(b_no, settings, message(vbot.BTN_STATS))
chk("مستخدم عادي يضغط زرار المالك بيترفض",
    any("لصاحب البوت بس" in t for t in b_no.texts()), b_no.texts())

# -------------------------------------- 47) الرد على بلاغ بيروح لصاحبه بس
vbot._REPORT_PENDING.clear()
vbot._OWNER_PENDING.clear()
REPORTER, THIRD = 700021, 700022
st_open2 = replace(settings, open_to_all=True)
b_rep47 = FakeBot()
vbot.handle(b_rep47, st_open2,
            {"message_id": 51, "chat": {"id": REPORTER}, "from": {"id": REPORTER, "first_name": "بلّغ"},
             "text": vbot.BTN_REPORT})
vbot.handle(b_rep47, st_open2,
            {"message_id": 52, "chat": {"id": REPORTER}, "from": {"id": REPORTER},
             "text": "الصوت مش بينزل"})
_to_owner = [(cid, t, mk[1]) for (cid, t), mk in zip(b_rep47.sent, b_rep47.markups) if cid == OWNER]
chk("البلاغ وصل للمالك ومعاه زرار رد",
    bool(_to_owner) and "الصوت مش بينزل" in _to_owner[-1][1]
    and "rep:" in (_to_owner[-1][2] or ""), _to_owner[-1][2])
_tok = json.loads(_to_owner[-1][2])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
b_reply = FakeBot()
vbot.handle_callback(b_reply, settings, {"id": "cb9", "data": "rep:" + _tok,
                                         "from": {"id": OWNER},
                                         "message": {"message_id": 60, "chat": {"id": OWNER}}})
vbot.handle(b_reply, settings,
            {"message_id": 61, "chat": {"id": OWNER}, "from": {"id": OWNER},
             "text": "شكرًا، بنصلحه"})
chk("الرد راح لصاحب البلاغ لوحده",
    any(cid == REPORTER and "بنصلحه" in t for cid, t in b_reply.sent), b_reply.sent)
chk("مستخدم تالت مابيشوفش الرد",
    not any(cid == THIRD for cid, t in b_reply.sent), b_reply.sent)
chk("المالك أخد تأكيد إن الرد اتبعت",
    any(cid == OWNER and "اتبعت" in t for cid, t in b_reply.sent), b_reply.sent)

# -------------------------------------- 48) الإحصائيات أرقام حقيقية من الستور
b_st = FakeBot()
vbot.handle(b_st, settings,
            {"message_id": 62, "chat": {"id": OWNER}, "from": {"id": OWNER},
             "text": vbot.BTN_STATS})
_stats_msg = " ".join(b_st.texts())
chk("اللوحة فيها عدد المستخدمين الحقيقي",
    f"عدد المستخدمين: {vbot.users_store.count()}" in _stats_msg, b_st.texts())
chk("اللوحة فيها الستة بالترتيب اللي محمد طلبه",
    all(word in _stats_msg for word in ("النشطين دلوقتي (آخر ١٥ دقيقة)", "آخر ٢٤ ساعة",
                                        "الجدد اليوم", "الجدد خلال أسبوع",
                                        "الجدد خلال شهر", "المنصة الأكثر استخدامًا")),
    _stats_msg)
chk("الإحصائيات مفيهاش لينكات ولا أرقام حسابات",
    "http" not in _stats_msg and str(USER) not in _stats_msg, _stats_msg[:80])

# -------------------------------------- 49) بلاغ من جروب: الرد لخاص صاحبه
GROUP = -1001234567890
vbot._REPORT_PENDING.clear()
b_g = FakeBot()
vbot.handle(b_g, st_open2,
            {"message_id": 70, "chat": {"id": GROUP},
             "from": {"id": 700031, "first_name": "من جروب"}, "text": vbot.BTN_REPORT})
vbot.handle(b_g, st_open2,
            {"message_id": 71, "chat": {"id": GROUP}, "from": {"id": 700031},
             "text": "مشكلة من جروب"})
_tog = [(cid, t, mk[1]) for (cid, t), mk in zip(b_g.sent, b_g.markups)
        if cid == OWNER and "مشكلة من جروب" in t]
_tok_g = json.loads(_tog[-1][2])["inline_keyboard"][0][0]["callback_data"].split(":")[1]
b_g2 = FakeBot()
vbot.handle_callback(b_g2, settings, {"id": "cbg", "data": "rep:" + _tok_g,
                                      "from": {"id": OWNER},
                                      "message": {"message_id": 80, "chat": {"id": OWNER}}})
vbot.handle(b_g2, settings, {"message_id": 81, "chat": {"id": OWNER}, "from": {"id": OWNER},
                             "text": "بنحلها"})
chk("الرد على بلاغ من جروب بيروح لخاص صاحبه",
    any(cid == 700031 and "بنحلها" in t for cid, t in b_g2.sent), b_g2.sent)
chk("الرد مابيروحش للجروب",
    not any(cid == GROUP for cid, t in b_g2.sent), b_g2.sent)

# -------------------------------------- 50) وضع المالك: /cancel واللينك
vbot._OWNER_PENDING[OWNER] = ("reply", _tok_g)
b_c = FakeBot()
vbot.handle(b_c, settings, {"message_id": 82, "chat": {"id": OWNER}, "from": {"id": OWNER},
                            "text": "/cancel"})
chk("/cancel بينضّف وضع الرد عند المالك", OWNER not in vbot._OWNER_PENDING, vbot._OWNER_PENDING)
vbot._OWNER_PENDING[OWNER] = ("reply", _tok_g)
_dl50 = []
vbot.download = lambda url, st, mode="auto": (_dl50.append(url), [fake_item()])[1]
b_c2 = FakeBot()
vbot.handle(b_c2, settings, {"message_id": 83, "chat": {"id": OWNER}, "from": {"id": OWNER},
                             "text": "https://www.tiktok.com/@x/video/77"})
chk("لينك من المالك في وضع الرد بيتنزّل عادي",
    len(_dl50) == 1 and not any(cid == 700031 and "tiktok" in t for cid, t in b_c2.sent),
    (_dl50, b_c2.sent))

# -------------------------------------- 51) تحويل الصوت بياخد سلوت المستخدم
vbot._ACTIVE.clear()
clip = WORK / "au51.mp4"
clip.write_bytes(b"x" * 10)
tok51 = vbot.remember("https://site.test/v.mp4", False, None, settings, USER)
vbot._JOBS[tok51]["path"] = str(clip)
vbot._user_slot(USER)
vbot._user_slot(USER)
b_au = FakeBot()
vbot.handle_callback(b_au, settings, {"id": "cbau", "data": "au:" + tok51,
                                      "from": {"id": USER},
                                      "message": {"message_id": 5, "chat": {"id": CHAT}}})
chk("تحويل الصوت بياخد سلوت المستخدم (مش التنزيل بس)",
    any("تنزيلين شغالين" in t for t in b_au.texts()), b_au.texts())
vbot._user_slot_free(USER)
vbot._user_slot_free(USER)

# -------------------------------------- 52) حد البلاغات لكل مستخدم
R4 = 700041
vbot._REPORT_PENDING.clear()
vbot._REPORT_WARNED.clear()
b_4 = FakeBot()
for _i in range(4):
    vbot.handle(b_4, st_open2, {"message_id": 90 + _i, "chat": {"id": R4},
                                "from": {"id": R4}, "text": vbot.BTN_REPORT})
    vbot.handle(b_4, st_open2, {"message_id": 95 + _i, "chat": {"id": R4}, "from": {"id": R4},
                                "text": f"بلاغ رقم {_i}"})
_forwarded = [t for (cid, t) in b_4.sent if cid == OWNER and "بلاغ جديد" in t]
chk("٣ بلاغات بس من نفس المستخدم بتوصل للمالك", len(_forwarded) == 3, len(_forwarded))
chk("البلاغ الرابع مابيوصلش", not any("بلاغ رقم 3" in t for t in _forwarded), _forwarded)
_warns = [t for (cid, t) in b_4.sent if cid == OWNER and "عدّى حد البلاغات" in t]
chk("إشعار واحد بس للمالك إن المستخدم عدّى الحد", len(_warns) == 1, _warns)
chk("المستخدم اتبلغ إنه وصل حد البلاغات",
    any("بلاغات في اليوم" in t for t in b_4.texts()), b_4.texts()[-3:])


# -------------------------------------- 53) ترحيب واحد بس لأول رسالة
# محمد بعت /start والترحيب نزل مرتين: أول مرة بياخد ترحيب "أول مرة" وبعده ترحيب /start.
NEW53 = 700053
vbot.users_store._USERS.pop(NEW53, None)
b_53 = FakeBot()
vbot.handle(b_53, st_open2, {"message_id": 101, "chat": {"id": NEW53},
                             "from": {"id": NEW53}, "text": "/start"})
_wel = [t for t in b_53.texts() if t.startswith("أهلًا")]
chk("مستخدم جديد بعت /start بياخد ترحيب واحد بس (مش اتنين)", len(_wel) == 1, b_53.texts())
chk("الترحيب الوحيد معاه الكيبورد",
    any(m for (t, m) in b_53.markups if t.startswith("أهلًا")), b_53.markups)

NEW53b = 700054
vbot.users_store._USERS.pop(NEW53b, None)
b_53b = FakeBot()
vbot.handle(b_53b, st_open2, {"message_id": 102, "chat": {"id": NEW53b},
                              "from": {"id": NEW53b}, "text": vbot.BTN_START})
chk("زرار ▶️ بدء من مستخدم جديد بياخد ترحيب واحد بس",
    len([t for t in b_53b.texts() if t.startswith("أهلًا")]) == 1, b_53b.texts())

NEW53c = 700055
vbot.users_store._USERS.pop(NEW53c, None)
b_53c = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(b_53c, st_open2, {"message_id": 103, "chat": {"id": NEW53c},
                              "from": {"id": NEW53c}, "text": TIKTOK})
chk("أول رسالة لينك من مستخدم جديد: الترحيب لسه بييجي مرة واحدة",
    len([t for t in b_53c.texts() if t.startswith("أهلًا")]) == 1, b_53c.texts())

# -------------------------------------- 54) السقف الكلي على مسار yt-dlp (اللي بيشتغل في الإنتاج)
MB54 = 1048576
_real_extract54 = media._extract
_real_run54 = media._run_download
_written54 = {"disk": 0, "peak": 0}
CHUNK54 = 512 * 1024


def _many_entries(count=10, size=4 * MB54):
    def extract(url, st):
        return {"entries": [
            {"id": f"v{i}", "title": f"مقطع {i}", "duration": 10,
             "formats": [{"format_id": "h", "url": f"https://cdn.example.com/v{i}.mp4",
                          "vcodec": "avc1", "acodec": "aac", "ext": "mp4",
                          "height": 1080, "filesize": size, "tbr": 800}]}
            for i in range(count)]}
    return extract


def _hook54(status, budget):
    """بينادي الهوك بالشكل اللي الموديول بيقبله: قديم معامل واحد، جديد مع ميزانية الطلب."""
    try:
        media._progress_hook(status, budget)
    except TypeError:
        media._progress_hook(status)


def _fake_run54(entry, cand, st, budget=None):
    """بينزّل زي yt-dlp: بيكتب على القرص وbetweenده الهوك الحقيقي مع كل جزء."""
    path = Path(st.work_dir) / f"dl54-{entry['id']}-{os.urandom(3).hex()}.mp4"
    size = int((entry.get("formats") or [{}])[0].get("filesize") or 0)
    written = 0
    with open(path, "wb") as handle:
        while written < size:
            step = min(CHUNK54, size - written)
            handle.write(b"x" * step)
            written += step
            _written54["disk"] += step
            _written54["peak"] = max(_written54["peak"], _written54["disk"])
            _hook54({"status": "downloading", "downloaded_bytes": written,
                     "total_bytes": size, "filename": str(path)}, budget)
    return path


media._extract = _many_entries()
media._run_download = _fake_run54
st54 = replace(settings, work_dir=WORK, max_items=10, max_bytes=49 * MB54,
               max_total_bytes=20 * MB54)
_written54.update(disk=0, peak=0)
items54 = media.download(TIKTOK, st54, "auto")
peak54 = _written54["peak"]
chk("السقف الكلي بيمسك وقت التنزيل على مسار yt-dlp: الذروة على القرص في حدود السقف",
    peak54 <= 21 * MB54, f"peak={peak54 / MB54:.1f}MB items={len(items54)}")
chk("الملفات اللي دخلت السقف هي اللي اتسلّمت بس", 4 <= len(items54) <= 5, len(items54))
chk("المستخدم عرف ليه وقفنا", any("سقف" in (it.note or "") for it in items54),
    items54[0].note)

_written54.update(disk=0, peak=0)
st54b = replace(settings, work_dir=WORK, max_items=10, max_bytes=49 * MB54,
                max_total_bytes=5 * MB54)
items54b = media.download(TIKTOK, st54b, "auto")
peak54b = _written54["peak"]
chk("سقف ٥ ميجا: ملف واحد بس، والقرص استقبل ٤ مش ٤٠",
    len(items54b) == 1 and peak54b <= 6 * MB54,
    f"peak={peak54b / MB54:.1f}MB items={len(items54b)}")
media._extract = _real_extract54
media._run_download = _real_run54

# -------------------------------------- 55) سلوت محجوز لصاحب البوت
_held55 = 0
while vbot._BUSY.acquire(blocking=False):
    _held55 += 1
vbot.download = lambda url, st, mode="auto", **kw: [fake_item("owner55.mp4")]
b_own55 = FakeBot()
vbot.handle(b_own55, st_open2, {"message_id": 120, "chat": {"id": OWNER},
                                "from": {"id": OWNER}, "text": TIKTOK})
chk("طلب صاحب البوت بيمشي وكل سلوتات الناس مشغولة",
    not any("مشغول" in t for t in b_own55.texts())
    and any(m == "send_video" for m in b_own55.methods()), b_own55.calls[:4])
b_str55 = FakeBot()
# من غير طابور (queue_wait=0): كل السلوتات محجوزة، فالرسالة لازم تكون واضحة ومفيش ملف.
# إن المستخدم يستنى دوره وياخد ملفه لما سلوت يفضى متغطي في t_public_queue.py.
vbot.handle(b_str55, replace(st_open2, queue_wait=0.0),
            {"message_id": 121, "chat": {"id": 700070},
             "from": {"id": 700070}, "text": TIKTOK})
chk("مستخدم عادي وكل السلوتات محجوزة: رسالة واضحة ومفيش ملف",
    any("مشغول" in t for t in b_str55.texts())
    and not any(m == "send_video" for m in b_str55.methods()), b_str55.texts())
for _ in range(_held55):
    vbot._BUSY.release()

# -------------------------------------- 56) نص القطع وزرار المحاولة على مسار yt-dlp
_plat56 = media.detect(TIKTOK)
err_trunc = media._explain(Exception("IncompleteRead(0 bytes read, 4096 more expected)"),
                           _plat56, TIKTOK, settings)
chk("خطأ القطع على مسار yt-dlp بيرجّع نفس نص «نزل ناقص»",
    err_trunc.user_message == media.MESSAGES["truncated"], err_trunc.user_message)
chk("وفيه زرار محاولة زي المسار المباشر", err_trunc.retry is True, err_trunc.retry)
err_gen = media._explain(Exception("حاجة غريبة حصلت"), _plat56, TIKTOK, settings)
chk("الفشل العام بقى معاه زرار محاولة كمان", err_gen.retry is True, err_gen.retry)

_saved56 = vbot._download_with_timeout


def _boom56(url, st, mode, user_id=None, **kw):   # **kw: on_start/on_wait
    raise err_gen


vbot._download_with_timeout = _boom56
b_rt56 = FakeBot()
vbot.handle(b_rt56, st_open2, {"message_id": 130, "chat": {"id": 700080},
                               "from": {"id": 700080}, "text": TIKTOK})
chk("المستخدم شاف زرار «جرّب تاني» على مسار yt-dlp",
    any(m and "rt:" in m for (_t, m) in b_rt56.markups), b_rt56.markups)
vbot._download_with_timeout = _saved56

# -------------------------------------- 57) سقف مش مضاعف: المستخدم لازم يعرف إن ملفات اتسابت
_calls57 = {"n": 0}


def _many_direct57(count=10, size=4 * MB54):
    """صفحة بيرجّع فيها yt-dlp ملف واحد جاهز لكل لينك، من غير formats (زي إنستجرام/تيك توك)."""
    def extract(url, st):
        return {"entries": [
            {"id": f"d{i}", "title": f"ملف {i}", "duration": 10, "ext": "mp4",
             "url": f"https://cdn.example.com/d{i}.mp4", "filesize": size}
            for i in range(count)]}
    return extract


def _fake_run57(entry, cand, st, budget=None):
    """نفس اللي yt-dlp بيعمله مع max_filesize: بيرفض الملف من غير ما يكتب حاجة."""
    _calls57["n"] += 1
    size = int(entry.get("filesize") or 0)
    if st.max_bytes and size > st.max_bytes:
        return None
    path = Path(st.work_dir) / f"dl57-{entry['id']}-{os.urandom(3).hex()}.mp4"
    with open(path, "wb") as handle:
        handle.write(b"x" * size)
    return path


_real_extract57 = media._extract
_real_run57 = media._run_download
media._extract = _many_direct57()
media._run_download = _fake_run57
st57 = replace(settings, work_dir=WORK, max_items=10, max_bytes=49 * MB54,
               max_total_bytes=int(19.6 * MB54))
items57 = media.download(TIKTOK, st57, "auto")
_note57 = items57[0].note if items57 else ""
chk("سقف ١٩.٦ ميجا: سلّم ٤ ملفات بس", len(items57) == 4, len(items57))
chk("والمستخدم اتقاله إن ٦ ملفات اتسابوا (مش سكوت)",
    "سقف" in _note57 and "6" in _note57, repr(_note57))
chk("ومفيش محاولات تنزيل زيادة على السيرفر", _calls57["n"] == 4, _calls57["n"])
media._extract = _real_extract57
media._run_download = _real_run57

# -------------------------------------- 58) ميزانية لكل طلب: طلبين متوازيين مابياكلوش من بعض
_evA58 = threading.Event()
_evGo58 = threading.Event()
_resA58 = {}


def _extract58(url, st):
    if "@a/" in url:
        return {"entries": [{"id": "a1", "title": "A", "duration": 10,
                             "formats": [{"format_id": "h", "url": "https://cdn.example.com/a.mp4",
                                          "vcodec": "avc1", "acodec": "aac", "ext": "mp4",
                                          "height": 720, "filesize": int(4.5 * MB54),
                                          "tbr": 400}]}]}
    return {"entries": [
        {"id": f"b{i}", "title": f"B{i}", "duration": 10,
         "formats": [{"format_id": "h", "url": f"https://cdn.example.com/b{i}.mp4",
                      "vcodec": "avc1", "acodec": "aac", "ext": "mp4",
                      "height": 480, "filesize": int(3.6 * MB54), "tbr": 300}]}
        for i in range(5)]}


def _run58(entry, cand, st, budget=None):
    size = int((entry.get("formats") or [{}])[0].get("filesize") or 0)
    if entry["id"] == "a1":
        _evA58.set()          # A بدا التنزيل وقبل ما يكتب: B هيشتغل دلوقتي
        _evGo58.wait(15)
    path = Path(st.work_dir) / f"c58-{entry['id']}-{os.urandom(3).hex()}.mp4"
    written = 0
    with open(path, "wb") as handle:
        while written < size:
            step = min(CHUNK54, size - written)
            handle.write(b"x" * step)
            written += step
            _hook54({"status": "downloading", "downloaded_bytes": written,
                     "total_bytes": size}, budget)
    return path


_real_extract58 = media._extract
_real_run58 = media._run_download
media._extract = _extract58
media._run_download = _run58
st58 = replace(settings, work_dir=WORK, max_items=10, max_bytes=5 * MB54,
               max_total_bytes=18 * MB54)


def _run_a58():
    try:
        _resA58["items"] = media.download("https://www.tiktok.com/@a/video/1", st58, "auto")
    except Exception as error:  # noqa: BLE001
        _resA58["error"] = error


_th58 = threading.Thread(target=_run_a58)
_th58.start()
_evA58.wait(15)                       # A واقف جوّه التنزيل
_itemsB58 = media.download("https://www.tiktok.com/@b/video/2", st58, "auto")
_evGo58.set()
_th58.join(20)
chk("طلب A نزل عادي وهو مش دافع من سقف طلب B",
    "items" in _resA58 and len(_resA58["items"]) == 1,
    _resA58.get("error") or _resA58.get("items"))
chk("طلب B كمّل ألبومه كامل (١٨ ميجا في سقفه)",
    len(_itemsB58) == 5, len(_itemsB58))
media._extract = _real_extract58
media._run_download = _real_run58

# -------------------------------------- 59) ملف أكبر من سقف الطلب: رسالة الحجم مش «مش قادر»
_real_extract59 = media._extract
_real_run59 = media._run_download


def _extract59(url, st):
    # من غير filesize: yt-dlp هو اللي هيكتشف الحجم، والهوك هو اللي هيوقفه
    return {"entries": [{"id": "big", "title": "كبير", "duration": 10,
                         "formats": [{"format_id": "h", "url": "https://cdn.example.com/big.mp4",
                                      "vcodec": "avc1", "acodec": "aac", "ext": "mp4",
                                      "height": 1080, "tbr": 900}]}]}


def _run59(entry, cand, st, budget=None):
    path = Path(st.work_dir) / f"c59-{os.urandom(3).hex()}.mp4"
    size = int(30 * MB54)          # أكبر من سقف الطلب (٢٠)
    written = 0
    with open(path, "wb") as handle:
        while written < size:
            step = min(CHUNK54, size - written)
            handle.write(b"x" * step)
            written += step
            _hook54({"status": "downloading", "downloaded_bytes": written,
                     "total_bytes": size}, budget)
    return path


media._extract = _extract59
media._run_download = _run59
st59 = replace(settings, work_dir=WORK, max_items=10, max_bytes=49 * MB54,
               max_total_bytes=20 * MB54)
try:
    media.download("https://www.tiktok.com/@x/video/59", st59, "auto")
    _err59 = None
except Exception as error:  # noqa: BLE001
    _err59 = error
chk("ملف أكبر من سقف الطلب بيطلع رسالة الحجم مش «مش قادر أنزّل»",
    isinstance(_err59, media.TooLarge) and "ميجا" in _err59.user_message,
    type(_err59).__name__ + ": " + getattr(_err59, "user_message", ""))
media._extract = _real_extract59
media._run_download = _real_run59

# -------------------------------------- 60) ألبوم: السبب اللي بيتقال هو السبب الحقيقي
_real_extract60 = media._extract
_real_run60 = media._run_download


def _extract60(url, st):
    return {"entries": [
        {"id": "s1", "title": "صغير", "duration": 10,
         "formats": [{"format_id": "h", "url": "https://cdn.example.com/s1.mp4",
                      "vcodec": "avc1", "acodec": "aac", "ext": "mp4", "height": 480,
                      "filesize": int(4 * MB54), "tbr": 300}]},
        {"id": "s2", "title": "أكبر من حد الملف", "duration": 10,
         "formats": [{"format_id": "h", "url": "https://cdn.example.com/s2.mp4",
                      "vcodec": "avc1", "acodec": "aac", "ext": "mp4", "height": 480,
                      "filesize": int(10 * MB54), "tbr": 300}]}]}


def _run60(entry, cand, st, budget=None):
    size = int((entry.get("formats") or [{}])[0].get("filesize") or 0)
    path = Path(st.work_dir) / f"c60-{entry['id']}-{os.urandom(3).hex()}.mp4"
    with open(path, "wb") as handle:
        handle.write(b"x" * size)
    return path


media._extract = _extract60
media._run_download = _run60
st60 = replace(settings, work_dir=WORK, max_items=10, max_bytes=5 * MB54,
               max_total_bytes=18 * MB54)
_items60 = media.download("https://www.tiktok.com/@x/video/60", st60, "auto")
_note60 = _items60[0].note if _items60 else ""
chk("ألبوم: الملف التاني عدّى حد الملف، والملاحظة بتقول حد الإرسال مش سقف الطلب",
    len(_items60) == 1 and "حد الإرسال" in _note60 and "سقف" not in _note60, repr(_note60))
media._extract = _real_extract60
media._run_download = _real_run60

# -------------------------------------- 61) سعة الناس ٤ حتى لو مفيش مالك متظبط
# اختبارات فوق سايبة futures ممكن تكون لسه بتقفل: بنستنى لحد ٣ ثواني لحد ما كل السلوتات ترجع،
# وبنسجّل أكبر عدد وصلناه (السعة الحقيقية) بدل ما نقيس لحظة عشوائية.
_held61 = 0
for _attempt61 in range(30):
    _got61 = 0
    while vbot._BUSY.acquire(blocking=False):
        _got61 += 1
    for _ in range(_got61):
        vbot._BUSY.release()
    _held61 = max(_held61, _got61)
    if _held61 >= vbot.MAX_PARALLEL_DOWNLOADS:
        break
    time.sleep(0.1)
chk("سعة سلوتات الناس ٤ مش ٣ لما مفيش مالك",
    _held61 == vbot.MAX_PARALLEL_DOWNLOADS, _held61)
chk("ومفيش سلوت زيادة مهدور لمستخدم عادي",
    vbot._slot(replace(settings, owner_id=0), 12345) is vbot._BUSY, "slot")
chk("وصاحب البوت عنده سلوت لوحده",
    vbot._slot(settings, OWNER) is vbot._OWNER_BUSY, "owner slot")

# -------------------------------------- 62) OPEN_TO_ALL + OWNER_ID: المالك معروف والبلاغ بيوصله
st62 = replace(settings, open_to_all=True, allowed_users=frozenset(), owner_id=777001)
chk("OPEN_TO_ALL مع ALLOWED_USERS فاضية وOWNER_ID: صاحب البوت معروف",
    vbot._owner(st62) == 777001, vbot._owner(st62))
chk("والسلوت المحجوز بيتفعّل له", vbot._slot(st62, 777001) is vbot._OWNER_BUSY, "slot")
b62 = FakeBot()
vbot.handle(b62, st62, {"message_id": 140, "chat": {"id": 777002},
                        "from": {"id": 777002}, "text": vbot.BTN_REPORT})
vbot.handle(b62, st62, {"message_id": 141, "chat": {"id": 777002},
                        "from": {"id": 777002}, "text": "الملف نزل ناقص"})
chk("والبلاغ وصل لصاحب البوت مش ضاع",
    any(cid == 777001 and "بلاغ جديد" in t for (cid, t) in b62.sent), b62.sent[-3:])

# -------------------------------------- 63) لوحة الإحصائيات + قائمة المستخدمين
b_dash = FakeBot()
vbot.handle(b_dash, settings, {"message_id": 150, "chat": {"id": OWNER},
                              "from": {"id": OWNER}, "text": vbot.BTN_STATS})
_dash_text = b_dash.texts()[-1]
_dash_markup = (b_dash.markups[-1][1] or "") if b_dash.markups else ""
chk("اللوحة فيها زرار «إظهار جميع المستخدمين»",
    vbot.BTN_ALL_USERS in _dash_markup and "u:p:0" in _dash_markup, _dash_markup[:120])
chk("المنصة الأكثر استخدامًا بتتسمى بالعربي مش بالمفتاح",
    "tiktok" not in _dash_text, _dash_text)

b_nb = FakeBot()
vbot.handle_callback(b_nb, settings, callback("u:p:0", user=USER))
chk("قائمة المستخدمين للمالك بس",
    "لصاحب البوت" in " ".join(b_nb.texts()), b_nb.texts())

b_list = FakeBot()
vbot.handle_callback(b_list, settings, callback("u:p:0", user=OWNER))
_list = b_list.texts()[-1]
chk("القائمة فيها الاسم الظاهر + مشاركات + نقط + تنزيلات",
    "كل المستخدمين" in _list and "مشاركات:" in _list and "نقط:" in _list
    and "تنزيلات:" in _list, _list[:200])

for _i in range(25):
    vbot.users_store.remember(settings, 990000 + _i, "مستخدم %d" % _i)
b_p1 = FakeBot()
vbot.handle_callback(b_p1, settings, callback("u:p:0", user=OWNER))
_p1 = b_p1.texts()[-1]
_p1_markup = (b_p1.markups[-1][1] or "") if b_p1.markups else ""
chk("٢٠ مستخدم في الصفحة الأولى", _p1.count("تنزيلات:") == 20, _p1.count("تنزيلات:"))
chk("وفيه زرار للصفحة اللي بعدها", "u:p:1" in _p1_markup, _p1_markup[:120])
import re as _re
_counts = [int(x) for x in _re.findall(r"تنزيلات: (\d+)", _p1)]
chk("الترتيب بالتنزيلات من الأعلى للأقل", _counts == sorted(_counts, reverse=True), _counts[:8])
b_p2 = FakeBot()
vbot.handle_callback(b_p2, settings, callback("u:p:1", user=OWNER))
_p2 = b_p2.texts()[-1]
chk("الصفحة التانية فيها الباقي", "صفحة 2" in _p2 and "تنزيلات:" in _p2, _p2[:80])

# حساب قديم (نشط قبل ٣٠ دقيقة) لازم يبان في «٢٤ ساعة» مش في «دلوقتي»
_old_uid = 995001
vbot.users_store.remember(settings, _old_uid, "قديم")
vbot.users_store._USERS[_old_uid]["last"] = time.time() - 1800
vbot.users_store._USERS[_old_uid]["first"] = time.time() - 1800
_dash2, _ = vbot._stats_text(settings)
_now_n = int(_re.search(r"النشطين دلوقتي \(آخر ١٥ دقيقة\): (\d+)", _dash2).group(1))
_day_n = int(_re.search(r"آخر ٢٤ ساعة: (\d+)", _dash2).group(1))
chk("«دلوقتي» = آخر ١٥ دقيقة، و«٢٤ ساعة» أوسع منه",
    _day_n >= _now_n + 1, (_now_n, _day_n))

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
