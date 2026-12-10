# -*- coding: utf-8 -*-
"""طبقة الإحالات في بوت التحميل: لينك دعوة لكل مستخدم، وعدّ مؤهل، وحماية من الغش.

What this suite protects:
  محمد عايز مكافأة على المشاركة. المشاركة نفسها مش قابلة للتأكيد، فالاتفاق: كل مستخدم
  ليه لينك دعوة، الحساب الجديد اللي يدخل منه بيتحسب لصاحب اللينك، والحساب ميتحسبش
  «مؤهل» غير لما ينزّل فيديو واحد ناجح فعلًا. والطبقة مخفية: مفيش زرار ولا إعلان ولا
  بث عنها، ومنطق الفلوس مش هنا خالص.

  السويتة دي بتقفل على: شكل اللينك (كود مش رقم حساب)، الربط مرة واحدة، مفيش حساب
  يتحسب لنفسه، الحساب القديم ميتحسبش، الكود الغلط ميتقبلش، التأهيل بأول تنزيل ناجح
  مرة واحدة، و/ref بتوري التقدم من غير ما تبعت لحد تاني.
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
import media                # noqa: E402
import settings as vs       # noqa: E402
import users_store          # noqa: E402

# الكود القديم مالوش الطبقة دي خالص: بنقرا الدوال بحذر عشان الفشل يطلع سطر FAIL
# واضح بدل traceback، والسويتة تفضل مقروءة على الفرعين.
_ref_link = getattr(vbot, "_ref_link", None) or (lambda *a, **k: "")
_ref_owner = getattr(vbot, "_ref_owner", None) or (lambda *a, **k: None)
_ref_stats = getattr(users_store, "ref_stats", None) or (
    lambda uid: {"new": 0, "ok": 0, "referred": False})

OWNER = 1000
PEOPLE = [2001, 2002, 2003]
NEWCOMER = 3001
OTHER_NEW = 3002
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
    getattr(vbot, "_BROADCAST_PENDING", {}).clear()
    for uid in [OWNER] + PEOPLE:
        users_store.remember(SET, uid, "u%d" % uid)


def say(fake, uid, text):
    vbot.handle(fake, SET, {"message_id": 1, "chat": {"id": uid},
                            "from": {"id": uid, "first_name": "u"}, "text": text})


def deliver_ok(uid):
    """تنزيل ناجح واحد: بنستبدل النزّل والإرسال، ونسيب deliver نفسها تشتغل."""
    saved_dl, saved_send = vbot._download_with_timeout, vbot.send_items
    item = media.Item(path=WORK / "clip.mp4", kind="video", title="clip",
                      platform="tiktok", size=1048576)
    (WORK / "clip.mp4").write_bytes(b"x")
    vbot._download_with_timeout = lambda *a, **k: [item]
    vbot.send_items = lambda *a, **k: None
    try:
        vbot.deliver(fake, SET, uid, "https://www.tiktok.com/@u/video/1", "auto", user_id=uid)
    finally:
        vbot._download_with_timeout, vbot.send_items = saved_dl, saved_send


# ---------------------------------------------------------------- ١) شكل اللينك
reset()
link = _ref_link(SET, PEOPLE[0])
code = vbot._fp(SET, PEOPLE[0])
chk("اللينك بصيغة t.me/<البوت>?start=ref_<كود>",
    link.startswith("https://t.me/") and "?start=ref_" in link, link)
chk("الكود هو البصمة مش رقم الحساب", link.endswith("?start=ref_" + code), link)
chk("رقم الحساب مش موجود في اللينك", str(PEOPLE[0]) not in link, link)
chk("كل مستخدم ليه كود مختلف", _ref_link(SET, PEOPLE[0]) != _ref_link(SET, PEOPLE[1]), "")
chk("الكود بيرجع لصاحبه", _ref_owner(SET, code) == PEOPLE[0], _ref_owner(SET, code))
chk("كود مش بتاع حد بيرجع None", _ref_owner(SET, "deadbeef0000") is None,
    _ref_owner(SET, "deadbeef0000"))

# ---------------------------------------------------------------- ٢) حساب جديد بيدخل من لينك
fake = FakeBot()
say(fake, NEWCOMER, "/start ref_" + code)
chk("الحساب الجديد اتربط بصاحب اللينك", entry(NEWCOMER).get("ref") == PEOPLE[0], entry(NEWCOMER))
chk("صاحب اللينك عنده واحد داخل من لينكه", _ref_stats(PEOPLE[0])["new"] == 1,
    _ref_stats(PEOPLE[0]))
chk("ولسه مفيش مؤهل قبل التنزيل", _ref_stats(PEOPLE[0])["ok"] == 0,
    _ref_stats(PEOPLE[0]))
chk("الترحيب وصل للحساب الجديد",
    any(m["text"] == vbot.WELCOME for m in fake.to(NEWCOMER)), fake.to(NEWCOMER))
chk("مفيش رسالة طلعت لصاحب اللينك (النظام مخفي)", fake.to(PEOPLE[0]) == [], fake.to(PEOPLE[0]))

# ---------------------------------------------------------------- ٣) حساب واحد لصاحب لينك واحد
code2 = vbot._fp(SET, PEOPLE[1])
fake = FakeBot()
say(fake, NEWCOMER, "/start ref_" + code2)
chk("نفس الحساب مابيتحسبش لصاحب لينك تاني", entry(NEWCOMER).get("ref") == PEOPLE[0],
    entry(NEWCOMER))
chk("وصاحب اللينك التاني ماخدش عدّاد", _ref_stats(PEOPLE[1])["new"] == 0,
    _ref_stats(PEOPLE[1]))

# ---------------------------------------------------------------- ٤) مفيش حساب يتحسب لنفسه
reset()
fake = FakeBot()
say(fake, PEOPLE[0], "/start ref_" + vbot._fp(SET, PEOPLE[0]))
chk("الحساب مابيتحسبش لنفسه", not entry(PEOPLE[0]).get("ref"), entry(PEOPLE[0]))
chk("ومفيش عدّاد على نفسه", _ref_stats(PEOPLE[0])["new"] == 0,
    _ref_stats(PEOPLE[0]))

# ---------------------------------------------------------------- ٥) الحساب القديم ميتحسبش إحالة
fake = FakeBot()
say(fake, PEOPLE[1], "/start ref_" + vbot._fp(SET, PEOPLE[0]))
chk("حساب موجود في الستور قبل كده مابيتحسبش إحالة جديدة",
    not entry(PEOPLE[1]).get("ref"), entry(PEOPLE[1]))
chk("وعدّاد صاحب اللينك فضل زي ما هو", _ref_stats(PEOPLE[0])["new"] == 0,
    _ref_stats(PEOPLE[0]))

# ---------------------------------------------------------------- ٦) كود غلط أو صاحب لينك مش في الستور
fake = FakeBot()
say(fake, OTHER_NEW, "/start ref_deadbeef0000")
chk("كود مش موجود مابيربطش حد", not entry(OTHER_NEW).get("ref"), entry(OTHER_NEW))
fake = FakeBot()
say(fake, 3999, "/start ref_" + vbot._fp(SET, 7777))
chk("صاحب لينك مش مسجّل في الستور مابيتحسبش", not entry(3999).get("ref"), entry(3999))

# ---------------------------------------------------------------- ٧) التأهيل بأول تنزيل ناجح
reset()
fake = FakeBot()
say(fake, NEWCOMER, "/start ref_" + vbot._fp(SET, OWNER))
chk("قبل التنزيل: صفر مؤهل", _ref_stats(OWNER)["ok"] == 0,
    _ref_stats(OWNER))
fake = FakeBot()
deliver_ok(NEWCOMER)
chk("بعد أول تنزيل ناجح: واحد مؤهل", _ref_stats(OWNER)["ok"] == 1,
    _ref_stats(OWNER))
chk("والتأهيل اتسجّل على الحساب نفسه", bool(entry(NEWCOMER).get("ref_ok")), entry(NEWCOMER))
fake = FakeBot()
deliver_ok(NEWCOMER)
chk("تنزيل تاني مابيزوّدش العدّاد", _ref_stats(OWNER)["ok"] == 1,
    _ref_stats(OWNER))
chk("ومفيش رسالة اتبعتت لصاحب اللينك بعد التأهيل", fake.to(OWNER) == [],
    fake.to(OWNER))

fake = FakeBot()
deliver_ok(PEOPLE[2])
chk("تنزيل حساب مش جاي من لينك مابيتحسبش لأي حد",
    all(_ref_stats(uid)["ok"] == 0 for uid in PEOPLE),
    [_ref_stats(uid) for uid in PEOPLE])

# ---------------------------------------------------------------- ٨) /ref بتوري التقدم
fake = FakeBot()
say(fake, OWNER, "/ref")
texts = [m["text"] for m in fake.to(OWNER)]
chk("/ref ردّت على صاحب اللينك", len(texts) == 1, texts)
chk("/ref فيها لينكه", "?start=ref_" + vbot._fp(SET, OWNER) in texts[0], texts)
chk("/ref بتقول الرصيد من الهدف",
    "رصيدك: " in texts[0] and "من 1000 نقطة" in texts[0] and "المؤهلون: 1" in texts[0], texts)
chk("/ref فيها سطر «لينكك الخاص:» فوق اللينك",
    "لينكك الخاص:" in texts[0], texts)
chk("/ref بتقول إن 1000 نقطة تعادل 1000 جنيه",
    "1000 نقطة تعادل 1000 جنيه" in texts[0] and "اكسب 1000 جنيه" in texts[0], texts)
chk("/ref بتشرح شرط الحساب الجديد صراحة",
    "أن يكون الحساب جديدًا ولم يستخدم البوت من قبل" in texts[0], texts)
chk("/ref بتقول إن التحصيل مش بمجرد الدخول",
    "فيديو واحد بنجاح" in texts[0], texts)
import re as _re
_url = (_re.search(r"https://t\.me/\S+", texts[0]) or [""])[0]
chk("/ref مابتذكرش رقم حساب في اللينك", str(OWNER) not in _url
    and _url.endswith("?start=ref_" + vbot._fp(SET, OWNER)), _url)

# ---------------------------------------------------------------- ٩) /ref مفتوحة لكل المستخدمين
fake = FakeBot()
say(fake, PEOPLE[0], "/ref")
outs = [m["text"] for m in fake.to(PEOPLE[0])]
chk("أي مستخدم بياخد شاشة الإحالة", len(outs) == 1 and "اكسب 1000 جنيه" in outs[0], outs)
chk("وفيها لينكه هو", "?start=ref_" + vbot._fp(SET, PEOPLE[0]) in outs[0], outs)
chk("وشاشته بتوري رصيده هو (صفر)", "رصيدك: 0 من 1000 نقطة" in outs[0], outs)

# ---------------------------------------------------------------- ٩) مخفي: مفيش زرار ولا بث
kb = json.loads(vbot._keyboard(SET, PEOPLE[1]))
labels = [b["text"] for row in kb["keyboard"] for b in row]
chk("زرار «كسب المال» في الكيبورد", vbot.BTN_REF in labels, labels)
chk("نص الزرار «💰 كسب المال» من غير رقم ولا «شارك البوت»",
    vbot.BTN_REF == "💰 كسب المال" and "100" not in vbot.BTN_REF
    and "شارك" not in vbot.BTN_REF, vbot.BTN_REF)
chk("والكيبورد فيه ٤ زراير للمستخدم العادي",
    labels == [vbot.BTN_START, vbot.BTN_REF, vbot.BTN_REPORT, vbot.BTN_SHARE], labels)
chk("مفيش بث اتبعت من الإحالات", not (getattr(vbot, "_BROADCAST_PENDING", {}) or {}), "")
chk("الترحيب مافيهوش لينك إحالة",
    "ref_" not in vbot.WELCOME, vbot.WELCOME[:200])
chk("زرار «كسب المال» بيفتح نفس شاشة الإحالة",
    (lambda fb: (say(fb, PEOPLE[1], vbot.BTN_REF), "?start=ref_" in fb.to(PEOPLE[1])[0]["text"])[1])(FakeBot()), "")

# ---------------------------------------------------------------- ٩ب) الربط بيتحفظ فورًا
reset()
_flushed = []
_saved_flush = users_store.flush
users_store.flush = lambda settings, force=False: (_flushed.append(bool(force)), True)[1]
try:
    say(FakeBot(), 6100, "/start ref_" + vbot._fp(SET, OWNER))
finally:
    users_store.flush = _saved_flush
chk("ربط الإحالة بيتحفظ في الستور فورًا (force)", _flushed == [True], _flushed)

# ---------------------------------------------------------------- ١٠) حظر البوت أو مسح الشات
# رقم تليجرام ثابت، والحظر أو مسح الشات مابيغيّروش الرقم ومابيشيلوش الحساب من الستور
# (مفيش أي دالة بتحذف مستخدم). فأول ما يرجع، remember() بترجع False و_ref_capture
# مابتربطش حاجة.
reset()
users_store.remember(SET, PEOPLE[1], "قديم")
fake = FakeBot()
say(fake, PEOPLE[1], "/start ref_" + vbot._fp(SET, OWNER))
chk("حساب قديم حظر البوت ورجع مابيتحسبش إحالة جديدة",
    not entry(PEOPLE[1]).get("ref"), entry(PEOPLE[1]))
chk("وعدّاد صاحب اللينك فضل صفر", _ref_stats(OWNER)["new"] == 0, _ref_stats(OWNER))
chk("ومفيش أي دالة بتحذف مستخدم من الستور",
    not any(name in dir(users_store) for name in ("forget", "remove", "delete_user")), "")

# ---------------------------------------------------------------- ١١) بعد التأهيل كمان
reset()
late = 6001
say(FakeBot(), late, "/start ref_" + vbot._fp(SET, OWNER))
users_store.note_ref_qualified(SET, late)
points_first = _ref_stats(OWNER)["pts"]
say(FakeBot(), late, "/start ref_" + vbot._fp(SET, PEOPLE[1]))
chk("حساب اتأهل خلاص مابيتحسبش لصاحب لينك تاني", entry(late).get("ref") == OWNER,
    entry(late))
chk("وصاحب اللينك التاني ماخدش عدّاد ولا نقط",
    _ref_stats(PEOPLE[1])["new"] == 0 and _ref_stats(PEOPLE[1])["ok"] == 0,
    _ref_stats(PEOPLE[1]))
chk("ونقط الأول زي ما هي", _ref_stats(OWNER)["pts"] == points_first, _ref_stats(OWNER)["pts"])

print("\n%d checks passed" % n)

# ------------------------------------- المكافأة ١٠٠٠ جنيه في كل مكان ظاهر
import pathlib as _pl
_src = _pl.Path(__file__).with_name("video_bot").joinpath("bot.py").read_text(encoding="utf-8")
chk("مفيش «100 جنيه» في أي نص ظاهر في الكود",
    "100 جنيه" not in _src, [l for l in _src.splitlines() if "100 جنيه" in l])
chk("REWARD_EGP = 1000",
    "REWARD_EGP = 1000" in _src and "REWARD_EGP = 500" not in _src, "")
chk("رسالة طلب السحب فيها المبلغ ١٠٠٠ جنيه",
    "المبلغ: 1000 جنيه" in vbot._payout_message("اسم", "@u", 2, None, None, 1000, 1000,
                                               "01012345678", None),
    vbot._payout_message("اسم", "@u", 2, None, None, 1000, 1000, "01012345678", None))
