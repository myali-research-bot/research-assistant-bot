# -*- coding: utf-8 -*-
"""حد الإرسال في خدمة التحميل: بيتبع السيرفر اللي شغال، والرسالة بتقول السبب الحقيقي.

What this suite protects:
  • viddl.py pinned LIMIT_MB = 49, so the download service refused anything over 49 MB even when the bot runs against
    a self-hosted Bot API server, where Telegram allows 2000 MB (bot.py already sends up to 1900 there). The whole
    point of the local server was lost on this one path.
  • The message blamed "حد تيليجرام الرسمي" in both cases, which is false on the local server, and it advised
    "لينك أقصر أو جودة أقل" although the service has no quality choice.
"""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")

import viddl

MB = 1048576
n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)

# ------------------------------------------------------------------ 1) سيرفر محلي: 2000 ميجا
os.environ["TG_API_URL"] = "http://localhost:8081"
local_limit = getattr(viddl, "_limit_bytes", lambda: viddl.LIMIT_MB * MB)()
chk("السيرفر المحلي: الحد 1900 ميجا (نفس هامش bot.py)", local_limit == 1900 * MB, local_limit / MB)
chk("والخدمة بتحجز بنفس الحد", viddl._settings().max_bytes == 1900 * MB, viddl._settings().max_bytes / MB)
msg = viddl.TooBig(2500 * MB, local_limit).user_message
chk("رسالة الحجم بتقول حد السيرفر المحلي", "السيرفر المحلي" in msg, msg)
chk("ومش بتقول حد تيليجرام الرسمي وهو مش كده", "الرسمي" not in msg, msg)
chk("والرقم اللي فيها هو الحد الحقيقي", "1900.0" in msg, msg)
chk("ومفيش نصيحة بجودة أقل (مفيش اختيار جودة أصلًا)", "جودة أقل" not in msg, msg)

# ------------------------------------------------------------------ 2) تيليجرام العام: 49 ميجا
os.environ.pop("TG_API_URL", None)
public_limit = getattr(viddl, "_limit_bytes", lambda: viddl.LIMIT_MB * MB)()
chk("العام: الحد 49 ميجا", public_limit == 49 * MB, public_limit / MB)
msg2 = viddl.TooBig(120 * MB, public_limit).user_message
chk("رسالة الحجم في العام بتقول حد تيليجرام الرسمي", "الرسمي" in msg2, msg2)
chk("وفيها الحجم الحقيقي للملف", "120.0" in msg2, msg2)

# ------------------------------------------------------------------ 3) fetch بيستخدم الحد الحقيقي في TooBig
os.environ["TG_API_URL"] = "http://localhost:8081"
class _TooLarge(Exception):
    def __init__(self, size, limit):
        self.size = size; self.limit = limit
class _MediaError(Exception):
    def __init__(self, msg):
        self.user_message = msg
fake = type(sys)("media")
fake.TooLarge = _TooLarge
fake.MediaError = _MediaError
def big(url, settings, mode="auto"):
    raise _TooLarge(settings.max_bytes + 100 * MB, settings.max_bytes)
fake.download = big
saved = sys.modules.get("media")
sys.modules["media"] = fake
try:
    try:
        viddl.fetch("https://youtu.be/x")
        chk("ملف أكبر من الحد لازم يوقف", False)
    except viddl.TooBig as error:
        chk("fetch بياخد الحد من الإعدادات مش رقم ثابت", error.limit == 1900 * MB, error.limit / MB)
finally:
    if saved is not None:
        sys.modules["media"] = saved
    else:
        sys.modules.pop("media", None)

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
