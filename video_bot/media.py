"""تنزيل الميديا: yt-dlp الأول، وبعدين قراءة وسوم og:video كخطة بديلة.

الفكرة: نختار أعلى جودة بتدخل تحت حد تليجرام، ولو الملف أكبر من الحد نضغطه،
ولو لسه كبير نقسّمه أجزاء.
"""
from __future__ import annotations

import html as html_lib
import http.client
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path

import yt_dlp

from platforms import GENERIC, Platform, detect

# لوج الميديا: قبل كده كان بيستخدم print وبعض المسارات ماكانتش بتسجل سببها خالص.
log = logging.getLogger("video_bot.media")

IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif"}

# الجودة المتوسطة هي الأساس: ٤٨٠p بحد أدنى للبتريت بيمنع الصورة إنها تبقى مكسّرة.
# الهدف أقل من ميجا لو ينفع من غير ما الجودة تنزل عن المتوسطة — مش سقف إجباري،
# فالفيديو الطويل بيعدّي الميجا عادي وده مش خطأ ولا محتاج تحذير.
MEDIUM_MAX_HEIGHT = 480
MEDIUM_MIN_KBPS = 400       # أقل من كده الصورة بتتكسر: نفضل المتوسطة والحجم يكبر
MEDIUM_MAX_KBPS = 1200      # فوق كده مبقاش "متوسط"
MEDIUM_AUDIO_KBPS = 64
_MEDIUM_TIMEOUT = 600        # ثانية: ضغط فيديو طويل مايمسكش العامل للأبد
VIDEO_EXTS = {"mp4", "mov", "m4v", "webm", "mkv"}
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# --------------------------------------------------------------------------- أخطاء
class MediaError(Exception):
    """خطأ بنشرحه للمستخدم بالعربي."""

    def __init__(self, user_message: str, detail: str = "", retry: bool = False):
        super().__init__(detail or user_message)
        self.user_message = user_message
        self.detail = detail
        self.retry = retry      # الفشل ده يستاهل زرار «جرّب تاني»؟


# رسايل مسار التحميل: مكان واحد، ومن غير أي ذكر لملفات دخول.
# كل رسالة بتقول السبب الحقيقي، وبتقول للعميل يعمل إيه بعد كده — مفيش طريق مسدود.
MESSAGES = {
    "blocked": "المنصة دي بترفض التنزيل من سيرفر البوت (بتحجب الطلبات اللي جاية من سيرفرات زي ده). جرّب لينك تاني، أو منصة تانية.",
    "unknown": "مش عارف أنزّل اللينك ده. اتأكد إنه لينك فيديو عام بيفتح في المتصفح، وجرّب تاني.",
    "no_media": "اللينك مفيهوش فيديو أو صور أقدر أنزلها.",
    "nothing": "مش قادر أنزّل أي حاجة من اللينك ده. جرّب لينك تاني.",
    "no_version": "مفيش نسخة قابلة للتنزيل من اللينك ده.",
    "no_file": "مش قادر أنزّل الملف من اللينك ده.",
    "empty": "الملف اللي طلع من الصفحة فاضي.",
    "truncated": "الملف نزل ناقص: السيرفر قفل الاتصال قبل ما يبعت الحجم اللي قال عليه. مش هبعتلك ملف بيقف في النص — جرّب تاني.",
    "too_small": "الملف اللي نزل أصغر من إنه يكون فيديو سليم، فمش هبعته.",
    "not_video": "اللينك رجّع صفحة مش فيديو.",
    "login": "الموقع مش بيرد على السيرفر من غير حساب مستخدم، والبوت مش بيدخل بحساب حد. جرّب لينك عام تاني.",
    "youtube_blocked": "يوتيوب مش مدعوم حاليًا",
    "no_audio": "نزّلت الملف بس مش قدرت أطلع منه الصوت.",
    "no_audio_track": "الفيديو ده مفيهوش صوت أصلًا، فمفيش ملف صوت أبعته.",
    "timeout": "التنزيل أخد وقت أطول من المسموح فوقفته. جرّب لينك تاني أو ملف أصغر.",
    "no_media_page": "اللينك ده صفحة مفيهاش فيديو ولا صورة ولا ملف أقدر أنزّله.",
    "unsupported_platform": (
        "اللينك ده مش مدعوم حاليًا — جرّب لينك من تيك توك أو انستجرام أو فيسبوك."
    ),
    # فشل مؤقت (شبكة، مهلة، 429، 5xx): السبب مش اللينك، فمفيش داعي نخترع سبب عن المحتوى.
    "temporary": "مش قادر أوصل للفيديو دلوقتي — جرّب تاني بعد شوية.",
    "bad_link": "اللينك ده مش مسموح: مسموح بس لينكات http/https لمواقع عامة (مش عناوين داخلية).",
    "not_found": "اللينك مش بيفتح: الصفحة ردت إنها مش موجودة (404). اتأكد إن اللينك صح وجرّب تاني.",
    "gdrive_private": (
        "الملف على جوجل درايف مش متاح للعامة: جوجل بترفض أي تنزيل من غير حساب. "
        "لازم صاحب الملف يخلي المشاركة «أي حد معاه اللينك» (Anyone with the link) "
        "ويبعت اللينك تاني — وأنا هنزّله على طول."
    ),
}


# منصات بننزّل منها فعلًا، بس مستخرجها بيرجّع «مفيش صيغ» على لينكات فيها فيديو
# (إكس بتحجب سيرفرات زي سيرفر البوت). يعني «مفيش صيغ» منها مش دليل، فالفشل بياخد
# رسالة «مش قادر أوصل للفيديو دلوقتي» بزرار محاولة — مش «مش مدعوم» (البوت بينزّل من
# إكس فعلًا) ومش «الصفحة مفيهاش فيديو» (ادعاء ممكن يكون غلط).
UNRELIABLE_NO_MEDIA = frozenset({"x"})


class TooLarge(MediaError):
    """الملف أكبر من الحد. مفيش قص ولا ضغط: رسالة واحدة واضحة وبس."""

    def __init__(self, size_bytes: int, limit_bytes: int, url: str = "", is_local: bool = False):
        self.size = size_bytes
        self.limit = limit_bytes
        self.url = url
        if is_local:
            message = (
                f"الملف حجمه {_mb(size_bytes)} ميجا، وأكبر من حد الإرسال عندنا "
                f"({_mb(limit_bytes)} ميجا)."
            )
        else:
            message = (
                f"الملف حجمه {_mb(size_bytes)} ميجا، وتيليجرام الرسمي بيسمح للبوت بـ"
                f"{_mb(limit_bytes)} ميجا بس. مش بقص ولا بضغط الملفات."
            )
        super().__init__(message)


class TooLargeUnknown(TooLarge):
    """رفض الحجم من غير رقم مفبرك: yt-dlp عرف إن الملف عدّى الباقي من السقف ووقف،

    ومقالناش الحجم قبل التنزيل. قبل كده كنا بنبعت max_bytes + 1 كأنه حجم الملف،
    فالمستخدم كان بيقرا «الملف حجمه 50.0 ميجا وتيليجرام بيسمح بـ50.0 ميجا» —
    رقم مخترع، والسبب الحقيقي إن الملف عدّى سقف الطلب.
    """

    def __init__(self, cap_bytes: int, url: str = ""):
        super().__init__(int(cap_bytes) + 1, int(cap_bytes), url)
        self.size = None
        self.user_message = (
            f"الملف لوحده أكبر من سقف الطلب ({_mb(cap_bytes)} ميجا)، ومقدرتش أعرف حجمه "
            f"قبل التنزيل. جرّب اللينك لوحده أو من غير الألبوم كله."
        )
        self.args = (self.user_message,)     # str(error) واللوج: الرسالة الصح مش القديمة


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
    highest: bool = False   # دي أعلى نسخة متاحة من اللينك؟ (زرار "بدقة أعلى" بيعتمد عليها)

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


# --------------------------------------------------------------------------- حماية اللينكات
# المسار ده بينزّل أي لينك بيجي من المستخدم، وأي لينك بيلاقيه في وسوم الصفحة. من غير الحاجز
# ده، لينك زي file:///etc/passwd أو http://169.254.169.254/ يبقى بوابة على السيرفر نفسه.
ALLOWED_SCHEMES = frozenset({"http", "https"})
MAX_REDIRECTS = 5
_BLOCKED_HOSTS = frozenset({"localhost", "localhost.localdomain", "metadata.google.internal",
                            "metadata", "instance-data"})


def _ip_ok(ip) -> bool:
    """العنوان ده عام؟ (مش داخلي ولا loopback ولا link-local ولا metadata)."""
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified)


def check_url(url: str) -> str:
    """حاجز واحد لكل لينك قبل أي اتصال: السكيم، الاسم، والعنوان اللي الاسم بيتحل ليه."""
    parts = urllib.parse.urlsplit(url or "")
    scheme = (parts.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise MediaError(MESSAGES["bad_link"], f"scheme={scheme!r}")
    host = (parts.hostname or "").strip().lower()
    if not host or host in _BLOCKED_HOSTS:
        raise MediaError(MESSAGES["bad_link"], f"host={host!r}")
    try:
        infos = socket.getaddrinfo(host, parts.port or (443 if scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, ValueError) as error:
        raise MediaError(MESSAGES["bad_link"], str(error))
    ips = []
    for info in infos:
        try:
            ips.append(ipaddress.ip_address(str(info[4][0]).split("%")[0]))
        except ValueError:
            continue
    if not ips or not all(_ip_ok(ip) for ip in ips):
        raise MediaError(MESSAGES["bad_link"], f"resolved={[str(i) for i in ips]}")
    return url


DEFAULT_DEADLINE = 240.0        # ثانية: سقف زمني كلي لأي طلب، مش لكل قراءة سوكيت
_local = threading.local()


def _set_deadline(seconds: float | None) -> None:
    _local.deadline_at = None if not seconds else time.monotonic() + seconds


def _deadline_left() -> float | None:
    at = getattr(_local, "deadline_at", None)
    if at is None:
        return None
    left = at - time.monotonic()
    if left <= 0:
        raise MediaError(MESSAGES["timeout"])
    return left


def _check_deadline() -> None:
    _deadline_left()


def _set_socket_timeout(response, left: float | None) -> None:
    """بيحدد مهلة السوكيت على الباقي من المهلة قبل كل قراءة."""
    if left is None:
        return
    sock = getattr(getattr(getattr(response, "fp", None), "raw", None), "_sock", None)
    if sock is None:
        return
    try:
        sock.settimeout(max(0.2, left))
    except OSError:
        pass


# أرضية صغيرة لما مفيش Content-Length: الحارس الحقيقي هو فحص الكونتينر (_looks_like_video)،
# والرقم ده بس بيمنع "ملف" من كام بايت يتقال عليه فيديو.
MIN_VIDEO_BYTES = 1_000
# استخراج الصوت: ffmpeg كان بياخد لحد 900 ثانية ويمسك العامل. 300 زي سقف التنزيل.
AUDIO_TIMEOUT = 300


def _declared_length(response) -> int | None:
    """الطول اللي السيرفر قال عليه، أو None لو مش قال (أو الرد مفيهوش هيدرز أصلًا)."""
    headers = getattr(response, "headers", None)
    try:
        raw = headers.get("Content-Length") if headers is not None else None
        return int(raw) if raw else None
    except (TypeError, ValueError, AttributeError):
        return None


def _read_some(response, size: int) -> bytes:
    """قراءة بتخلي المهلة تمسك حتى لو السيرفر بيبعت بايت كل شوية.

    `response.read(n)` بتستنى لحد ما تجمع n بايت أو الاتصال يقفل، فالفحص اللي بعدها
    مبيوصلوش أبدًا مع سيرفر بطيء — والطلب بيمسك العامل. هنا بنقرا بـ`read1` (بترجّع
    أي بايت متاح على طول) وبنحط مهلة السوكيت على الباقي من المهلة قبل كل قراءة،
    فالمهلة بتقطع القراءة نفسها مش بس بعد ما تخلص.
    """
    reader = getattr(response, "read1", None) or response.read
    _set_socket_timeout(response, _deadline_left())
    try:
        return reader(size)
    except (TimeoutError, socket.timeout) as error:
        raise MediaError(MESSAGES["timeout"], f"read timeout: {error}") from error


class _BudgetHit(Exception):
    """الطلب عدّى السقف الكلي وهو بينزّل: بنوقف التنزيل فورًا بدل ما نكمل ونمسح بعدين."""

    def __init__(self, written: int, cap: int):
        self.written = written
        self.cap = cap
        super().__init__(f"budget: wrote {written} of {cap}")


# ميزانية الطلب: كائن بيتعمل جوه download وبيتبعت للهوك وللتنزيل. مفيش أي حالة
# مشتركة بين الطلبات: قبل كده كانت dict عامة، فمستخدم بينزّل ألبوم ١٨٠ ميجا كان
# بياكل من سقف مستخدم تاني في نفس اللحظة (وترفض له ملف ٤٥ ميجا على حد ٥٠)،
# والعكس: طلب جديد كان بيصفّر عدّاد طلب شغال فالملفات تتعدى السقف على القرص.
class _Budget:
    """سقف الطلب الواحد: الباقي منه بيتقسم على الملفات، والعدّاد بتاعه لوحده."""

    def __init__(self, cap: int):
        self.cap = int(cap or 0)
        self.spent = 0
        self._lock = threading.Lock()

    def left(self) -> int | None:
        if not self.cap:
            return None
        return max(0, self.cap - self.spent)

    def check(self, downloaded: int) -> None:
        """بيتنادى من الهوك مع كل جزء: أي تجاوز للسقف بيوقف التنزيل فورًا."""
        if not self.cap:
            return
        with self._lock:
            written = self.spent + int(downloaded or 0)
        if written > self.cap:
            raise _BudgetHit(written, self.cap)


def _progress_hook(status, budget: _Budget | None = None):
    """yt-dlp بينده ده كل شوية: لو عدّينا المهلة أو سقف الطلب بنوقف التنزيل فورًا."""
    if (status or {}).get("status") == "downloading":
        _check_deadline()
        if budget is not None:
            budget.check(int((status or {}).get("downloaded_bytes") or 0))


def _params(settings, budget: _Budget | None = None, **extra):
    params = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "nocheckcertificate": True,
        "socket_timeout": max(5, min(30, int(_deadline_left() or 30))),
        "retries": 3,
        "extractor_retries": 2,
        "outtmpl": str(settings.work_dir / "%(id).50s.%(ext)s"),
        "restrictfilenames": True,
        "trim_file_name": 60,
        "noplaylist": False,
        "ignoreerrors": False,
        # الهوك بياخد ميزانية الطلب اللي جوه الـclosure: مفيش متغير عام.
        "progress_hooks": [(lambda status: _progress_hook(status, budget))],
        # اختيار الجودة صريح: أعلى فيديو + أعلى صوت، مدموجين. مفيش أي default منخفض يتحسب.
        "format": "bv*+ba/b",
    }
    left = budget.left() if budget is not None else None
    if left is not None:
        # yt-dlp بيرفض يبدأ ملف أكبر من الباقي من السقف (لما الحجم معروف قبل التنزيل)،
        # فمش بنكتب ملف كبير على القرص عشان نمسحه بعدين.
        params["max_filesize"] = left
    if settings.cookies_file:
        params["cookiefile"] = str(settings.cookies_file)
    params.update(extra)
    return params


def _resolve_redirects(url: str) -> str:
    """بنتبع الـredirects بنفسنا — كل خطوة بتعدي من الحاجز — وبنسلّم yt-dlp اللينك النهائي.

    من غير كده yt-dlp بيتبع redirects لوحده من غير ما يسأل الحاجز، فأي لينك عام
    يقدر يحوّلنا على عنوان داخلي.
    """
    check_url(url)
    for method in ("HEAD", "GET"):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": UA}, method=method)
            with _open(request, 20) as response:
                return response.geturl() or url
        except MediaError:
            raise
        except Exception:  # noqa: BLE001 - مواقع بترفض HEAD: بنجرب GET
            continue
    return url


def _extract(url: str, settings) -> dict:
    started = time.time()
    final = _resolve_redirects(url)
    _mark("تحويل الرابط", started)
    check_url(final)   # yt-dlp بيعمل اتصاله بنفسه، فلازم الحاجز يبقى قبله
    platform = detect(final) or detect(url)
    extra = {}
    if getattr(platform, "fast_fail", False):
        # انستجرام/فيسبوك بيرفضوا الاستخراج من سيرفر البوت؛ إعادة المحاولة بتضيف
        # ثواني (٢+٤) قبل ما نروح لمسار الصفحة اللي بينجح أصلًا.
        extra = {"retries": 1, "extractor_retries": 0}
    attempt = time.time()
    with yt_dlp.YoutubeDL(_params(settings, **extra)) as ydl:
        info = ydl.extract_info(final, download=False)
    _mark("استخراج", attempt)
    return info


def _mark(label: str, started: float) -> None:
    """سطر توقيت واحد لكل مرحلة — الأرقام دي هي اللي بنقيس بيها البطء."""
    try:
        log.info("توقيت %s: %.1fs", label, time.time() - started)
    except Exception:  # noqa: BLE001 - القياس عمره ما يوقف التنزيل
        pass


# --------------------------------------------------------------------------- الواجهة
def download(url: str, settings, mode: str = "auto",
             deadline_seconds: float | None = DEFAULT_DEADLINE) -> list[Item]:
    """بينزّل الميديا ويرجع ملفات جاهزة للإرسال.

    mode: auto (الفيديو/الصور زي ما هي) | hd (أعلى نسخة بس) | audio (الصوت بس)
    """
    audio_only = mode == "audio"
    _set_deadline(deadline_seconds)
    # ميزانية الطلب: كائن جديد لكل طلب، بيتنقل للهوك وللتنزيل — مفيش حالة مشتركة.
    budget = _Budget(int(getattr(settings, "max_total_bytes", 0) or 0))
    check_url(url)   # أي لينك داخلي أو سكيم غريب بيترفض قبل أي محاولة
    platform = detect(url)
    info = None
    failure: Exception | None = None

    try:
        info = _extract(url, settings)
    except Exception as error:  # noqa: BLE001 - بنحوّل كل حاجة لرسالة مفهومة
        failure = error

    if info is None:
        # ١) اللينك نفسه ملف (mp4 / jpg / pdf / zip...): ننزّله زي ما هو، من غير أي مكتبة.
        items = _direct_file(url, settings, platform)
        if items:
            return _finish(items, mode, settings)

        # ٢) مصدر استخراج خاص بالمنصة (تيك توك): أدق من قراءة الصفحة، وبيتنداه الأول.
        items = _api_fallback(url, settings, platform)
        if items:
            return _finish(items, mode, settings)

        # ٢.٥) جوجل درايف: الملف العام ليه طريق تنزيل مباشر، والمقفول بيتقال سببه صريح
        #      بدل «اتأكد إنه لينك فيديو عام» — درايف مش صفحة فيديو أصلًا.
        items = _drive_items(url, settings, platform)
        if items:
            return _finish(items, mode, settings)

        # ٣) الصفحة نفسها: أي ميديا فيها (og:video / og:image / JSON-LD / <video src> / og:audio).
        #    الصور بنقبلها لو المكتبة قالت إن الصفحة مفيهاش فيديو خالص (بنترست مثلًا)، أو لو الموقع
        #    مش معروف. لو منصة معروفة فشلت بحجب/شبكة، الغلاف هيكون نتيجة مضللة — الغلاف مش الفيديو.
        allow_images = (platform is GENERIC
                        or isinstance(failure, yt_dlp.utils.UnsupportedError)
                        or _no_video_formats(failure))
        page_started = time.time()
        page, status = _read_page_with_status(url)
        _mark("قراءة الصفحة", page_started)
        if page is not None:
            items = _page_items(page, url, settings, platform, allow_images=allow_images)
            if items:
                return _finish(items, mode, settings)

        raise _explain(failure, platform, url, settings,
                       page_read=page is not None, status=status)

    entries = _flatten(info, settings.max_items)
    if not entries:
        raise MediaError(MESSAGES["no_media"])

    items: list[Item] = []
    total = 0
    stopped = False
    stop_reason = ""
    for entry in entries:
        _guard_entry(entry)
        # سقف الطلب بيتقسّم على الملفات: كل ملف بياخد الباقي بس، فمفيش ملف
        # بيتنزّل بحجمه الكامل وهو أصغر من إنه يدخل السقف أصلًا.
        per = settings
        left = budget.left()
        if left is not None:
            if left <= 0:
                stopped, stop_reason = True, "cap"
                break
            per = replace(settings, max_bytes=min(settings.max_bytes, left))
        try:
            got = _download_entry(entry, per, platform, mode, url, budget)
        except _BudgetHit as hit:
            if not items:
                # ملف واحد أكبر من سقف الطلب كله: رسالة الحجم الحقيقية، مش
                # «مش قادر أنزّل أي حاجة» من غير زرار محاولة.
                raise TooLarge(hit.written, budget.cap, url,
                               is_local=settings.is_local) from hit
            stopped, stop_reason = True, "cap"
            break
        except TooLarge:
            if not items:
                raise          # أول ملف أكبر من حد الإرسال: رسالة الحجم الواضحة
            # السبب الحقيقي: حد الملف هو اللي وقفنا، ولا الباقي من سقف الطلب؟
            stop_reason = "file" if per.max_bytes >= settings.max_bytes else "cap"
            stopped = True
            break
        except MediaError:
            if len(entries) == 1:
                raise
            continue
        items.extend(got)
        total += sum(int(item.size or 0) for item in got)
        budget.spent = total
    if not items:
        raise MediaError(MESSAGES["nothing"])
    if stopped and len(items) < len(entries):
        if stop_reason == "file":
            note = (f"وقفت عند {len(items)} من {len(entries)} ملف: الملف اللي بعده أكبر "
                    f"من حد الإرسال ({_mb(settings.max_bytes)} ميجا)")
        else:
            note = (f"وقفت عند {len(items)} من {len(entries)} ملف ({_mb(total)} ميجا) "
                    f"لأن الطلب كله بيعدي سقف {_mb(budget.cap)} ميجا في المرة")
        first = items[0]
        first.note = (first.note + " — " + note) if first.note else note
    return _finish(items, mode, settings)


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


def _guard_entry(entry: dict) -> None:
    """كل لينك هيستخدمه yt-dlp لازم يعدي الحاجز: النسخ، أو لينك الملف الواحد."""
    formats = entry.get("formats") or []
    requested = entry.get("requested_formats") or []
    for fmt in requested:
        check_url(fmt.get("url") or fmt.get("manifest_url") or "")
    if formats:
        if not _prune_formats(entry):
            raise MediaError(MESSAGES["bad_link"], "كل نسخ الملف لينكها مش مسموح")
        return
    for key in ("url", "manifest_url"):
        value = entry.get(key)
        if value:
            check_url(value)


def _prune_formats(entry: dict) -> bool:
    """بتشيل أي نسخة لينكها مش مسموح (عنوان داخلي، سكيم غريب). بترجع True لو فضلت نسخ.

    yt-dlp بينزّل من formats[*].url مباشرة، فالحاجز لازم يشتغل على اللينكات دي قبل أي تنزيل.
    """
    formats = entry.get("formats") or []
    kept = []
    for fmt in formats:
        try:
            check_url(fmt.get("url") or fmt.get("manifest_url") or "")
        except MediaError:
            continue
        kept.append(fmt)
    entry["formats"] = kept
    entry.pop("requested_downloads", None)
    entry.pop("requested_formats", None)
    return bool(kept)


# --------------------------------------------------------------------------- اختيار الجودة
def _size_of(fmt: dict, duration: float) -> int | None:
    size = fmt.get("filesize") or fmt.get("filesize_approx")
    if not size and fmt.get("tbr") and duration:
        size = fmt["tbr"] * 1000 / 8 * duration
    return int(size) if size else None


def _entry_size(entry: dict, duration: float) -> int | None:
    """حجم الملف لما الصفحة بترجّع ملف واحد من غير formats.

    من غير الرقم ده السقف بيتأخر: الملف بيتحاول يتنزّل، yt-dlp بيرفضه بـmax_filesize،
    والبوت بيكمّل على الملفات الباقية كلها من غير ما يقول للمستخدم إنهم اتسابوا.
    """
    size = entry.get("filesize") or entry.get("filesize_approx")
    if not size and entry.get("tbr") and duration:
        size = entry["tbr"] * 1000 / 8 * duration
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
        if not formats:
            # ملف واحد جاهز (mp4/webm مباشر): الصوت بيتستخرج منه بـffmpeg.
            return [Candidate("best", entry.get("height"), entry.get("ext"), _entry_size(entry, duration), 0, "mp4")]
        if best_audio:
            return [Candidate(best_audio["format_id"], None, best_audio.get("ext"),
                              _size_of(best_audio, duration), best_audio.get("tbr") or 0, "mp4")]
        merged = [
            f for f in formats
            if f.get("acodec") not in (None, "none") and f.get("vcodec") not in (None, "none")
        ]
        if merged:
            # تيك توك وإنستجرام بيرجعوا ملف واحد فيه صورة وصوت: الصوت بيتستخرج منه بـffmpeg.
            best = max(merged, key=lambda f: (f.get("height") or 0, f.get("tbr") or 0))
            return [Candidate(best["format_id"], best.get("height"), best.get("ext"),
                              _size_of(best, duration), best.get("tbr") or 0, "mp4")]
        if all(f.get("vcodec") is None and f.get("acodec") is None for f in formats):
            # ملف مباشر (mp4 حقيقي) yt-dlp بيرجّع كوديك مش معروف: مش معنى كده إنه مفيهوش صوت.
            # بنتعامل معاه كملف واحد والصوت بيتستخرج بـffmpeg.
            return [Candidate("best", entry.get("height"), entry.get("ext"), _entry_size(entry, duration), 0, "mp4")]
        raise MediaError(MESSAGES["no_audio_track"])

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
        out = [Candidate("best", entry.get("height"), entry.get("ext"), _entry_size(entry, duration), 0, "mp4")]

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
def _run_download(entry: dict, cand: Candidate, settings,
                  budget: _Budget | None = None) -> Path | None:
    """تنزيل نسخة واحدة في مجلد مؤقت خاص بالطلب.

    المجلد المشترك كان بيخلّي طلبين لنفس الفيديو يتخانقوا على نفس الاسم: واحد ياخد ملف
    الطلب التاني (نسخة أقدم أو أنصاف ملفات)، والتاني يرمي "Unable to rename file".
    """
    # حاجز أخير: أي لينك نسخة داخلي بيترفض قبل ما yt-dlp يلمسه.
    matched = False
    for fid in str(cand.fmt).split("+"):
        fmt = next((f for f in entry.get("formats") or []
                    if str(f.get("format_id")) == fid), None)
        if fmt is not None:
            matched = True
            check_url(fmt.get("url") or fmt.get("manifest_url") or "")
    if not matched:
        for key in ("url", "manifest_url"):
            if entry.get(key):
                check_url(entry[key])
    tmp = Path(tempfile.mkdtemp(dir=settings.work_dir, prefix="job-"))
    params = _params(settings, budget, format=cand.fmt, merge_output_format=cand.merge,
                     outtmpl=str(tmp / "%(id).50s.%(ext)s"))
    try:
        with yt_dlp.YoutubeDL(params) as ydl:
            ydl.process_ie_result(entry, download=True)
            downloads = entry.get("requested_downloads") or []
            found: Path | None = None
            if downloads and downloads[0].get("filepath"):
                candidate_path = Path(downloads[0]["filepath"])
                if candidate_path.is_file():
                    found = candidate_path
            if found is None:
                guess = Path(ydl.prepare_filename(entry))
                if guess.is_file():
                    found = guess
                else:
                    for ext in (cand.ext, "mp4", "mkv", "webm", "m4a"):
                        if ext and guess.with_suffix("." + ext).is_file():
                            found = guess.with_suffix("." + ext)
                            break
            if found is None:
                return None
            # اسم فريد في مجلد العمل: مستحيل طلبين يتصادموا، والحجم بيتقاس بعد اكتمال الملف.
            target = settings.work_dir / f"{found.stem[:40]}-{os.urandom(4).hex()}{found.suffix}"
            shutil.move(str(found), str(target))
            return target
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _download_entry(entry: dict, settings, platform: Platform, mode: str,
                    url: str, budget: _Budget | None = None) -> list[Item]:
    audio_only = mode == "audio"
    title = (entry.get("title") or entry.get("description") or "").strip() or platform.name_ar

    if not audio_only and _is_image(entry):
        return [_download_image(entry, settings, platform, title)]

    candidates = _candidates(entry, audio_only)
    if not candidates:
        raise MediaError(MESSAGES["no_version"])

    # الاختيار بالتقدير قبل التنزيل: مش منطقي ننزّل أكبر نسخة كاملة ونمسحها لو عدّت الحد.
    capped: int | None = None
    if candidates[0].est is not None and candidates[0].est > settings.max_bytes:
        capped = candidates[0].est
    fits = [c for c in candidates if c.est is None or c.est <= settings.max_bytes]
    if not fits:
        known = [c.est for c in candidates if c.est is not None]
        raise TooLarge(min(known) if known else settings.max_bytes + 1, settings.max_bytes,
                       url, is_local=settings.is_local)
    if mode == "hd":
        fits = fits[:1]                 # أعلى نسخة بتدخل الحد، من غير تنزيل أضاع

    smallest: int | None = None
    for index, cand in enumerate(fits[:6]):
        try:
            path = _run_download(entry, cand, settings, budget)
        except _BudgetHit:
            raise
        except MediaError:
            raise
        except Exception as error:  # noqa: BLE001
            # yt-dlp بيرمي خطأ لما max_filesize يمنع الملف: ده مش فشل لينك، ده السقف خلص.
            left = budget.left() if budget is not None else None
            if (left is not None and left <= 0) or "max-filesize" in str(error).lower():
                raise _BudgetHit(budget.spent if budget is not None else 0,
                                 budget.cap if budget is not None else 0) from error
            raise _explain(error, platform, url, settings)
        if path is None:
            # yt-dlp سكت من غير استثناء ولا ملف. مع max_filesize متظبط (وهو متظبط
            # طول ما فيه سقف طلب) السكوت معناه إن الحجم المعروف عدّى الباقي من
            # السقف — المستخرِج العام مش بيعطي filesize في الميتاداتا، بس yt-dlp
            # بيشوف الحجم من السيرفر وبيتخطى الملف. قبل كده كنا بنكمل الست محاولات
            # ونرمي MediaError(no_file)، وdownload بتمسكها "continue"، فـstopped
            # عمره ما بيبقى True والمستخدم مبياخدش أي ملاحظة إن السقف قطعه.
            if budget is not None and budget.left() is not None:
                if budget.spent > 0:
                    raise _BudgetHit(budget.spent, budget.cap)
                # أول ملف وأكبر من السقف كله: رسالة بتقول السبب الحقيقي، من غير رقم مفبرك.
                raise TooLargeUnknown(budget.cap, url)
            raise MediaError(MESSAGES["no_file"])
        size = path.stat().st_size
        if size <= settings.max_bytes:
            item = _make_item(path, entry, platform, title, cand)
            item.highest = index == 0 and capped is None
            if capped is not None:
                # الجودة قلت لأن النسخة الأعلى عدّت الحد: لازم المستخدم يعرف السبب.
                item.note = (f"أعلى نسخة كانت {_mb(capped)} ميجا وأكبر من حد الإرسال "
                             f"({_mb(settings.max_bytes)} ميجا)، فدي أعلى نسخة أقدر أبعتها")
            return [item]
        path.unlink(missing_ok=True)
        if index == 0 and capped is None:
            capped = size
        smallest = size if smallest is None else min(smallest, size)

    if smallest is not None:
        raise TooLarge(smallest, settings.max_bytes, url, is_local=settings.is_local)
    raise MediaError(MESSAGES["no_file"])


def _is_image(entry: dict) -> bool:
    if entry.get("formats"):
        return False
    ext = (entry.get("ext") or "").lower()
    return ext in IMAGE_EXTS and bool(entry.get("url"))


def _probe_dims(path: Path) -> tuple[int | None, int | None]:
    """أبعاد الملف اللي نزل فعلاً. ميتاداتا الصفحة بتكذب (2250 لملف 240p)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=width,height", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=30).stdout
        stream = (json.loads(out or "{}").get("streams") or [{}])[0]
        return stream.get("width"), stream.get("height")
    except Exception:  # noqa: BLE001 - ffprobe مش موجود؟ منيتاداتا الصفحة
        return None, None


def _make_item(path: Path, entry: dict, platform: Platform, title: str,
               cand: Candidate) -> Item:
    real_w = real_h = None
    if path.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".m4v"}:
        real_w, real_h = _probe_dims(path)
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
        width=real_w or entry.get("width"),
        height=real_h or cand.height or entry.get("height"),
        duration=entry.get("duration"),
    )


# --------------------------------------------------------------------------- صور
_PINIMG_SIZE = re.compile(r"//(i\.pinimg\.com)/\d+x\d*/")


def _pinimg_original(link: str) -> str | None:
    """بنترست بتدي الغلاف بمقاس 736 بكسل. نسخة originals هي نفس الصورة بأعلى دقة."""
    if "pinimg.com/" not in link:
        return None
    upgraded = _PINIMG_SIZE.sub(r"//\1/originals/", link)
    return upgraded if upgraded != link else None


def _download_image(entry: dict, settings, platform: Platform, title: str) -> Item:
    link = entry["url"]
    ext = (entry.get("ext") or "jpg").lower()
    if ext not in IMAGE_EXTS:
        ext = "jpg"
    target = settings.work_dir / f"img-{int(time.time() * 1000)}.{ext}"
    request = urllib.request.Request(link, headers={"User-Agent": UA})
    left = _deadline_left()
    try:
        with _open(request, timeout=60 if left is None else max(1, min(60, left))) as response, \
                target.open("wb") as handle:
            while True:
                chunk = _read_some(response, 1024 * 256)
                _check_deadline()
                if not chunk:
                    break
                handle.write(chunk)
                if handle.tell() > settings.max_bytes:
                    handle.close()
                    target.unlink(missing_ok=True)
                    real = _declared_length(response) or settings.max_bytes + 1
                    raise TooLarge(max(real, settings.max_bytes + 1), settings.max_bytes,
                                   link, is_local=settings.is_local)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return Item(path=target, kind="photo", title=title, platform=platform.name_ar,
                size=target.stat().st_size, width=entry.get("width"),
                height=entry.get("height"))


# --------------------------------------------------------------------------- قراءة الصفحة
_META_RE = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR_RE = re.compile(r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'>]+)")
_TAG_SRC_RE = re.compile(r"<(?:video|source|audio)\b[^>]*\bsrc\s*=\s*(\"[^\"]+\"|'[^']+')", re.I)
_JSONLD_RE = re.compile(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.I | re.S)
AUDIO_EXTS = {"mp3", "m4a", "aac", "ogg", "opus", "wav", "flac"}
# أي ملف مباشر: اللينك نفسه بيقول نوعه، فمش محتاج مكتبة تنزيل
FILE_EXTS = {"pdf", "zip", "rar", "7z", "tar", "gz", "doc", "docx", "xls", "xlsx", "ppt",
             "pptx", "txt", "csv", "apk", "epub", "srt", "vtt"}


def _absolute(value: str, page_url: str | None) -> str | None:
    """اللينك مطلق، والنسبي بيتحل على عنوان الصفحة (`/media/clip.mp4`، `//cdn/x`، `../x`)."""
    value = html_lib.unescape((value or "").strip().strip("\"'"))
    if not value:
        return None
    if value.startswith(("http://", "https://")):
        return value
    if not page_url:
        return None
    joined = urllib.parse.urljoin(page_url, value)
    return joined if joined.startswith(("http://", "https://")) else None


@dataclass(frozen=True)
class Found:
    link: str
    kind: str          # video | photo | audio


def _ext_of(link: str) -> str:
    return Path(urllib.parse.urlsplit(link).path).suffix.lower().lstrip(".")


def _kind_of_link(link: str, default: str = "") -> str:
    """نوع الميديا من امتداد اللينك نفسه."""
    ext = _ext_of(link)
    if ext in VIDEO_EXTS:
        return "video"
    if ext in IMAGE_EXTS:
        return "photo"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in FILE_EXTS:
        return "document"
    return default


def _walk_json(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk_json(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk_json(value)


def _jsonld_kind(node: dict) -> str | None:
    types = node.get("@type") or ""
    if isinstance(types, list):
        types = " ".join(str(t) for t in types)
    types = str(types).lower()
    if "videoobject" in types:
        return "video"
    if "imageobject" in types:
        return "photo"
    if "audioobject" in types:
        return "audio"
    return None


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


def parse_page_media(page: str, allow_images: bool = True,
                     page_url: str | None = None) -> list[Found]:
    """كل الميديا اللي في الصفحة: وسوم المشاركة، <video src>، JSON-LD، وبعدين الصور.

    الفيديو الأول دايمًا: لو الصفحة فيها فيديو، الغلاف مش هو اللي بيتبعت.
    """
    metas: dict[str, str] = {}
    for tag in _META_RE.findall(page or ""):
        attrs = {k.lower(): v.strip("\"'") for k, v in _ATTR_RE.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        content = attrs.get("content")
        if key and content and key not in metas:
            metas[key] = html_lib.unescape(content)

    found: list[Found] = []
    for key in ("og:video:secure_url", "og:video:url", "og:video", "twitter:player:stream"):
        value = _absolute(metas.get(key, ""), page_url)
        if value:
            found.append(Found(value, "video"))
    for key in ("og:audio:secure_url", "og:audio"):
        value = _absolute(metas.get(key, ""), page_url)
        if value:
            found.append(Found(value, "audio"))
    for raw in _TAG_SRC_RE.findall(page or ""):
        value = _absolute(raw, page_url)
        if value:
            found.append(Found(value, _kind_of_link(value, "video")))
    for block in _JSONLD_RE.findall(page or ""):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for node in _walk_json(data):
            kind = _jsonld_kind(node)
            if not kind:
                continue
            value = node.get("contentUrl") or node.get("url")
            value = _absolute(value, page_url) if isinstance(value, str) else None
            if value:
                found.append(Found(value, kind))
    if allow_images:
        for key in ("og:image:secure_url", "og:image", "twitter:image", "twitter:image:src"):
            value = _absolute(metas.get(key, ""), page_url)
            if value:
                found.append(Found(value, "photo"))

    seen: set[str] = set()
    unique: list[Found] = []
    for item in found:
        if item.link in seen:
            continue
        seen.add(item.link)
        unique.append(item)
    return unique


class _Redirects(urllib.request.HTTPRedirectHandler):
    """urllib مش بيعرف 307/308، وبيديهم HTTPError.

    pin.it (اللينك المختصر بتاع بنترست) بيرد 308 دائم، فكل الصفحة كانت بتفشل من غير ما نعرف ليه.
    """

    # urllib ماعندهاش معالج لـ308 خالص، فبيترمى كـHTTPError قبل ما redirect_request تتنداه.
    http_error_308 = urllib.request.HTTPRedirectHandler.http_error_302

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # كل خطوة redirect بتعدي من نفس الحاجز: الصفحة ممكن تحوّلنا على عنوان داخلي.
        hops = getattr(req, "_hops", 0) + 1
        if hops > MAX_REDIRECTS:
            raise MediaError(MESSAGES["bad_link"], f"too many redirects ({hops})")
        check_url(newurl)
        if code in (307, 308):
            new = urllib.request.Request(newurl, headers=dict(req.headers),
                                         origin_req_host=req.origin_req_host,
                                         unverifiable=True, method=req.get_method())
        else:
            new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new._hops = hops
        return new


def _open(request, timeout: int = 45):
    """فتح لينك مع متابعة 307/308. دالة مش أوبجكت ثابت عشان الاختبارات تقدر تستبدلها."""
    check_url(request.full_url)
    return urllib.request.build_opener(_Redirects).open(request, timeout=timeout)


def _fetch_page(url: str, limit: int = 4 * 1024 * 1024) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept-Language": "en-US,en;q=0.9",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    left = _deadline_left()
    with _open(request, 45 if left is None else max(1, min(45, left))) as response:
        chunks: list[bytes] = []
        total = 0
        while total < limit:
            chunk = _read_some(response, min(65536, limit - total))
            _check_deadline()
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        charset = response.headers.get_content_charset() or "utf-8"
    return b"".join(chunks).decode(charset, "replace")


# --------------------------------------------------------------------------- جوجل درايف
DRIVE_HOSTS = ("drive.google.com", "drive.usercontent.google.com", "docs.google.com")
DRIVE_ID_RE = re.compile(
    r"/(?:file|document)/d/([A-Za-z0-9_-]{20,})"
    r"|/d/([A-Za-z0-9_-]{20,})"
    r"|[?&]id=([A-Za-z0-9_-]{20,})"
)


def drive_id(url: str) -> str | None:
    """الـfile id من لينك درايف، أو None لو اللينك مش لينك درايف."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if not any(host == known or host.endswith("." + known) for known in DRIVE_HOSTS):
        return None
    match = DRIVE_ID_RE.search(url)
    if not match:
        return None
    for group in match.groups():
        if group:
            return group
    return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """التحويل نفسه هو الدليل: تحويل لتسجيل دخول جوجل معناه الملف مش عام."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _check_drive_public(link: str) -> None:
    """بترفع gdrive_private لو جوجل عاوزة تسجيل دخول، وnot_found لو الملف مش موجود."""
    opener = urllib.request.build_opener(_NoRedirect)
    request = urllib.request.Request(link, method="HEAD", headers={"User-Agent": UA})
    try:
        with opener.open(request, timeout=20) as response:
            if int(getattr(response, "status", 200) or 200) in (401, 403):
                raise MediaError(MESSAGES["gdrive_private"])
    except urllib.error.HTTPError as error:
        location = str(error.headers.get("Location") or "")
        if "accounts.google.com" in location or "ServiceLogin" in location:
            raise MediaError(MESSAGES["gdrive_private"]) from error
        if error.code in (401, 403):
            raise MediaError(MESSAGES["gdrive_private"]) from error
        if error.code == 404:
            raise MediaError(MESSAGES["not_found"]) from error
        raise


def _drive_items(url: str, settings, platform: Platform) -> list[Item]:
    """ملف درايف عام: تنزيل مباشر من غير yt-dlp (مفيش مستخرج لدرايف فيه).

    المقفول بيرجع برسالة صريحة (gdrive_private) لأن ده أشهر سبب فشل للّينك ده؛
    أي فشل تاني بيرجع [] عشان مسار الصفحة والرسالة العامة يكمّلوا زي الأول.
    """
    file_id = drive_id(url)
    if not file_id:
        return []
    link = ("https://drive.usercontent.google.com/download?id=%s&export=download&confirm=t"
            % file_id)
    try:
        _check_drive_public(link)
        return [_download_direct(link, "video", settings, platform,
                                 referer="https://drive.google.com/", require_video=True)]
    except MediaError as error:
        if error.user_message in (MESSAGES["gdrive_private"], MESSAGES["not_found"]):
            raise
        log.info("درايف: التنزيل المباشر فشل (%s) — بنكمل بمسار الصفحة",
                 error.detail or error.user_message)
        return []


def _read_page_with_status(url: str) -> tuple[str | None, int | None]:
    """زي _read_page، وبترجع كمان كود الرد.

    الفرق مهم: صفحة ردت 401/403 مش زي صفحة مفيهاش فيديو، والرسالة لازم تفرّق.
    """
    try:
        return _fetch_page(url), 200
    except urllib.error.HTTPError as error:
        return None, int(getattr(error, "code", 0) or 0) or None
    except Exception as error:  # noqa: BLE001 - حجب/شبكة: مفيش صفحة ولا كود
        # من غير السطر ده، الفشل اللي مش HTTP (شبكة/تحويلات) بيضيع سببه في اللوج.
        log.info("الصفحة ما اتقريتش (%s): %s", type(error).__name__, error)
        return None, None


def _read_page(url: str) -> str | None:
    """بتقرا الصفحة، وبترجع None لو مش قادرة تفتحها خالص (حجب/شبكة)."""
    return _read_page_with_status(url)[0]


def _page_items(page: str, url: str, settings, platform: Platform,
                allow_images: bool = True) -> list[Item]:
    """بتطلّع الميديا من صفحة مقروءة (فيديو/صوت/صور) وتنزّلها بنفسها."""
    items: list[Item] = []
    too_large: TooLarge | None = None
    cap = int(getattr(settings, "max_total_bytes", 0) or 0)
    total = 0
    found_items = parse_page_media(page, allow_images=allow_images,
                                   page_url=url)[: settings.max_items]
    for found in found_items:
        # السقف بيتحسب أثناء التنزيل مش بعده: الملف اللي مش هيدخل السقف مايتنزّلش أصلًا،
        # فالذروة على القرص تفضل حوالي السقف بدل عدد الملفات × سقف الملف.
        left = cap - total if cap else None
        if left is not None and left <= 0:
            break
        per = settings if left is None else replace(
            settings, max_bytes=min(settings.max_bytes, left))
        try:
            item = _download_direct(found.link, found.kind, per, platform, referer=url)
        except TooLarge as error:
            too_large = too_large or error
            continue
        except Exception:  # noqa: BLE001
            continue
        if item.kind == "photo":
            # الصورة مش فيديو: العميل لازم يعرف إن ده اللي اللينك فيه.
            item.note = "دي صورة مش فيديو"
        items.append(item)
        total += item.size or 0
    if cap and items and len(items) < len(found_items):
        note = (f"وقفت عند {len(items)} من {len(found_items)} ملف ({_mb(total)} ميجا) "
                f"لأن الطلب كله بيعدي سقف {_mb(cap)} ميجا في المرة")
        first = items[0]
        first.note = (first.note + " — " + note) if first.note else note
    # مسار الصفحة بيوصل لنسخة واحدة بس اللي الموقع بيعرضها للسيرفرات: مفيش نسخة أعلى
    # أقدر أجيبها من غير تسجيل دخول، فبنعلّمها إنها الأعلى — عشان زرار "دقة أعلى"
    # يقول الحقيقة بدل ما يعيد تنزيل نفس الملف ويبعته تاني.
    for item in items:
        if item.kind != "photo":
            item.highest = True
            break
    if not items and too_large is not None:
        raise too_large
    return items


def _direct_file(url: str, settings, platform: Platform) -> list[Item]:
    """اللينك نفسه ملف (mp4/jpg/pdf/zip...): ننزّله زي ما هو، من غير yt-dlp."""
    kind = _kind_of_link(url)
    if not kind:
        return []
    try:
        return [_download_direct(url, kind, settings, platform)]
    except TooLarge:
        raise
    except Exception:  # noqa: BLE001 - لو مش ملف فعلي، الصفحة هتتكلم بعدين
        return []


def _to_audio(item: Item, settings, keep_source: bool = False) -> Item:
    """فيديو اتنزّل والعميل عايز الصوت: نفصل الصوت بـffmpeg بدل ما نقول مش قادر."""
    if item.kind == "audio":
        return item
    target = item.path.with_suffix(".mp3")
    command = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(item.path),
               "-vn", "-acodec", "libmp3lame", "-q:a", "4", str(target)]
    try:
        subprocess.run(command, check=True, timeout=AUDIO_TIMEOUT, capture_output=True)
    except subprocess.TimeoutExpired as error:
        raise MediaError(MESSAGES["timeout"], f"ffmpeg timeout: {error}")
    except Exception as error:  # noqa: BLE001
        raise MediaError(MESSAGES["no_audio"], str(error))
    size = target.stat().st_size
    if size > settings.max_bytes:
        target.unlink(missing_ok=True)
        raise TooLarge(size, settings.max_bytes, is_local=settings.is_local)
    if not keep_source:
        item.path.unlink(missing_ok=True)
    return Item(path=target, kind="audio", title=item.title, platform=item.platform,
                size=size, duration=item.duration, note=item.note, highest=item.highest)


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
                     duration: float | None = None, highest: bool = False) -> Item:
    if kind == "photo":
        better = _pinimg_original(link)
        if better:
            try:
                return _download_direct(better, kind, settings, platform, title=title,
                                        referer=referer, duration=duration)
            except Exception:  # noqa: BLE001 - أعلى دقة مش متاحة؟ نكمل بالمقاس اللي في الصفحة
                pass
    ext = _ext_of(link)
    if not ext or len(ext) > 5:
        ext = {"video": "mp4", "photo": "jpg", "audio": "m4a", "document": "bin"}.get(kind, "bin")
    target = settings.work_dir / f"og-{int(time.time() * 1000)}-{os.urandom(3).hex()}.{ext}"
    headers = {"User-Agent": UA}
    if referer:
        headers["Referer"] = referer
    request = urllib.request.Request(link, headers=headers)
    left = _deadline_left()
    declared: int | None = None
    try:
        with _open(request, 90 if left is None else max(1, min(90, left))) as response, \
                target.open("wb") as handle:
            declared = _declared_length(response)
            while True:
                chunk = _read_some(response, 1024 * 256)
                _check_deadline()
                if not chunk:
                    break
                handle.write(chunk)
                if handle.tell() > settings.max_bytes:
                    handle.close()
                    target.unlink(missing_ok=True)
                    # الحجم اللي في الرسالة هو اللي السيرفر قال عليه، مش رقم الحد:
                    # "الملف 100 ميجا والحد 49" مش "الملف 49 ميجا والحد 49".
                    raise TooLarge(_declared_length(response) or settings.max_bytes + 1,
                                   settings.max_bytes, link, is_local=settings.is_local)
    except BaseException:
        # مهلة أو شبكة أو أي حاجة: مفيش نص ملف يفضل على القرص
        target.unlink(missing_ok=True)
        raise
    size = target.stat().st_size
    if size == 0:
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["empty"])
    # الملف المقطوع أخطر من الفشل: المستخدم بياخد فيديو بيقف في النص والبوت بيقول نجح.
    if declared is not None and size < declared:
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["truncated"],
                         f"Content-Length {declared} but got {size}", retry=True)
    if (declared is None and kind == "video" and size < MIN_VIDEO_BYTES
            and not _looks_like_video(target)):
        # مفيش Content-Length نحكم بيه: الملف الصغير اللي مش فيديو من جوه = مش فيديو
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["too_small"], f"only {size} bytes, no Content-Length",
                         retry=True)
    if size < 1000 and require_video:
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["not_video"])
    if require_video and not _looks_like_video(target):
        target.unlink(missing_ok=True)
        raise MediaError(MESSAGES["not_video"])
    if kind == "video" and ext in VIDEO_EXTS:
        item_kind = "video"
    elif kind == "audio" or ext in AUDIO_EXTS:
        item_kind = "audio"
    elif kind == "photo" or ext in IMAGE_EXTS:
        item_kind = "photo"
    else:
        item_kind = "document"
    return Item(path=target, kind=item_kind, title=title or platform.name_ar,
                platform=platform.name_ar, size=size, duration=duration, highest=highest)


# --------------------------------------------------------------------------- خطة المصدر العام
def _api_fallback(url: str, settings, platform: Platform) -> list[Item]:
    """لما yt-dlp يفشل: مصدر استخراج عام بيرجع لينك مباشر، والبوت بينزّله بنفسه.

    تيك توك بترفض طلب الصفحة من سيرفرات كتير، وده مش محتاج أي ملف دخول.
    أي فشل هنا بيرجع [] عشان الرسالة العادية تتقال، ومش بيوقف التنزيل.
    """
    if settings.max_items < 1:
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
    item.highest = bool(found.get("hd"))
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


def _no_video_formats(error: Exception | None) -> bool:
    """yt-dlp قرا الصفحة وقال إن مفيهاش فيديو (بين صورة). ده مش حجب ولا خطأ شبكة.

    مطابقة نص ضيقة ومقصودة: الرسالة دي معناها إن الاستخراج نجح والنتيجة صورة، عشان كده بنقبل
    الصورة. مش بنصنّف أخطاء عشان كلمة عامة زي "latest version" اللي كانت بتتقري غلط زمان.
    """
    return "no video formats" in str(error or "").lower()


def _needs_login(error: Exception | None) -> bool:
    """الموقع طلب تسجيل دخول صريح. بنطابق صيغ محددة، مش أي كلمة عامة في نص الخطأ."""
    low = str(error or "").lower()
    return any(mark in low for mark in (
        "login required", "requires authentication", "sign in to confirm", "private video",
        "members-only", "account is private", "requested content is not available",
        # جوجل بتحوّل الطلب لصفحة تسجيل دخول (Drive/Docs) — ده «محتاج حساب»، مش «مش عارف».
        "accounts.google.com", "signin/rejected", "servicelogin",
        # فيسبوك (ستوري/ريلز مقفول) بيرمينا على login.php أو checkpoint بدل المحتوى.
        "login.php", "login/?next", "checkpoint",
    ))


def _finish(items: list[Item], mode: str, settings) -> list[Item]:
    """آخر خطوة مشتركة: سقف لكل الطلب، وبعده وضع الصوت بيحوّل أي فيديو اتنزّل لصوت.

    في الوضع الافتراضي الفيديو بيخرج بنسخة متوسطة (٤٨٠p). الدقة العالية (hd) مبتتلمسش.
    """
    items = _cap_total(items, settings)
    if mode == "audio":
        return [_to_audio(item, settings) for item in items]
    if mode == "hd":
        return items
    return [_medium_copy(item, settings) for item in items]


def _probe_seconds(path: Path) -> float | None:
    """طول الفيديو بالثواني من الملف نفسه (الميتاداتا بتكذب)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=30).stdout
        value = float((json.loads(out or "{}").get("format") or {}).get("duration") or 0)
        return value if value > 0 else None
    except Exception:  # noqa: BLE001 - ffprobe مش موجود؟ مفيش ضغط
        return None


def _medium_copy(item: Item, settings) -> Item:
    """نسخة متوسطة الجودة من الفيديو، أقل من الميجا لو ده ممكن من غير ما الجودة تنزل.

    • الهدف أقل من ميجا: بيتحسب منه البتريت، بس مابينزلش تحت حد المتوسطة.
    • فيديو طويل: الحجم بيعدّى الميجا عادي — من غير رفض ولا تحذير.
    • أي مشكلة (ffmpeg مش موجود/فشل): الملف الأصلي زي ما هو، من غير ما نوقف التسليم.
    """
    target = int(getattr(settings, "medium_bytes", 0) or 0)
    if item.kind != "video" or (target and item.size <= target):
        return item
    if not shutil.which("ffmpeg"):
        return item
    seconds = item.duration or _probe_seconds(item.path)
    if not seconds or seconds <= 0:
        return item
    if target:
        budget_kbps = (target * 8 / seconds / 1000) - MEDIUM_AUDIO_KBPS
    else:
        budget_kbps = MEDIUM_MAX_KBPS
    video_kbps = int(max(MEDIUM_MIN_KBPS, min(MEDIUM_MAX_KBPS, budget_kbps)))
    out = item.path.with_name(item.path.stem + ".medium.mp4")
    command = [
        "ffmpeg", "-y", "-loglevel", "error", "-i", str(item.path),
        "-vf", ("scale='min(854,iw)':'min(%d,ih)':force_original_aspect_ratio=decrease,"
                "scale=trunc(iw/2)*2:trunc(ih/2)*2" % MEDIUM_MAX_HEIGHT),
        "-c:v", "libx264", "-preset", "veryfast", "-b:v", "%dk" % video_kbps,
        "-maxrate", "%dk" % int(video_kbps * 1.3), "-bufsize", "%dk" % int(video_kbps * 2),
        "-c:a", "aac", "-b:a", "%dk" % MEDIUM_AUDIO_KBPS,
        "-movflags", "+faststart", str(out),
    ]
    encode_started = time.time()
    try:
        subprocess.run(command, capture_output=True, timeout=_MEDIUM_TIMEOUT)
        _mark("ضغط متوسط", encode_started)
    except Exception as error:  # noqa: BLE001 - الضغط عمره ما يوقف التسليم
        out.unlink(missing_ok=True)
        log.info("نسخة متوسطة فشلت (%s): %s", type(error).__name__, error)
        return item
    if not out.is_file() or out.stat().st_size == 0:
        out.unlink(missing_ok=True)
        return item
    if out.stat().st_size >= item.size:
        # الضغط كبّر الملف (فيديو أصلي صغير أصلًا): الأصل أحسن.
        out.unlink(missing_ok=True)
        return item
    if not getattr(settings, "keep_files", False):
        item.path.unlink(missing_ok=True)
    # الأبعاد الحقيقية للنسخة المضغوطة: زرار «دقة أعلى» بيقارن بيها، فلازم تكون صح.
    out_w, out_h = _probe_dims(out)
    return Item(path=out, kind="video", title=item.title, platform=item.platform,
                size=out.stat().st_size, width=out_w, height=out_h,
                duration=seconds, note=item.note, highest=False)


def _cap_total(items: list[Item], settings) -> list[Item]:
    """سقف بايتات لكل طلب.

    لينك واحد بيرجّع ألبوم عشر صور مش معناه إننا ننزّل ونرفع أي حجم. بنسيب الملفات
    بالترتيب لحد السقف، والباقي بيتشال من القرص، والمستخدم بيعرف إننا وقفنا وليه.
    """
    cap = int(getattr(settings, "max_total_bytes", 0) or 0)
    if not cap or len(items) < 2:
        return items
    kept: list[Item] = []
    total = 0
    for item in items:
        size = item.size or (item.path.stat().st_size if item.path.is_file() else 0)
        if kept and total + size > cap:
            item.path.unlink(missing_ok=True)
            continue
        kept.append(item)
        total += size
    if len(kept) < len(items):
        note = (f"وقفت عند {len(kept)} من {len(items)} ملف ({_mb(total)} ميجا) "
                f"لأن الطلب كله بيعدي سقف {_mb(cap)} ميجا في المرة")
        first = kept[0]
        first.note = (first.note + " — " + note) if first.note else note
    return kept


def _explain(error: Exception | None, platform: Platform | None, url: str, settings,
             page_read: bool = False, status: int | None = None) -> MediaError:
    """رسالة العميل: سبب حقيقي واحد من تلاتة، مش "مش عارف".

    • فشل مؤقت (شبكة، مهلة، 429، 5xx) => «مش قادر أوصل دلوقتي، جرّب تاني».
    • رفض صريح من المنصة (403) => الموقع بيمنع السيرفر.
    • الموقع طلب تسجيل دخول => المحتوى مش متاح من غير حساب.
    • منصة مش مدعومة، أو صفحة اتقرت ومفيش فيها ميديا => «اللينك مش مدعوم».
    • «مفيهوش فيديو» بتتقال بس لما المستخرج نفسه (yt-dlp) يقرا الصفحة ويقول إن
      مفيهاش فيديو — يعني إحنا متأكدين، مش بنخمّن.
    النص الحقيقي من المنصة بيتسجل في اللوج، مش بيتقال للعميل.
    """
    text = str(error or "")
    low = text.lower()
    # نفس نص "الملف نزل ناقص" وزرار المحاولة اللي على المسار المباشر: السبب واحد،
    # فمش منطقي إن العميل يشوف "مش عارف أنزّل" من غير زرار على مسار yt-dlp.
    if any(mark in low for mark in ("incompleteread", "incomplete read", "content too short")):
        return MediaError(MESSAGES["truncated"], text, retry=True)
    # كود الرد بيقول السبب الحقيقي قبل أي تخمين من نص الخطأ.
    if drive_id(url) and (status in (401, 403) or _needs_login(error)):
        return MediaError(MESSAGES["gdrive_private"], text)
    if status == 401:
        return MediaError(MESSAGES["login"], text)
    # 429 و5xx: السيرفر مشغول/بيرفض الطلب دلوقتي، مش اللينك غلط. زرار المحاولة بيفيد.
    if status == 429 or (status is not None and status >= 500):
        return MediaError(MESSAGES["temporary"], text, retry=True)
    if status == 403:
        return MediaError(MESSAGES["blocked"], text)
    if status in (404, 410):
        return MediaError(MESSAGES["not_found"], text)
    if _is_network(error):
        return MediaError(MESSAGES["temporary"], text, retry=True)
    if _needs_login(error):
        key = str(getattr(platform, "key", "") or "")
        if "youtube" in key or "youtube.com" in str(url) or "youtu.be" in str(url):
            return MediaError(MESSAGES["youtube_blocked"], text)
        return MediaError(MESSAGES["login"], text)
    key = str(getattr(platform, "key", "") or "")
    if _no_video_formats(error) and key in UNRELIABLE_NO_MEDIA:
        # المستخرج قال «مفيش صيغ» على منصة بننزّل منها فعلًا: ده مش دليل إن اللينك
        # مفيهوش فيديو. بنقول اللي نعرفه: مش قادرين نوصله دلوقتي، وفيه محاولة.
        return MediaError(MESSAGES["temporary"], text, retry=True)
    if _no_video_formats(error):
        # المستخرج قرا الصفحة بنفسه وقال إن مفيهاش فيديو: ده دليل كافي.
        return MediaError(MESSAGES["no_media_page"], text, retry=True)
    if page_read:
        # الصفحة اتقرت عندنا ومالقيناش ميديا، وده مش دليل إن مفيش فيديو (صفحات كتير
        # بتحمّل الفيديو بجافاسكريبت). لو المنصة معروفة ومدعومة، «مش مدعوم» ادعاء غلط
        # وبيتناقض مع نفس الرسالة اللي بتقترح المنصة دي (حصل مع لينك تيك توك) =>
        # نقول الحقيقة: مش قادرين نوصله دلوقتي، وفيه زرار محاولة.
        # «مش مدعوم» تفضل للينك المجهول بس — كل منصة معروفة عندنا مدعومة.
        if platform is not None and key and key != "generic":
            return MediaError(MESSAGES["temporary"], text, retry=True)
        return MediaError(MESSAGES["unsupported_platform"], text)
    return MediaError(MESSAGES["unknown"], text, retry=True)


# --------------------------------------------------------------------------- تنظيف
def cleanup(settings, older_than_seconds: int = 3600, all_jobs: bool = False) -> None:
    """بيمسح الملفات القديمة، ومجلدات job-* اللي بقالها أكتر من المهلة.

    كان بيمسح job-* بلا شرط عمر، واللوب بينده cleanup بعد كل دفعة تحديثات — يعني
    كان بيمسح مجلد التنزيل الشغال من تحته (وأي رسالة جديدة من أي مستخدم بتمسح
    تنزيلات الكل فورًا). دلوقتي العمر شرط، و`all_jobs=True` في بداية التشغيل بس:
    ساعتها مفيش تنزيل شغال أصلًا، وأي job-* قديم من رن اتقتل بيتشال.
    """
    work = settings.work_dir
    now = time.time()
    for entry in list(work.glob("job-*")):
        try:
            if not all_jobs:
                try:
                    if now - entry.stat().st_mtime <= older_than_seconds:
                        continue   # التنزيل ده شغال دلوقتي — إيدك بعيد
                except OSError:
                    continue
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink(missing_ok=True)
        except OSError:
            continue
    for path in work.glob("*"):
        try:
            if path.name == "keep":
                continue
            if path.is_file() and now - path.stat().st_mtime > older_than_seconds:
                path.unlink(missing_ok=True)
        except OSError:
            continue
