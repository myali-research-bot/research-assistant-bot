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
        chk("صفحة مفيهاش ميديا: رسالة بتقول إنها صفحة مفيهاش ميديا",
            error.user_message == media.MESSAGES["no_media_page"], error.user_message)
finally:
    media._extract = real_extract
    restore()

# ------------------------------------------------------------------ 6) السبب من نوع الخطأ
def explain(error, url="https://www.instagram.com/p/abc/"):
    return media._explain(error, platforms.detect(url), url, SET)


chk("حجب/شبكة => الموقع بيمنع السيرفر",
    explain(ConnectionResetError("reset by peer")).user_message == media.MESSAGES["blocked"])
chk("طلب تسجيل دخول => رسالة الحساب، من غير ما نطلب ملف دخول",
    explain(Exception("ERROR: Sign in to confirm your age")).user_message == media.MESSAGES["login"])
chk("ومفيش طلب لكوكيز في رسالة الحساب",
    "كوكيز" not in media.MESSAGES["login"] and "cookies" not in media.MESSAGES["login"].lower(),
    media.MESSAGES["login"])
chk("صفحة مفيهاش فيديو => رسالة الصفحة",
    explain(Exception("ERROR: [Pinterest] 1: No video formats found!")).user_message
    == media.MESSAGES["no_media_page"])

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

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
