#!/usr/bin/env python3
"""لستة المستخدمين اللي استخدموا البوت، محفوظة في الستور الخاص.

السبب: البوت بيقوم على رن جديد كل ~٦ ساعات، وWORK_DIR بيتفضل من الأول كل مرة،
فلستة في ملف محلي مش هتعيش. الستور (research-bot-store) هو المكان الوحيد اللي بيفضل
بين الرنات — نفس الطريق اللي record_start.py بيسجّل بيه.

القاعدة: عمرها ما توقف البوت. أي فشل في الستور = تحذير في اللوج وملف محلي بديل.
"""
from __future__ import annotations

import base64
import json
import os
import random
import secrets
import threading
import time
import urllib.request
from pathlib import Path

import store_write

PATH = "state/video-bot-users.json"

# ---------------------------------------------------------------- النقط
# محمد عايز الوصول لـ١٠٠٠ نقطة (١٠٠٠ جنيه) عند ٥٠-٦٠ شخص مؤهل، متوسط ~٥٥.
# محاكاة ٢٠ ألف حالة على القاعدة اللي تحت (نسبة من الباقي + إقفال لما الباقي يقل عن ٣٠):
# ٥.٩٪-٦.٩٪ طلعت متوسط ٥٤.٩، وسيط ٥٥، المدى ٥٣-٥٧، فأول إحالة ٥٩-٦٩ نقطة.
POINT_GOAL = 1000
POINT_PCT = (0.059, 0.069)   # نسبة عشوائية من الباقي مع كل إحالة مؤهلة
POINT_MIN_REST = 30          # الباقي الأقل من كده بيتاخد كله وبيقفل الهدف
RNG = random.Random()
FLUSH_EVERY = 300.0      # ثانية: مش بنكتب في الستور مع كل رسالة

_LOCK = threading.Lock()
_USERS: dict[int, dict] = {}
_LAST_FLUSH = 0.0


def _token() -> str:
    return (os.environ.get("STORE_TOKEN") or "").strip()


def _repo() -> str:
    return (os.environ.get("STORE_REPO") or "myali-research-bot/research-bot-store").strip()


def _call(method: str, data: dict | None = None) -> dict:
    url = "https://api.github.com/repos/%s/contents/%s" % (_repo(), PATH)
    request = urllib.request.Request(
        url, method=method,
        data=json.dumps(data).encode() if data else None,
        headers={"Authorization": "Bearer " + _token(),
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def _fresh_sha() -> str | None:
    """الـsha الحالي للملف (بعد 409 حد تاني كتبه). None لو القراءة نفسها فشلت."""
    try:
        return _call("GET").get("sha")
    except Exception:  # noqa: BLE001
        return None


def _fresh_platform_sha() -> str | None:
    try:
        return _platform_call("GET").get("sha")
    except Exception:  # noqa: BLE001
        return None


def _cache_path(settings) -> Path:
    return Path(getattr(settings, "work_dir", ".")) / "users.json"


def _read_cache(settings) -> dict[int, dict]:
    try:
        raw = json.loads(_cache_path(settings).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - أول مرة أو ملف بايظ
        return {}
    out: dict[int, dict] = {}
    for key, value in (raw or {}).items():
        try:
            out[int(key)] = dict(value or {})
        except (TypeError, ValueError):
            continue
    return out


def _write_cache(settings, users: dict[int, dict]) -> None:
    try:
        path = _cache_path(settings)
        path.parent.mkdir(parents=True, exist_ok=True)
        # اسم مؤقت فريد لكل خيط: ٨ عمال بيكتبوا في نفس اللحظة، وملف مؤقت واحد بيتخانق.
        tmp = path.with_suffix(".%d.%d.tmp" % (os.getpid(), threading.get_ident()))
        tmp.write_text(json.dumps({str(k): v for k, v in users.items()},
                                  ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except Exception:  # noqa: BLE001
        pass


def load(settings) -> dict[int, dict]:
    """الستور الأول، وبعده الكاش المحلي: أي مستخدم شافه أي رن بيرجع في اللستة."""
    users = _read_cache(settings)
    if _token():
        try:
            data = _call("GET")
            remote = json.loads(base64.b64decode(data.get("content") or "").decode("utf-8"))
            for key, value in (remote or {}).items():
                try:
                    users.setdefault(int(key), dict(value or {}))
                except (TypeError, ValueError):
                    continue
        except Exception as error:  # noqa: BLE001 - الستور مش موجود أول مرة
            print("users_store: قراءة الستور فشلت (%s) — الكاش المحلي بس" % error, flush=True)
    with _LOCK:
        _USERS.update(users)
    _write_cache(settings, _USERS)
    return dict(_USERS)


def remember(settings, user_id, name: str = "", username: str = "") -> bool:
    """بيسجّل المستخدم أول ما يتكلم، ويرجع True لو ده أول مرة.

    مفيش أي بيانات تانية غير اللي تليجرام بيبعتها.
    """
    if not user_id:
        return False
    with _LOCK:
        is_new = int(user_id) not in _USERS
        entry = _USERS.setdefault(int(user_id), {})
        if name:
            entry["name"] = name
        if username:
            entry["username"] = username
        now = int(time.time())
        entry.setdefault("first", now)      # أول استخدام
        entry["last"] = now                 # آخر استخدام
        entry["seen"] = now
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)
    return is_new


def note_download(settings, user_id) -> None:
    """بيسجّل تنزيل: الوقت بس — مفيش محتوى ولا لينكات ولا أسماء ملفات."""
    if not user_id:
        return
    now = time.time()
    with _LOCK:
        entry = _USERS.setdefault(int(user_id), {})
        stamps = [t for t in (entry.get("recent") or []) if now - t < 86400]
        stamps.append(now)
        entry["recent"] = stamps[-60:]      # كفاية على حد اليوم، مش سجل دايم
        entry["downloads"] = int(entry.get("downloads") or 0) + 1
        entry["last"] = int(now)
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)


def note_bytes(settings, user_id, megabytes: float) -> None:
    """بيسجّل ميجا التنزيل: (وقت، ميجا) بس — مفيش اسم ملف ولا لينك ولا محتوى."""
    if not user_id or megabytes <= 0:
        return
    now = time.time()
    with _LOCK:
        entry = _USERS.setdefault(int(user_id), {})
        rows = [r for r in (entry.get("bytes") or [])
                if isinstance(r, list) and len(r) == 2 and now - r[0] < 86400]
        rows.append([now, round(float(megabytes), 2)])
        entry["bytes"] = rows[-200:]
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)


def bytes_today(user_id) -> tuple[float, float]:
    """(مجموع الميجا في آخر ٢٤ ساعة، ثواني لحد ما أقدم تنزيل يخرج من النافذة)."""
    now = time.time()
    with _LOCK:
        raw = list((_USERS.get(int(user_id)) or {}).get("bytes") or [])
    rows = [r for r in raw if isinstance(r, list) and len(r) == 2 and now - r[0] < 86400]
    total = sum(float(r[1]) for r in rows)
    back = 86400 - (now - min(r[0] for r in rows)) if rows else 0.0
    return total, back


def window(user_id) -> tuple[int, int, dict]:
    """(عدد آخر ساعة، عدد آخر ٢٤ ساعة، ثواني لحد ما أقدم طلب يخرج من النافذة)."""
    now = time.time()
    with _LOCK:
        raw = list((_USERS.get(int(user_id)) or {}).get("recent") or [])
    stamps = [t for t in raw if now - t < 86400]
    hour = [t for t in stamps if now - t < 3600]
    back = {"hour": 0.0, "day": 0.0}
    if hour:
        back["hour"] = 3600 - (now - min(hour))
    if stamps:
        back["day"] = 86400 - (now - min(stamps))
    return len(hour), len(stamps), back


def note_report(settings, user_id) -> None:
    """بيسجّل بلاغ: الوقت بس، عشان سقف البلاغات اليومي."""
    if not user_id:
        return
    now = time.time()
    with _LOCK:
        entry = _USERS.setdefault(int(user_id), {})
        stamps = [t for t in (entry.get("reports") or []) if now - t < 86400]
        stamps.append(now)
        entry["reports"] = stamps[-50:]
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)


def reports_window(user_id) -> tuple[int, float]:
    """(عدد بلاغات آخر ٢٤ ساعة، ثواني لحد ما أقدم واحد يخرج من النافذة)."""
    now = time.time()
    with _LOCK:
        raw = list((_USERS.get(int(user_id)) or {}).get("reports") or [])
    stamps = [t for t in raw if now - t < 86400]
    back = 86400 - (now - min(stamps)) if stamps else 0.0
    return len(stamps), back


def stats(user_id) -> dict:
    with _LOCK:
        entry = dict(_USERS.get(int(user_id)) or {})
    return {key: entry.get(key) for key in ("first", "last", "downloads")}


def all_ids() -> list[int]:
    with _LOCK:
        return sorted(_USERS)


def count() -> int:
    with _LOCK:
        return len(_USERS)


def flush(settings, force: bool = False) -> bool:
    """كتابة اللستة في الستور، مش أكتر من مرة كل ٥ دقايق (أو force عند القفلة)."""
    global _LAST_FLUSH
    if not _token():
        return False
    now = time.time()
    with _LOCK:
        if not force and now - _LAST_FLUSH < FLUSH_EVERY:
            return False
        snapshot = dict(_USERS)
    payload = {str(k): v for k, v in snapshot.items()}
    body = {"message": "video-bot users (%d)" % len(payload),
            "content": base64.b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode()}
    try:
        body["sha"] = _call("GET").get("sha")
    except Exception:  # noqa: BLE001 - أول مرة
        pass
    ok, error = store_write.put_with_retry(
        _call, body, refresh_sha=_fresh_sha,
        on_error=lambda attempt, attempts, err: print(
            "users_store: محاولة %d من %d فشلت: %s" % (attempt, attempts, err), flush=True))
    if not ok:
        # فشل نهائي: اللستة مش محفوظة في الستور، وده لازم يبان مش يتوه.
        print("users_store: الكتابة في الستور فشلت بعد كل المحاولات: %s — "
              "اللستة المحفوظة في الستور ممكن تكون قديمة" % error, flush=True)
        return False
    _LAST_FLUSH = now
    return True


# ------------------------------------------------------------------- المنصات
# عدّاد المنصات: بيتزوّد مرة واحدة مع كل تنزيل ناجح. في ملف لوحده لأن مفاتيح لستة
# المستخدمين أرقام حسابات بس، وأي مفتاح تاني فيها بيكسر القراءة.
PLATFORMS_PATH = "state/video-bot-platforms.json"
_PLATFORMS: dict[str, int] = {}
_PLATFORMS_LOADED = False
_PLATFORMS_LOCK = threading.Lock()


def _platform_call(method: str, data: dict | None = None) -> dict:
    url = "https://api.github.com/repos/%s/contents/%s" % (_repo(), PLATFORMS_PATH)
    request = urllib.request.Request(
        url, method=method,
        data=json.dumps(data).encode() if data else None,
        headers={"Authorization": "Bearer " + _token(),
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def platforms(settings=None) -> dict[str, int]:
    """عدّاد التنزيلات لكل منصة. أول قراءة بتيجي من الستور، وبعدها من الذاكرة."""
    global _PLATFORMS_LOADED
    if _PLATFORMS_LOADED:
        return dict(_PLATFORMS)
    if _token():
        try:
            data = _platform_call("GET")
            raw = json.loads(base64.b64decode(data.get("content") or "").decode("utf-8"))
            for key, value in (raw or {}).items():
                try:
                    _PLATFORMS[str(key)] = int(value or 0)
                except (TypeError, ValueError):
                    continue
        except Exception as error:  # noqa: BLE001 - أول مرة أو الستور وقع
            print("users_store: قراءة عدّاد المنصات فشلت (%s)" % error, flush=True)
    _PLATFORMS_LOADED = True
    return dict(_PLATFORMS)


def flush_platforms(settings) -> bool:
    if not _token():
        return False
    with _PLATFORMS_LOCK:
        snapshot = dict(_PLATFORMS)
    body = {"message": "video bot platforms (%d)" % len(snapshot),
            "content": base64.b64encode(json.dumps(snapshot, ensure_ascii=False).encode()).decode()}
    try:
        body["sha"] = _platform_call("GET").get("sha")
    except Exception:  # noqa: BLE001 - أول مرة
        pass
    ok, error = store_write.put_with_retry(
        _platform_call, body, refresh_sha=_fresh_platform_sha,
        on_error=lambda attempt, attempts, err: print(
            "users_store: محاولة %d من %d لكتابة عدّاد المنصات فشلت: %s"
            % (attempt, attempts, err), flush=True))
    if not ok:
        print("users_store: كتابة عدّاد المنصات فشلت بعد كل المحاولات: %s" % error, flush=True)
        return False
    return True


def note_platform(settings, key: str) -> None:
    """تنزيل ناجح من منصة: زوّد عدّادها واكتبه في الستور فورًا."""
    key = (key or "").strip().lower()
    if not key:
        return
    platforms(settings)
    with _PLATFORMS_LOCK:
        _PLATFORMS[key] = int(_PLATFORMS.get(key, 0)) + 1
    flush_platforms(settings)


def top_platform(settings=None) -> tuple[str, int]:
    """أكتر منصة اتنزّل منها: (الاسم، العدد)، أو ("", 0) لو لسه مفيش تنزيل."""
    rows = platforms(settings)
    if not rows:
        return "", 0
    key = max(rows, key=lambda k: (rows[k], k))
    return key, int(rows[key])


# --------------------------------------------------------------------- الإحالات
# محمد عايز مكافأة على المشاركة، والشرط إننا مانكافئش على «المشاركة» نفسها (تليجرام
# مابيبعتش للبوت عدّاد مشاركات، فالحسابات الوهمية بتاخدها ببلاش)، نكافئ على حسابات
# جداد دخلوا من لينك حد واستخدموا البوت فعلًا. الطبقة دي مخفية: مفيش زرار ولا بث،
# والأرقام بتتقرا من أمر /ref بس.

def note_ref(settings, user_id, referrer_id) -> bool:
    """بيربط حساب جديد بصاحب لينك واحد. True لو الربط اتحفظ.

    الشروط كلها بتمنع الغش بأبسط شكل:
      - صاحب اللينك لازم يكون في الستور قبل كده.
      - الحساب ميتحسبش لنفسه.
      - حساب واحد لصاحب لينك واحد، وأول واحد يفوز (مفيش تبديل بعد كده).
    """
    if not user_id or not referrer_id:
        return False
    uid, rid = int(user_id), int(referrer_id)
    if uid == rid:
        return False
    now = int(time.time())
    with _LOCK:
        if rid not in _USERS:
            return False
        entry = _USERS.setdefault(uid, {})
        if entry.get("ref"):
            return False
        entry["ref"] = rid
        entry["ref_ts"] = now
        owner = _USERS.setdefault(rid, {})
        owner["refs_new"] = int(owner.get("refs_new") or 0) + 1
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)
    return True


def _points_award(remaining: int) -> int:
    """نقط الإحالة: نسبة عشوائية من الباقي، والباقي الصغير بيتاخد كله فيقفل الهدف.

    تحت الهدف: النقط دايمًا min(محسوب، الباقي) عشان أول دورة تقفل على ١٠٠٠ بالظبط.
    بعد الهدف (قرار محمد ١٠ ديسمبر): النقط بتكمل تزيد بنفس نسبة الإحالة من الهدف،
    وكل نقطة = جنيه، فالمبلغ بيكبر مع النقط.
    """
    remaining = int(remaining)
    if remaining <= 0:
        return max(1, int(round(POINT_GOAL * RNG.uniform(POINT_PCT[0], POINT_PCT[1]))))
    if remaining < POINT_MIN_REST:
        return remaining
    points = int(round(remaining * RNG.uniform(POINT_PCT[0], POINT_PCT[1])))
    return max(1, min(points, remaining))


def note_ref_qualified(settings, user_id) -> int:
    """أول تنزيل ناجح لحساب جاي من لينك: الإحالة بتتأهل لصاحب اللينك مرة واحدة بس.

    النقط بتتحسب هنا مرة واحدة وبتتخزن مع الإحالة (وقت + عدد نقط). ممنوع تتحسب تاني
    لما حد يفتح /ref: العدد اللي المستخدم شافه لازم يفضل هو هو.
    """
    if not user_id:
        return 0
    uid = int(user_id)
    now = int(time.time())
    with _LOCK:
        entry = _USERS.get(uid) or {}
        rid = entry.get("ref")
        if not rid or entry.get("ref_ok"):
            return 0
        entry["ref_ok"] = now
        owner = _USERS.setdefault(int(rid), {})
        owner["refs_ok"] = int(owner.get("refs_ok") or 0) + 1
        points = _points_award(POINT_GOAL - int(owner.get("pts") or 0))
        owner["pts"] = int(owner.get("pts") or 0) + points
        log_rows = [r for r in (owner.get("ref_log") or []) if isinstance(r, list)]
        log_rows.append([now, points])
        owner["ref_log"] = log_rows[-50:]
        owner.setdefault("ref_first_ts", now)
        owner["ref_last_ts"] = now
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)
    return points


def request_payout(settings, user_id, wallet: str, share: str = "", method: str = "vcash"):
    """طلب سحب واحد بس في نفس الوقت. بيرجع توكن الطلب، أو None لو مش مسموح.

    مفيش أي تحويل تلقائي: الطلب بيقف «مستني» لحد ما صاحب البوت يوافق أو يرفض.
    """
    if not user_id:
        return None
    uid = int(user_id)
    now = int(time.time())
    with _LOCK:
        entry = _USERS.get(uid) or {}
        # طلب واحد بس في الدورة: معلّق أو موافق عليه ولسه ما اتحولش. من غير كده
        # طلب جديد كان بيمسح الطلب الموافق عليه والتوكن بتاعه.
        if (entry.get("payout") or {}).get("state") in ("pending", "approved"):
            return None
        points = int(entry.get("pts") or 0)
        if points < POINT_GOAL:
            return None
        req_token = secrets.token_hex(4)
        entry["payout"] = {"id": req_token, "ts": now, "wallet": wallet,
                           "method": (method or "vcash").strip(),
                           "share": (share or "").strip(), "pts": points, "state": "pending"}
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)
    return req_token


def payout_get(user_id) -> dict:
    with _LOCK:
        return dict((_USERS.get(int(user_id)) or {}).get("payout") or {})


def payout_find(req_token: str):
    """صاحب الطلب من التوكن: المالك بيرد على الطلب من غير ما يشوف رقم حساب."""
    req_token = (req_token or "").strip()
    if not req_token:
        return None
    with _LOCK:
        for uid, entry in _USERS.items():
            if (entry.get("payout") or {}).get("id") == req_token:
                return int(uid)
    return None


def payout_close(settings, user_id, state: str, reset: bool = False,
                 allow_from: tuple = ("pending",)) -> bool:
    """يغيّر حالة الطلب: موافقة، مدفوع، أو مرفوض.

    النقط بتتصفّر بس مع state="paid" (القبض الفعلي)، مش مع الموافقة. allow_from
    بيحدد الحالات اللي ينفع نتحرك منها.
    """
    if not user_id:
        return False
    uid = int(user_id)
    now = int(time.time())
    with _LOCK:
        entry = _USERS.get(uid)
        if not entry:
            return False
        payout = dict(entry.get("payout") or {})
        if payout.get("state") not in tuple(allow_from):
            return False
        payout["state"] = state
        payout["closed_ts"] = now
        entry["payout"] = payout
        if state == "paid" and reset:
            # بيتخصم المبلغ اللي اتحوّل بس: أي نقط كسبها بعد الطلب بتفضل معاه.
            entry["pts"] = max(0, int(entry.get("pts") or 0) - int(payout.get("pts") or 0))
            entry["cycle"] = int(entry.get("cycle") or 0) + 1
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)
    return True


def profile(user_id) -> dict:
    """الاسم واليوزرنيم وتواريخ النشاط: لرسالة المالك بس، مش للعرض العام."""
    with _LOCK:
        entry = dict(_USERS.get(int(user_id)) or {})
    return {"name": entry.get("name") or "",
            "username": entry.get("username") or "",
            "first": entry.get("first"),
            "last": entry.get("last")}


def ref_stats(user_id) -> dict:
    """أرقام الإحالة اللي المستخدم بيشوفها: النقط، المؤهلين، وآخر ٥ إحالات."""
    with _LOCK:
        entry = dict(_USERS.get(int(user_id)) or {})
    rows = [list(r) for r in (entry.get("ref_log") or [])
            if isinstance(r, list) and len(r) == 2]
    return {"new": int(entry.get("refs_new") or 0),
            "ok": int(entry.get("refs_ok") or 0),
            "pts": int(entry.get("pts") or 0),
            "goal": POINT_GOAL,
            "log": rows[-5:],
            "first_ts": entry.get("ref_first_ts"),
            "last_ts": entry.get("ref_last_ts"),
            "referred": bool(entry.get("ref"))}
