# -*- coding: utf-8 -*-
"""الستور وقع (STORE_TOKEN مرفوض): المستخدم لازم يكمل شغل عادي.

What this suite protects:
  • STORE_TOKEN بقى مرفوض من GitHub (401 Bad credentials) وكل الكتابة في الستور فشلت.
    ده ممنوع يوصل للمستخدم: التنزيل و/start والبلاغ لازم يشتغلوا زي ما هما، والفشل
    يتسجل في اللوج بس. أي استثناء بيطلع من users_store/record_delivery/record_start
    معناه إن مستخدم طلب تنزيل وماخدش حاجة عشان الإحصاء وقع.
"""
import io
import os
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

os.environ["STORE_TOKEN"] = "bad-token-401"
os.environ["STORE_REPO"] = "myali-research-bot/research-bot-store"
HERE = os.path.dirname(os.path.abspath(__file__))
VB = os.path.join(HERE, "video_bot")
WORK = Path(tempfile.mkdtemp())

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

# كل نداء شبكة في التست ده بيرجع نفس رد GitHub الحقيقي: 401 Bad credentials.
CALLS = []


def _denied(request, *args, **kwargs):
    CALLS.append(getattr(request, "full_url", str(request)))
    raise urllib.error.HTTPError(
        getattr(request, "full_url", "https://api.github.com"), 401, "Unauthorized", {},
        io.BytesIO(b'{"message": "Bad credentials", "status": "401"}'))


urllib.request.urlopen = _denied

import bot as vbot            # noqa: E402
import media                  # noqa: E402
import tg                     # noqa: E402
import users_store            # noqa: E402
import record_delivery        # noqa: E402
from settings import load_settings  # noqa: E402

vbot._playable = lambda path: True
vbot.PER_HOUR, vbot.PER_DAY = 1000, 5000

_real_gai = media.socket.getaddrinfo


def _fake_gai(host, port, *args, **kwargs):
    ip = "93.184.216.34"
    return [(media.socket.AF_INET, media.socket.SOCK_STREAM, 6, "", (ip, port or 0))]


media.socket.getaddrinfo = _fake_gai

USER, OWNER = 777, 900001
SET = replace(load_settings(require_token=False), work_dir=WORK, max_bytes=49 * 1048576,
              max_items=4, keep_files=True, allowed_users=frozenset({USER}), owner_id=OWNER)

n = 0


def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


class FakeBot:
    def __init__(self):
        self.sent = []
        self.files = []
        self._id = 100

    def _next(self):
        self._id += 1
        return self._id

    def send_message(self, chat_id, text, reply_to=None, reply_markup=None):
        self.sent.append((chat_id, text))
        return {"message_id": self._next()}

    def send_chat_action(self, chat_id, action="upload_video"):
        pass

    def send_video(self, chat_id, path, caption="", width=None, height=None, duration=None,
                   thumb=None, reply_markup=None):
        self.files.append(("video", chat_id))

    def send_document(self, chat_id, path, caption="", reply_markup=None):
        self.files.append(("document", chat_id))

    def send_photo(self, chat_id, path, caption="", reply_markup=None):
        self.files.append(("photo", chat_id))

    def send_audio(self, chat_id, path, caption="", duration=None, title="", reply_markup=None):
        self.files.append(("audio", chat_id))

    def send_media_group(self, chat_id, paths, caption=""):
        self.files.append(("group", chat_id))

    def edit_message_text(self, chat_id, message_id, text):
        self.sent.append((chat_id, text))

    def delete_message(self, chat_id, message_id):
        pass

    def answer_callback_query(self, callback_query_id, text="", show_alert=False):
        pass


def msg(text):
    return {"message_id": 1, "chat": {"id": USER}, "from": {"id": USER}, "text": text}


def item():
    path = WORK / "video.mp4"
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 1024)
    return media.Item(path=path, kind="video", title="فيديو", platform="تيك توك",
                      size=3 * 1048576, width=1080, height=1920, duration=12.0)


# ---------------------------------------------------------------- ١) تنزيل عادي
b1 = FakeBot()
vbot.download = lambda url, st, mode="auto": [item()]
vbot.handle(b1, SET, msg("https://www.tiktok.com/@u/video/1"))
chk("تنزيل عادي: الفيديو اتبعت للمستخدم والستور وقع",
    ("video", USER) in b1.files, b1.files)
chk("ومفيش استثناء طلع للمستخدم", any("⏳" in t for c, t in b1.sent), b1.sent[:2])

# ---------------------------------------------------------------- ٢) /start
b2 = FakeBot()
vbot.handle(b2, SET, msg(vbot.BTN_START))
chk("/start بيرد على المستخدم والستور وقع", len(b2.sent) >= 1, b2.sent)

# ---------------------------------------------------------------- ٣) بلاغ
b3 = FakeBot()
vbot.handle(b3, SET, msg(vbot.BTN_REPORT))
vbot.handle(b3, SET, msg("الملف نزل ناقص"))
chk("البلاغ بيوصل لصاحب البوت والستور وقع",
    any(cid == OWNER for cid, t in b3.sent), b3.sent[-3:])

# ---------------------------------------------------------------- ٤) الدوال نفسها بترجع False مش بترمي
chk("users_store.flush بترجع False مش استثناء", users_store.flush(SET, force=True) is False, "raised")
chk("record_delivery.record بترجع False مش استثناء",
    record_delivery.record({"fp": "x", "result": "ok"}) is False, "raised")
chk("وفيه محاولة شبكة فعلية اترفضت (يعني التست بيمر في المسار الحقيقي)",
    len(CALLS) >= 2, CALLS[:3])

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
