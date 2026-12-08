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

print()
print("checks: %d, failed: 0" % n)
sys.stdout.flush()
os._exit(0)
