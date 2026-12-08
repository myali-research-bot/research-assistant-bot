# -*- coding: utf-8 -*-
"""خدمة تحميل الفيديو/الصور/الصوت جوه البوت الأكاديمي — لصاحب الحساب بس.

المنطق كله في `video_bot/` (نفس الكود اللي اتجرب هناك)، والملف ده بس بيوصّله بالبوت الأكاديمي:
بينزّل بأعلى جودة تحت حد تيليجرام الرسمي، وبيبعت الناتج بنوعه.

مفيش قص ولا ضغط: الملف أكبر من الحد => رسالة واحدة فيها الحجم بالظبط، وخلاص.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

ROOT = os.path.dirname(os.path.abspath(__file__))
_VB = os.path.join(ROOT, "video_bot")
if _VB not in sys.path:                 # video_bot modules import each other by bare name
    sys.path.insert(0, _VB)

LIMIT_MB = 49      # حد تيليجرام العام (٥٠ ميجا، ونسيب هامش). السيرفر المحلي ليه حد أكبر، وبيتقري من الإعدادات
MAX_ITEMS = 4      # كاروسيل طويل مايزحمش الشات


class ViddlError(Exception):
    """خطأ بنشرحه للمستخدم بالعربي، مش traceback.

    detail: النص الحقيقي اللي جاي من المنصة/المكتبة، بيتسجل في اللوج عشان السبب يتقرا مش يتخمّن.
    """

    def __init__(self, user_message, detail=""):
        super().__init__(user_message)
        self.user_message = user_message
        self.detail = detail or ""


class TooBig(ViddlError):
    """الملف أكبر من حد تيليجرام: رسالة واحدة بالحجم، من غير قص ولا ضغط."""

    def __init__(self, size_bytes, limit_bytes):
        self.size = int(size_bytes or 0)
        self.limit = int(limit_bytes or 0)
        # السبب الحقيقي: السيرفر المحلي ولا تيليجرام العام. والرقم هو الحد اللي اتبعت بيه فعلًا.
        why = ("حد السيرفر المحلي" if self.limit >= 1000 * 1048576 else "حد تيليجرام الرسمي")
        super().__init__(
            "الملف حجمه %s ميجا، وده أكبر من %s (%s ميجا).\n"
            "مش بقص ولا بضغط." % (mb(self.size), why, mb(self.limit))
        )


def _limit_bytes():
    """حد الإرسال الحقيقي: 2000 ميجا مع سيرفر Bot API المحلي، و49 مع تيليجرام العام.

    نفس اللي `bot.py` بيبعت بيه، ونفس اللي `video_bot/settings.py` بيحسبه: الخدمة دي مش ليها حد لوحدها.
    """
    try:
        import settings as vs
        s = vs.load_settings(require_token=False)
        # نفس هامش bot.py في sendfile: 1900 محلي و49 عام، وأقل لو الإعدادات حدّت أكثر
        return int(min(s.max_bytes, (1900 if s.is_local else LIMIT_MB) * 1024 * 1024))
    except Exception:
        return LIMIT_MB * 1024 * 1024


def mb(num):
    return "%.1f" % ((num or 0) / 1048576.0)


def find_url(text):
    """اللينك من نص حواليه كلام، أو None لو مفيش لينك."""
    import platforms
    return platforms.extract_url(text or "")


def platform_name(url):
    """اسم المنصة اللي البوت عرفها من اللينك."""
    import platforms
    return platforms.detect(url).name_ar


def work_dir():
    d = os.path.join(tempfile.gettempdir(), "viddl")
    os.makedirs(d, exist_ok=True)
    return d


def _settings(cookie_path=None):
    import settings as vs
    base = vs.load_settings(require_token=False)     # التنزيل مش محتاج توكن
    return replace(base, work_dir=Path(work_dir()), max_bytes=_limit_bytes(),
                   max_items=MAX_ITEMS, keep_files=True,
                   cookies_file=Path(cookie_path) if cookie_path else None)


def fetch(url, mode="auto"):
    """بينزّل ويرجع العناصر الجاهزة للإرسال (path / kind / title / platform / size)."""
    try:
        import media
    except Exception:
        raise ViddlError("خدمة التحميل مش متاحة على السيرفر دلوقتي (مكتبة التنزيل ناقصة).")
    # كوكيز صاحب الحساب (لو رفعها): نسخة مؤقتة بتعيش قد التنزيل بس
    cookie_path = None
    try:
        import cookies as _ck
        cookie_path = _ck.materialize()
    except Exception:
        cookie_path = None
    try:
        items = media.download(url, _settings(cookie_path), mode=mode)
    except media.TooLarge as error:
        raise TooBig(getattr(error, "size", 0), getattr(error, "limit", _limit_bytes()))
    except media.MediaError as error:
        raise ViddlError(error.user_message or str(error),
                         getattr(error, "detail", "") or str(error))
    except Exception as error:
        raise ViddlError("مش عارف أنزّل اللينك ده، ارفع الفيديو من جهازك.", str(error))
    finally:
        if cookie_path:
            try:
                import cookies as _ck
                _ck.drop(cookie_path)
            except Exception:
                pass
    if not items:
        raise ViddlError("اللينك مفيهوش حاجة أقدر أنزلها.")
    return items


def cleanup(items=None, older_than=3600):
    """بيمسح اللي نزلناه، وأي بقايا قديمة من رن سابق."""
    for it in items or []:
        try:
            Path(it.path).unlink(missing_ok=True)
        except Exception:
            pass
    try:
        now = time.time()
        for name in os.listdir(work_dir()):
            p = os.path.join(work_dir(), name)
            try:
                if os.path.isfile(p) and now - os.path.getmtime(p) > older_than:
                    os.unlink(p)
            except Exception:
                pass
    except Exception:
        pass


_FIELDS = {"video": ("sendVideo", "video"), "photo": ("sendPhoto", "photo"), "audio": ("sendAudio", "audio")}


def send_media(api, cid, path, kind, caption="", timeout=180):
    """بيبعت الملف بنوعه (فيديو/صورة/صوت) ويرجع True لو تيليجرام قبله. False معناها: ابعته كـdocument."""
    import requests
    method, field = _FIELDS.get(kind, ("sendDocument", "document"))
    for attempt in range(3):
        try:
            with open(path, "rb") as f:
                r = requests.post("%s/%s" % (api, method),
                                  data={"chat_id": cid, "caption": (caption or "")[:1000]},
                                  files={field: f}, timeout=timeout)
            try:
                j = r.json()
            except Exception:
                j = {}
            if j.get("ok"):
                return True
            code = j.get("error_code") or r.status_code
            if code == 429:
                time.sleep(min(int((j.get("parameters") or {}).get("retry_after", 5)), 30) + 1)
                continue
            if 400 <= int(code) < 500:
                return False
        except Exception:
            pass
        time.sleep(2 * (attempt + 1))
    return False
