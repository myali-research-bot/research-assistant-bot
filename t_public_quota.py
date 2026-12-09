# -*- coding: utf-8 -*-
"""سقف الميجا اليومي لكل مستخدم: البوت مفتوح للناس، ومحدش يسحب السيرفر كله.

What this suite protects:
  البوت بقى مفتوح للعامة (OPEN_TO_ALL=1). كان فيه حد لينكات (١٠/ساعة، ٣٠/يوم) بس
  مفيش أي حد حجم: حساب واحد يقدر يطلب ١٠ لينكات × ٢ جيجا = ٢٠ جيجا في الساعة من
  نفس السيرفر. السويتة دي بتقفل على السقف ده، وعلى إن الطلب اللي اترفض (مشغول)
  ماياكلش من رصيد المستخدم — قبل كده كان بيتحسب قبل ما التنزيل يبدأ أصلًا.
"""
import os
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
VB = os.path.join(HERE, "video_bot")
WORK = Path(tempfile.mkdtemp())

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.pop("STORE_TOKEN", None)
os.environ.pop("STORE_REPO", None)

sys.path.insert(0, VB)

import bot as vbot          # noqa: E402
import media                # noqa: E402
import settings as vs       # noqa: E402
import users_store          # noqa: E402

MB = 1048576
OWNER = 1
USER = 700001
CAP = 1

_FIELDS = getattr(vs.Settings, "__dataclass_fields__", {})
SET = replace(vs.load_settings(require_token=False), work_dir=WORK, open_to_all=True,
              owner_id=OWNER, keep_files=True,
              **({"max_mb_per_day": CAP, "queue_wait": 0.0}
                 if "max_mb_per_day" in _FIELDS else {}))

n = 0


def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


class FakeBot:
    """بوت وهمي بيسجّل كل نداء بدل ما يبعته لتليجرام."""

    def __init__(self):
        self.sent = []

    def send_message(self, chat_id, text, reply_markup=None, reply_to=None):
        self.sent.append(("msg", chat_id, text))
        return {"message_id": len(self.sent)}

    def edit_message_text(self, chat_id, message_id, text):
        self.sent.append(("edit", chat_id, text))
        return True

    def delete_message(self, chat_id, message_id):
        self.sent.append(("del", chat_id, ""))
        return True

    def send_chat_action(self, chat_id, action="upload_video"):
        return True

    def send_video(self, chat_id, path, caption="", **kw):
        self.sent.append(("video", chat_id, str(path)))
        return {"message_id": 1}

    def send_document(self, chat_id, path, caption="", **kw):
        self.sent.append(("doc", chat_id, str(path)))
        return {"message_id": 1}

    def send_photo(self, chat_id, path, caption="", **kw):
        self.sent.append(("photo", chat_id, str(path)))
        return {"message_id": 1}

    def send_audio(self, chat_id, path, caption="", **kw):
        self.sent.append(("audio", chat_id, str(path)))
        return {"message_id": 1}

    def send_media_group(self, chat_id, paths, caption=""):
        self.sent.append(("group", chat_id, str(paths)))
        return [{"message_id": 1}]

    def texts(self, chat_id):
        return [t for kind, cid, t in self.sent if cid == chat_id and kind in ("msg", "edit")]

    def files(self, chat_id):
        return [t for kind, cid, t in self.sent if cid == chat_id and kind in ("video", "doc", "photo")]


def reset():
    with users_store._LOCK:
        users_store._USERS.clear()
    vbot._BUSY = vbot.threading.Semaphore(vbot.MAX_PARALLEL_DOWNLOADS)
    vbot._OWNER_BUSY = vbot.threading.Semaphore(1)
    with vbot._ACTIVE_LOCK:
        vbot._ACTIVE.clear()


def fake_item(size_mb=2.0, name=None):
    path = WORK / (name or ("x-%d.mp4" % int(time.time() * 1000000)))
    path.write_bytes(b"\x00" * 32)
    return media.Item(path=path, kind="video", title="t", platform="generic",
                      size=int(size_mb * MB), highest=True)


def send(fake, uid, url):
    vbot.handle(fake, SET, {"chat": {"id": uid}, "from": {"id": uid, "first_name": "U"},
                            "text": url})


# ============================================================ ١) السلوك: السقف بيوقف الطلب
# الفحص ده هو العيب نفسه: قبل الفيكس مفيش أي سقف، فالتالت بينزل زي الأول.
reset()
vbot.download = lambda *a, **k: [fake_item(0.6)]
fake = FakeBot()
for i in range(1, 4):
    send(fake, USER, "https://example.com/v/%d" % i)
files = len(fake.files(USER))
chk("تالت طلب بعد ما عدّى سقف اليوم مابينزلش", files == 2, "نزل %d ملفات بدل ٢" % files)
chk("وقّالوا ليه السبب برقم السقف",
    any(("وصلت لحد" in t) and (str(CAP) in t) for t in fake.texts(USER)), fake.texts(USER))

# ============================================================ ٢) السقف موجود ومقروء
chk("فيه سقف ميجا يومي في الإعدادات وفيه دالة بتحسبه",
    hasattr(vs, "DEFAULT_MB_PER_DAY") and hasattr(vbot, "quota_hit"),
    "مالوش سقف ميجا يومي خالص")
chk("السقف الافتراضي مش صغير", getattr(vs, "DEFAULT_MB_PER_DAY", 0) >= 1000,
    getattr(vs, "DEFAULT_MB_PER_DAY", None))
os.environ["MAX_MB_PER_DAY"] = "250"
chk("MAX_MB_PER_DAY من البيئة بيتقرا",
    vs.load_settings(require_token=False).max_mb_per_day == 250,
    getattr(vs.load_settings(require_token=False), "max_mb_per_day", None))
os.environ.pop("MAX_MB_PER_DAY", None)

# ============================================================ ٣) عدّاد الميجا
reset()
users_store.note_bytes(SET, USER, 12.5)
chk("الميجا بتتسجل وتتجمع", abs(users_store.bytes_today(USER)[0] - 12.5) < 0.01,
    users_store.bytes_today(USER)[0])
users_store.note_bytes(SET, USER, 0)
chk("صفر ميجا مش بيتسجل", abs(users_store.bytes_today(USER)[0] - 12.5) < 0.01,
    users_store.bytes_today(USER)[0])
with users_store._LOCK:
    users_store._USERS[USER]["bytes"].append([time.time() - 90000, 500.0])
chk("أي ميجا أقدم من ٢٤ ساعة بتخرج من الحساب",
    abs(users_store.bytes_today(USER)[0] - 12.5) < 0.01, users_store.bytes_today(USER)[0])

# ============================================================ ٤) رسالة السقف
reset()
chk("تحت السقف مفيش رسالة", vbot.quota_hit(SET, USER) is None, vbot.quota_hit(SET, USER))
users_store.note_bytes(SET, USER, CAP + 5)
msg = vbot.quota_hit(SET, USER) or ""
chk("عدّى السقف: رسالة فيها الرقم", str(CAP) in msg and "وصلت لحد" in msg, msg)
chk("الرسالة بتقول إمتى يرجع", "تقدر ترجع" in msg, msg)
users_store.note_bytes(SET, OWNER, CAP + 500)
chk("صاحب البوت مش محجوز على نفسه", vbot.quota_hit(SET, OWNER) is None,
    vbot.quota_hit(SET, OWNER))

# ============================================================ ٥) الطلب اللي اترفض مش بياكل رصيد
reset()
held = [vbot._BUSY.acquire(blocking=False) for _ in range(vbot.MAX_PARALLEL_DOWNLOADS)]
chk("كل السلوتات محجوزة للتجربة", all(held), held)
fake = FakeBot()
send(fake, USER, "https://example.com/v/busy")
hour, day, _ = users_store.window(USER)
chk("طلب اترفض بـ«مشغول» مالوش عدّاد", (hour, day) == (0, 0), (hour, day))
chk("وقّالوا ليه إن البوت مشغول", any("مشغول" in t for t in fake.texts(USER)), fake.texts(USER))
for _ in range(vbot.MAX_PARALLEL_DOWNLOADS):
    vbot._BUSY.release()

# ============================================================ ٦) الطلب اللي نزل بيتحسب
reset()
vbot.download = lambda *a, **k: [fake_item(0.3)]
fake = FakeBot()
send(fake, USER, "https://example.com/v/ok")
chk("التنزيل الناجح بيتحسب في عدّاد اللينكات", users_store.window(USER)[1] == 1,
    users_store.window(USER))
used, _ = users_store.bytes_today(USER)
chk("والميجا اللي اتبعتت بتتسجل", abs(used - 0.3) < 0.02, used)

print("\n%d فحص كلهم نجحوا" % n)
