"""تنزيل الميديا: yt-dlp الأول، وبعدين قراءة وسوم og:video كخطة بديلة.

الفكرة: نختار أعلى جودة بتدخل تحت حد تليجرام، ولو الملف أكبر من الحد نضغطه،
ولو لسه كبير نقسّمه أجزاء.
"""
from __future__ import annotations

import html as html_lib
import http.client
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import yt_dlp

from platforms import Platform, detect

IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif"}
VIDEO_EXTS = {"mp4", "mov", "m4v"}
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# --------------------------------------------------------------------------- أخطاء
class MediaError(Exception):
    """خطأ بنشرحه للمستخدم بالعربي."""

    def __init__(self, user_message: str, detail: str = ""):
        super().__init__(detail or user_message)
        self.user_message = user_message
        self.detail = detail


# رسايل مسار التحميل: مكان واحد، ومن غير أي ذكر لملفات دخول.
# اللي بيحصل إن المنصة بترفض السيرفر أو اللينك مش مدعوم، والحل إنه يرفع الملف بنفسه.
MESSAGES = {
    "blocked": "المنصة دي رافضة السيرفر بتاعنا، يعني مش قادرين ننزّلها من هنا. لو الملف عندك على جهازك ابعته وأنا أشتغل عليه.",
    "unknown": "مش عارف أنزّل اللينك ده، ارفع الفيديو من جهازك.",
    "no_media": "اللينك مفيهوش فيديو أو صور أقدر أنزلها.",
    "nothing": "مش قادر أنزّل أي حاجة من اللينك ده.",
    "no_version": "مفيش نسخة قابلة للتنزيل من اللينك ده.",
    "no_file": "مش قادر أنزّل الملف من اللينك ده.",
    "empty": "الملف اللي طلع من الصفحة فاضي.",
    "not_video": "اللينك رجّع صفحة مش فيديو.",
}


class TooLarge(MediaError):
    """الملف أكبر من الحد. مفيش قص ولا ضغط: رسالة واحدة واضحة وبس."""

    def __init__(self, size_bytes: int, limit_bytes: int, url: str = "", is_local: bool = False):
        self.size = size_bytes
        self.limit = limit_bytes
        self.url = url
        if is_local:
            message = (
                f"الملف حجمه {_mb(size_bytes)} ميجا، وأكبر من حد السيرفر المحلي "
                f"({_mb(limit_bytes)} ميجا)."
            )
        else:
            message = (
                f"الملف حجمه {_mb(size_bytes)} ميجا. تليجرام الرسمي بيسمح للبوت بـ"
                f"{_mb(limit_bytes)} ميجا بس، ومش بقص ولا بضغط الملفات.\n"
                f"شغّل سيرفر Bot API المحلي (docker compose up -d) وأعد الإرسال، "
                f"وساعتها الحد ٢٠٠٠ ميجا."
            )
        super().__init__(message)


def _mb(num: float) -> str:
    return f"{num / 1048576:.1f}"


# --------------------------------------------------------------------------- نتيجة
@dataclass
class Item:
    path: Path
    kind: str  # video | photo | audio | document
    title: str
    platform: str
    size: int = 0
    width: int | None = None
    height: int | None = None
    duration: float | None = None
    note: str = ""

    def caption(self, limit: int = 1000) -> str:
        parts = [self.title.strip()] if self.title.strip() else []
        if self.platform:
            parts.append(f"من {self.platform}")
        parts.append(f"{_mb(self.size)} ميجا")
        if self.note:
            parts.append(self.note)
        return " · ".join(parts)[:limit]


@dataclass
class Candidate:
    fmt: str
    height: int | None
    ext: str | None
    est: int | None
    tbr: float
    merge: str  # mp4 | mkv


# --------------------------------------------------------------------------- yt-dlp
class _Logger:
    def __init__(self):
        self.lines: list[str] = []

    def debug(self, msg):
        if not msg.startswith("[debug] "):
            self.lines.append(msg)

    def info(self, msg):
        self.lines.append(msg)

    def warning(self, msg):
        self.lines.append(msg)

    def error(self, msg):
        self.lines.append(msg)


def _params(settings, **extra):
    params = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "nocheckcertificate": True,
        "socket_timeout": 30,
        "retries": 3,
        "extractor_retries": 2,
        "outtmpl": str(settings.work_dir / "%(id).50s.%(ext)s"),
        "restrictfilenames": True,
        "trim_file_name": 60,
        "noplaylist": False,
        "ignoreerrors": False,
    }
    if settings.cookies_file:
        params["cookiefile"] = str(settings.cookies_file)
    params.update(extra)
    return params


def _extract(url: str, settings) -> dict:
    with yt_dlp.YoutubeDL(_params(settings)) as ydl:
        return ydl.extract_info(url, download=False)


# --------------------------------------------------------------------------- الواجهة
def download(url: str, settings, mode: str = "auto") -> list[Item]:
    """بينزّل الميديا ويرجع ملفات جاهزة للإرسال.

    mode: auto (الفيديو/الصور زي ما هي) | audio (الصوت بس)
    """
    audio_only = mode == "audio"
    platform = detect(url)
    info = None
    failure: Exception | None = None

    try:
        info = _extract(url, settings)
    except Exception as error:  # noqa: BLE001 - بنحوّل كل حاجة لرسالة مفهومة
        failure = error

    if info is None and platform.html_fallback:
        # بنقبل صورة من الصفحة بس لو المكتبة مش عارفة المنصة خالص.
        # لو المنصة معروفة وفشلت (حجب/محتوى متشال) فالصورة هتكون نتيجة مضللة.
        allow_images = isinstance(failure, yt_dlp.utils.UnsupportedError)
        items = _html_fallback(url, settings, platform, allow_images=allow_images)
        if items:
            return items

    if info is None:
        items = _api_fallback(url, settings, platform, mode)
        if items:
            return items
        raise _explain(failure, platform, url, settings)

    entries = _flatten(info, settings.max_items)
    if not entries:
        raise MediaError(MESSAGES["no_media"])

    items: list[Item] = []
    for entry in entries:
        try:
            items.extend(_download_entry(entry, settings, platform, mode, url))
        except TooLarge:
            raise
        except MediaError:
            if len(entries) == 1:
                raise
    if not items:
        raise MediaError(MESSAGES["nothing"])
    return items


# --------------------------------------------------------------------------- تفكيك القوائم
def _flatten(info: dict, limit: int) -> list[dict]:
    out: list[dict] = []

    def walk(node):
        if not node or len(out) >= limit:
            return
        children = node.get("entries")
        if children is None:
            out.append(node)
            return
        for child in children:
            if len(out) >= limit:
                return
            walk(child)

    walk(info)
    return out


# --------------------------------------------------------------------------- اختيار الجودة
def _size_of(fmt: dict, duration: float) -> int | None:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if not size and fmt.get("tbr") and duration:
        size = fmt["tbr"] * 1000 / 8 * duration
    return int(size) if size else None


def _candidates(entry: dict, audio_only: bool) -> list[Candidate]:
    formats = entry.get("formats") or []
    duration = float(entry.get("duration") or 0)

    audios = [
        f for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
    ]
    best_audio = max(audios, key=lambda f: (f.get("abr") or 0, _size_of(f, duration) or 0),
                     default=None)

    if audio_only:
        if best_audio:
            return [Candidate(best_audio["format_id"], None, best_audio.get("ext"),
                              _size_of(best_audio, duration), best_audio.get("tbr") or 0, "mp4")]
        return [Candidate("bestaudio/best", None, None, None, 0, "mp4")]

    videos = [
        f for f in formats
        if f.get("vcodec") not in (None, "none")
        and f.get("ext") not in ("mhtml",)
        and "storyboard" not in (f.get("format_note") or "").lower()
    ]

    out: list[Candidate] = []
    for video in videos:
        has_audio = video.get("acodec") not in (None, "none")
        codec = (video.get("vcodec") or "").lower()
        merge = "mp4" if (codec.startswith(("avc", "h264", "hev", "hvc"))
                          or video.get("ext") == "mp4") else "mkv"
        fmt = video["format_id"]
        est = _size_of(video, duration)
        if not has_audio and best_audio:
            fmt = f"{video['format_id']}+{best_audio['format_id']}"
            audio_size = _size_of(best_audio, duration)
            est = est + audio_size if est is not None and audio_size is not None else None
            if best_audio.get("ext") != "m4a" and merge == "mp4":
                merge = "mkv"
        out.append(Candidate(fmt, video.get("height"), video.get("ext"), est,
                             video.get("tbr") or 0, merge))

    if not out:
        # مواقع بترجع ملف واحد جاهز من غير قائمة formats
        out = [Candidate("best", entry.get("height"), entry.get("ext"), None, 0, "mp4")]

    out.sort(key=lambda c: (c.height or 0, 1 if c.ext == "mp4" else 0, c.tbr), reverse=True)

    seen, unique = set(), []
    for cand in out:
        key = (cand.height, cand.ext)
        if key in seen:
            continue
        seen.add(key)
        unique.append(cand)
    return unique


# --------------------------------------------------------------------------- التنزيل
def _run_download(entry: dict, cand: Candidate, settings) -> Path | None:
    params = _params(settings, format=cand.fmt, merge_output_format=cand.merge)
    with yt_dlp.YoutubeDL(params) as ydl:
        ydl.process_ie_result(entry, download=True)
        downloads = entry.get("requested_downloads") or []
        if downloads and downloads[0].get("filepath"):
            return Path(downloads[0]["filepath"])
        guess = Path(ydl.prepare_filename(entry))
        if guess.is_file():
            return guess
        for ext in (cand.ext, "mp4", "mkv", "webm", "m4a"):
            if ext and guess.with_suffix("." + ext).is_file():
                return guess.with_suffix("." + ext)
    return None


def _download_entry(entry: dict, settings, platform: Platform, mode: str,
                    url: str) -> list[Item]:
    audio_only = mode == "audio"
    title = (entry.get("title") or entry.get("description") or "").strip() or platform.name_ar

    if not audio_only and _is_image(entry):
        return [_download_image(entry, settings, platform, title)]

    candidates = _candidates(entry, audio_only)
    if not candidates:
        raise MediaError(MESSAGES["no_version"])

    # Candidates are biggest-first, so a version that does not fit is not the end of the request: the same video
    # usually has a smaller one that does. Only when every one of them is over the limit is the size reported, and
    # then it is the smallest version that actually exists, never a made-up number.
    smallest: int | None = None
    for cand in candidates[:6]:
        try:
            path = _run_download(entry, cand, settings)
        except MediaError:
            raise
        except Exception as error:  # noqa: BLE001
            raise _explain(error, platform, url, settings)
        if path is None:
            continue
        size = path.stat().st_size
        if size <= settings.max_bytes:
            return [_make_item(path, entry, platform, title, cand)]
        path.unlink(missing_ok=True)
        smallest = size if smallest is None else min(smallest, size)

    if smallest is not None:
        raise TooLarge(smallest, settings.max_bytes, url, is_local=settings.is_local)
    raise MediaError(MESSAGES["no_file"])


def _is_image(entry: dict) -> bool:
    if entry.get("formats"):
        return False
    ext = (entry.get("ext") or "").lower()
    return ext in IMAGE_EXTS and bool(entry.get("url"))


def _make_item(path: Path, entry: dict, platform: Platform, title: str,
               cand: Candidate) -> Item:
    ext = path.suffix.lower().lstrip(".")
    if ext in VIDEO_EXTS:
        kind = "video"
    elif ext in {"m4a", "mp3", "opus", "ogg", "aac"}:
        kind = "audio"
    else:
        kind = "document"
    return Item(
        path=path,
        kind=kind,
        title=title,
        platform=platform.name_ar,
        size=path.stat().st_size,
        width=entry.get("width"),
        height=entry.get("height") or cand.height,
        duration=entry.get("duration"),
    )


# --------------------------------------------------------------------------- صور
def _download_image(entry: dict, settings, platform: Platform, title: str) -> Item:
    link = entry["url"]
    ext = (entry.get("ext") or "jpg").lower()
    if ext not in IMAGE_EXTS:
        ext = "jpg"
    target = settings.work_dir / f"img-{int(time.time() * 1000)}.{ext}"
    request = urllib.request.Request(link, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=60) as response, target.open("wb") as handle:
        while chunk := response.read(1024 * 256):
            handle.write(chunk)
            if handle.tell() > settings.max_bytes:
                handle.close()
                target.unlink(missing_ok=True)
                raise TooLarge(settings.max_bytes + 1, settings.max_bytes, link,
                               is_local=settings.is_local)
    return Item(path=target, kind="photo", title=title, platform=platform.name_ar,
                size=target.stat().st_size, width=entry.get("width"),
                height=entry.get("height"))


# --------------------------------------------------------------------------- خطة HTML
_META_RE = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR_RE = re.compile(r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'>]+)")


def parse_og_media(page: str, allow_images: bool = True) -> list[tuple[str, str]]:
    """بيطلع روابط الفيديو/الصورة من وسوم المشاركة في الصفحة."""
    metas: dict[str, str] = {}
    for tag in _META_RE.findall(page or ""):
        attrs = {k.lower(): v.strip("\"'") for k, v in _ATTR_RE.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        content = attrs.get("content")
        if key and content and key not in metas:
            metas[key] = html_lib.unescape(content)

    videos: list[str] = []
    for key in ("og:video:secure_url", "og:video:url", "og:video", "twitter:player:stream"):
        value = metas.get(key)
        if value and value.startswith("http"):
            videos.append(value)
    images: list[str] = []
    for key in ("og:image:secure_url", "og:image", "twitter:image"):
        value = metas.get(key)
        if value and value.startswith("http"):
            images.append(value)

    ordered = [(v, "video") for v in dict.fromkeys(videos)]
    if not ordered and allow_images:
        ordered = [(i, "photo") for i in dict.fromkeys(images)]
    return ordered


def _fetch_page(url: str, limit: int = 4 * 1024 * 1024) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urllib.request.urlopen(request, timeout=45) as response:
        raw = response.read(limit)
        charset = response.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, "replace")


def _html_fallback(url: str, settings, platform: Platform,
                   allow_images: bool = True) -> list[Item]:
    try:
        page = _fetch_page(url)
    except Exception:  # noqa: BLE001 - الخطة البديلة اختيارية
        return []
    items: list[Item] = []
    for link, kind in parse_og_media(page, allow_images=allow_images)[: settings.max_items]:
        try:
            items.append(_download_direct(link, kind, settings, platform))
        except Exception:  # noqa: BLE001
            continue
    return items


def _looks_like_video(path: Path) -> bool:
    """أول بايتات الملف: MP4 فيها ftyp، وMKV/WebM بتبدأ بـEBML. صفحة HTML مش فيديو."""
    try:
        with path.open("rb") as handle:
            head = handle.read(16)
    except OSError:
        return False
    return b"ftyp" in head or head[:4] == b"\x1aE\xdf\xa3"


def _download_direct(link: str, kind: str, settings, platform: Platform, title: str = "",
                     referer: str = "", require_video: bool = False,
                     duration: float | None = None) -> Item:
    ext = "mp4" if kind == "video" else "jpg"
    guess = Path(urllib.parse.urlsplit(link).path).suffix.lower().lstrip(".")
    if guess and len(guess) <= 4:
        ext = guess
    target = settings.work_dir / f"og-{int(time.time() * 1000)}.{ext}"
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(link, headers=headers)
    with urllib.request.urlopen(request, timeout=90) as response, target.open("wb") as handle:
        while chunk := response.read(1024 * 256):
            handle.write(chunk)
            if handle.tell() > settings.max_bytes:
                handle.close()
                target.unlink(missing_ok=True)
                raise TooLarge(settings.max_bytes + 1, settings.max_bytes, link,
                               is_local=settings.is_local)
    size = target.stat().st_size
    if size < 10_000:
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["empty"])
    if require_video and not _looks_like_video(target):
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["not_video"])
    item_kind = "video" if kind == "video" and ext in VIDEO_EXTS else "photo"
    return Item(path=target, kind=item_kind, title=title or platform.name_ar,
                platform=platform.name_ar, size=size, duration=duration)


# --------------------------------------------------------------------------- خطة المصدر العام
def _api_fallback(url: str, settings, platform: Platform, mode: str) -> list[Item]:
    """لما yt-dlp يفشل: مصدر استخراج عام بيرجع لينك مباشر، والبوت بينزّله بنفسه.

    تيك توك بترفض طلب الصفحة من سيرفرات كتير، وده مش محتاج أي ملف دخول.
    أي فشل هنا بيرجع [] عشان الرسالة العادية تتقال، ومش بيوقف التنزيل.
    """
    if mode == "audio" or settings.max_items < 1:
        return []
    try:
        import direct_api

        found = direct_api.lookup(url, platform)
    except Exception:  # noqa: BLE001 - خطة اختيارية
        return []
    if not found or not found.get("link"):
        return []
    try:
        item = _download_direct(
            found["link"], "video", settings, platform,
            title=found.get("title") or "",
            referer="https://www.tiktok.com/" if platform.key == "tiktok" else "",
            require_video=True,
            duration=found.get("duration"),
        )
    except Exception:  # noqa: BLE001
        return []
    if found.get("watermark"):
        item.note = "نسخة بواترمارك"
    return [item]


# --------------------------------------------------------------------------- شرح الأخطاء
# بنصنّف بنوع الاستثناء نفسه، مش بكلمة في نصه: المطابقة بالكلمات كانت بتقرا boilerplate من
# yt-dlp ("Confirm you are on the latest version") على إنه طلب دخول، فتقول للعميل حاجة غلط.
_NET_TYPES: tuple[type, ...] = (
    ConnectionError, TimeoutError, socket.timeout, socket.gaierror,
    ssl.SSLError, urllib.error.URLError, http.client.HTTPException,
)
try:  # yt-dlp بيلف أخطاء الشبكة في TransportError
    from yt_dlp.networking.exceptions import TransportError as _TransportError

    _NET_TYPES += (_TransportError,)
except Exception:  # noqa: BLE001 - النسخة دي مش موجودة؟ مفيش مشكلة
    pass


def _is_network(error: Exception | None) -> bool:
    """الخطأ (أو السبب اللي جواه) من نوع شبكة: اتصال، تايم آوت، DNS، TLS، HTTP."""
    seen: set[int] = set()
    node = error
    while node is not None and id(node) not in seen:
        seen.add(id(node))
        if isinstance(node, _NET_TYPES):
            return True
        cause = getattr(node, "exc_info", None)
        if isinstance(cause, tuple) and len(cause) > 1 and cause[1] is not None:
            node = cause[1]
            continue
        node = node.__cause__ or node.__context__
    return False


def _explain(error: Exception | None, platform: Platform | None, url: str, settings) -> MediaError:
    """رسالة العميل: حجب/شبكة => المنصة رافضة السيرفر، وغير كده => مش عارف أنزّل اللينك.

    الاتنين بيقولوا له يرفع الملف بنفسه. النص الحقيقي من المنصة بيتسجل في اللوج مش بيتقال للعميل.
    """
    text = str(error or "")
    if _is_network(error):
        return MediaError(MESSAGES["blocked"], text)
    return MediaError(MESSAGES["unknown"], text)


# --------------------------------------------------------------------------- تنظيف
def cleanup(settings, older_than_seconds: int = 3600) -> None:
    """بيمسح الملفات القديمة من مجلد التنزيل."""
    now = time.time()
    for path in settings.work_dir.glob("*"):
        try:
            if path.is_file() and now - path.stat().st_mtime > older_than_seconds:
                path.unlink(missing_ok=True)
        except OSError:
            continue
