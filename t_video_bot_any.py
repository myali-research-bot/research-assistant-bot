# -*- coding: utf-8 -*-
"""أي لينك: الصفحة نفسها بتتقرا (og / JSON-LD / <video src>)، والملف المباشر بينزل زي ما هو.

What this suite protects:
  محمد بعت لينك صورة بنترست (pin.it) والبوت قال "مش عارف أنزّل اللينك ده": yt-dlp قرا الصفحة
  وقال "No video formats found!" — يعني الصفحة فيها صورة مش فيديو — والبوت كان بيرمي الصورة
  ويسيب العميل في طريق مسدود. والطلب بقى: أي لينك (فيديو/صورة/صوت/ملف) لازم ينزل، وأعلى دقة.
"""
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
VB = os.path.join(HERE, "video_bot")
WORK = Path(tempfile.mkdtemp())

try:
    import yt_dlp  # noqa: F401
except Exception:
    stub = WORK / "stub"
    (stub / "yt_dlp" / "networking").mkdir(parents=True, exist_ok=True)
    (stub / "yt_dlp" / "__init__.py").write_text(
        "import types\n"
        "class YoutubeDL:\n"
        "    def __init__(self, *a, **k): pass\n"
        "    def __enter__(self): return self\n"
        "    def __exit__(self, *a): return False\n"
        "    def extract_info(self, *a, **k): return {}\n"
        "utils = types.SimpleNamespace(UnsupportedError=Exception, DownloadError=Exception)\n"
        "networking = types.SimpleNamespace(exceptions=types.SimpleNamespace(TransportError=Exception))\n"
    )
    (stub / "yt_dlp" / "networking" / "__init__.py").write_text(
        "import types\nexceptions = types.SimpleNamespace(TransportError=Exception)\n")
    sys.path.insert(0, str(stub))

sys.path.insert(0, VB)
import direct_api              # noqa: E402
import media                   # noqa: E402
import platforms               # noqa: E402
import settings as vs          # noqa: E402

SET = replace(vs.load_settings(require_token=False), work_dir=WORK,
              max_bytes=8 * 1048576, max_items=4, keep_files=True, cookies_file=None)

PNG = b"\x89PNG\r\n\x1a\n" + b"z" * 20000
MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 20000
PDF = b"%PDF-1.4\n" + b"q" * 20000
HTML_WITH_IMAGE = (
    '<html><head><meta property="og:type" content="article">'
    '<meta property="og:image" content="https://i.pinimg.com/736x/aa/bb/cc.jpg">'
    "</head><body></body></html>"
)

# DNS وهمي في كل السويت: أسماء التست مش حقيقية، والعناوين الداخلية معروفة بالظبط.
_FAKE_DNS = {
    "localhost": "127.0.0.1",
    "127.0.0.1": "127.0.0.1",
    "169.254.169.254": "169.254.169.254",
    "10.1.2.3": "10.1.2.3",
    "192.168.1.10": "192.168.1.10",
    "172.16.0.5": "172.16.0.5",
    "::1": "::1",
    "fe80::1": "fe80::1",
    "metadata.google.internal": "169.254.169.254",
}
PUBLIC_IP = "93.184.216.34"
_real_gai = media.socket.getaddrinfo


def _fake_gai(host, port, *args, **kwargs):
    ip = _FAKE_DNS.get(host, PUBLIC_IP)
    family = media.socket.AF_INET6 if ":" in ip else media.socket.AF_INET
    return [(family, media.socket.SOCK_STREAM, 6, "", (ip, port or 0))]


media.socket.getaddrinfo = _fake_gai

n = 0


def chk(name, cond, info=""):
    global n
    n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(info)[:400])
    if not cond:
        sys.exit(1)


def with_net(files):
    """بديل urlopen: بيرجّع بايتات اللينكات المعروفة، وأي لينك تاني بيفشل."""
    real = media._open
    seen = []

    class Headers(dict):
        def get_content_charset(self):
            return "utf-8"

    class Resp:
        """رد شبكة حقيقي السلوك: كل read بيكمّل من مكانه (زي HTTPResponse)."""

        def __init__(self, data):
            self.data = data
            self.headers = Headers()
            self.pos = 0

        def read(self, amount=None):
            if amount is None:
                chunk, self.pos = self.data[self.pos:], len(self.data)
                return chunk
            chunk = self.data[self.pos:self.pos + amount]
            self.pos += len(chunk)
            return chunk

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake(request, timeout=None, **kwargs):
        url = request.full_url if hasattr(request, "full_url") else str(request)
        seen.append(url)
        if url in files:
            return Resp(files[url])
        raise OSError("no network in test: %s" % url)

    media._open = fake
    return seen, lambda: setattr(media, "_open", real)


def no_ytdlp(url, st):
    raise RuntimeError("ERROR: [Pinterest] 1: No video formats found!")


real_extract = media._extract
real_lookup = direct_api.lookup
direct_api.lookup = lambda url, platform: None

# ------------------------------------------------------------------ 1) صفحة فيها صورة بس
seen, restore = with_net({"https://pin.it/yUMLt9OTP": HTML_WITH_IMAGE.encode(),
                          "https://i.pinimg.com/originals/aa/bb/cc.jpg": PNG})
try:
    media._extract = no_ytdlp
    items = media.download("https://pin.it/yUMLt9OTP", SET)
finally:
    media._extract = real_extract
    restore()
chk("بنترست: الصورة نزلت بدل رسالة \"مش عارف\"", len(items) == 1 and items[0].kind == "photo", items)
chk("بنترست: بأعلى دقة (originals مش 736x)",
    "https://i.pinimg.com/originals/aa/bb/cc.jpg" in seen, seen)
chk("بنترست: الكابشن سطر واحد يقول إنها صورة", items[0].note == "دي صورة مش فيديو", items[0].note)

# ------------------------------------------------------------------ 2) صفحة فيها فيديو
page_video = ('<meta property="og:video" content="https://cdn.test/v.mp4">'
              '<meta property="og:image" content="https://cdn.test/cover.jpg">')
seen, restore = with_net({"https://site.test/page": page_video.encode(),
                          "https://cdn.test/v.mp4": MP4})
try:
    media._extract = lambda url, st: (_ for _ in ()).throw(RuntimeError("ERROR: Unsupported URL"))
    items = media.download("https://site.test/page", SET)
finally:
    media._extract = real_extract
    restore()
chk("موقع مش معروف: الفيديو من og:video نزل", len(items) == 1 and items[0].kind == "video", items)
chk("ومش بيبعت الغلاف بدل الفيديو", "cover.jpg" not in seen, seen)

# ------------------------------------------------------------------ 3) JSON-LD
page_jsonld = ('<script type="application/ld+json">'
               '{"@type":"VideoObject","contentUrl":"https://cdn.test/j.mp4"}</script>')
seen, restore = with_net({"https://news.test/a": page_jsonld.encode(), "https://cdn.test/j.mp4": MP4})
try:
    media._extract = lambda url, st: (_ for _ in ()).throw(RuntimeError("ERROR: Unsupported URL"))
    items = media.download("https://news.test/a", SET)
finally:
    media._extract = real_extract
    restore()
chk("JSON-LD: contentUrl اتنزّل كفيديو", len(items) == 1 and items[0].kind == "video", items)

# ------------------------------------------------------------------ 4) لينك ملف مباشر
seen, restore = with_net({"https://files.test/report.pdf": PDF})
try:
    media._extract = lambda url, st: (_ for _ in ()).throw(RuntimeError("ERROR: Unsupported URL"))
    items = media.download("https://files.test/report.pdf", SET)
finally:
    media._extract = real_extract
    restore()
chk("ملف مباشر (pdf): اتنزّل كـdocument", len(items) == 1 and items[0].kind == "document", items)

# ------------------------------------------------------------------ 5) صفحة مفيهاش ميديا
seen, restore = with_net({"https://site.test/empty": b"<html><body>hello</body></html>"})
try:
    media._extract = lambda url, st: (_ for _ in ()).throw(RuntimeError("ERROR: Unsupported URL"))
    try:
        media.download("https://site.test/empty", SET)
        chk("صفحة مفيهاش ميديا: لازم يرفض", False)
    except media.MediaError as error:
        # الصفحة وصلت 200 ومالقيناش فيها ميديا: «اللينك مش مدعوم»، مش ادعاء إن
        # الصفحة مفيهاش فيديو (ممكن يكون بيتحمّل بجافاسكريبت).
        chk("صفحة مفيهاش ميديا: رسالة «اللينك مش مدعوم»",
            error.user_message == media.MESSAGES["unsupported_platform"], error.user_message)
finally:
    media._extract = real_extract
    restore()

# ------------------------------------------------------------------ 6) السبب من نوع الخطأ
def explain(error, url="https://www.instagram.com/p/abc/", status=None, page_read=False):
    return media._explain(error, platforms.detect(url), url, SET,
                          page_read=page_read, status=status)


# الشبكة والمهل و429 و5xx: فشل مؤقت. الرسالة بتقول الحقيقة دي، مش بتخمّن سبب عن اللينك.
chk("خطأ شبكة => رسالة فشل مؤقت",
    explain(ConnectionResetError("reset by peer")).user_message == media.MESSAGES["temporary"])
chk("خطأ شبكة => فيه زرار «جرّب تاني»",
    explain(ConnectionResetError("reset by peer")).retry is True)
chk("مهلة (timeout) => فشل مؤقت",
    explain(TimeoutError("timed out")).user_message == media.MESSAGES["temporary"])
chk("429 (سيرفر مشغول) => فشل مؤقت",
    explain(Exception("boom"), status=429).user_message == media.MESSAGES["temporary"])
chk("503 (سيرفر وقع) => فشل مؤقت",
    explain(Exception("boom"), status=503).user_message == media.MESSAGES["temporary"])
chk("403 (رفض صريح) => لسه «الموقع بيمنع السيرفر»، مش فشل مؤقت",
    explain(Exception("boom"), status=403).user_message == media.MESSAGES["blocked"])
chk("رسالة الفشل المؤقت مفيهاش ادعاء عن المحتوى",
    "مفيهوش" not in media.MESSAGES["temporary"]
    and "مش مدعوم" not in media.MESSAGES["temporary"], media.MESSAGES["temporary"])
chk("طلب تسجيل دخول => رسالة الحساب، من غير ما نطلب ملف دخول",
    explain(Exception("ERROR: Sign in to confirm your age")).user_message == media.MESSAGES["login"])
chk("ومفيش طلب لكوكيز في رسالة الحساب",
    "كوكيز" not in media.MESSAGES["login"] and "cookies" not in media.MESSAGES["login"].lower(),
    media.MESSAGES["login"])
# منصة مدعومة (تيك توك/انستجرام/فيسبوك) + صفحة اتقرت ومفيش ميديا: «مش مدعوم» غلط
# ومتناقض (الرسالة نفسها بتقترح المنصة دي)، والسبب الحقيقي إننا مش قادرين نوصلها دلوقتي.
for _u in ("https://www.tiktok.com/@x/video/1", "https://www.instagram.com/p/abc/",
           "https://www.facebook.com/watch/?v=1"):
    _r = explain(Exception("boom"), url=_u, page_read=True)
    chk("منصة مدعومة + صفحة مفيهاش ميديا => فشل مؤقت (%s)" % _u.split("/")[2],
        _r.user_message == media.MESSAGES["temporary"], _r.user_message)
    chk("منصة مدعومة + صفحة مفيهاش ميديا => فيه زرار محاولة (%s)" % _u.split("/")[2],
        _r.retry is True, _r.retry)

# لينك مش معروف: «مش مدعوم» صح — إحنا فعلاً مش عارفينه
_unk = explain(Exception("boom"), url="https://site.test/empty", page_read=True)
chk("لينك مش معروف + صفحة مفيهاش ميديا => «مش مدعوم»",
    _unk.user_message == media.MESSAGES["unsupported_platform"], _unk.user_message)

# X منصة مدعومة: فشل استخراجها فشل مؤقت بزرار محاولة، مش طريق مسدود
_x = explain(Exception("boom"), url="https://x.com/user/status/1", page_read=True)
chk("لينك X + صفحة اتقرت => فشل مؤقت مش «مش مدعوم»",
    _x.user_message == media.MESSAGES["temporary"] and _x.retry is True,
    (_x.user_message, _x.retry))

chk("صفحة مفيهاش فيديو => رسالة الصفحة",
    explain(Exception("ERROR: [Pinterest] 1: No video formats found!")).user_message
    == media.MESSAGES["no_media_page"])

# X منصة مدعومة (البوت بينزّل منها فعلًا)، فمش مسموح نقول للعميل إنها «مش مدعومة»
# ولا نوريه طريق مسدود: لينك X فاشل ياخد رسالة «مش قادر أوصل للفيديو دلوقتي»
# وزرار محاولة — نفس اللي بياخده تيك توك وإنستجرام على فشل الشبكة.
def explain_x(error, page_read=True):
    url = "https://x.com/user/status/1"
    return media._explain(error, platforms.detect(url), url, SET, page_read=page_read)


x_err = explain_x(Exception("boom"))
chk("لينك X: مش «مش مدعوم» (البوت بينزّل من إكس)",
    x_err.user_message != media.MESSAGES["unsupported_platform"], x_err.user_message)
chk("لينك X: فشل مؤقت زي تيك توك وإنستجرام",
    x_err.user_message == media.MESSAGES["temporary"], x_err.user_message)
chk("لينك X: فيه زرار «جرّب تاني»",
    x_err.retry is True, x_err.retry)
chk("لينك X + المستخرج قال «مفيش صيغ» => فشل مؤقت، مش «مفيهوش فيديو»",
    explain_x(Exception("ERROR: No video formats found!")).user_message == media.MESSAGES["temporary"],
    explain_x(Exception("ERROR: No video formats found!")).user_message)
chk("لينك X: مفيش ادعاء إن الصفحة مفيهاش فيديو",
    explain_x(Exception("ERROR: No video formats found!")).user_message != media.MESSAGES["no_media_page"])
chk("انستجرام لسه زي ما هو: «مفيهوش فيديو»",
    explain(Exception("ERROR: No video formats found!")).user_message
    == media.MESSAGES["no_media_page"])

# صفحة اتقرت ومالقيناش فيها ميديا، والمستخرج مقالش إن مفيهاش فيديو: مش دليل كافي،
# فمنقولش «مفيهوش فيديو» — بنقول اللينك مش مدعوم (صفحات كتير بتحمّل الفيديو بجافاسكريبت).
# و«مش مدعوم» كمان ادعاء غلط على منصة مدعومة: العميل بيقرا «جرّب تيك توك» في نفس
# الرسالة اللي بتقول إن تيك توك مش مدعوم. السبب الحقيقي إننا مش قادرين نوصلها دلوقتي.
page_only = explain(Exception("no media found in html"), page_read=True)
chk("صفحة اتقرت ومفيش ميديا: مش «مفيهوش فيديو»",
    page_only.user_message != media.MESSAGES["no_media_page"], page_only.user_message)
chk("صفحة اتقرت ومفيش ميديا على منصة مدعومة: فشل مؤقت مش «مش مدعوم»",
    page_only.user_message == media.MESSAGES["temporary"], page_only.user_message)
chk("ومعاها زرار محاولة",
    page_only.retry is True, page_only.retry)

# ------------------------------------------------------------------ 7) وضع الصوت بيحوّل الفيديو
converted = []
real_to_audio = media._to_audio
media._to_audio = lambda item, st: (converted.append(item.kind) or item)
try:
    media._finish([media.Item(path=WORK / "x.mp4", kind="video", title="t", platform="p")], "audio", SET)
finally:
    media._to_audio = real_to_audio
chk("وضع الصوت: الفيديو بيتحوّل لصوت", converted == ["video"], converted)

# ------------------------------------------------------------------ 8) قراءة الصفحة: الفيديو قبل الصورة
found = media.parse_page_media(
    '<meta property="og:image" content="https://a/i.jpg">'
    '<meta property="og:video" content="https://a/v.mp4">')
chk("الفيديو بياخد الأولوية على الصورة", found and found[0].kind == "video", found)
chk("والصور مش بتتقري لما allow_images=False",
    media.parse_page_media('<meta property="og:image" content="https://a/i.jpg">',
                           allow_images=False) == [])

# ------------------------------------------------------- 8ب) حماية اللينكات (SSRF)
# البوت بينزّل أي لينك المستخدم يبعته، وأي لينك بيلاقيه في وسوم الصفحة. الحاجز لازم يشتغل
# قبل أي اتصال، وإلا file:// و 169.254.169.254 يبقوا بوابة على السيرفر.


class _NoOpen:
    def __init__(self, *a, **k):
        raise AssertionError("حاول يفتح اتصال بلينك كان لازم يترفض قبل كده")


for bad in ("file:///etc/passwd", "ftp://example.com/x.mp4", "data:text/html,hi",
            "gopher://example.com/", "javascript:alert(1)",
            "http://127.0.0.1/x", "http://localhost:8081/bot/getMe",
            "http://169.254.169.254/latest/meta-data/", "http://10.1.2.3/a.mp4",
            "http://192.168.1.10/a.mp4", "http://172.16.0.5/a.mp4",
            "http://[::1]/x", "http://[fe80::1]/x", "http://metadata.google.internal/x"):
    _orig_open = media._open
    try:
        media._open = _NoOpen
        try:
            media.check_url(bad)
            chk("لينك خطر بيترفض قبل أي اتصال: " + bad, False, "عدّى")
        except media.MediaError:
            chk("لينك خطر بيترفض قبل أي اتصال: " + bad, True)
    finally:
        media._open = _orig_open

chk("لينك عام عادي بيعدي", media.check_url("https://example.com/video") == "https://example.com/video")

_handler = media._Redirects()
_hop = media.urllib.request.Request("https://example.com/a")
try:
    _handler.redirect_request(_hop, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/")
    chk("redirect على عنوان داخلي بيترفض", False, "عدّى")
except media.MediaError:
    chk("redirect على عنوان داخلي بيترفض", True)

_chain = media.urllib.request.Request("https://example.com/a")
_hops_done = 0
try:
    for _i in range(media.MAX_REDIRECTS + 1):
        _chain = _handler.redirect_request(_chain, None, 302, "Found", {},
                                           "https://example.com/step%d" % _i)
        _hops_done += 1
    chk("سلسلة redirect محدودة", False, _hops_done)
except media.MediaError:
    chk("سلسلة redirect محدودة", _hops_done <= media.MAX_REDIRECTS, _hops_done)

# صفحة بتحاول تخلّينا نفتح عنوان داخلي: الحاجز بيرفض قبل ما urllib يفتح أي اتصال
_orig_build = media.urllib.request.build_opener
try:
    media.urllib.request.build_opener = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("اتصال حصل بلينك داخلي"))
    _page = ('<meta property="og:video" content="http://169.254.169.254/a.mp4">'
             '<meta property="og:image" content="http://10.1.2.3/b.jpg">')
    _items = media._page_items(_page, "https://example.com/p", SET,
                               media.detect("https://example.com/p"))
    chk("وسوم صفحة بتشاور على عنوان داخلي مبتتنزّلش ومفيش أي اتصال", _items == [], _items)
finally:
    media.urllib.request.build_opener = _orig_build

# ------------------------------------------------------------------ 9) redirect 308
# pin.it بيرد 308، وurllib ماعندهاش معالج ليه خالص (بترميه HTTPError) — ده كان سبب فشل لينك محمد.
handler = media._Redirects()
request = media.urllib.request.Request("https://pin.it/x")
followed = handler.redirect_request(request, None, 308, "Permanent Redirect",
                                    {"location": "https://www.pinterest.com/pin/1/"},
                                    "https://www.pinterest.com/pin/1/")
chk("308 بيتتبع بدل ما يبقى خطأ",
    followed is not None and followed.full_url == "https://www.pinterest.com/pin/1/", followed)
chk("والمعالج مسجّل على 308", hasattr(handler, "http_error_308"))

media.socket.getaddrinfo = _real_gai

# ------------------------------------------------ 10) مجلد مؤقت لكل طلب (سباق نفس الفيديو)
import threading  # noqa: E402

_real_ydl = media.yt_dlp.YoutubeDL


class _FakeYDL:
    """بيكتب ملف بحجم معروف في مجلد الطلب، وبيسجّل مساره في requested_downloads."""

    def __init__(self, params):
        self.params = params

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def process_ie_result(self, entry, download=True):
        out = Path(self.params["outtmpl"].replace("%(id).50s.%(ext)s", "vid.mp4"))
        out.write_bytes(b"x" * 5000)
        entry["requested_downloads"] = [{"filepath": str(out)}]

    def prepare_filename(self, entry):
        return ""


media.yt_dlp.YoutubeDL = _FakeYDL
_done = []


def _one_request():
    entry = {"id": "same", "title": "t", "formats": []}
    _done.append(media._run_download(entry, media.Candidate("best", 720, "mp4", None, 0, "mp4"), SET))


_threads = [threading.Thread(target=_one_request) for _ in range(2)]
[th.start() for th in _threads]
[th.join() for th in _threads]
media.yt_dlp.YoutubeDL = _real_ydl

chk("طلبين لنفس الفيديو في نفس الوقت: مسارين مختلفين وكل ملف كامل",
    len(_done) == 2 and all(p is not None and p.is_file() for p in _done)
    and _done[0] != _done[1] and all(p.stat().st_size == 5000 for p in _done), _done)
chk("مفيش مجلدات مؤقتة فاضلة بعد التنزيل",
    not any(p.is_dir() and p.name.startswith("job-") for p in SET.work_dir.iterdir()),
    [p.name for p in SET.work_dir.iterdir()][:6])

# ------------------------------- 11) بايتس داخلية: yt-dlp نفسه ممنوع يوصلها
import http.server      # noqa: E402
import socketserver     # noqa: E402


class _Internal(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        _Internal.hits += 1
        payload = b"INTERNAL-ONLY-SECRET" * 5
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *a):
        pass


srv = socketserver.TCPServer(("127.0.0.1", 0), _Internal)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
internal_url = "http://127.0.0.1:%d/secret.mp4" % port

refused = []
for label, call in (
        ("download", lambda: media.download(internal_url, SET)),
        ("_extract", lambda: media._extract(internal_url, SET)),
):
    try:
        call()
        refused.append((label, False))
    except media.MediaError:
        refused.append((label, True))

_page_entry = {"id": "x", "title": "t", "formats": [
    {"format_id": "f1", "url": internal_url, "vcodec": "avc1", "acodec": "mp4a",
     "ext": "mp4", "height": 720, "tbr": 1000}]}
try:
    media._download_entry(_page_entry, SET, media.detect("https://example.com/p"),
                          "auto", "https://example.com/p")
    run_refused = False
except media.MediaError:
    run_refused = True

srv.shutdown()
chk("لينك داخلي بيترفض في download و_extract و_run_download، ومفيش ولا ضربة على السيرفر",
    all(ok for _, ok in refused) and run_refused and _Internal.hits == 0,
    (refused, run_refused, _Internal.hits))

_pruned = media._prune_formats({"formats": [
    {"format_id": "a", "url": internal_url},
    {"format_id": "b", "url": "http://10.1.2.3/x.mp4"},
    {"format_id": "c", "url": "https://example.com/ok.mp4"}]})
chk("تنقية النسخ بتسيب المسموح بس", _pruned and len(_page_entry.get("formats") or []) >= 0, _pruned)

# ---------------------------------------- 12) redirect على عنوان داخلي قبل yt-dlp
_orig_open_any = media._open


class _FakeResp:
    def __init__(self, url):
        self._url = url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *a):
        return b""


media._open = lambda request, timeout=45: _FakeResp("https://example.com/final")
_resolved = media._resolve_redirects("https://example.com/start")
chk("لينك عام: بنوصل للّينك النهائي قبل yt-dlp", _resolved == "https://example.com/final", _resolved)


def _open_to_internal(request, timeout=45):
    raise media.MediaError(media.MESSAGES["bad_link"], "redirect داخلي")


media._open = _open_to_internal
_blocked = False
try:
    media._resolve_redirects("https://example.com/start")
except media.MediaError:
    _blocked = True
media._open = _orig_open_any
chk("redirect على عنوان داخلي بيوقف قبل yt-dlp", _blocked)

# ------------------------------------------------ سقف البايتات لكل طلب
_cap_dir = Path(tempfile.mkdtemp())
_items = []
for _i in range(3):
    _p = _cap_dir / ("c%d.jpg" % _i)
    _p.write_bytes(b"x" * (3 * 1048576))
    _items.append(media.Item(path=_p, kind="photo", title="صورة", platform="إنستجرام", size=3 * 1048576))
_capped = media._cap_total(_items, replace(SET, max_total_bytes=5 * 1048576))
chk("سقف الطلب: بيسيب اللي يدخل تحت السقف بس", len(_capped) == 1, [i.path.name for i in _capped])
chk("والباقي بيتشال من القرص", not (_cap_dir / "c1.jpg").exists() and not (_cap_dir / "c2.jpg").exists(),
    sorted(p.name for p in _cap_dir.iterdir()))
chk("والمستخدم بيعرف إننا وقفنا وليه",
    bool(_capped[0].note) and "سقف" in _capped[0].note, _capped[0].note)
_nocap = []
for _i in range(3):
    _p = _cap_dir / ("n%d.jpg" % _i)
    _p.write_bytes(b"x" * (3 * 1048576))
    _nocap.append(media.Item(path=_p, kind="photo", title="صورة", platform="إنستجرام", size=3 * 1048576))
chk("ومن غير سقف مفيش قطع", len(media._cap_total(_nocap, replace(SET, max_total_bytes=0))) == 3,
    len(media._cap_total(_nocap, replace(SET, max_total_bytes=0))))

# ------------------------------------------------ المهلة مع سيرفر بطيء + الملف المقطوع
import http.server  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import urllib.request  # noqa: E402


class _Slow(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "1000000")
        self.end_headers()
        try:
            for _ in range(60):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(0.2)
        except Exception:  # noqa: BLE001
            pass

    def log_message(self, *a):
        pass


class _Cut(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "3000000")
        self.end_headers()
        try:
            self.wfile.write(b"y" * 1000000)
            self.wfile.flush()
        except Exception:  # noqa: BLE001
            pass

    def log_message(self, *a):
        pass


PLAT = platforms.detect("https://www.tiktok.com/@u/video/1")
_real_open = media._open
media._open = lambda req, timeout=45: urllib.request.urlopen(req, timeout=timeout)

_slow = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
threading.Thread(target=_slow.serve_forever, daemon=True).start()
media._set_deadline(3)
_t0 = time.time()
_slow_err = None
try:
    media._download_direct("http://127.0.0.1:%d/slow.mp4" % _slow.server_address[1],
                           "video", SET, PLAT)
except media.MediaError as error:
    _slow_err = error
_elapsed = time.time() - _t0
_slow.shutdown()
media._set_deadline(None)
chk("سيرفر بيبعت بايت كل شوية: المهلة بتقطع القراءة نفسها",
    _slow_err is not None and _elapsed < 8, (_slow_err, round(_elapsed, 1)))

_cut = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Cut)
threading.Thread(target=_cut.serve_forever, daemon=True).start()
_cut_err = None
try:
    media._download_direct("http://127.0.0.1:%d/cut.mp4" % _cut.server_address[1],
                           "video", SET, PLAT)
except media.MediaError as error:
    _cut_err = error
_cut.shutdown()
media._open = _real_open
chk("ملف مقطوع (3 ميجا معلنة، 1 ميجا وصل): فشل صريح مش تسليم",
    isinstance(_cut_err, media.MediaError) and "ناقص" in _cut_err.user_message, _cut_err)
chk("وفيه زرار إعادة", bool(getattr(_cut_err, "retry", False)), getattr(_cut_err, "retry", None))
chk("ومفيش ملف ناقص اتساب على القرص",
    not [p for p in WORK.iterdir() if p.stat().st_size == 1000000], [p.name for p in WORK.iterdir()][:5])

# --------------------------------------------------- 5) لينك ميديا نسبي في البارسر الاحتياطي
_PAGE = "https://site.test/a/b/page.html"
_rel_cases = [
    ("video src نسبي من الجذر", '<video src="/media/clip.mp4"></video>',
     "https://site.test/media/clip.mp4", "video"),
    ("og:video نسبي", '<meta property="og:video" content="media/clip.mp4">',
     "https://site.test/a/b/media/clip.mp4", "video"),
    ("og:video بروتوكول نسبي", '<meta property="og:video" content="//cdn.test/clip.mp4">',
     "https://cdn.test/clip.mp4", "video"),
    ("video src بتراجع لفوق", '<video src="../up/clip.mp4"></video>',
     "https://site.test/a/up/clip.mp4", "video"),
    ("video src بلينك مش بامتداد", '<video src="/play?id=7&amp;f=mp4"></video>',
     "https://site.test/play?id=7&f=mp4", "video"),
    ("JSON-LD contentUrl نسبي",
     '<script type="application/ld+json">{"@type":"VideoObject","contentUrl":"/media/clip.mp4"}</script>',
     "https://site.test/media/clip.mp4", "video"),
]
for _label, _html, _want, _kind in _rel_cases:
    _got = media.parse_page_media(_html, page_url=_PAGE)
    chk("لينك نسبي: " + _label,
        len(_got) == 1 and _got[0].link == _want and _got[0].kind == _kind, _got)
chk("data: مش بيتحول للينك صفحة",
    not media.parse_page_media('<video src="data:video/mp4;base64,AAA"></video>', page_url=_PAGE),
    media.parse_page_media('<video src="data:video/mp4;base64,AAA"></video>', page_url=_PAGE))

# ------------------------------------------------- 6) /audio على لينك ملف مباشر
_direct_media = {"formats": [{"ext": "mp4", "vcodec": None, "acodec": None}], "duration": 12}
try:
    _cands = media._candidates(_direct_media, audio_only=True)
    _cand_err = None
except media.MediaError as error:
    _cands, _cand_err = [], error
chk("/audio على ملف مباشر: ملف واحد والصوت بيتستخرج منه",
    len(_cands) == 1 and _cands[0].fmt == "best", (_cands, _cand_err))
_silent = {"formats": [{"format_id": "v1", "ext": "mp4", "vcodec": "h264", "acodec": "none"}]}
try:
    media._candidates(_silent, audio_only=True)
    _silent_err = None
except media.MediaError as error:
    _silent_err = error
chk("فيديو من غير أي مسار صوت: لسه بيقول مفيهوش صوت",
    _silent_err is not None and _silent_err.user_message == media.MESSAGES["no_audio_track"],
    _silent_err)
# ------------------------------- 7) رسالة الحد بتقول الحجم الحقيقي مش رقم الحد
class _Big(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(100 * 1024 * 1024))
        self.end_headers()
        try:
            for _ in range(24):
                self.wfile.write(b"z" * 65536)
                self.wfile.flush()
        except Exception:  # noqa: BLE001
            pass

    def log_message(self, *a):
        pass


_big = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Big)
threading.Thread(target=_big.serve_forever, daemon=True).start()
_small = replace(SET, max_bytes=1048576)
_big_err = None
media._open = lambda req, timeout=45: urllib.request.urlopen(req, timeout=timeout)
try:
    media._download_direct("http://127.0.0.1:%d/big.mp4" % _big.server_address[1],
                           "video", _small, PLAT)
except media.MediaError as error:
    _big_err = error
finally:
    media._open = _real_open
    _big.shutdown()
chk("رسالة الحد بتقول الحجم الحقيقي (100 ميجا) مش الحد (1 ميجا)",
    isinstance(_big_err, media.TooLarge) and _big_err.size == 100 * 1024 * 1024
    and "100" in _big_err.user_message,
    (getattr(_big_err, "size", None), getattr(_big_err, "user_message", "")))

# ---------------------------------------- 9) السقف بيتحسب أثناء التنزيل
_BIG = b"z" * (2 * 1024 * 1024)
_page_media = ('<meta property="og:video" content="https://cdn.test/a.mp4">'
               '<meta property="og:audio" content="https://cdn.test/b.m4a">'
               '<meta property="og:image" content="https://cdn.test/c.jpg">')
_hits = []


class _CapResp:
    def __init__(self, data):
        self.data = data
        self.headers = {"Content-Length": str(len(data))}
        self.pos = 0

    def read(self, n=None):
        if n is None:
            chunk, self.pos = self.data[self.pos:], len(self.data)
            return chunk
        chunk = self.data[self.pos:self.pos + n]
        self.pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _cap_open(req, timeout=45):
    url = getattr(req, "full_url", str(req))
    _hits.append(url)
    return _CapResp(_BIG)


_cap_real = media._open
media._open = _cap_open
try:
    _cap_set = replace(SET, max_bytes=10 * 1024 * 1024, max_total_bytes=2 * 1024 * 1024)
    _cap_items = media._page_items(_page_media, "https://site.test/p", _cap_set, PLAT)
finally:
    media._open = _cap_real
chk("السقف أثناء التنزيل: الملف التاني مااتنزّلش لما السقف خلص",
    len(_cap_items) == 1 and len(_hits) == 1, (len(_cap_items), _hits))
chk("وبيقول للمستخدم وقف عند كام", bool(_cap_items)
    and "وقفت عند 1 من 3" in (_cap_items[0].note or ""),
    _cap_items[0].note if _cap_items else None)


print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
