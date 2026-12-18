"""إعدادات البوت: كل قيمة بتيجي من متغير بيئة أو من ملف .env جانب bot.py."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# api.telegram.org بيسمح للبوت بـ50 ميجا. السيرفر المحلي (telegram-bot-api --local)
# بيسمح بـ2000 ميجا، حسب توثيق تليجرام الرسمي.
PUBLIC_UPLOAD_LIMIT_MB = 50
DEFAULT_MB_PER_DAY = 3000     # ٣ جيجا في اليوم لكل مستخدم: كفاية لاستخدام عادي، وتمنع السحب الجماعي
DEFAULT_QUEUE_WAIT = 45.0     # ثانية: المستخدم يستنى دوره بدل ما يترفض فورًا
LOCAL_UPLOAD_LIMIT_MB = 2000
DEFAULT_API_URL = "https://api.telegram.org"
BASE_DIR = Path(__file__).resolve().parent


def load_dotenv(path: Path | None = None) -> None:
    """قراءة .env بدون مكتبات خارجية. القيم اللي في البيئة بتغلب الملف."""
    path = path or (BASE_DIR / ".env")
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    token: str
    api_url: str
    is_local: bool
    max_bytes: int
    work_dir: Path
    cookies_file: Path | None
    allowed_users: frozenset[int]
    max_items: int
    keep_files: bool
    max_total_bytes: int = 0     # سقف لكل الطلب (مش للملف الواحد)
    medium_bytes: int = 1048576  # الافتراضي: نسخة متوسطة أقل من ١ ميجا (الدقة العالية بالطلب)
    owner_id: int = 0            # صاحب البوت: البلاغات والبث بيروحوا له هو بس
    open_to_all: bool = False    # مفتوح للعامة: أي حد يكتب للبوت يتقبل
    max_mb_per_day: int = 0      # سقف الميجا في اليوم لكل مستخدم (0 = مفيش سقف)
    queue_wait: float = 0.0      # ثواني يستنى المستخدم سلوت فاضي قبل ما نقوله مشغول


def load_settings(require_token: bool = True) -> Settings:
    load_dotenv()
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if not token and require_token:
        print("مفيش توكن: حط TELEGRAM_BOT_TOKEN في ملف .env (شوف .env.example).", file=sys.stderr)
        # كود خروج 1 صريح: الرن لازم يبان فاشل، مش ناجح وهو معمول ولا حاجة.
        raise SystemExit(1)

    api_url = (os.environ.get("TG_API_URL") or "").strip().rstrip("/") or DEFAULT_API_URL
    is_local = api_url != DEFAULT_API_URL
    ceiling = LOCAL_UPLOAD_LIMIT_MB if is_local else PUBLIC_UPLOAD_LIMIT_MB
    try:
        max_mb = int(os.environ.get("MAX_FILE_MB") or ceiling)
    except ValueError:
        max_mb = ceiling
    max_mb = max(1, min(max_mb, ceiling))

    cookies_file = None      # مفيش ملف دخول في المسار ده: التنزيل بيشتغل بالطرق العامة بس

    raw_users = (os.environ.get("ALLOWED_USERS") or "").replace(" ", "")
    allowed = frozenset(int(x) for x in raw_users.split(",") if x.isdigit())

    work_dir = Path(os.environ.get("WORK_DIR") or (BASE_DIR / "downloads")).expanduser()
    work_dir.mkdir(parents=True, exist_ok=True)

    try:
        max_items = max(1, min(int(os.environ.get("MAX_ITEMS") or 10), 20))
    except ValueError:
        max_items = 10

    # سقف الطلب كله: ألبوم صور كبير ميفضلش ينزّل مئات الميجا ويرفعها في مرة.
    try:
        total_mb = int(os.environ.get("MAX_TOTAL_MB") or (max_mb * 4))
        medium_mb = int(os.environ.get("MAX_MEDIUM_MB") or 1)   # الافتراضي ١ ميجا
    except ValueError:
        total_mb = max_mb * 4
    total_mb = max(max_mb, min(total_mb, 1000))

    # صاحب البوت: OWNER_ID لو موجود، وإلا المستخدم الوحيد المسموح (الحالة الحالية).
    try:
        owner_id = int((os.environ.get("OWNER_ID") or "").strip() or 0)
    except ValueError:
        owner_id = 0
    open_to_all = (os.environ.get("OPEN_TO_ALL") or "").strip().lower() in {"1", "true", "yes"}

    # سقف الميجا في اليوم لكل مستخدم: البوت مفتوح للناس، ومن غير سقف حساب واحد
    # يقدر يسحب ١٠ طلبات × ٢ جيجا = ٢٠ جيجا في الساعة على نفس السيرفر.
    try:
        per_day = int(os.environ.get("MAX_MB_PER_DAY") or DEFAULT_MB_PER_DAY)
    except ValueError:
        per_day = DEFAULT_MB_PER_DAY
    per_day = max(0, per_day)

    # الطابور: المستخدم بيستنى سلوت فاضي بدل ما ياخد «مشغول» في وشه على طول.
    try:
        queue_wait = float(os.environ.get("QUEUE_WAIT") or DEFAULT_QUEUE_WAIT)
    except ValueError:
        queue_wait = DEFAULT_QUEUE_WAIT
    queue_wait = max(0.0, min(queue_wait, 300.0))
    if not owner_id and len(allowed) == 1:
        owner_id = next(iter(allowed))

    return Settings(
        token=token,
        api_url=api_url,
        is_local=is_local,
        max_bytes=max_mb * 1024 * 1024,
        work_dir=work_dir,
        cookies_file=cookies_file if cookies_file and cookies_file.is_file() else None,
        allowed_users=allowed,
        max_items=max_items,
        keep_files=(os.environ.get("KEEP_FILES") or "").strip().lower() in {"1", "true", "yes"},
        max_total_bytes=total_mb * 1048576,
        medium_bytes=medium_mb * 1048576,
        owner_id=owner_id,
        open_to_all=open_to_all,
        max_mb_per_day=per_day,
        queue_wait=queue_wait,
    )
