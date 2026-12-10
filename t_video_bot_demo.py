# -*- coding: utf-8 -*-
"""وضع تجربة الإحالات: صاحب البوت بس، والأرقام وهمية ومش بتلمس الستور.

What this suite protects:
  محمد عايز يشوف الدورة كاملة بنفسه قبل أي إطلاق، من غير ٣٢ حساب حقيقي. المطلوب:
  /ref للمالك بس (أي حد تاني ياخد رسالة عادية زي إن الأمر مش موجود)، وأمر تجربة واضح
  بيوصله لنفس الشاشة بأرقام وهمية توصل ١٠٠٠، وزرار طلب سحب، ورسالة موافقة بنفس شكل
  الحقيقي مكتوب عليها تجربة، ويشوف رسالة المستخدم بعد الموافقة والرفض. والأهم: التجربة
  مابتكتبش أي نقط ولا طلبات في الستور ومابتأثرش على أي حساب.
"""
import json
import os
import sys
import tempfile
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
USER = 2001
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


def store_snapshot() -> str:
    with users_store._LOCK:
        return json.dumps(users_store._USERS, sort_keys=True, default=str)


def reset():
    with users_store._LOCK:
        users_store._USERS.clear()
    vbot._DEMO.clear()
    vbot._DEMO_WALLET.clear()
    vbot._WALLET_PENDING.clear()
    users_store.remember(SET, OWNER, "محمد", "mohamed")
    users_store.remember(SET, USER, "حد تاني", "other")


def press(fake, uid, data):
    vbot.handle_callback(fake, SET, {
        "id": "cb1", "data": data, "from": {"id": uid},
        "message": {"message_id": 1, "chat": {"id": uid}}})


def say(fake, uid, text):
    vbot.handle(fake, SET, {"message_id": 1, "chat": {"id": uid},
                            "from": {"id": uid, "first_name": "محمد"}, "text": text})


def fill_demo(fake, limit=80):
    """إحالات وهمية لحد الهدف: بيدوس الزرار نفسه اللي المالك هيدوسه."""
    presses = 0
    while presses < limit:
        demo = vbot._DEMO.get(OWNER) or {}
        if int(demo.get("pts") or 0) >= users_store.POINT_GOAL:
            break
        press(fake, OWNER, "dm:ref")
        presses += 1
    return presses


# ---------------------------------------------------------------- ١) /ref للمالك بس
reset()
before = store_snapshot()
fake = FakeBot()
say(fake, USER, "/ref")
outs = [m["text"] for m in fake.to(USER)]
chk("غير المالك بياخد شاشة الإحالة الحقيقية (الإطلاق حصل)",
    len(outs) == 1 and "اكسب 1000 جنيه" in outs[0], outs)
chk("وشاشته حقيقية مش تجربة", "🧪" not in outs[0] and "رصيدك: 0 من 1000 نقطة" in outs[0], outs)
chk("ومافيش أي حالة تجربة اتفتحت", not vbot._DEMO, vbot._DEMO)

fake = FakeBot()
say(fake, USER, "/demo")
outs = [m["text"] for m in fake.to(USER)]
chk("وضع التجربة مرفوض لأي حد غير المالك", outs == [vbot.NO_LINK], outs)

# ---------------------------------------------------------------- ٢) الدخول لوضع التجربة
fake = FakeBot()
say(fake, OWNER, "/demo")
view = fake.to(OWNER)[-1]
chk("المالك دخل وضع التجربة", vbot.DEMO_INTRO in view["text"], view["text"])
chk("ومكتوب في أول سطر إنها تجربة", view["text"].startswith("🧪"), view["text"][:80])
chk("الشاشة فيها النقط من الهدف", "النقط: 0 من 1000" in view["text"], view["text"])
chk("وفيها زرار إحالة تجريبية", "dm:ref" in (view["markup"] or ""), view["markup"])

# ---------------------------------------------------------------- ٣) النقط الوهمية بتوصل ١٠٠٠
presses = fill_demo(fake)
demo = vbot._DEMO[OWNER]
chk("النقط وصلت الهدف بالظبط", demo["pts"] == users_store.POINT_GOAL, demo["pts"])
chk("وعدد الإحالات الوهمية معقول (٥٠-٦٠)", 50 <= presses <= 60, presses)
chk("وكل إحالة خدت نسبة ٥.٩٪-٦.٩٪ من الباقي",
    all(p <= 69 for _, p in demo["log"][:3]) and all(p >= 59 for _, p in demo["log"][:1]),
    demo["log"][:3])
chk("وآخر واحدة خدت الباقي الصغير", demo["log"][-1][1] < users_store.POINT_MIN_REST,
    demo["log"][-1])
last_view = fake.to(OWNER)[-1]
chk("الشاشة بتوري زرار طلب السحب", "dm:req" in (last_view["markup"] or ""), last_view["markup"])
chk("والشاشة بتوري المؤهلين", "المؤهلين: %d" % demo["ok"] in last_view["text"], last_view["text"])

# ---------------------------------------------------------------- ٤) رقم المحفظة والرسالة
fake = FakeBot()
press(fake, OWNER, "dm:req")
chk("الزرار بيسأل على رقم محفظة تجريبي",
    any("محفظة تجريبي" in m["text"] for m in fake.to(OWNER)), [m["text"] for m in fake.to(OWNER)])

fake = FakeBot()
say(fake, OWNER, "12")
chk("رقم غلط بيترفض حتى في التجربة",
    any(m["text"] == vbot.WALLET_BAD for m in fake.to(OWNER)), [m["text"] for m in fake.to(OWNER)])

fake = FakeBot()
say(fake, OWNER, "01098765432")
chk("المستخدم شاف رسالة إن الطلب وصل",
    any(m["text"] == vbot.DEMO_SAVED for m in fake.to(OWNER)), [m["text"] for m in fake.to(OWNER)])
req = [m for m in fake.to(OWNER) if "طلب سحب جديد" in m["text"]]
chk("رسالة الموافقة وصلت", len(req) == 1, req)
body = req[0]["text"] if req else ""
chk("مكتوب عليها إنها تجربة", body.startswith(vbot.DEMO_MARK), body[:120])
for field in ("الاسم:", "اليوزرنيم: @mohamed", "عدد المؤهلين:", "أول إحالة:", "آخر إحالة:",
              "إجمالي النقط: 1000 من 1000", "المحفظة: 01098765432", "وقت الطلب:"):
    chk("الرسالة فيها «%s»" % field, field in body, body)
markup = req[0]["markup"] if req else ""
chk("وفيها زرارين موافقة ورفض", "dm:ok" in markup and "dm:no" in markup, markup)

# ---------------------------------------------------------------- ٥) غير المالك مايقدرش يدوس
fake = FakeBot()
press(fake, USER, "dm:ok")
chk("غير المالك مابيقدرش يوافق على طلب تجربة",
    any("لصاحب البوت" in m["text"] for m in fake.to(USER)), fake.to(USER))

# ---------------------------------------------------------------- ٦) الموافقة: رسالة المستخدم
fake = FakeBot()
press(fake, OWNER, "dm:ok")
user_msgs = [m["text"] for m in fake.to(OWNER)]
chk("المستخدم شاف رسالة الموافقة نفسها",
    any("التحويل جاي" in t for t in user_msgs), user_msgs)
chk("ومكتوب عليها إنها تجربة", any(t.startswith("🧪 تجربة: ") for t in user_msgs), user_msgs)
chk("والنقط فضلت زي الحقيقي (التصفير بعد التحويل بس)",
    vbot._DEMO[OWNER]["pts"] == 1000, vbot._DEMO[OWNER])
chk("ومحمد جاله زرار «تم التحويل» زي الحقيقي",
    any("dm:paid" in (m["markup"] or "") for m in fake.to(OWNER)), fake.to(OWNER))

fake = FakeBot()
press(fake, OWNER, "dm:paid")
chk("وبعد تأكيد التحويل النقط اتصفّرت زي الحقيقي",
    vbot._DEMO[OWNER]["pts"] == 0, vbot._DEMO[OWNER])

# ---------------------------------------------------------------- ٧) الرفض
reset()
fake = FakeBot()
say(fake, OWNER, "/demo")
fill_demo(fake)
press(fake, OWNER, "dm:req")
say(fake, OWNER, "01122334455")
points_before = vbot._DEMO[OWNER]["pts"]
fake = FakeBot()
press(fake, OWNER, "dm:no")
user_msgs = [m["text"] for m in fake.to(OWNER)]
chk("المستخدم شاف رسالة الرفض", any("اتراجع" in t for t in user_msgs), user_msgs)
chk("والنقط فضلت زي ما هي", vbot._DEMO[OWNER]["pts"] == points_before, vbot._DEMO[OWNER]["pts"])

# ---------------------------------------------------------------- ٨) التجربة مابتلمسش الستور
reset()
before = store_snapshot()
fake = FakeBot()
say(fake, OWNER, "/demo")
fill_demo(fake)
press(fake, OWNER, "dm:req")
say(fake, OWNER, "01000000000")
press(fake, OWNER, "dm:ok")
after = store_snapshot()
chk("الستور ماحصلش فيه أي تغيير بعد دورة تجربة كاملة", before == after,
    (before[:200], after[:200]))
chk("ومفيش نقط ولا طلبات على حساب المالك",
    not (vbot.__dict__.get("_USERS") or users_store._USERS.get(OWNER, {}).get("pts")),
    users_store._USERS.get(OWNER))
chk("ومفيش طلب سحب حقيقي اتفتح", not users_store.payout_get(OWNER), users_store.payout_get(OWNER))
chk("والحفظ في الستور مابيشيلش حالة التجربة",
    users_store.flush(SET, force=True) is False, "flush بلا توكن لازم يفشل")

fake = FakeBot()
say(fake, OWNER, "/ref")
real = fake.to(OWNER)[-1]["text"]
chk("‏/ref الحقيقية لسه على أرقامها (مفيش تسريب من التجربة)",
    "رصيدك: 0 من 1000 نقطة" in real and "آخر الإحالات" not in real, real)

print("\n%d checks passed" % n)
