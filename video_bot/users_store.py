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
import threading
import time
import urllib.request
from pathlib import Path

PATH = "state/video-bot-users.json"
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
        try:
            body["sha"] = _call("GET").get("sha")
        except Exception:  # noqa: BLE001 - أول مرة
            pass
        _call("PUT", body)
    except Exception as error:  # noqa: BLE001 - عمرها ما توقف البوت
        print("users_store: الكتابة في الستور فشلت: %s" % error, flush=True)
        return False
    _LAST_FLUSH = now
    return True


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


def note_ref_qualified(settings, user_id) -> bool:
    """أول تنزيل ناجح لحساب جاي من لينك: الإحالة بتتأهل لصاحب اللينك مرة واحدة بس."""
    if not user_id:
        return False
    uid = int(user_id)
    now = int(time.time())
    with _LOCK:
        entry = _USERS.get(uid) or {}
        rid = entry.get("ref")
        if not rid or entry.get("ref_ok"):
            return False
        entry["ref_ok"] = now
        owner = _USERS.setdefault(int(rid), {})
        owner["refs_ok"] = int(owner.get("refs_ok") or 0) + 1
        snapshot = dict(_USERS)
    _write_cache(settings, snapshot)
    return True


def ref_stats(user_id) -> dict:
    """أرقام الإحالة اللي المستخدم بيشوفها: دخلوا من لينكه، ومنهم كام اتأهل."""
    with _LOCK:
        entry = dict(_USERS.get(int(user_id)) or {})
    return {"new": int(entry.get("refs_new") or 0),
            "ok": int(entry.get("refs_ok") or 0),
            "referred": bool(entry.get("ref"))}
