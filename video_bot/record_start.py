#!/usr/bin/env python3
"""بيسجّل سطر التشغيل في الستور قبل ما البوت يقوم.

السبب: لوج الرن مش مقروء وهو شغال (404)، فمفيش طريقة نعرف البوت شغال على أي API
إلا لو وقفناه — وده ممنوع وهو بيخدم عميل. الملف ده بيتكتب من نفس الخطوة اللي
بتشغّل البوت، بنفس القيم اللي البوت بياخدها (TG_API_URL)، وبيتقرا من الستور في أي وقت.

مش بيفشّل الرن: أي مشكلة هنا بتطلع تحذير وخلاص.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request

# السكربت بيتشغّل من جذر الريبو (python video_bot/record_start.py) ومن جوه video_bot
# في التستات — فالمجلد بتاعه لازم يبقى على المسار قبل استيراد الموديول اللي جنبه.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store_write  # noqa: E402

PATH = "state/video-bot-start.json"


def _owner_fp(token: str, owner: str) -> str | None:
    """بصمة صاحب البوت بنفس معادلة bot._fp — من غير التوكن مفيش بصمة خالص."""
    if not token:
        return None
    key = ("video-bot-fp:" + token).encode("utf-8")
    return hmac.new(key, owner.encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def stale_marker_line(run_id: str) -> str:
    """رسالة الفشل النهائي: تقول صريح إن السجل في الستور قديم ومش الرن الحي."""
    return ("::error::سطر التشغيل ماتسجلش في الستور بعد %d محاولات: "
            "state/video-bot-start.json لسه بيقول رن قديم، ومش الرن الحي الحقيقي (%s)"
            % (store_write.ATTEMPTS, run_id or "غير معروف"))


def main() -> int:
    store_token = (os.environ.get("STORE_TOKEN") or "").strip()
    repo = (os.environ.get("STORE_REPO") or "myali-research-bot/research-bot-store").strip()
    api = (os.environ.get("TG_API_URL") or "").strip()
    local = bool(api)
    owner = (os.environ.get("OWNER_ID") or "").strip()
    # أسماء صريحة: store_token للكتابة في الستور، bot_token لحساب البصمة بس.
    # (غلطة قبل كده: متغير اسمه token اتعاد استخدامه، فتوكن تيليجرام اتبعت لـGitHub => 401.)
    bot_token = (os.environ.get("BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    payload = {
        "head": (os.environ.get("GITHUB_SHA") or "")[:12],
        "run_id": os.environ.get("GITHUB_RUN_ID") or "",
        "api_url": api or "https://api.telegram.org",
        "local": local,
        "max_mb": 2000 if local else 50,
        "ts": int(time.time()),
        # دليل حي على إن صاحب البوت متظبط في العملية اللي بتشتغل، من غير رقمه.
        "owner_set": bool(owner),
    }
    if owner:
        # نفس معادلة bot._fp بالظبط (HMAC بمفتاح التوكن): البصمة في الملف لازم تطابق
        # البصمة اللي البوت بيطبعها في اللوج، وإلا يبان إن فيه مالكين مختلفين.
        payload["owner_fp"] = _owner_fp(bot_token, owner)
    where = "سيرفر محلي" if local else "API عام"
    if not owner:
        owner_note = "صاحب البوت مش متظبط"
    elif payload.get("owner_fp"):
        owner_note = "صاحب البوت معروف (fp=%s)" % payload["owner_fp"]
    else:
        owner_note = "صاحب البوت معروف (البصمة مش متاحة: BOT_TOKEN مش متمرر للخطوة دي)"
    # السطر ده هو الدليل: بيتطبع في اللوج كـnotice، وبيتكتب في الستور في نفس اللحظة.
    print("::notice::شغال عبر %s — %s، حد الإرسال %d ميجا · %s (head %s)" % (
        payload["api_url"], where, payload["max_mb"], owner_note, payload["head"]), flush=True)
    if not store_token:
        print("::warning::مفيش STORE_TOKEN: مفيش تسجيل في الستور", flush=True)
        return 0
    url = "https://api.github.com/repos/%s/contents/%s" % (repo, PATH)

    def call(method: str, data: dict | None = None) -> dict:
        request = urllib.request.Request(
            url, method=method,
            data=json.dumps(data).encode() if data else None,
            headers={"Authorization": "Bearer " + store_token,
                     "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response)

    try:
        sha = call("GET").get("sha")
    except Exception:  # noqa: BLE001 - أول مرة: الملف مش موجود
        sha = None
    body = {"message": "video-bot start",
            "content": base64.b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode()}
    if sha:
        body["sha"] = sha
    # الـPUT بيفشل بـ409 لو حد تاني كتب الملف بين القراءة والكتابة (رن قديم بيتلغي
    # ورن جديد بيقوم في نفس اللحظة)، وبيفشل بـ5xx لما GitHub نفسه يتعب. من غير إعادة
    # محاولة السطر بيضيع بصمت والدليل الحي يفضل على الـrun_id القديم — حصل فعلاً في
    # 48224674279 وفي 50028437938 (ستّ 500 ورا بعض الساعة 16:01Z).
    def note(attempt: int, attempts: int, error: Exception) -> None:
        reason = getattr(error, "code", None) or error
        detail = ""
        try:
            raw = error.read().decode("utf-8", "replace")[:300]
            rid = (error.headers or {}).get("x-github-request-id", "")
            detail = " · رد GitHub: %s · request-id: %s" % (raw, rid)
        except Exception:  # noqa: BLE001 - التشخيص عمره ما يوقف البوت
            pass
        print("::warning::محاولة %d من %d: تسجيل سطر التشغيل فشل: %s%s"
              % (attempt, attempts, reason, detail), flush=True)

    def fresh_sha() -> str | None:
        try:
            return call("GET").get("sha")
        except Exception:  # noqa: BLE001 - نجيب الـsha أو نحاول بالقديم
            return None

    ok, _error = store_write.put_with_retry(call, body, refresh_sha=fresh_sha, on_error=note)
    if not ok:
        print(stale_marker_line(payload["run_id"]), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
