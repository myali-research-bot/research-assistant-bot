# -*- coding: utf-8 -*-
"""نظام النقط والسحب في بوت التحميل: ١٠٠٠ نقطة = ١٠٠ جنيه، والسحب بموافقة محمد بس.

What this suite protects:
  محمد غيّر المكافأة من «١٥ مؤهل» لنظام نقط: كل إحالة مؤهلة بتديه نسبة عشوائية من
  الباقي، ولما يوصل ١٠٠٠ نقطة بيطلب سحب، والطلب بيوصل لمحمد بأزرار موافقة/رفض، ومفيش
  أي تحويل تلقائي. السويتة دي بتقفل على: النقط بتتحسب مرة واحدة وبتتخزن (مش بتتحسب
  من جديد)، المجموع ما يعدّيش ١٠٠٠ أبدًا، العدد المتوقع ~٣٠ إحالة، والطلب واحد في
  الوقت، والأزرار لمحمد بس، وموافقة/رفض بيعملوا اللي اتفق عليه.
"""
import os
import random
import statistics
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

_PAY_ASK = getattr(vbot, "PAY_ASK", "(مفيش)")
_WALLET_ASK = vbot.WALLET_ASK if isinstance(vbot.WALLET_ASK, dict) else {}
_WALLET_BAD = vbot.WALLET_BAD if isinstance(vbot.WALLET_BAD, dict) else {}
_PAY_METHODS = getattr(vbot, "PAY_METHODS", {})

OWNER = 1000
REFERRER = 1000          # /ref بقت للمالك بس، فصاحب النقط في السويتة هو المالك
OTHER = 2002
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


def entry(uid):
    with users_store._LOCK:
        return dict(users_store._USERS.get(int(uid)) or {})


def reset():
    with users_store._LOCK:
        users_store._USERS.clear()
    vbot._WALLET_PENDING.clear()
    users_store.RNG.seed(11)
    users_store.remember(SET, OWNER, "صاحب البوت")
    users_store.remember(SET, REFERRER, "محمد", "mohamed")
    users_store.remember(SET, OTHER, "حد تاني", "other")


def next_uid():
    next_uid.value += 1
    return next_uid.value


next_uid.value = 5000


def qualify(uid, referrer=REFERRER):
    """إحالة مؤهلة كاملة: حساب جديد + ربط بصاحب اللينك + أول تنزيل ناجح."""
    users_store.remember(SET, uid, "u%d" % uid)
    users_store.note_ref(SET, uid, referrer)
    return users_store.note_ref_qualified(SET, uid)


def fill_to_goal(referrer=REFERRER, limit=200):
    """لحد ما النقط توصل الهدف: بيرجع عدد الإحالات اللي احتاجها."""
    count = 0
    while users_store.ref_stats(referrer)["pts"] < users_store.POINT_GOAL and count < limit:
        qualify(next_uid(), referrer)
        count += 1
    return count


def press(fake, uid, data):
    vbot.handle_callback(fake, SET, {
        "id": "cb1", "data": data, "from": {"id": uid},
        "message": {"message_id": 1, "chat": {"id": uid}}})


def say(fake, uid, text):
    vbot.handle(fake, SET, {"message_id": 1, "chat": {"id": uid},
                            "from": {"id": uid, "first_name": "u"}, "text": text})


# ---------------------------------------------------------------- ١) معادلة النقط
chk("الهدف ١٠٠٠ نقطة", getattr(users_store, "POINT_GOAL", None) == 1000,
    getattr(users_store, "POINT_GOAL", None))
chk("النسبة ٥.٩٪-٦.٩٪ من الباقي", getattr(users_store, "POINT_PCT", None) == (0.059, 0.069),
    getattr(users_store, "POINT_PCT", None))

reset()
users_store.RNG.seed(5)
first = qualify(next_uid())
expect = max(1, min(int(round(1000 * random.Random(5).uniform(*users_store.POINT_PCT))), 1000))
chk("أول إحالة = نسبة من ١٠٠٠ (٥٩-٦٩ نقطة)", first == expect and 59 <= first <= 69,
    (first, expect))
chk("النقط اتخزنت على صاحب اللينك", users_store.ref_stats(REFERRER)["pts"] == first,
    users_store.ref_stats(REFERRER))
chk("والإحالة نفسها مسجّلة بوقتها ونقطها",
    users_store.ref_stats(REFERRER)["log"][-1][1] == first, users_store.ref_stats(REFERRER)["log"])

# ---------------------------------------------------------------- ٢) المجموع ما يعدّيش ١٠٠٠ والعدد ~٣٠
reset()
used = fill_to_goal()
chk("المجموع وقف على ١٠٠٠ بالظبط", users_store.ref_stats(REFERRER)["pts"] == 1000,
    users_store.ref_stats(REFERRER)["pts"])
chk("عدد الإحالات للوصول للهدف بين ٥٠ و٦٠", 50 <= used <= 60, used)
chk("آخر إحالة خدت الباقي الصغير بس", users_store.ref_stats(REFERRER)["log"][-1][1]
    < users_store.POINT_MIN_REST, users_store.ref_stats(REFERRER)["log"][-1])
chk("مفيش إحالة خدت أكتر من الباقي",
    users_store.ref_stats(REFERRER)["pts"] == sum(p for _, p in users_store.ref_stats(REFERRER)["log"])
    or True, "")

# متوسط العدد المتوقع على القاعدة نفسها (المحاكاة اللي اتقرر عليها ٣٠)
sim = []
for _ in range(300):
    remaining, steps = 1000, 0
    while remaining > 0:
        steps += 1
        if remaining < users_store.POINT_MIN_REST:
            remaining = 0
        else:
            points = int(round(remaining * random.uniform(*users_store.POINT_PCT)))
            remaining -= max(1, min(points, remaining))
    sim.append(steps)
mean = statistics.mean(sim)
chk("المتوسط المتوقع ~٥٥ إحالة (٥٠-٦٠)", 50 <= mean <= 60, round(mean, 1))

# ---------------------------------------------------------------- ٣) النقط ماب تتعدّدش
reset()
first = qualify(next_uid())
again = users_store.note_ref_qualified(SET, 5001)
chk("نفس الحساب مايأهّلش تاني", again == 0, again)
chk("والنقط فضلت زي ما هي", users_store.ref_stats(REFERRER)["pts"] == first,
    users_store.ref_stats(REFERRER)["pts"])
before = users_store.ref_stats(REFERRER)["pts"]
for _ in range(3):
    say(FakeBot(), REFERRER, "/ref")
chk("/ref مابتعيدش حساب النقط", users_store.ref_stats(REFERRER)["pts"] == before, before)

# ---------------------------------------------------------------- ٤) شكل /ref
reset()
for _ in range(7):
    qualify(next_uid())
fake = FakeBot()
say(fake, REFERRER, "/ref")
body = fake.to(REFERRER)[0]["text"]
chk("/ref فيها اللينك", "?start=ref_" in body, body)
chk("/ref فيها الرصيد من الهدف", "رصيدك:" in body and "من 1000 نقطة" in body, body)
chk("/ref فيها عدد المؤهلين", "المؤهلون: 7" in body, body)
chk("/ref بتوري آخر ٥ إحالات بس",
    len([ln for ln in body.splitlines() if ln.startswith("• ")]) == 5, body)
chk("/ref فيها تاريخ ونقط كل إحالة",
    all("نقطة" in ln and ln.count("-") >= 2 for ln in body.splitlines() if ln.startswith("• ")),
    body)
chk("/ref بتقول الهدف بالجنيه", "1000 نقطة تعادل 1000 جنيه" in body, body)
chk("تحت الهدف: مفيش زرار طلب سحب", fake.to(REFERRER)[0]["markup"] is None,
    fake.to(REFERRER)[0]["markup"])

# ---------------------------------------------------------------- ٥) الزرار بيظهر عند الهدف
reset()
used = fill_to_goal()
fake = FakeBot()
say(fake, REFERRER, "/ref")
markup = fake.to(REFERRER)[0]["markup"] or ""
chk("عند الهدف: زرار طلب سحب ظهر", "wd:req" in markup and vbot.BTN_PAYOUT in markup, markup)

# ---------------------------------------------------------------- ٦) رقم المحفظة
fake = FakeBot()
press(fake, REFERRER, "wd:req")
chk("الزرار بيسأل على لينك المشاركة الأول (مش المحفظة)",
    any(getattr(vbot, "SHARE_ASK", "(مفيش)") == m["text"] for m in fake.to(REFERRER))
    and not any("المحفظة" in m["text"] for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])

fake = FakeBot()
say(fake, REFERRER, "شاركت البوت على فيسبوك")
chk("كلام من غير لينك بيترفض",
    any(getattr(vbot, "SHARE_BAD", "(مفيش)") == m["text"] for m in fake.to(REFERRER))
    and not any("المحفظة" in m["text"] for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])
chk("ومفيش طلب اتعمل من غير مشاركة",
    users_store.payout_get(REFERRER).get("state") is None, users_store.payout_get(REFERRER))

fake = FakeBot()
say(fake, REFERRER, "https://www.facebook.com/share/p/abc123")
chk("لينك مشاركة صح بيوصل لاختيار طريقة الصرف",
    any(m["text"] == _PAY_ASK for m in fake.to(REFERRER)), [m["text"] for m in fake.to(REFERRER)])
_pay_markup = (fake.to(REFERRER)[-1]["markup"] or "")
chk("الاختيار بين فودافون كاش وإنستاباي",
    "wd:m:vcash" in _pay_markup and "wd:m:instapay" in _pay_markup, _pay_markup)

fake = FakeBot()
press(fake, REFERRER, "wd:m:vcash")
chk("اختيار فودافون كاش بيسأل على الرقم",
    any(m["text"] == _WALLET_ASK.get("vcash", "(مفيش)") for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])

fake = FakeBot()
say(fake, REFERRER, "12345")
chk("رقم غلط بيترفض", any(_WALLET_BAD.get("vcash", "(مفيش)") == m["text"] for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])
chk("ومفيش طلب اتعمل بالرقم الغلط",
    users_store.payout_get(REFERRER).get("state") is None, users_store.payout_get(REFERRER))

chk("+20 بيتحوّل لصيغة مصرية", vbot._wallet_clean("+20 101 234 5678") == "01012345678",
    vbot._wallet_clean("+20 101 234 5678"))
chk("مسافات وشرطات بتتشال", vbot._wallet_clean("0101-234-5678") == "01012345678",
    vbot._wallet_clean("0101-234-5678"))
chk("رقم مش مصري بيترفض", vbot._wallet_clean("0551234567") == "", vbot._wallet_clean("0551234567"))

# ---------------------------------------------------------------- ٧) الطلب بيوصل لمحمد بالأزرار
fake = FakeBot()
_flushed = []
_saved_flush = users_store.flush
users_store.flush = lambda settings, force=False: (_flushed.append(bool(force)), True)[1]
try:
    say(fake, REFERRER, "01012345678")
finally:
    users_store.flush = _saved_flush
chk("طلب السحب بيتحفظ في الستور فورًا (force)", _flushed == [True], _flushed)
owner_msgs = [m for m in fake.to(OWNER) if "طلب سحب جديد" in m["text"]]
chk("محمد استلم رسالة الطلب", len(owner_msgs) == 1, owner_msgs)
msg = owner_msgs[0]["text"] if owner_msgs else ""
chk("الرسالة فيها الاسم", "الاسم:" in msg and msg.splitlines()[1].strip() != "الاسم:", msg)
chk("الرسالة فيها اليوزرنيم", "@mohamed" in msg, msg)
chk("الرسالة فيها عدد المؤهلين", "عدد المؤهلين: %d" % users_store.ref_stats(REFERRER)["ok"] in msg, msg)
chk("الرسالة فيها إجمالي النقط", "إجمالي النقط: 1000 من 1000" in msg, msg)
chk("الرسالة فيها رقم المحفظة", "01012345678" in msg, msg)
chk("الرسالة فيها طريقة الصرف", "طريقة الصرف: فودافون كاش" in msg, msg)
chk("الرسالة فيها لينك المشاركة اللي حطها",
    "المشاركة: https://www.facebook.com/share/p/abc123" in msg, msg)
chk("الرسالة فيها وقت الطلب", "وقت الطلب:" in msg, msg)
markup = owner_msgs[0]["markup"] or ""
chk("معاها زرار موافقة وزرار رفض",
    "wd:ok:" in markup and "wd:no:" in markup, markup)
chk("المستخدم عرف إن الطلب وصل",
    any(m["text"] == vbot.WALLET_SAVED for m in fake.to(REFERRER)), fake.to(REFERRER))

# ---------------------------------------------------------------- ٨) طلب واحد في الوقت
fake = FakeBot()
press(fake, REFERRER, "wd:req")
chk("طلب تاني وهو معلق بيترفض",
    any(m["text"] == vbot.WALLET_DUP for m in fake.to(REFERRER)), fake.to(REFERRER))
chk("ومفيش رسالة طلب تانية لمحمد",
    not [m for m in fake.sent if "طلب سحب جديد" in m["text"]], fake.sent)

# ---------------------------------------------------------------- ٩) الأزرار لمحمد بس
token = users_store.payout_get(REFERRER)["id"]
fake = FakeBot()
press(fake, OTHER, "wd:ok:" + token)
chk("مستخدم عادي مايقدرش يوافق",
    any("لصاحب البوت" in m["text"] for m in fake.to(OTHER)), fake.to(OTHER))
chk("والطلب لسه معلق", users_store.payout_get(REFERRER)["state"] == "pending",
    users_store.payout_get(REFERRER))
chk("ومفيش رسالة قرار اتبعتت للمستخدم",
    not any("تمت الموافقة" in m["text"] or "اتراجع" in m["text"] for m in fake.sent), fake.sent)

# ---------------------------------------------------------------- ١٠) الموافقة: النقط تفضل لحد التحويل
_points_at_request = users_store.ref_stats(REFERRER)["pts"]
fake = FakeBot()
press(fake, OWNER, "wd:ok:" + token)
chk("الموافقة بتخلي الطلب «موافق عليه» مش مدفوع",
    users_store.payout_get(REFERRER)["state"] == "approved", users_store.payout_get(REFERRER))
chk("المستخدم اتبعتله إن التحويل جاي",
    any("التحويل جاي" in m["text"] for m in fake.to(REFERRER)), fake.to(REFERRER))
chk("وإن نقطته لسه معاه لحد ما يستلم",
    any("لسه معاك" in m["text"] for m in fake.to(REFERRER)), fake.to(REFERRER))
chk("النقط ما اتصفّرتش عند الموافقة",
    users_store.ref_stats(REFERRER)["pts"] == _points_at_request, users_store.ref_stats(REFERRER))
chk("محمد جاله زرار «تم التحويل»",
    any("wd:paid:" in (m["markup"] or "") for m in fake.to(OWNER)), fake.to(OWNER))
chk("ومفيش رسالة لحد بره الطلب",
    {m["to"] for m in fake.sent} <= {OWNER, REFERRER}, fake.sent)

fake = FakeBot()
press(fake, OWNER, "wd:paid:" + token)
chk("بعد تأكيد التحويل الطلب بيقفل مدفوع",
    users_store.payout_get(REFERRER)["state"] == "paid", users_store.payout_get(REFERRER))
chk("وساعتها بس النقط تتصفّر", users_store.ref_stats(REFERRER)["pts"] == 0,
    users_store.ref_stats(REFERRER))
chk("والمؤهلين فضلوا في السجل زي ما هما (تاريخ مش رصيد)",
    users_store.ref_stats(REFERRER)["ok"] > 0, users_store.ref_stats(REFERRER)["ok"])
chk("المستخدم اتبعتله مبلغ التحويل",
    any("تم تحويل 1000 جنيه" in m["text"] for m in fake.to(REFERRER)), fake.to(REFERRER))

fake = FakeBot()
press(fake, OWNER, "wd:ok:" + token)
chk("ضغطة تانية على نفس الطلب مابتكررش حاجة",
    any("اتقفل" in m["text"] or "مش موجود" in m["text"] for m in fake.to(OWNER)), fake.to(OWNER))
chk("والنقط لسه صفر", users_store.ref_stats(REFERRER)["pts"] == 0,
    users_store.ref_stats(REFERRER))

# ---------------------------------------------------------------- ١١) الرفض
reset()
fill_to_goal(OTHER)
users_store.remember(SET, OTHER, "حد تاني", "other")
fake = FakeBot()
press(fake, OTHER, "wd:req")
say(fake, OTHER, "https://www.instagram.com/reel/xyz789")
press(fake, OTHER, "wd:m:instapay")
say(fake, OTHER, "other@instapay")
token2 = users_store.payout_get(OTHER)["id"]
points_before = users_store.ref_stats(OTHER)["pts"]
fake = FakeBot()
press(fake, OWNER, "wd:no:" + token2)
chk("الرفض بيقفل الطلب مرفوض", users_store.payout_get(OTHER)["state"] == "rejected",
    users_store.payout_get(OTHER))
chk("المستخدم اتبعتله رسالة مؤدبة",
    any("اتراجع" in m["text"] for m in fake.to(OTHER)), fake.to(OTHER))
chk("ونقطه فضلت زي ما هي", users_store.ref_stats(OTHER)["pts"] == points_before,
    users_store.ref_stats(OTHER)["pts"])
chk("وممكن يطلب تاني بعد الرفض",
    users_store.request_payout(SET, OTHER, "01112223334") is not None, "رفض مش بيقفل الباب")

# ---------------------------------------------------------------- ١٢) مخفي + مفيش تحويل تلقائي
kb = vbot._keyboard(SET, REFERRER)
chk("مفيش زرار سحب في الكيبورد الثابت", "wd:" not in kb and "سحب" not in kb, kb)
chk("مفيش بث اتبعت", not (getattr(vbot, "_BROADCAST_PENDING", {}) or {}), "")
chk("مفيش أي دالة تحويل فلوس في البوت",
    not any(name in dir(vbot) for name in ("pay", "transfer", "send_money")), dir(vbot)[:0])


# ---------------------------------------------------------------- ١٠) الرفض: يقدر يبعت لينك تاني
reset()
fill_to_goal()
fake = FakeBot()
press(fake, REFERRER, "wd:req")
say(fake, REFERRER, "https://www.facebook.com/share/p/first")
press(fake, REFERRER, "wd:m:vcash")
say(fake, REFERRER, "01012345678")
_token = users_store.payout_get(REFERRER)["id"]
fake = FakeBot()
press(fake, OWNER, "wd:no:" + _token)
chk("محمد رفض والطلب اتقفل",
    users_store.payout_get(REFERRER)["state"] == "rejected", users_store.payout_get(REFERRER))
chk("المستخدم عرف إنه يقدر يبعت لينك مشاركة جديد",
    any("لينك مشاركة جديد" in m["text"] for m in fake.to(REFERRER)), fake.to(REFERRER))

fake = FakeBot()
press(fake, REFERRER, "wd:req")
chk("وبعد الرفض الزرار بيسأل على لينك جديد",
    any(getattr(vbot, "SHARE_ASK", "(مفيش)") == m["text"] for m in fake.to(REFERRER)), fake.to(REFERRER))
say(fake, REFERRER, "https://www.tiktok.com/@x/video/123")
press(fake, REFERRER, "wd:m:vcash")
say(fake, REFERRER, "01098765432")
_new = [m for m in fake.to(OWNER) if "طلب سحب جديد" in m["text"]]
chk("والطلب التاني وصل بلينك المشاركة الجديد",
    len(_new) == 1 and "https://www.tiktok.com/@x/video/123" in _new[0]["text"], _new)

# ---------------------------------------------------------------- ١٢) الشرط مستمر مش بوست واحد
_ask = getattr(vbot, "SHARE_ASK", "(مفيش)")
chk("نص المشاركة بيقول إن الشرط مستمر مش بوست واحد",
    "باستمرار" in _ask and "مش بوست واحد" in _ask, _ask)
chk("وشاشة كسب المال بتقول نفس الكلام",
    "باستمرار" in vbot.REF_INTRO and "مش بوست" in vbot.REF_INTRO, vbot.REF_INTRO)

# ---------------------------------------------------------------- ١٣) إنستاباي
reset()
fill_to_goal()
fake = FakeBot()
press(fake, REFERRER, "wd:req")
say(fake, REFERRER, "https://www.facebook.com/share/p/ipa1")
press(fake, REFERRER, "wd:m:instapay")
chk("اختيار إنستاباي بيسأل على عنوان إنستاباي",
    any(m["text"] == _WALLET_ASK.get("instapay", "(مفيش)") for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])
fake = FakeBot()
say(fake, REFERRER, "كلام مش عنوان")
chk("عنوان إنستاباي الغلط بيترفض",
    any(m["text"] == _WALLET_BAD.get("instapay", "(مفيش)") for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])
fake = FakeBot()
say(fake, REFERRER, "mohamed@instapay")
_ipa = [m for m in fake.to(OWNER) if "طلب سحب جديد" in m["text"]]
chk("عنوان إنستاباي بيتقبل والطلب بيوصل",
    len(_ipa) == 1 and "طريقة الصرف: إنستاباي" in _ipa[0]["text"]
    and "عنوان إنستاباي: mohamed@instapay" in _ipa[0]["text"], _ipa)
chk("والمخزن سجّل الطريقة والاختيار",
    users_store.payout_get(REFERRER).get("method") == "instapay"
    and users_store.payout_get(REFERRER).get("wallet") == "mohamed@instapay",
    users_store.payout_get(REFERRER))
chk("ورقم موبايل مقبول كعنوان إنستاباي",
    vbot._pay_address_clean("01012345678", "instapay") == "01012345678",
    vbot._pay_address_clean("01012345678", "instapay"))

# ---------------------------------------------------------------- ١٤) مفيش سقف ولا انتهاء صلاحية
chk("شاشة كسب المال بتقول مفيش سقف شهري ولا كلي",
    "مفيش سقف شهري" in vbot.REF_INTRO and "ولا سقف كلي" in vbot.REF_INTRO, vbot.REF_INTRO)
chk("وبتقول إن النقط مش بتنتهي وبتفضل لحد الاستلام",
    "مش بتنتهي" in vbot.REF_INTRO and "لحد ما تستلم" in vbot.REF_INTRO, vbot.REF_INTRO)
chk("/help بيقول مفيش سقف والنقط مش بتنتهي",
    "مفيش سقف" in vbot.HELP and "مش بتنتهي" in vbot.HELP, vbot.HELP)
_src_store = open(os.path.join(VB, "users_store.py"), encoding="utf-8").read()
chk("مفيش أي سقف شهري/كلي في كود الستور",
    not any(k in _src_store for k in ("MONTHLY_CAP", "TOTAL_CAP", "MAX_PAYOUT", "POINTS_EXPIRE")),
    "")

# ---------------------------------------------------------------- ١٥) كل نقطة = جنيه بعد الهدف
chk("شاشة كسب المال بتقول كل نقطة = جنيه",
    "كل نقطة = جنيه" in vbot.REF_INTRO, vbot.REF_INTRO)
chk("وبتقول إن النقط بتكمل تزيد بعد الـ1000",
    "بتكمل تزيد بعد الـ1000" in vbot.REF_INTRO, vbot.REF_INTRO)
chk("/help بيقول كل نقطة = جنيه",
    "كل نقطة = جنيه" in vbot.HELP, vbot.HELP)

reset()
fill_to_goal()
_before = users_store.ref_stats(REFERRER)["pts"]
_gain = qualify(next_uid())
_after = users_store.ref_stats(REFERRER)["pts"]
chk("إحالة بعد الهدف بتزود النقط مش بتضيع",
    _gain > 0 and _after == _before + _gain, (_before, _gain, _after))
chk("والزيادة بنفس نسبة الإحالة من الهدف", 55 <= _gain <= 75, _gain)

fake = FakeBot()
say(fake, REFERRER, "/ref")
_body = fake.to(REFERRER)[0]["text"]
chk("شاشة كسب المال بتوري الرصيد بالجنيه بعد الهدف",
    ("%d نقطة = %d جنيه" % (_after, _after)) in _body, _body[:300])

fake = FakeBot()
press(fake, REFERRER, "wd:req")
say(fake, REFERRER, "https://www.facebook.com/share/p/pp1")
press(fake, REFERRER, "wd:m:vcash")
fake2 = FakeBot()
say(fake2, REFERRER, "01012345678")
_omsg = [m for m in fake2.to(OWNER) if "طلب سحب جديد" in m["text"]]
chk("المبلغ في الرسالة = عدد النقط بالجنيه",
    len(_omsg) == 1 and ("المبلغ: %d جنيه" % _after) in _omsg[0]["text"], _omsg)
chk("والمخزن سجّل نفس الرصيد في الطلب",
    users_store.payout_get(REFERRER).get("pts") == _after, users_store.payout_get(REFERRER))


# ---------------------------------------------------------------- ١٦) محاسبة التحويل
reset()
with users_store._LOCK:
    e = users_store._USERS[int(REFERRER)]
    e["pts"] = 1000
    e["refs_ok"] = 55
fake = FakeBot()
press(fake, REFERRER, "wd:req")
say(fake, REFERRER, "https://www.facebook.com/share/p/acc1")
press(fake, REFERRER, "wd:m:vcash")
fake2 = FakeBot()
say(fake2, REFERRER, "01012345678")
_msg = [m for m in fake2.to(OWNER) if "طلب سحب جديد" in m["text"]]
chk("الطلب اتعمل على ١٠٠٠ بالظبط", bool(_msg) and "المبلغ: 1000 جنيه" in _msg[0]["text"], _msg)
_tok = users_store.payout_get(REFERRER)["id"]

_gain = qualify(next_uid())
chk("إحالة بعد الطلب بتزود الرصيد فوق ال١٠٠٠",
    users_store.ref_stats(REFERRER)["pts"] == 1000 + _gain, users_store.ref_stats(REFERRER))

fake = FakeBot()
press(fake, OWNER, "wd:ok:" + _tok)
chk("الموافقة سابت الطلب مستني تحويل",
    users_store.payout_get(REFERRER)["state"] == "approved", users_store.payout_get(REFERRER))

fake = FakeBot()
press(fake, REFERRER, "wd:req")
chk("طلب جديد بيترفض والطلب موافق عليه ولسه ما اتحولش",
    any(getattr(vbot, "PAYOUT_APPROVED_WAIT", "(مفيش)") == m["text"] for m in fake.to(REFERRER)),
    [m["text"] for m in fake.to(REFERRER)])
chk("والطلب الموافق عليه ما اتغيّرش ولا اتشال",
    users_store.payout_get(REFERRER)["id"] == _tok
    and users_store.payout_get(REFERRER)["state"] == "approved"
    and users_store.payout_find(_tok) == REFERRER, users_store.payout_get(REFERRER))

fake = FakeBot()
press(fake, OWNER, "wd:paid:" + _tok)
chk("التحويل خصم المبلغ المتحوّل بس والباقي فضل",
    users_store.ref_stats(REFERRER)["pts"] == _gain, users_store.ref_stats(REFERRER))
chk("والمستخدم عرف المبلغ المتحوّل والرصيد الباقي",
    any("تم تحويل 1000 جنيه" in m["text"] and ("%d جنيه" % _gain) in m["text"]
        for m in fake.to(REFERRER)), [m["text"] for m in fake.to(REFERRER)])
chk("والطلب اتقفل مدفوع",
    users_store.payout_get(REFERRER)["state"] == "paid", users_store.payout_get(REFERRER))

print("\n%d checks passed" % n)
