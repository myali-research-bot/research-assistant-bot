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
    cookie_hint: str = ""
    html_fallback: bool = False


PLATFORMS: tuple[Platform, ...] = (
    Platform(
        "youtube", "يوتيوب",
        hosts=("youtube.com", "youtu.be", "youtube-nocookie.com"),
        cookie_hint="يوتيوب بقى بيطلب تأكيد إنك مش بوت من سيرفرات كتير. الحل ملف كوكيز من متصفحك (الطريقة في README).",
    ),
    Platform(
        "tiktok", "تيك توك",
        hosts=("tiktok.com",),
        cookie_hint="تيك توك بيحجب سيرفرات كتير. ملف كوكيز بيحل المشكلة، ولو فضلت جرّب من شبكة تانية.",
    ),
    Platform(
        "instagram", "انستجرام",
        hosts=("instagram.com", "instagr.am"),
        cookie_hint="انستجرام بيمنع معظم المحتوى من غير تسجيل دخول. لازم ملف كوكيز من حسابك.",
    ),
    Platform(
        "facebook", "فيسبوك",
        hosts=("facebook.com", "fb.watch", "fb.com", "fb.me"),
        cookie_hint="الفيديوهات العامة بتشتغل، لكن فيديوهات الأصدقاء والخاصة بتحتاج ملف كوكيز من حسابك.",
    ),
    Platform("x", "إكس (تويتر)", hosts=("x.com", "twitter.com", "t.co"), html_fallback=True),
    Platform(
        "reddit", "ريديت",
        hosts=("reddit.com", "redd.it"),
        cookie_hint="ريديت بيطلب تسجيل دخول لسيرفرات كتير. ملف كوكيز بيحل المشكلة.",
    ),
    Platform(
        "threads", "ثريدز",
        hosts=("threads.net", "threads.com"),
        cookie_hint="ثريدز مش مدعوم في مكتبة التنزيل. البوت بيحاول يقرا الفيديو من الصفحة نفسها؛ لو فشل جرّب لينك «مشاركة» من التطبيق.",
        html_fallback=True,
    ),
    Platform(
        "snapchat", "سناب شات",
        hosts=("snapchat.com",),
        cookie_hint="سناب شات بيمنع التحميل من غير تسجيل دخول في أغلب الحالات.",
        html_fallback=True,
    ),
    Platform("pinterest", "بنترست", hosts=("pin.it",), fuzzy=("pinterest.",), html_fallback=True),
    Platform("linkedin", "لينكدإن", hosts=("linkedin.com", "lnkd.in"), html_fallback=True),
    Platform("tumblr", "تمبلر", hosts=("tumblr.com",), html_fallback=True),
    Platform("vimeo", "فيميو", hosts=("vimeo.com",), html_fallback=True),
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
