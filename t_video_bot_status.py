# -*- coding: utf-8 -*-
"""بوت التنزيل المستقل: رسالة حالة قبل التنزيل، تختفي بعد النتيجة، والملف نفسه بيوصل.

What this suite protects:
  محمد طلب إن البوت يبقى زي البوت الأكاديمي: رسالة "⏳ جاري التنزيل من <المنصة>" الأول،
  وتتعدّل أو تتشال بعد النتيجة. وقبل كده البوت كان بيسيب "بستخرج من X..." في الشات للأبد،
  ولو تليجرام رفض الفيديو (sendVideo بيرفض ملفات مش متوافقة) كان العميل بياخد رسالة
  "تليجرام رفض يستقبله" من غير أي ملف — طريق مسدود. السويت بيثبت التلاتة:
  الحالة بتتفتح وتتقفل صح، والملف بيوصل كـdocument لو الفيديو اترفض، والفشل بيقول سببه
  في نفس رسالة الحالة بدل ما يسيبها معلّقة.
"""
import os
import sys
import tempfile
from pathlib import Path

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
import media                  # noqa: E402
import tg                     # noqa: E402
from settings import load_settings  # noqa: E402

CHAT = 777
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
        self._id = 100
        self.fail_video = fail_video
        self.fail_delete = fail_delete

    def _next(self):
        self._id += 1
        return self._id

    # ---------- اللي bot.py بيستخدمه ----------
    def send_message(self, chat_id, text, reply_to=None):
        mid = self._next()
        self.calls.append(("send_message", text, mid))
        return {"message_id": mid}

    def send_chat_action(self, chat_id, action="upload_video"):
        self.calls.append(("send_chat_action", action))

    def send_video(self, chat_id, path, caption="", width=None, height=None, duration=None, thumb=None):
        if self.fail_video:
            raise tg.TelegramError("Bad Request: wrong file identifier/HTTP URL specified")
        self.calls.append(("send_video", Path(path).name))

    def send_document(self, chat_id, path, caption=""):
        self.calls.append(("send_document", Path(path).name))

    def send_photo(self, chat_id, path, caption=""):
        self.calls.append(("send_photo", Path(path).name))

    def send_audio(self, chat_id, path, caption="", duration=None, title=""):
        self.calls.append(("send_audio", Path(path).name))

    def edit_message_text(self, chat_id, message_id, text):
        self.calls.append(("edit_message_text", message_id, text))

    def delete_message(self, chat_id, message_id):
        if self.fail_delete:
            raise tg.TelegramError("Bad Request: message can't be deleted")
        self.calls.append(("delete_message", message_id))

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


def make_settings():
    base = load_settings(require_token=False)
    from dataclasses import replace
    return replace(base, work_dir=WORK, max_bytes=49 * 1048576, max_items=4, keep_files=True,
                   allowed_users=frozenset())


def fake_item(name="video.mp4", kind="video", size=3 * 1048576):
    path = WORK / name
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024)
    return media.Item(path=path, kind=kind, title="فيديو تجربة", platform="تيك توك",
                      size=size, width=1080, height=1920, duration=12.0)


def message(text=TIKTOK):
    return {"message_id": 1, "chat": {"id": CHAT}, "from": {"id": CHAT}, "text": text}


def final_state(bot, message_id):
    """آخر حاجة حصلت لرسالة الحالة: 'sent' أو 'edited:<text>' أو 'deleted'."""
    state = None
    for call in bot.calls:
        if call[0] == "send_message" and call[2] == message_id:
            state = ("sent", call[1])
        elif call[0] == "edit_message_text" and call[1] == message_id:
            state = ("edited", call[2])
        elif call[0] == "delete_message" and call[1] == message_id:
            state = ("deleted", "")
    return state or ("missing", "")


settings = make_settings()

# --------------------------------------------------------------- 1) نجاح: حالة => مسح => فيديو
bot1 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot1, settings, message())

chk("أول رسالة في الشات هي حالة التنزيل وفيها اسم المنصة",
    bot1.texts() and "⏳ جاري التنزيل من تيك توك" in bot1.texts()[0], bot1.calls[:2])
chk("رسالة الحالة قبل أي إرسال للملف",
    bot1.methods().index("send_message") < bot1.methods().index("send_video"), bot1.methods())
status_id = [c for c in bot1.calls if c[0] == "send_message"][0][2]
chk("الحالة اتشالت بعد نجاح التنزيل",
    ("delete_message", status_id) in bot1.calls, bot1.calls)
chk("والفيديو نفسه اتبعت (مش لينك ولا صورة)",
    ("send_video", "video.mp4") in bot1.calls, bot1.calls)
chk("مفيش رسالة \"بستخرج\" القديمة اللي كانت بتفضل في الشات",
    not any("بستخرج" in t for t in bot1.texts()), bot1.texts())
chk("مفيش حالة معلّقة بعد النجاح (آخر حاجة حصلت للحالة: اتمسحت)",
    final_state(bot1, status_id)[0] == "deleted", final_state(bot1, status_id))

# --------------------------------------------------------------- 2) فشل: الحالة بتتعدّل لسبب حقيقي
bot2 = FakeBot()
reason = media.MESSAGES["blocked"]


def boom(url, st, mode="auto"):
    raise media.MediaError(reason, "TikTok: Unexpected response from webpage request")


vbot.download = boom
vbot.handle(bot2, settings, message())
chk("الفشل اتقال في نفس رسالة الحالة (تعديل، مش رسالة زيادة)",
    bot2.methods().count("send_message") == 1 and "edit_message_text" in bot2.methods(), bot2.methods())
edited = [c for c in bot2.calls if c[0] == "edit_message_text"]
chk("ونص التعديل فيه السبب الحقيقي",
    edited and reason in edited[0][2], edited)
chk("والحالة بقت رسالة الخطأ، مش سايبة \"جاري التنزيل\"",
    final_state(bot2, edited[0][1])[0] == "edited" and "⏳" not in final_state(bot2, edited[0][1])[1],
    final_state(bot2, edited[0][1]) if edited else "")
chk("ومفيش أي ذكر لكوكيز في رسالة الفشل",
    not any(k in t for t in bot2.texts() for k in ("كوكيز", "cookies", "تسجيل دخول")), bot2.texts())

# --------------------------------------------------------------- 3) تليجرام رفض الفيديو => يوصل كملف
bot3 = FakeBot(fail_video=True)
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot3, settings, message())
chk("الفيديو لما تليجرام يرفضه، بيتبعت كملف (الملف بيوصل فعلًا)",
    ("send_document", "video.mp4") in bot3.calls, bot3.calls)
chk("ومفيش طريق مسدود: مش بيقول \"رفض يستقبله\" بدل ما يبعت الملف",
    not any("رفض يستقبله" in t for t in bot3.texts()), bot3.texts())

# --------------------------------------------------------------- 4) مسح الحالة نفسه فشل: الملف لسه بيوصل
bot4 = FakeBot(fail_delete=True)
vbot.handle(bot4, settings, message())
chk("لو مسح رسالة الحالة فشل، الفيديو لسه بيوصل", ("send_video", "video.mp4") in bot4.calls, bot4.calls)

# --------------------------------------------------------------- 5) منصة تانية: الاسم الصح في الحالة
bot5 = FakeBot()
vbot.download = lambda url, st, mode="auto": [fake_item()]
vbot.handle(bot5, settings, message("https://youtu.be/abc123"))
chk("اسم المنصة في الحالة بيتبع اللينك (يوتيوب)",
    bot5.texts() and "⏳ جاري التنزيل من يوتيوب" in bot5.texts()[0], bot5.calls[:2])

# --------------------------------------------------------------- 6) حجم أكبر من الحد: سبب واضح
bot6 = FakeBot()


def too_big(url, st, mode="auto"):
    raise media.TooLarge(120 * 1048576, 49 * 1048576, url, is_local=False)


vbot.download = too_big
vbot.handle(bot6, settings, message())
big = [c for c in bot6.calls if c[0] == "edit_message_text"]
chk("الملف الكبير: رسالة الحالة اتعدّلت لحجم حقيقي وحد حقيقي",
    big and "120.0" in big[0][2] and "49.0" in big[0][2], big)
chk("ومش بتطلب من العميل يشغّل سيرفر محلي (ده كلام صاحب البوت مش مستخدم عام)",
    not any("docker" in t or "Bot API المحلي" in t for t in bot6.texts()), bot6.texts())

# --------------------------------------------------------------- 7) دوال تيليجرام المطلوبة موجودة
chk("tg.Bot فيه edit_message_text وdelete_message",
    callable(getattr(tg.Bot, "edit_message_text", None)) and callable(getattr(tg.Bot, "delete_message", None)))

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
