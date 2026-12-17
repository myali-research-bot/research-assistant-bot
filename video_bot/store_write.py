#!/usr/bin/env python3
"""كتابة في الستور بإعادة محاولة محدودة.

السبب: في تسليم النوبة الساعة 16:01Z يوم 17 ديسمبر 2026 (الرن 50028437938) GitHub رجّع
HTTP 500 ست مرات على كتابة الستور. الكتابة اللي بتسجّل «مين الرن الحي» مارجعتش حاولت
تاني، فالسجل فضل بيقول رن قديم، ولستة المستخدمين (users_store) عمرها ما كان ليها
إعادة محاولة أصلًا.

القاعدة هنا:
- أخطاء السيرفر (5xx) والشبكة: بنعيد المحاولة بفاصل زمني متزايد ومحدود.
- 401/403 (توكن مرفوض): مفيش فايدة من التكرار — بنوقف فورًا ونرجّع الفشل.
- 409 (حد تاني كتب نفس الملف): بنجيب الـsha الجديد ونحاول تاني.
- آخر المحاولات: الفشل بيترجع للنداء اللي فوقه عشان يسجّله بوضوح، مش بيتبلع.
"""
from __future__ import annotations

import time

ATTEMPTS = 4
BACKOFF = (1.0, 2.0, 4.0)
NO_RETRY_STATUS = (401, 403)


def _status(error: Exception) -> int | None:
    code = getattr(error, "code", None)
    try:
        return int(code) if code is not None else None
    except (TypeError, ValueError):
        return None


def put_with_retry(call, body: dict, refresh_sha=None, attempts: int = ATTEMPTS,
                   backoff: tuple[float, ...] = BACKOFF, sleep=time.sleep,
                   on_error=None) -> tuple[bool, Exception | None]:
    """يحاول PUT على الستور لحد `attempts` مرات. بيرجع (نجح؟، آخر خطأ)."""
    attempts = max(1, int(attempts))
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            call("PUT", body)
            return True, None
        except Exception as error:  # noqa: BLE001 - عمرها ما توقف البوت
            last = error
            status = _status(error)
            if on_error is not None:
                try:
                    on_error(attempt + 1, attempts, error)
                except Exception:  # noqa: BLE001 - التسجيل عمره ما يوقف الكتابة
                    pass
            if status in NO_RETRY_STATUS:
                return False, error      # توكن مرفوض: التكرار مش هيغيّر حاجة
            if status == 409 and refresh_sha is not None:
                try:
                    fresh = refresh_sha()
                except Exception:  # noqa: BLE001 - نجيب الـsha أو نحاول بالقديم
                    fresh = None
                if fresh:
                    body["sha"] = fresh
            if attempt + 1 < attempts:
                sleep(backoff[min(attempt, len(backoff) - 1)])
    return False, last
