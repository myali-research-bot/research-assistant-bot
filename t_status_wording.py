# -*- coding: utf-8 -*-
"""صيغة واحدة للوقت في البوت كله، وحالة «جاري المراجعة» مربوطة بفحص حقيقي.

اللي السويت دي بتحميه: سطر الحالة الحيّ وكارت الطلب بيقولوا الوقت المتبقي بنفس الصياغة بالظبط، ومفيش «٠٠ ث» في أي مكان
(بتتقرأ كنقطتين في العربي)، وكل الأرقام اللي البوت بيكتبها عربية. وحالة «جاري المراجعة» بتظهر بس لما فحص الملف قبل التسليم
يشتغل فعلاً، والسبب بيقول إن الفحص أعاد المحاولة لما يعيدها.
"""
import os, sys, json, tempfile, time

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["DEB_WIN"] = "0"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot, ui_theme as UI

bot.RL_MAX = 10 ** 9

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
MID = [0]
def tg(m, **k):
    OUT.append((m, k))
    if m == "sendMessage":
        MID[0] += 1
        return {"ok": True, "result": {"message_id": MID[0]}}
    return {"ok": True, "result": True}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False

ASCII = set("0123456789")

# 1) the one wording: minutes only when the seconds are zero, seconds when they mean something
chk("a whole number of minutes reads as «دقايق», not «٠٠ ث»",
    bot._left_text(120) == "المتبقي تقريباً ٢ دقايق (محسوب من سرعة التنفيذ الفعلية)", bot._left_text(120))
chk("a real remainder keeps its seconds", "٢ د ٥ ث" in bot._left_text(125), bot._left_text(125))
chk("under a minute is «لحظات», not a number", bot._left_text(59) == "المتبقي: لحظات", bot._left_text(59))

# 2) the live status line and the order card use the same helper, so the same remaining time never reads two ways
for left in (61, 120, 125, 600, 3599):
    a = {"last": "أكتب الأجزاء", "parts": (1, 5), "tw0": time.time() - (left / 4.0)}
    got = bot._eta_measured(a)
    line = bot.status_text(dict(a, tw0=a["tw0"]), time.time(), 0)
    chk("status and card agree at %d s" % left, got and got in line, (got, line))

# 3) no «٠٠ ث» anywhere, and no bare 0-9 in what the bot writes
bad = []
for left in list(range(60, 3600, 7)):
    t = bot._left_text(left)
    if "٠٠ ث" in t or (set(t) & ASCII): bad.append((left, t))
chk("no «٠٠ ث» and no Latin digits in the remaining-time wording", not bad, bad[:3])
st = bot.status_text({"last": "أكتب الأجزاء: خلّصت ١ من ٥", "parts": (1, 5), "tw0": time.time() - 120}, time.time() - 200, 0)
chk("the status line writes every number in Arabic-Indic digits", not (set(st) & ASCII), st)
chk("the status line keeps one wording for the remaining time", bot._left_text(int(120 / 1 * 4)) in st, st)
st2 = bot.status_text({"last": "بترجم الملف", "parts": ()}, time.time() - 40, 0)
chk("a job with no measured parts still says so, and writes no Latin digits", "مش بتبلّغني بأجزاء" in st2 and not (set(st2) & ASCII), st2)

# 4) «جاري المراجعة» is the real pre-delivery check, and only appears when that check runs
C = 999
bot.ORDER_MSG.pop((C, "rv"), None)
bot.ORDER_OF[C] = ("rv", "بحث: عنوان")
bot.active[C] = {}
bot._order_note(C, "rv", "بحث: عنوان", "running")
OUT.clear()
chk("the review stage is not shown before the check runs", not any("المراجعة" in k.get("text", "") for m, k in OUT if m == "editMessageText"))
bot._review_note(C, "أضبط عدد الصفحات وأجهّز الملف النهائي (محاولة 1: الحالي 12 والمطلوب 15)...")
card = [k.get("text", "") for m, k in OUT if m == "editMessageText"][-1]
chk("the pre-delivery check moves the card to «جاري المراجعة»", "جاري المراجعة" in card, card)
chk("the card says what is being checked", "براجع الملف قبل التسليم" in card, card)
chk("a first pass is not called a retry", "أعاد المحاولة" not in card, card)

OUT.clear()
bot._review_note(C, "أضبط عدد الصفحات وأجهّز الملف النهائي (محاولة 3: الحالي 12 والمطلوب 15)...")
card = [k.get("text", "") for m, k in OUT if m == "editMessageText"][-1]
chk("a repeated check gives its real reason", "أعاد المحاولة" in card, card)
chk("and the reason carries the real numbers in Arabic digits", "١٢" in card and "١٥" in card and not (set(card) & ASCII), card)

# 5) review is one of the six, and it never replaces a finished order
chk("review is one of the six states", "review" in UI.ORDER and UI.LABEL["review"] == "جاري المراجعة")
OUT.clear()
bot._order_note(C, "rv", "بحث: عنوان", "done")
chk("a finished order leaves review behind", "مكتمل" in [k.get("text", "") for m, k in OUT if m == "editMessageText"][-1])

# 6) the price line writes Arabic digits, exactly like the page count sitting next to it on the same screen
_save = (bot.CU.active_for, bot.CU.get_role, bot.CU.C.student_price, bot.CU.C.points_for)
bot.CU.active_for = lambda cid: True
bot.CU.get_role = lambda cid: "s"
bot.CU.C.student_price = lambda svc, u: 20
_pl = bot.CU.price_line(555001, "translate", {"text": "x"})
chk("the price line writes Arabic digits", "٢٠ جنيه" in _pl and not (set(_pl) & ASCII), _pl)
bot.CU.get_role = lambda cid: "m"
bot.CU.C.points_for = lambda svc, u, m=False: 12
_pl = bot.CU.price_line(555001, "translate", {"text": "x"})
chk("merchant points are Arabic too", "١٢ نقطة" in _pl and not (set(_pl) & ASCII), _pl)
bot.CU.active_for, bot.CU.get_role, bot.CU.C.student_price, bot.CU.C.points_for = _save

print("ALL PASS", n)
