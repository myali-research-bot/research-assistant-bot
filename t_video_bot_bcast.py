# -*- coding: utf-8 -*-
"""البث في بوت التحميل مابيتشعّش لوحده: معاينة + تأكيد صاحب البوت.

What this suite protects:
  محمد طلب: «خليه يديني تاكيد قبل ارسال الرساله بعد كدا». قبل كده `/broadcast`
  (وزرار «📣 إرسال رسالة») كان بيبعت لكل المستخدمين على طول بمجرد ما يكتب النص —
  مفيش مراجعة ولا رجوع. السويتة دي بتقفل على إن: مفيش رسالة بتطلع لحد قبل تأكيد
  صريح من صاحب البوت، والتأكيد/الإلغاء لصاحب البوت بس، والمعاينة بتبطل بعد وقت.
"""
import json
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
import settings as vs       # noqa: E402
import users_store          # noqa: E402

OWNER = 1000
PEOPLE = [2001, 2002, 2003]
SET = replace(vs.load_settings(require_token=False), work_dir=WORK, open_to_all=True,
              owner_id=OWNER, keep_files=True)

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

    def send_message(self, chat_id, text, reply_markup=None, reply_to=None):
        self.sent.append({"to": chat_id, "text": text, "markup": reply_markup})
        return {"message_id": len(self.sent)}

    def edit_message_text(self, chat_id, message_id, text):
        self.sent.append({"to": chat_id, "text": text, "markup": None})
        return True

    def delete_message(self, chat_id, message_id):
        return True

    def send_chat_action(self, chat_id, action="upload_video"):
        return True

    def answer_callback_query(self, callback_id, text="", show_alert=False):
        return True

    def to(self, chat_id):
        return [m for m in self.sent if m["to"] == chat_id]

    def delivered(self, body):
        """مين وصلته الرسالة دي بالظبط؟"""
        return sorted(m["to"] for m in self.sent if m["text"] == body)


def pending():
    """البث المعلّق. الكود القديم مالوش الحالة دي خالص، فبترجع فاضية."""
    return getattr(vbot, "_BROADCAST_PENDING", {}) or {}


def reset():
    with users_store._LOCK:
        users_store._USERS.clear()
    getattr(vbot, "_BROADCAST_PENDING", {}).clear()
    for uid in [OWNER] + PEOPLE:
        users_store.remember(SET, uid, "u%d" % uid)


def press(fake, uid, data):
    vbot.handle_callback(fake, SET, {
        "id": "cb1", "data": data, "from": {"id": uid},
        "message": {"message_id": 1, "chat": {"id": uid}}})


def say(fake, uid, text):
    vbot.handle(fake, SET, {"message_id": 1, "chat": {"id": uid},
                            "from": {"id": uid, "first_name": "u"}, "text": text})


BODY = "شاركوا البوت مع أصحابكم 🙌"

# ---------------------------------------------------------------- ١) الكتابة لوحدها مش كفاية
reset()
fake = FakeBot()
say(fake, OWNER, "/broadcast " + BODY)
chk("مفيش رسالة طلعت للناس بمجرد ما المالك كتب", fake.delivered(BODY) == [],
    fake.delivered(BODY))
preview = [m for m in fake.to(OWNER) if "معاينة" in m["text"]]
chk("المالك شاف معاينة", len(preview) == 1, fake.to(OWNER))
chk("المعاينة فيها نص الرسالة نفسه", BODY in preview[0]["text"], preview[0]["text"])
chk("المعاينة بتقول عدد اللي هيوصلهم", str(len(PEOPLE)) in preview[0]["text"],
    preview[0]["text"])
markup = preview[0]["markup"] or ""
chk("المعاينة فيها زرار تأكيد وزرار إلغاء",
    "bc:ok" in markup and "bc:no" in markup, markup)
chk("مفيش بث اتبعت من غير تأكيد", len(pending()) == 1,
    pending())

# ---------------------------------------------------------------- ٢) التأكيد بيبعت مرة واحدة
fake = FakeBot()
press(fake, OWNER, "bc:ok")
chk("بعد التأكيد الرسالة وصلت لكل الناس", fake.delivered(BODY) == sorted(PEOPLE),
    fake.delivered(BODY))
chk("المالك أخد ملخص بالعدّاد",
    any("البث خلص" in m["text"] and "وصل 3" in m["text"] for m in fake.to(OWNER)),
    [m["text"] for m in fake.to(OWNER)])
chk("التأكيد بيتشال بعد الاستخدام", not pending(), pending())

fake = FakeBot()
press(fake, OWNER, "bc:ok")
chk("ضغطة تأكيد تانية مابتبعتش حاجة", fake.delivered(BODY) == [], fake.delivered(BODY))

# ---------------------------------------------------------------- ٣) الإلغاء
reset()
fake = FakeBot()
say(fake, OWNER, "/broadcast " + BODY)
press(fake, OWNER, "bc:no")
chk("زرار الإلغاء مابيبعتش حاجة", fake.delivered(BODY) == [], fake.delivered(BODY))
chk("وقال للمالك إن مفيش حاجة اتبعتت",
    any("مفيش حاجة اتبعتت" in m["text"] for m in fake.to(OWNER)),
    [m["text"] for m in fake.to(OWNER)])

reset()
fake = FakeBot()
say(fake, OWNER, "/broadcast " + BODY)
say(fake, OWNER, "الغاء")
chk("كلمة «الغاء» بتلغي البث", fake.delivered(BODY) == [], fake.delivered(BODY))
chk("والبث المعلّق اتشال", not pending(), pending())

reset()
fake = FakeBot()
say(fake, OWNER, "/broadcast " + BODY)
say(fake, OWNER, "/cancel")
chk("‏/cancel بيلغي البث كمان", fake.delivered(BODY) == [], fake.delivered(BODY))

# ---------------------------------------------------------------- ٤) التأكيد لصاحب البوت بس
reset()
fake = FakeBot()
say(fake, OWNER, "/broadcast " + BODY)
press(fake, PEOPLE[0], "bc:ok")
chk("مستخدم عادي مايقدرش يأكّد البث", fake.delivered(BODY) == [], fake.delivered(BODY))
chk("وقاله إن الزرار لصاحب البوت",
    any("لصاحب البوت" in m["text"] for m in fake.to(PEOPLE[0])),
    [m["text"] for m in fake.to(PEOPLE[0])])
chk("والبث لسه مستني تأكيد المالك", len(pending()) == 1,
    pending())

fake = FakeBot()
press(fake, PEOPLE[0], "bc:no")
chk("ومستخدم عادي مايقدرش يلغي بث المالك", len(pending()) == 1,
    pending())

# ---------------------------------------------------------------- ٥) المعاينة بتبطل بالوقت
reset()
fake = FakeBot()
say(fake, OWNER, "/broadcast " + BODY)
pending()[OWNER]["ts"] = time.time() - (vbot.BROADCAST_TTL + 60)
fake = FakeBot()
press(fake, OWNER, "bc:ok")
chk("معاينة قديمة مابتبعتش حاجة", fake.delivered(BODY) == [], fake.delivered(BODY))
chk("والمالك عرف إن المعاينة بطلت",
    any("قعدت أكتر" in m["text"] for m in fake.to(OWNER)),
    [m["text"] for m in fake.to(OWNER)])

# ---------------------------------------------------------------- ٦) زرار «إرسال رسالة» زي /broadcast
reset()
fake = FakeBot()
say(fake, OWNER, vbot.BTN_SEND)
say(fake, OWNER, BODY)
chk("زرار «إرسال رسالة» بيعرض معاينة برضه", fake.delivered(BODY) == [],
    fake.delivered(BODY))
chk("والزرار كمان بيستنى تأكيد", len(pending()) == 1, pending())
fake = FakeBot()
press(fake, OWNER, "bc:ok")
chk("وبعد التأكيد بيوصل", fake.delivered(BODY) == sorted(PEOPLE), fake.delivered(BODY))

# ---------------------------------------------------------------- ٧) غير المالك مايستخدمش الأمر
reset()
fake = FakeBot()
say(fake, PEOPLE[0], "/broadcast " + BODY)
chk("مستخدم عادي مايبدأش بث", fake.delivered(BODY) == [] and not pending(),
    fake.delivered(BODY))
chk("وقاله إن الأمر لصاحب البوت",
    any("لصاحب البوت" in m["text"] for m in fake.to(PEOPLE[0])),
    [m["text"] for m in fake.to(PEOPLE[0])])

print("\n%d فحص كلهم نجحوا" % n)
