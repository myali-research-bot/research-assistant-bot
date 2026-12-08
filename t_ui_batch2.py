# -*- coding: utf-8 -*-
"""دفعة المراجع التانية: سؤال الصفحات، النسخة الاحتياطية، شحن الطالب، الزرار الميت، الدعوات، والسيرة الذاتية.

What this suite protects:
  • The pages question did not pin `await`, so free text after it went to the general classifier (and a price card)
    instead of the page validator that already existed for the "رقم تاني" button.
  • A store with customers/orders but no merchant accounts refused to back up at all.
  • "➕ شحن رصيد" sent a student to the merchant sign-up screen, and the account separator "▫️ حسابك ومحفظتك" was a
    dead button (m:noop -> None).
  • "🎁 العروض والكود" answered with a dead end when the bot username was unknown.
  • CV: three wrong phone numbers repeated "مرة أخيرة" forever with no way out; typing text at the language step
    dropped the message and returned to the menu.
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ["TELEGRAM_TOKEN"] = "123:abc"
os.environ["OWNER_ID"] = "100000001"
os.environ["NO_SELF_UPDATE"] = "1"

import bot, llm, chatintake, intent, backup, modE_cv
import commerce as C, commerce_ui as CU


class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def get_checked(s, p): return (True, json.loads(s.f[p]) if p in s.f else None)
    def get_text(s, p): return s.f.get(p, "")
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix):
        out = []
        for k in sorted(s.f):
            if k.startswith(prefix + "/") and k.count("/") == prefix.count("/") + 1:
                try: out.append(json.loads(s.f[k]))
                except Exception: pass
        return out


F = Fake()
C.S = F; CU.store = F; bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9
bot._start_item = lambda cid, item: None
SENT = []
def tg(method, **kw):
    SENT.append((method, kw)); return {"ok": True, "result": {"message_id": len(SENT)}}
bot.tg = tg
chatintake.read = lambda *a, **k: {}
intent.gate = lambda text: False
llm.ask = lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("no ai in test"))

UID = 100000001
MID = [0]
def say(text, extra=None):
    SENT.clear(); MID[0] += 1
    m = {"chat": {"id": UID}, "from": {"id": UID, "first_name": "x"}, "message_id": MID[0], "text": text}
    m.update(extra or {})
    bot.handle(m)
    return [kw.get("text", "") for method, kw in SENT if method in ("sendMessage", "editMessageText")]

SEEN = []
def classify(text, media=None, budget=None, light=False):
    SEEN.append((text or "")[:60]); return {"type": "research", "pages": 10}
bot.pipeline.classify = classify

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:300])
    if not cond: sys.exit(1)

# ---------------------------------------------------------------- 1) سؤال الصفحات بيثبت الحالة
bot.state.clear()
bot.state[UID] = {"await": None, "job": {"type": "research", "topic": "الذكاء الاصطناعي", "field": "حاسبات"}}
try:
    bot.step(UID)
except Exception:
    pass
chk("سؤال الصفحات بيحط await=pages", (bot.state.get(UID) or {}).get("await") == "pages", bot.state.get(UID))
SEEN.clear()
texts = say("abc")
chk("ونص غلط بعد السؤال بيترفض برسالة عدد الصفحات", any("عدد صفحات" in x for x in texts), texts)
chk("ومش بيروح للتصنيف", SEEN == [], SEEN)
bot.state.clear()

# ---------------------------------------------------------------- 2) النسخة الاحتياطية
ok_cfg = backup.check_minimum({"config/limits.json": "{}"})
chk("مخزن فيه إعدادات بس لسه بيترفض", ok_cfg[0] is False, ok_cfg)
ok_data = backup.check_minimum({"config/limits.json": "{}", "cust/1.json": "{}", "orders/1.json": "{}"})
chk("مخزن فيه عملاء وطلبات من غير حسابات تجار بيطلع نسخة", ok_data[0] is True, ok_data)
ok_led = backup.check_minimum({"ledger/a.json": "{}"})
chk("ومخزن فيه دفتر بس بيطلع نسخة", ok_led[0] is True, ok_led)

# ---------------------------------------------------------------- 3) شحن الرصيد للطالب
CU.get_role = lambda cid: "s"
CU.acct_of = lambda cid: None
CU.acct_state = lambda cid: ("ok", None)
SENT.clear()
CU.on_cb(UID, "recharge")
_t = [kw.get("text", "") for m2, kw in SENT if m2 in ("sendMessage", "editMessageAt", "sendMessage")]
chk("الطالب بياخد رسالة صريحة إن الشحن للتجار", any("التجار" in x for x in _t), _t)

# ---------------------------------------------------------------- 4) الزرار الميت
called = []
CU.on_cb = lambda cid, v: called.append(v)
bot.CU.on_cb = CU.on_cb
try:
    bot._on_callback_run(UID, "m:noop", {"message": {"message_id": 5}})
except Exception:
    pass
chk("زرار حسابك ومحفظتك بيفتح شاشة الحساب", called == ["home"], called)

# ---------------------------------------------------------------- 5) الدعوات
src_cu = open(os.path.join(HERE, "commerce_ui.py"), encoding="utf-8").read()
chk("الدعوات مابقاش فيها طريق مسدود", "الرابط مش جاهز دلوقتي" not in src_cu and "مش قادر أجيب رابط الدعوة" in src_cu)

# ---------------------------------------------------------------- 6) السيرة: خروج بعد تلات محاولات
s = modE_cv.Session("ar")
s.i = 0
s.answer("ar")                      # اللغة
s.answer("محمد أحمد علي")            # الاسم
msgs = []
for bad in ("12", "12", "12"):
    r = s.answer(bad); msgs.append(r.get("message", ""))
chk("تاني محاولة غلط بتقول مرة أخيرة", "مرة أخيرة" in msgs[1], msgs)
chk("وبعد تالت محاولة العدد وصل 3 (البوت بيقفل الطلب عنده)", s.fails.get("phone", 0) == 3, s.fails)
src_bot = open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
chk("والبوت عنده خروج واضح بعد 3 محاولات", '_k, 0) >= 3' in src_bot and "تلات محاولات" in src_bot)

# ---------------------------------------------------------------- 7) السيرة: خطوة أزرار
s2 = modE_cv.Session("ar")
s2.i = 0
r2 = s2.answer("foo")
chk("نص في خطوة اللغة بيترد عليه يختار من الأزرار", (not r2["ok"]) and "الأزرار" in r2["message"], r2)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
