"""مصادر استخراج عامة: بترجع لينك mp4 مباشر لما yt-dlp يفشل.

تيك توك بترفض طلب الصفحة من سيرفرات كتير، وده مش عايز أي ملف دخول. فبنجيب اللينك
المباشر من tikwm.com (مجاني، من غير مفتاح) والبوت بينزّل الملف بنفسه من الـCDN.

ملحوظة: اللينك بيتبعت للخدمة دي، وهي بتشوف الفيديو العام وبس.
"""
from __future__ import annotations

import json
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
TIKWM_API = "https://www.tikwm.com/api/?url=%s"
API_TIMEOUT = 25


def _get_json(url: str) -> dict:
    request = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=API_TIMEOUT) as response:
        raw = response.read(4 * 1024 * 1024)
    data = json.loads(raw.decode("utf-8", "replace"))
    return data if isinstance(data, dict) else {}


def _text(value) -> str:
    return str(value or "").strip()


def tiktok(url: str) -> dict | None:
    """لينك mp4 مباشر لفيديو تيك توك عام: hdplay الأول، وبعده play، وآخر حل wmplay (بواترمارك)."""
    data = _get_json(TIKWM_API % urllib.parse.quote(url, safe=""))
    if data.get("code") != 0:
        return None
    info = data.get("data")
    if not isinstance(info, dict):
        return None
    for key, watermark in (("hdplay", False), ("play", False), ("wmplay", True)):
        link = _text(info.get(key))
        if link.startswith("http"):
            hd = key == "hdplay"
            return {
                "link": link,
                "title": _text(info.get("title")),
                "duration": info.get("duration"),
                "size": (info.get("hd_size") if hd else None) or info.get("size"),
                "watermark": watermark,
                # مفتاح hd ناقص كان بيخلّي كل نسخة "مش أعلى جودة"، فالزرار يعيد نفس الملف.
                "hd": hd,
            }
    return None


def lookup(url: str, platform) -> dict | None:
    """بيدوّر على لينك مباشر حسب المنصة. بيرجع None لو مفيش مصدر متاح أو الخدمة فشلت."""
    if getattr(platform, "key", "") == "tiktok":
        return tiktok(url)
    return None
