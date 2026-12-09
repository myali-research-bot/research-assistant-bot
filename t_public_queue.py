# -*- coding: utf-8 -*-
"""الطابور: خمسة غرباء في نفس اللحظة — محدش بياخد «مشغول» وهو لسه مستني دوره.

What this suite protects:
  سعة التنزيل ٤ سلوتات للناس. لما ٥ حسابات مختلفة يبعتوا في نفس الثانية، الخامس كان
  بياخد «البوت مشغول دلوقتي» فورًا — رسالة خطأ لمستخدم مالوش ذنب، ومعاها كان رصيده
  بيتحسب (rate_note كان قبل التنزيل). السويتة دي بتقفل على الطابور وعلى الرصيد.
"""
import os
import sys
import tempfile
import threading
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
USERS = [700001, 700002, 700003, 700004, 700005]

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
        self.lock = threading.Lock()

    def _add(self, kind, chat_id, text=""):
        with self.lock:
            self.sent.append((kind, chat_id, text))

    def send_message(self, chat_id, text, reply_markup=None, reply_to=None):
        self._add("msg", chat_id, text)
        return {"message_id": len(self.sent)}

    def edit_message_text(self, chat_id, message_id, text):
        self._add("edit", chat_id, text)
        return True

    def delete_message(self, chat_id, message_id):
        self._add("del", chat_id, "")
        return True

    def send_chat_action(self, chat_id, action="upload_video"):
        return True

    def send_video(self, chat_id, path, caption="", **kw):
        self._add("video", chat_id, str(path))
        return {"message_id": 1}

    def send_document(self, chat_id, path, caption="", **kw):
        self._add("doc", chat_id, str(path))
        return {"message_id": 1}

    def send_photo(self, chat_id, path, caption="", **kw):
        self._add("photo", chat_id, str(path))
        return {"message_id": 1}

    def send_audio(self, chat_id, path, caption="", **kw):
        self._add("audio", chat_id, str(path))
        return {"message_id": 1}

    def send_media_group(self, chat_id, paths, caption=""):
        self._add("group", chat_id, str(paths))
        return [{"message_id": 1}]

    def texts(self, chat_id):
        with self.lock:
            return [t for kind, cid, t in self.sent if cid == chat_id and kind in ("msg", "edit")]

    def videos(self, chat_id):
        with self.lock:
            return [t for kind, cid, t in self.sent if cid == chat_id and kind in ("video", "doc")]


def reset():
    with users_store._LOCK:
        users_store._USERS.clear()
    vbot._BUSY = threading.Semaphore(vbot.MAX_PARALLEL_DOWNLOADS)
    vbot._OWNER_BUSY = threading.Semaphore(1)
    with vbot._ACTIVE_LOCK:
        vbot._ACTIVE.clear()


def slow_download(seconds=1.0, size_mb=2.0):
    def _run(*a, **k):
        time.sleep(seconds)
        path = WORK / ("d-%d.mp4" % int(time.time() * 1000))
        path.write_bytes(b"\x00" * 32)
        return [media.Item(path=path, kind="video", title="t", platform="generic",
                           size=int(size_mb * MB), highest=True)]
    return _run


def message(uid):
    return {"chat": {"id": uid}, "from": {"id": uid, "first_name": "U"},
            "text": "https://example.com/v/%d" % uid}


# ================================================ ١) السلوك: ٥ غرباء في نفس اللحظة
reset()
vbot.download = slow_download(1.0)
_FIELDS = getattr(vs.Settings, "__dataclass_fields__", {})
SET = replace(vs.load_settings(require_token=False), work_dir=WORK, open_to_all=True,
              owner_id=OWNER, keep_files=True,
              **({"queue_wait": 20.0} if "queue_wait" in _FIELDS else {}))
fake = FakeBot()
threads = [threading.Thread(target=vbot.handle, args=(fake, SET, message(uid))) for uid in USERS]
for t in threads:
    t.start()
for t in threads:
    t.join(60)

got = {uid: len(fake.videos(uid)) for uid in USERS}
chk("الخمسة كلهم أخدوا فيديو", all(count == 1 for count in got.values()), got)
busy = {uid: any("مشغول" in t for t in fake.texts(uid)) for uid in USERS}
chk("محدش أخد «البوت مشغول»", not any(busy.values()), busy)
queued = {uid: any("الطابور" in t for t in fake.texts(uid)) for uid in USERS}
chk("اللي استنى شاف إنه في الطابور", any(queued.values()), queued)
counters = {uid: users_store.window(uid)[1] for uid in USERS}
chk("كل الخمسة اتحسبوا مرة واحدة", all(v == 1 for v in counters.values()), counters)

# ================================================ ٣) الطابور مش بيمتد لآخر اليوم
reset()
held = [vbot._BUSY.acquire(blocking=False) for _ in range(vbot.MAX_PARALLEL_DOWNLOADS)]
chk("السلوتات محجوزة", all(held), held)
SHORT = replace(SET, queue_wait=0.4) if "queue_wait" in _FIELDS else SET
fake = FakeBot()
started = time.time()
vbot.handle(fake, SHORT, message(700009))
waited = time.time() - started
chk("بعد مهلة الطابور بيرفض برسالة واضحة", any("مشغول" in t for t in fake.texts(700009)),
    fake.texts(700009))
chk("مش بيستنى أكتر من المهلة", waited < 3.0, waited)
chk("ومفيش عدّاد اتحسب عليه", users_store.window(700009)[1] == 0,
    users_store.window(700009))
chk("رسالة التحذير مش مكررة (⚠️ ⏳)", not any("⚠️ ⏳" in t for t in fake.texts(700009)),
    fake.texts(700009))
for _ in range(vbot.MAX_PARALLEL_DOWNLOADS):
    vbot._BUSY.release()

# ================================================ ٤) الإعدادات اللي بنى عليها
chk("سعة الناس ٤", vbot.MAX_PARALLEL_DOWNLOADS == 4, vbot.MAX_PARALLEL_DOWNLOADS)
chk("فيه مهلة طابور في الإعدادات", getattr(vs, "DEFAULT_QUEUE_WAIT", 0) > 0,
    "مفيش أي مهلة انتظار: الرفض فوري")

print("\n%d فحص كلهم نجحوا" % n)
