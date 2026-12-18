"""التعرف على المنصة من اللينك، ولمّ اللينك من نص الرسالة."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

URL_RE = re.compile(r"https?://[^\s<>\"'،]+", re.I)
# لينك من غير https:// زي "tiktok.com/@x/video/123"
BARE_RE = re.compile(r"(?<![\w./@])((?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\"'،]*)?)", re.I)
TRAILING = ").,،;:!?»\"'"


@dataclass(frozen=True)
class Platform:
    key: str
    name_ar: str
    hosts: tuple[str, ...] = ()
    fuzzy: tuple[str, ...] = ()
    html_fallback: bool = False
    # الاستخراج (yt-dlp) بيفشل على المنصات دي من سيرفر البوت (حجب/لوجن)، فإعادة
    # المحاولات بتضيع ثواني قبل ما نروح لمسار الصفحة اللي بينجح. بنحاول مرة واحدة.
    fast_fail: bool = False


PLATFORMS: tuple[Platform, ...] = (
    Platform(
        "youtube", "يوتيوب",
        hosts=("youtube.com", "youtu.be", "youtube-nocookie.com"),
    ),
    Platform(
        "tiktok", "تيك توك",
        hosts=("tiktok.com",),
    ),
    Platform(
        "instagram", "انستجرام",
        hosts=("instagram.com", "instagr.am"),
        fast_fail=True,
    ),
    Platform(
        "facebook", "فيسبوك",
        hosts=("facebook.com", "fb.watch", "fb.com", "fb.me"),
        fast_fail=True,
    ),
    Platform("x", "إكس (تويتر)", hosts=("x.com", "twitter.com", "t.co"), html_fallback=True),
    Platform(
        "reddit", "ريديت",
        hosts=("reddit.com", "redd.it"),
    ),
    Platform(
        "threads", "ثريدز",
        hosts=("threads.net", "threads.com"),
        html_fallback=True,
    ),
    Platform(
        "snapchat", "سناب شات",
        hosts=("snapchat.com",),
        html_fallback=True,
    ),
    Platform("pinterest", "بنترست", hosts=("pin.it",), fuzzy=("pinterest.",), html_fallback=True),
    Platform("linkedin", "لينكدإن", hosts=("linkedin.com", "lnkd.in"), html_fallback=True),
    Platform("tumblr", "تمبلر", hosts=("tumblr.com",), html_fallback=True),
    Platform("vimeo", "فيميو", hosts=("vimeo.com",), html_fallback=True),
    # درايف ملفات مش صفحات فيديو: المنصة بتتعرف عشان الرسالة تقول السبب الحقيقي،
    # والتنزيل ليه مسار خاص (_drive_items) لأن yt-dlp مفيهوش مستخرج لدرايف.
    Platform(
        "gdrive", "جوجل درايف",
        hosts=("drive.google.com", "drive.usercontent.google.com"),
    ),
)

GENERIC = Platform("generic", "الموقع ده", html_fallback=True)


def detect(url: str) -> Platform:
    """بيرجع المنصة من اللينك، أو GENERIC لو مش معروفة."""
    host = (urlsplit(url).hostname or "").lower().strip(".")
    if host.startswith("www."):
        host = host[4:]
    for platform in PLATFORMS:
        for known in platform.hosts:
            if host == known or host.endswith("." + known):
                return platform
        for part in platform.fuzzy:
            if part in host:
                return platform
    return GENERIC


def _known_host(host: str) -> bool:
    return any(
        host == known or host.endswith("." + known)
        for platform in PLATFORMS
        for known in platform.hosts
    )


def extract_url(text: str) -> str | None:
    """أول لينك في الرسالة، بـ https:// لو ناقصة."""
    match = URL_RE.search(text or "")
    if match:
        return match.group(0).rstrip(TRAILING)
    match = BARE_RE.search(text or "")
    if match:
        candidate = match.group(1).rstrip(TRAILING)
        host = candidate.split("/")[0].lower()
        if _known_host(host) or (host.count(".") >= 1 and not host.endswith((".py", ".md", ".txt", ".json"))):
            return "https://" + candidate
    return None
