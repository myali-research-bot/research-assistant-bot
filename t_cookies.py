# -*- coding: utf-8 -*-
"""كوكيز التحميل: صاحب الحساب بس، محفوظة مشفّرة، ومحتواها مايظهرش في أي رسالة ولا لوج.

What this suite protects:
  • Only the owner can reach the upload: no button in a customer's keyboard, a typed copy does nothing, and calling the
    handler directly lands in the menu.
  • A real Netscape cookies.txt is accepted and stored ENCRYPTED in the private store — the plaintext cookie values are
    not in the stored record, not in any message the bot sends, and not in anything printed.
  • The temp copy on disk is deleted right after saving; the working copy used by the downloader is deleted after it.
  • A wrong file (JSON export, garbage, unsupported sites) is refused with a clear message and nothing is saved.
  • The delete command really removes it.
"""
import io, json, os, sys, tempfile, types, contextlib

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
os.environ["BACKUP_KEY"] = "test-key-not-a-real-one"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, cookies, store, viddl

bot.RL_MAX = 10 ** 9
OWNER, OTHER = bot.OWNER, bot.OWNER + 7
SECRET = "THE-SECRET-COOKIE-VALUE-9f3a"

GOOD = ("# Netscape HTTP Cookie File\n"
        ".facebook.com\tTRUE\t/\tTRUE\t1893456000\tc_user\t1000000\n"
        ".facebook.com\tTRUE\t/\tTRUE\t1893456000\txs\t" + SECRET + "\n"
        ".youtube.com\tTRUE\t/\tFALSE\t1893456000\tSID\tabc\n").encode()

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False
bot.CU.gate = lambda cid, fn, spec, label: False

def all_text():
    return "\n".join(str(k.get("text", "")) for _m, k in OUT)

def last_text(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid):
            return k.get("text", "")
    return ""

def flat(rows):
    return [x for row in rows for x in row]

def reset():
    OUT.clear(); bot.state.clear()

def doc_msg(raw, name="cookies.txt"):
    d = tempfile.mkdtemp(); p = os.path.join(d, name)
    open(p, "wb").write(raw)
    made = {"path": p}
    bot.get_file = lambda m: (p, "text/plain")
    return {"document": {"file_id": "F1", "file_name": name, "file_size": len(raw), "mime_type": "text/plain"}}, made

# ------------------------------------------------------------------ 1) مخفية عن العملاء
reset(); cookies.clear()
chk("زر الكوكيز في كيبورد صاحب الحساب بس",
    "🍪 كوكيز التحميل" in flat(bot._kb_rows(OWNER)) and "🍪 كوكيز التحميل" not in flat(bot._kb_rows(OTHER)),
    (flat(bot._kb_rows(OWNER)), flat(bot._kb_rows(OTHER))))
chk("ولو حد تاني كتب الاسم بإيده: مفيش حاجة", bot.kb_press(OTHER, "🍪 كوكيز التحميل") is False and OUT == [])
chk("ولو حد تاني نادى الهاندلر مباشرة: بيرجع للقائمة", bot.cookies_step(OTHER, {"text": "x"}) is None and cookies.status() is None)

# ------------------------------------------------------------------ 2) ملف صح: حفظ مشفّر
reset()
msg, made = doc_msg(GOOD)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    bot.cookies_step(OWNER, msg)
st = cookies.status()
chk("الملف الصح اتحفظ", bool(st), st)
chk("وبيقول عدد السطور", st and st["lines"] == 3, st)
chk("وبيقول المواقع", st and "facebook.com" in " ".join(st["domains"]), st)
chk("ومفيش قيمة كوكي في أي رسالة", SECRET not in all_text(), all_text()[:300])
rec = store.get(cookies.PATH, None)
import base64 as _b64
blob = _b64.b64decode(rec["blob"])
chk("مفيش قيمة كوكي في السجل المحفوظ (مشفّر مش base64 وبس)",
    SECRET.encode() not in blob and blob != GOOD and SECRET not in json.dumps(rec, ensure_ascii=False), "leak")
chk("ومفيش قيمة كوكي في أي لوج (stdout)", SECRET not in buf.getvalue(), buf.getvalue()[:300])
chk("النسخة المؤقتة اتمسحت بعد الحفظ", not os.path.exists(made["path"]), made["path"])
chk("والمجلد المؤقت اتمسح كمان", not os.path.exists(os.path.dirname(made["path"])), made["path"])

# ------------------------------------------------------------------ 3) نسخة الاستخدام
p = cookies.materialize()
chk("نسخة الاستخدام بتتكتب", bool(p) and os.path.exists(p), p)
chk("ومحتواها هو الملف الأصلي", open(p, "rb").read() == GOOD)
chk("وصلاحياتها 0600", (os.stat(p).st_mode & 0o777) == 0o600, oct(os.stat(p).st_mode & 0o777))
cookies.drop(p)
chk("وبتتمسح بعد الاستخدام", not os.path.exists(p) and not os.path.exists(os.path.dirname(p)), p)

# ------------------------------------------------------------------ 4) التنزيل بيستخدمها
seen = {}
fake = types.SimpleNamespace()
class _TooLarge(Exception):
    def __init__(self, size, limit): self.size = size; self.limit = limit
class _MediaError(Exception):
    def __init__(self, msg): self.user_message = msg
fake.TooLarge = _TooLarge; fake.MediaError = _MediaError
def fake_download(url, settings, mode="auto"):
    cf = settings.cookies_file
    seen["path"] = str(cf) if cf else None
    seen["exists"] = bool(cf and os.path.exists(cf))
    seen["same"] = bool(cf and open(cf, "rb").read() == GOOD)
    return [types.SimpleNamespace(path="/tmp/x.mp4", kind="video", title="t", platform="فيسبوك", size=1, caption=lambda: "c")]
fake.download = fake_download
saved = sys.modules.get("media"); sys.modules["media"] = fake
try:
    viddl.fetch("https://www.facebook.com/share/r/abc")
finally:
    if saved is not None: sys.modules["media"] = saved
    else: sys.modules.pop("media", None)
chk("التنزيل بياخد ملف الكوكيز المحفوظ", seen.get("exists") and seen.get("same"), seen)
chk("والنسخة بتتمسح بعد التنزيل", seen.get("path") and not os.path.exists(seen["path"]), seen)

# ------------------------------------------------------------------ 5) ملفات غلط: مفيش حفظ
cookies.clear(); reset()
msg, made = doc_msg(b'[{"name":"c_user","value":"1"}]', "cookies.json")
bot.cookies_step(OWNER, msg)
chk("تصدير JSON: رسالة واضحة", "JSON" in last_text(OWNER), last_text(OWNER))
chk("تصدير JSON: مفيش حفظ", cookies.status() is None, cookies.status())

reset()
msg, made = doc_msg(b"hello world\nthis is not a cookie file\n")
bot.cookies_step(OWNER, msg)
chk("ملف مش Netscape: رسالة واضحة", "٧ حقول" in last_text(OWNER), last_text(OWNER))
chk("ملف مش Netscape: مفيش حفظ", cookies.status() is None)

reset()
msg, made = doc_msg(b".example.com\tTRUE\t/\tFALSE\t1893456000\ta\tb\n")
bot.cookies_step(OWNER, msg)
chk("كوكيز لموقع مش مدعوم: رسالة واضحة", "مش من اللي البوت بيدعمها" in last_text(OWNER), last_text(OWNER))
chk("كوكيز لموقع مش مدعوم: مفيش حفظ", cookies.status() is None)

reset()
msg, made = doc_msg(b"")
bot.cookies_step(OWNER, msg)
chk("ملف فاضي: رسالة واضحة", "فاضي" in last_text(OWNER), last_text(OWNER))
chk("ملف فاضي: مفيش حفظ", cookies.status() is None)

# ------------------------------------------------------------------ 6) رسالة من غير ملف
reset()
bot.state[OWNER] = {"await": "other:cookies", "job": {}}
bot.cookies_step(OWNER, {"text": "الكوكيز"})
chk("من غير مستند: بيطلب الملف نفسه", "مستند" in last_text(OWNER), last_text(OWNER))

# ------------------------------------------------------------------ 7) المسح
cookies.save(GOOD)
chk("اتحفظ تاني قبل المسح", cookies.status() is not None)
reset()
bot.cookies_cb(OWNER, "del")
chk("المسح: اتمسح فعلًا", cookies.status() is None, cookies.status())
chk("والمسح بيقول إنه اتمسح", "اتمسح" in last_text(OWNER), last_text(OWNER))
chk("والمسح مش متاح لحد تاني", bot.cookies_cb(OTHER, "del") is None)

# ------------------------------------------------------------------ 8) الشاشة بتوري المحفوظ
cookies.save(GOOD); reset()
bot.cookies_open(OWNER)
chk("شاشة الكوكيز بتوري عدد السطور المحفوظة", "٣ سطر" in last_text(OWNER), last_text(OWNER))
chk("وفيها زر المسح", "امسح الكوكيز" in str(OUT), [k.get("reply_markup") for _m, k in OUT][:3])

# ------------------------------------------------------------------ 9) الجلسة والقايمة
chk("الجلسة دي في قايمة الجلسات اللي مش بتتعاد", "other:cookies" in bot._SKIP_PREFIX, bot._SKIP_PREFIX)
cookies.clear()
print()
# the key must come from the environment: a key kept in the store sits right beside the file it encrypts
reset(); cookies.clear()
_old = os.environ.pop("BACKUP_KEY", None)
_okr, _msg = cookies.save(GOOD)
chk("with no BACKUP_KEY in the environment the save is refused", _okr is False, (_okr, _msg))
chk("and the refusal names the missing key", "مفتاح التشفير" in _msg, _msg)
chk("and nothing is stored", cookies._record() is None, cookies._record())
os.environ["BACKUP_KEY"] = _old or "test-key-not-a-real-one"
_okr2, _msg2 = cookies.save(GOOD)
chk("with the key in the environment the save works again", _okr2 is True, (_okr2, _msg2))

print("checks: %d, failed: 0" % n)
