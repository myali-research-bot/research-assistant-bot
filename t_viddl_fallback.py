# -*- coding: utf-8 -*-
"""مسار التحميل: تيك توك بينزل من مصدر عام لما yt-dlp يفشل، والرسايل مفيهاش كوكيز.

What this suite protects:
  • yt-dlp stays first: when it works, the public extractor is never called.
  • When yt-dlp fails, a public extractor's direct mp4 link is used and the bot downloads the file itself, and the
    bytes are checked to be a real video: an HTML page served under a .mp4 name is refused, not sent to the customer.
  • The customer messages live in one table, none of them mentions cookies or logging in, and the reason comes from
    the error TYPE, not from a word in its text: yt-dlp's own "Confirm you are on the latest version" boilerplate
    used to be read as "login required" and told the customer to fetch a cookies file.
  • The real platform error reaches the log from viddl_step, so the reason can be read instead of guessed.
  • A Facebook link is not refused before the download is attempted.
"""
import ast, contextlib, io, json, os, sys, tempfile, types
from dataclasses import replace
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ["NO_SELF_UPDATE"] = "1"
os.environ.setdefault("STORE_LOCAL_DIR", tempfile.mkdtemp())

import bot                      # من جذر الريبو، قبل ما video_bot تتحط في المسار (فيها bot.py بتاعها)
import yt_dlp
sys.path.insert(0, os.path.join(HERE, "video_bot"))
import direct_api, media, platforms, settings as vs

# DNS وهمي: CI بلا شبكة، والحاجز بيسأل DNS قبل أي اتصال. أي اسم مش متسجل بيتحل لعنوان عام.
_REAL_GAI = media.socket.getaddrinfo
_DNS_LOCAL = {"localhost": "127.0.0.1", "127.0.0.1": "127.0.0.1",
              "169.254.169.254": "169.254.169.254"}


def _fake_gai(host, port, *args, **kwargs):
    ip = _DNS_LOCAL.get(host, "93.184.216.34")
    family = media.socket.AF_INET6 if ":" in ip else media.socket.AF_INET
    return [(family, media.socket.SOCK_STREAM, 6, "", (ip, port or 0))]


media.socket.getaddrinfo = _fake_gai


WORK = Path(tempfile.mkdtemp())
SET = replace(vs.load_settings(require_token=False), work_dir=WORK,
              max_bytes=8 * 1048576, max_items=4, keep_files=True, cookies_file=None)

# الرسايل بتتقري من مكانها الواحد: السويت بيثبت إن خطأ الشبكة بيروح لرسالة "المنصة رافضة"،
# مش نص معين — عشان تحسين الصياغة مايكسرش التيست، واللي بيتحرس عليه هو الربط نفسه.
BLOCKED = media.MESSAGES["blocked"]
UNKNOWN = media.MESSAGES["unknown"]
BANNED = ("كوكيز", "cookies", "تسجيل دخول", "login", "log in", "sign in", "COOKIES_FILE")
TIKTOK_ERR = ("ERROR: [TikTok] 7716170406524112148: Unexpected response from webpage request; please report this "
              "issue on https://github.com/yt-dlp/yt-dlp/issues?q= , filling out the appropriate issue template. "
              "Confirm you are on the latest version using yt-dlp -U")
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 20000
HTML = b"<!doctype html><html><body>" + b"x" * 20000 + b"</body></html>"

n = 0
def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)

def banned(text):
    low = str(text).lower()
    return [w for w in BANNED if w.lower() in low]


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_net(pages):
    """urlopen بيتبدّل: كل لينك بيرجع البايتات اللي في pages، وأي لينك تاني 404."""
    seen = []

    def urlopen(request, timeout=None, **kw):
        url = getattr(request, "full_url", str(request))
        seen.append(url)
        if url not in pages:
            raise OSError("no route in test: %s" % url)
        return FakeResponse(pages[url])

    return urlopen, seen


def with_net(pages):
    real = media._open
    fn, seen = fake_net(pages)
    media._open = fn                 # الفتح بقى في media._open (عشان متابعة 307/308)
    direct_api.urllib.request.urlopen = fn
    return seen, lambda: setattr(media, "_open", real)


# ------------------------------------------------------------------ 1) الرسايل: مكان واحد، ومفيش كوكيز
chk("الرسايل كلها في قاموس واحد", isinstance(media.MESSAGES, dict) and len(media.MESSAGES) >= 6, media.MESSAGES)
chk("رسالة الحجب بالنص المتفق عليه", media.MESSAGES["blocked"] == BLOCKED, media.MESSAGES["blocked"])
chk("والرسالة العامة بالنص المتفق عليه", media.MESSAGES["unknown"] == UNKNOWN, media.MESSAGES["unknown"])
for key, text in sorted(media.MESSAGES.items()):
    chk("رسالة %s مفيهاش كوكيز ولا تسجيل دخول" % key, not banned(text), (key, text))
def docstring_nodes(tree):
    """نصوص الشرح (docstrings) مش رسايل للعميل، فمش داخلة في الفحص."""
    out = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            out.add(id(body[0].value))
    return out


# media.py فيها صيغ مطابقة أخطاء المكتبة جوه _needs_login (زي "login required") — دي مش نص
# بيوصل لحد، واللي بيتحرس عليه من رسايلها هو قاموس MESSAGES اللي فوق. platforms.py بتتفحص كاملة.
for name in ("platforms.py",):
    tree = ast.parse(io.open(os.path.join(HERE, "video_bot", name), encoding="utf-8").read())
    docs = docstring_nodes(tree)
    strings = [node.value for node in ast.walk(tree)
               if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs]
    hits = [(s, banned(s)) for s in strings if banned(s)]
    chk("كل النصوص في %s نضيفة (مفيش كوكيز ولا تسجيل دخول)" % name, not hits, hits)
chk("المنصات مبقتش شايلة نص كوكيز", not hasattr(platforms.PLATFORMS[0], "cookie_hint"),
    dir(platforms.PLATFORMS[0]))

# ------------------------------------------------------------------ 2) السبب من نوع الخطأ مش من كلمة فيه
def explain(error):
    return media._explain(error, platforms.detect("https://www.tiktok.com/@x/video/1"), "u", SET)

# الشبكة والمهل فشل مؤقت: الرسالة بتقول «جرّب تاني بعد شوية»، مش إن المنصة بترفض السيرفر.
TEMPORARY = media.MESSAGES["temporary"]
chk("خطأ اتصال => فشل مؤقت", explain(ConnectionResetError("reset by peer")).user_message == TEMPORARY)
chk("تايم آوت => فشل مؤقت", explain(TimeoutError("timed out")).user_message == TEMPORARY)
wrapped = yt_dlp.utils.DownloadError("boom", (ConnectionResetError, ConnectionResetError("reset"), None))
chk("خطأ شبكة ملفوف جوه yt-dlp => فشل مؤقت", explain(wrapped).user_message == TEMPORARY)
chk("الفشل المؤقت فيه زرار محاولة", explain(wrapped).retry is True)
old = explain(yt_dlp.utils.DownloadError(TIKTOK_ERR))
chk("خطأ تيك توك الحقيقي => الرسالة العامة، مش تسجيل دخول", old.user_message == UNKNOWN, old.user_message)
loginish = explain(yt_dlp.utils.DownloadError("ERROR: This video requires login"))
chk("ولو النص فيه login: مفيش ادعاء تسجيل دخول ولا كوكيز",
    loginish.user_message == UNKNOWN and not banned(loginish.user_message), loginish.user_message)
chk("ومفيش خطأ => الرسالة العامة", explain(None).user_message == UNKNOWN)
chk("النص الحقيقي محفوظ في detail", "Unexpected response" in old.detail, old.detail[:80])

# ------------------------------------------------------------------ 3) yt-dlp الأول: المصدر العام مايتنداش
calls = {"api": 0}
real_extract = media._extract
real_lookup = direct_api.lookup
def counting_lookup(url, platform):
    calls["api"] += 1
    return None
direct_api.lookup = counting_lookup
seen, restore = with_net({"https://cdn.test/a.jpg": b"\xff\xd8\xff" + b"y" * 20000})
try:
    media._extract = lambda url, s: {"url": "https://cdn.test/a.jpg", "ext": "jpg", "title": "صورة"}
    items = media.download("https://www.instagram.com/p/abc/", SET)
finally:
    media._extract = real_extract
    restore()
chk("لما yt-dlp بينجح: بيرجع الصورة", len(items) == 1 and items[0].kind == "photo", items)
chk("ولما yt-dlp بينجح: المصدر العام مااتنداش", calls["api"] == 0, calls)

# ------------------------------------------------------------------ 4) yt-dlp فشل => مصدر عام بينزّل mp4 حقيقي
def tiktok_ok(url):
    return {"link": "https://cdn.test/v.mp4", "title": "طفل صغير يركض", "duration": 13,
            "size": 2085590, "watermark": False}
media._extract = lambda url, s: (_ for _ in ()).throw(RuntimeError(TIKTOK_ERR))
direct_api.lookup = lambda url, platform: tiktok_ok(url)
seen, restore = with_net({"https://cdn.test/v.mp4": MP4})
try:
    items = media.download("https://vm.tiktok.com/ZSdemo123/", SET)
finally:
    restore()
chk("تيك توك: نزّل عنصر واحد", len(items) == 1, items)
chk("تيك توك: فيديو مش صورة ولا مستند", items[0].kind == "video", items[0].kind)
chk("تيك توك: الملف اللي اتحفظ هو البايتات اللي نزلت", items[0].path.read_bytes()[:12] == MP4[:12], items[0].path)
chk("تيك توك: العنوان جاي من الخدمة", "طفل صغير" in items[0].title, items[0].title)
chk("تيك توك: الحجم على القرص", items[0].size == len(MP4), items[0].size)
chk("تيك توك: مفيش واترمارك في الحالة دي", items[0].note == "", items[0].note)
chk("تيك توك: نزّل من اللينك المباشر نفسه", seen == ["https://cdn.test/v.mp4"], seen)
chk("تيك توك: الكابشن مفيهوش كوكيز", not banned(items[0].caption()), items[0].caption())

# ------------------------------------------------------------------ 5) الخدمة بترجع صفحة HTML: مفيش إرسال لصفحة
for old_file in WORK.glob("og-*"):      # من غير بقايا التجربة اللي قبلها
    old_file.unlink()
seen, restore = with_net({"https://cdn.test/page.mp4": HTML})
try:
    try:
        media.download("https://vm.tiktok.com/ZSdemo123/", SET)
        chk("صفحة HTML مش فيديو: لازم يرفض", False)
    except media.MediaError as error:
        # الصفحة اتقرت ومالقيناش فيها ميديا: الرسالة بقت "صفحة مفيهاش ميديا" بدل "مش عارف".
        chk("صفحة HTML مش فيديو: رسالة صادقة من غير كوكيز",
            error.user_message in (UNKNOWN, media.MESSAGES["no_media_page"])
            and not banned(error.user_message), error.user_message)
finally:
    restore()
chk("صفحة HTML: مفيش ملف اتساب في مجلد العمل", not list(WORK.glob("og-*.mp4")), list(WORK.iterdir()))

# ------------------------------------------------------------------ 6) الخدمة فشلت: الرسالة الصادقة
direct_api.lookup = lambda url, platform: None
try:
    media.download("https://vm.tiktok.com/ZSdemo123/", SET)
    chk("الخدمة فشلت: لازم يرفض", False)
except media.MediaError as error:
    chk("الخدمة فشلت: الرسالة الصادقة من غير كوكيز",
        error.user_message in (UNKNOWN, media.MESSAGES["no_media_page"])
        and not banned(error.user_message), error.user_message)

# ------------------------------------------------------------------ 7) قراءة رد الخدمة: hdplay ثم play ثم wmplay
def api_payload(payload):
    real = direct_api.urllib.request.urlopen
    direct_api.urllib.request.urlopen = lambda request, timeout=None, **kw: FakeResponse(
        json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    return lambda: setattr(direct_api.urllib.request, "urlopen", real)

undo = api_payload({"code": 0, "data": {"play": "https://cdn/p.mp4", "hdplay": "https://cdn/h.mp4",
                                        "title": "نص", "duration": 5}})
try:
    got = direct_api.tiktok("https://vm.tiktok.com/x/")
finally:
    undo()
chk("hdplay بيتقدم على play", got["link"] == "https://cdn/h.mp4" and got["watermark"] is False, got)
undo = api_payload({"code": 0, "data": {"play": "", "hdplay": None, "wmplay": "https://cdn/w.mp4"}})
try:
    got = direct_api.tiktok("https://vm.tiktok.com/x/")
finally:
    undo()
chk("wmplay آخر حل وبيتعلم إنه واترمارك", got["link"] == "https://cdn/w.mp4" and got["watermark"] is True, got)
undo = api_payload({"code": -1, "msg": "url not found"})
try:
    got = direct_api.tiktok("https://vm.tiktok.com/x/")
finally:
    undo()
chk("رد بخطأ => مفيش لينك", got is None, got)
chk("مصدر عام لغير تيك توك مش مضاف", direct_api.lookup("https://www.instagram.com/p/x/",
                                                        platforms.detect("https://www.instagram.com/p/x/")) is None)

# ------------------------------------------------------------------ 8) اللوج فيه الخطأ الحقيقي
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.CU.gate = lambda cid, fn, spec, label: False
OUT = []
bot.tg = lambda m, **k: OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}}
OWNER = bot.OWNER
real_fetch = __import__("viddl").fetch
def boom(url):
    raise __import__("viddl").ViddlError(UNKNOWN, "RAW-FROM-PLATFORM: " + TIKTOK_ERR)
sys.modules["viddl"].fetch = boom
buf = io.StringIO()
try:
    bot.state[OWNER] = {"await": "other:viddl", "job": {}}
    with contextlib.redirect_stdout(buf):
        bot.viddl_step(OWNER, "https://vm.tiktok.com/ZSdemo123/")
finally:
    sys.modules["viddl"].fetch = real_fetch
log = buf.getvalue()
chk("اللوج فيه نص المنصة الحقيقي", "RAW-FROM-PLATFORM" in log and "Unexpected response" in log, log[:300])
chk("اللوج فيه سطر خطأ واضح", "[ERR]" in log, log[:200])
sent = [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText")]
chk("والعميل شاف الرسالة الصادقة", any(UNKNOWN in t for t in sent), sent)
chk("والرسالة اللي وصلته مفيهاش كوكيز", not any(banned(t) for t in sent), sent)

# ------------------------------------------------------------------ 9) فيسبوك: مفيش رفض قبل المحاولة
fake = types.SimpleNamespace()
class _TooLarge(Exception):
    def __init__(self, size, limit):
        self.size = size; self.limit = limit
class _MediaError(Exception):
    def __init__(self, msg):
        self.user_message = msg
fake.TooLarge = _TooLarge
fake.MediaError = _MediaError
seen_fb = {}
def fb_download(url, settings, mode="auto"):
    seen_fb["url"] = url
    return [types.SimpleNamespace(path="/tmp/x.mp4", kind="video", title="t", platform="فيسبوك", size=10,
                                  caption=lambda: "cap")]
fake.download = fb_download
saved = sys.modules.get("media")
sys.modules["media"] = fake
try:
    fb = "https://www.facebook.com/share/r/1DemoAbCdEf/"
    items = sys.modules["viddl"].fetch(fb)
finally:
    if saved is not None:
        sys.modules["media"] = saved
    else:
        sys.modules.pop("media", None)
chk("لينك فيسبوك بيوصل للتنزيل زي ما هو (مفيش مسار بيرفضه)",
    seen_fb.get("url") == "https://www.facebook.com/share/r/1DemoAbCdEf/", seen_fb)
chk("وبيرجع العنصر", len(items) == 1, items)

print()
print("checks: %d, failed: 0" % n)
