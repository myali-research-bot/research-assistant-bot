#!/usr/bin/env python3
"""بوت تليجرام لتنزيل الميديا من أي لينك (فيديو / صوت / صورة / ملف).

التشغيل: python bot.py
"""
from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import logging
import secrets
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import record_delivery
import tg
from pathlib import Path

from media import Item, MediaError, TooLarge, _to_audio, cleanup, download
from platforms import detect, extract_url
from settings import load_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("bot")

WELCOME = """أهلًا 👋
ابعتلي أي لينك وأنا أنزّله: فيديو، صوت، صورة، أو ملف.
بيشتغل مع يوتيوب، تيك توك، انستجرام، فيسبوك، إكس، ريديت، ثريدز، سناب، بنترست، وأي موقع فيه ميديا.
تحت كل فيديو زرارين: تحميل بدقة أعلى، وتحميل كصوت.

/help للأوامر."""

HELP = """الأوامر:
• ابعت اللينك لوحده — أنزّل الفيديو أو الصور أو الملف اللي فيه.
• /audio <اللينك> — الصوت بس.
• /id — رقم محادثتك.
• /help — الرسالة دي.

لو الموقع رفض السيرفر أو اللينك مفيهوش ميديا، هقولك السبب بالظبط."""

# قايمة الأوامر في زرار ☰ — /start الأول دايمًا، والباقي اللي البوت بيعرفه فعلًا.
COMMANDS = [
    {"command": "start", "description": "ابدأ من الأول: البوت بيعمل إيه"},
    {"command": "help", "description": "الأوامر وطريقة الاستخدام"},
    {"command": "audio", "description": "الصوت بس من لينك"},
    {"command": "id", "description": "رقم المحادثة بتاعتك"},
]

# حد الاستخدام: البوت للعامة، وواحد بيسيء الاستخدام بيوقف البوت للكل.
# حد سخي في الدقيقة، ومن غير سقف يومي — الهدف يمنع الإغراق مش يمنع الاستخدام.
PER_MINUTE = 20
DOWNLOAD_TIMEOUT = 300          # ثانية: تنزيل واقف مش هيمنع البوت من الرد
_TIMEOUT_SLACK = 30             # ثانية زيادة قبل ما نسيب الـfuture (شبكة أمان لو المهلة نفسها فشلت)
STATUS = "⏳ جاري التنزيل من {platform}…"
_JOB_TTL = 12 * 3600            # الزراير شغالة طول ما البوت شغال (نوبة واحدة ~٦ ساعات)
_KEEP_MAX_BYTES = 3 * 1024 ** 3  # سقف مكان الملفات المحفوظة (keep/): الأقدم بيتشال الأول
MIN_FREE_BYTES = 1536 * 1024 ** 2   # 1.5 جيجا: أقل من كده مفيش تنزيل جديد
NO_SPACE = ("⚠️ المساحة على السيرفر قربت تخلص، مش هقدر أنزّل دلوقتي. "
            "جرّب تاني بعد شوية.")


def _no_space(settings) -> bool:
    """القرص قرب يتمتلي؟ الرنر بيمتلئ فيخرب كل الطلبات اللي بعده بـENOSPC."""
    try:
        free = shutil.disk_usage(str(settings.work_dir)).free
    except OSError:
        return False
    return free < MIN_FREE_BYTES

_USE: dict[int, list[float]] = {}
_JOBS: dict[str, dict] = {}
_TIMED = ThreadPoolExecutor(max_workers=4)


# --------------------------------------------------------------------------- الحدود
def rate_limit_hit(user_id) -> str | None:
    """رسالة الحد لو المستخدم عدّى حده، وإلا None."""
    if not user_id:
        return None
    now = time.time()
    stamps = [t for t in _USE.get(user_id, []) if now - t < 3600]
    _USE[user_id] = stamps
    if sum(1 for t in stamps if now - t < 60) >= PER_MINUTE:
        return f"استنى شوية 🙂 — وصلت لحد {PER_MINUTE} لينك في الدقيقة. جرّب تاني بعد نص دقيقة."
    return None


def rate_note(user_id) -> None:
    if not user_id:
        return
    _USE.setdefault(user_id, []).append(time.time())
    if len(_USE) > 500:                      # تنضيف: مش محتاجين نحتفظ بمستخدمين مش نشطين
        cutoff = time.time() - 86400
        for key in [k for k, v in _USE.items() if not v or v[-1] < cutoff]:
            _USE.pop(key, None)


# --------------------------------------------------------------------------- الزراير
def store_file(item, settings) -> str | None:
    """بينقل الملف لمجلد محفوظ: الزراير بتشتغل من الملف ده، مش من المنصة تاني."""
    try:
        keep = settings.work_dir / "keep"
        keep.mkdir(parents=True, exist_ok=True)
        target = keep / f"{int(time.time())}-{item.path.name}"
        item.path.replace(target)
        # الملف اتنقل: لازم item.path يتبع المكان الجديد، وإلا الإرسال بيدوّر على ملف اتمسح.
        item.path = target
        return str(target)
    except OSError as error:
        log.warning("حفظ الملف للزراير فشل: %s", error)
        return None


def prune_stored(settings, older_than: float = _JOB_TTL) -> None:
    """بيمسح الملفات المحفوظة القديمة (نفس عمر الزراير)، وبعد كده بيحافظ على سقف الحجم."""
    keep = settings.work_dir / "keep"
    if not keep.is_dir():
        return
    now = time.time()
    for path in keep.glob("*"):
        try:
            if path.is_file() and now - path.stat().st_mtime > older_than:
                path.unlink(missing_ok=True)
        except OSError:
            continue
    # العمر لوحده مش كفاية: نوبة واحدة ممكن تحوش مئات الميجا في 12 ساعة. الأقدم بيتشال الأول.
    files: list[tuple[float, int, Path]] = []
    total = 0
    for path in keep.glob("*"):
        try:
            if not path.is_file():
                continue
            stat = path.stat()
        except OSError:
            continue
        files.append((stat.st_mtime, stat.st_size, path))
        total += stat.st_size
    if total <= _KEEP_MAX_BYTES:
        return
    for _mtime, size, path in sorted(files):
        if total <= _KEEP_MAX_BYTES:
            break
        try:
            path.unlink(missing_ok=True)
            total -= size
        except OSError:
            continue


def remember(url: str, highest: bool, item=None, settings=None, user_id=None) -> str:
    """بيدّي اللينك رمز قصير، والزرار بيشيل الرمز مش اللينك (تليجرام بيحدد بيانات الزرار بـ64 بايت)."""
    now = time.time()
    for key in [k for k, v in _JOBS.items() if now - v["ts"] > _JOB_TTL]:
        _JOBS.pop(key, None)
    token = secrets.token_hex(4)
    job = {"url": url, "highest": highest, "ts": now, "path": None, "kind": None,
           "title": "", "platform": "", "size": 0, "duration": None, "height": None,
           "note": "",
           "user_id": user_id}
    if item is not None and settings is not None:
        stored = store_file(item, settings)
        if stored:
            job.update(path=stored, kind=item.kind, title=item.title, platform=item.platform,
                       size=item.size, duration=item.duration, height=item.height,
                       note=item.note or "")
    _JOBS[token] = job
    return token


def retry_keyboard(token: str) -> str:
    """زرار «جرّب تاني» للفشل اللي يستاهل محاولة تانية (ملف مقطوع مثلًا)."""
    return json.dumps({"inline_keyboard": [[
        {"text": "🔄 جرّب تاني", "callback_data": f"rt:{token}"},
    ]]})


def keyboard(token: str) -> str:
    return json.dumps({"inline_keyboard": [[
        {"text": "⬇️ تحميل بدقة أعلى", "callback_data": f"hd:{token}"},
        {"text": "🎵 تحميل كصوت", "callback_data": f"au:{token}"},
    ]]})


# --------------------------------------------------------------------------- الإرسال
def _playable(path: Path) -> bool:
    """ffprobe: الملف ده فيديو سليم فعلًا قبل ما نبعته كفيديو؟

    sendVideo بيرفض الملف الناقص أو اللي مالهوش مسار فيديو، والمستخدم كان بياخد
    "تليجرام رفض يستقبله" بدل الملف. هنا بنعرف قبل الإرسال، فبنبعت الملف نفسه
    كـdocument مع سطر في اللوج يقول ليه.
    """
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=codec_type", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=20)
    except Exception:  # noqa: BLE001 - ffprobe مش موجود؟ منقفش قدام المستخدم
        return True
    if out.returncode != 0:
        return False
    try:
        return bool((json.loads(out.stdout or "{}").get("streams") or []))
    except ValueError:
        return False


def send_item(bot: tg.Bot, chat_id: int, item, reply_markup: str | None = None) -> bool:
    """بيبعت الملف بنوعه، ولو تليجرام رفض النوع بيرجّع يبعته كملف عادي.

    الهدف: الملف يوصل. sendVideo بيرفض ملفات مش متوافقة، ووقتها الطريق المسدود كان
    رسالة "رفض يستقبله" من غير أي حاجة توصل — دلوقتي الملف بيوصل كـdocument.
    """
    caption = item.note if item.kind == "photo" else ""
    try:
        if item.kind == "photo":
            bot.send_photo(chat_id, item.path, caption, reply_markup=reply_markup)
        elif item.kind == "audio":
            bot.send_audio(chat_id, item.path, "", duration=item.duration, title=item.title,
                           reply_markup=reply_markup)
        elif item.kind == "video":
            if not _playable(item.path):
                log.warning("ffprobe: الملف %s مالهوش مسار فيديو سليم، هيتقال كملف", item.path.name)
                raise tg.TelegramError("ffprobe: مفيش مسار فيديو سليم")
            bot.send_video(chat_id, item.path, "", width=item.width, height=item.height,
                           duration=item.duration, reply_markup=reply_markup)
        else:
            bot.send_document(chat_id, item.path, "", reply_markup=reply_markup)
        return True
    except tg.TelegramError as error:
        log.warning("إرسال %s فشل كنوع %s: %s", item.path.name, item.kind, error)

    if item.kind != "document":
        try:
            bot.send_document(chat_id, item.path, "")
            return True
        except tg.TelegramError as error:
            log.warning("إرسال %s كملف فشل كمان: %s", item.path.name, error)
            log.warning("تليجرام رفض الملف %s: %s", item.path.name, error)
            bot.send_message(chat_id, "الملف نزل بس تليجرام رفض يستقبله. جرّب لينك تاني أو ملف أصغر.")
    return False


def send_items(bot: tg.Bot, chat_id: int, items, token: str | None = None) -> None:
    """كاروسيل صور => ألبوم واحد؛ وغير كده كل ملف في رسالة، والفيديو بياخد الزراير."""
    photos = [item for item in items if item.kind == "photo"]
    if len(items) > 1 and len(photos) == len(items):
        try:
            bot.send_media_group(chat_id, [item.path for item in items],
                                 caption=items[0].note or "")
            return
        except tg.TelegramError as error:
            log.warning("ألبوم الصور فشل، هنبعتهم واحدة واحدة: %s", error)
    results = []
    for item in items:
        markup = keyboard(token) if (token and item.kind == "video") else None
        results.append(send_item(bot, chat_id, item, markup))
    return all(results) if results else False


# --------------------------------------------------------------------------- رسالة الحالة
def _open_status(bot: tg.Bot, chat_id: int, platform_name: str) -> int | None:
    """رسالة حالة قبل التنزيل، بترجع id بتاعها عشان تتعدّل أو تتشال بعد النتيجة."""
    try:
        message = bot.send_message(chat_id, STATUS.format(platform=platform_name))
    except tg.TelegramError as error:
        log.warning("رسالة الحالة فشلت: %s", error)
        return None
    return (message or {}).get("message_id")


def _close_status(bot: tg.Bot, chat_id: int, message_id: int | None, text: str = "") -> None:
    """بعد النتيجة: تتعدّل لرسالة الخطأ، أو تتشال لو نجح التنزيل."""
    if not message_id:
        return
    try:
        if text:
            bot.edit_message_text(chat_id, message_id, text)
        else:
            bot.delete_message(chat_id, message_id)
    except tg.TelegramError as error:
        log.warning("تعديل/مسح رسالة الحالة فشل: %s", error)


# --------------------------------------------------------------------------- التنزيل
def _download_with_timeout(url: str, settings, mode: str):
    """تنزيل بمهلة حقيقية.

    المهلة بتتحسب جوّه التنزيل نفسه (media.download) وبتوقف الاتصال؛ `future.result`
    لوحده مش بيلغي الشغل، فسايبناه كشبكة أمان بعد المهلة بشوية.
    """
    deadline = DOWNLOAD_TIMEOUT
    if "deadline_seconds" in inspect.signature(download).parameters:
        call = lambda: download(url, settings, mode, deadline_seconds=deadline)  # noqa: E731
    else:
        call = lambda: download(url, settings, mode)  # noqa: E731
    future = _TIMED.submit(call)
    try:
        return future.result(timeout=deadline + _TIMEOUT_SLACK)
    finally:
        future.cancel()


AUDIO_TIMEOUT = 300             # ثانية: نفس سقف استخراج الصوت في media


def _audio_with_timeout(source, settings):
    """استخراج الصوت بمهلة، على عمال _TIMED — مش على عامل من عمال الاستقبال."""
    future = _TIMED.submit(_to_audio, source, settings, True)
    try:
        return future.result(timeout=AUDIO_TIMEOUT + _TIMEOUT_SLACK)
    except FutureTimeout:
        raise MediaError(f"استخراج الصوت أخد أكتر من {AUDIO_TIMEOUT // 60} دقايق فوقفته.")
    finally:
        future.cancel()


def _is_better(item, old: tuple[int, int]) -> bool:
    """النسخة الجديدة أعلى فعلاً من المحفوظة؟ (طول أعلى، أو حجم أكبر بوضوح)."""
    old_height, old_size = old
    new_height = item.height or 0
    if new_height and old_height and new_height > old_height:
        return True
    if item.size and old_size and item.size > old_size + max(131072, old_size // 20):
        return True
    return False


def deliver(bot: tg.Bot, settings, chat_id: int, url: str, mode: str = "auto",
            better_than: tuple[int, int] | None = None, status_id: int | None = None,
            user_id: int | None = None) -> None:
    platform = detect(url)
    if status_id is None:
        # مفيش إقرار اتقال قبل الطابور: نقوله هنا (المسار القديم والزراير).
        bot.send_chat_action(chat_id, "upload_voice" if mode == "audio" else "upload_video")
        status_id = _open_status(bot, chat_id, platform.name_ar)

    started = time.time()
    fp = _fp(settings, chat_id)

    def note(result: str, reason: str = "", item=None) -> None:
        """سطر واحد لكل تسليم في الستور: الدليل اللي بيتقرا والبوت شغال."""
        try:
            record_delivery.record({
                "fp": fp, "result": result, "reason": reason[:300],
                "kind": getattr(item, "kind", ""), "mode": mode,
                "size_mb": round((getattr(item, "size", 0) or 0) / 1048576, 2),
                "seconds": round(time.time() - started, 1),
                "platform": getattr(platform, "key", ""),
            })
        except Exception:  # noqa: BLE001 - الدليل عمره ما يوقف تسليم
            log.warning("تسجيل التسليم في الستور فشل", exc_info=True)

    try:
        items = _download_with_timeout(url, settings, mode)
    except TooLarge as error:
        note("فشل", error.user_message)
        _close_status(bot, chat_id, status_id, f"⚠️ {error.user_message}")
        return
    except MediaError as error:
        log.warning("فشل %s (fp=%s): %s", url, fp, error.detail)
        note("فشل", error.user_message)
        if getattr(error, "retry", False):
            # فشل يستاهل محاولة تانية: زرار واحد بدل ما المستخدم يكتب اللينك من الأول.
            _close_status(bot, chat_id, status_id)
            token = remember(url, False, None, settings, user_id)
            bot.send_message(chat_id, f"⚠️ {error.user_message}", reply_markup=retry_keyboard(token))
            return
        _close_status(bot, chat_id, status_id, f"⚠️ {error.user_message}")
        return
    except FutureTimeout:
        log.warning("التنزيل عدّى المهلة (%ss): %s", DOWNLOAD_TIMEOUT, url)
        note("فشل", "تجاوز مهلة التنزيل")
        _close_status(bot, chat_id, status_id,
                      f"⚠️ التنزيل أخد أكتر من {DOWNLOAD_TIMEOUT // 60} دقايق فوقفته. "
                      "جرّب لينك تاني أو ملف أصغر.")
        return
    except Exception:  # noqa: BLE001
        log.exception("خطأ غير متوقع على %s", url)
        note("فشل", "خطأ غير متوقع")
        _close_status(bot, chat_id, status_id,
                      "⚠️ حصل خطأ غير متوقع وأنا بنزّل اللينك. جرّب تاني.")
        return

    # التنزيل نجح: رسالة الحالة تتشال قبل ما الملف يتبعت، ومفيش أي أثر ليها في الشات.
    _close_status(bot, chat_id, status_id)

    first = items[0] if items else None
    # طلب "دقة أعلى" اللي رجّع نفس الملف: بنقول الحقيقة بدل ما نبعت نفس الفيديو تاني.
    if better_than is not None and first is not None and not _is_better(first, better_than):
        # لو الفرق كان بسبب الحد (حجم/سقف) السبب بيبقى متسجل في note: نكرره بدل
        # ما نقول "مفيش نسخة أعلى" بعد ما البوت نفسه قال إن فيه نسخة أعلى من الحد.
        limit_note = (getattr(first, "note", "") or "").strip()
        reason = limit_note if ("حد" in limit_note or "سقف" in limit_note) else ""
        bot.send_message(chat_id, reason or
                         "دي أعلى دقة متاحة للفيديو ده — مفيش نسخة أعلى أقدر أوصلها.")
        for item in items:
            if not settings.keep_files:
                item.path.unlink(missing_ok=True)
        return
    token = remember(url, bool(first and first.highest), first, settings, user_id)
    sent = send_items(bot, chat_id, items, token)
    note("تم" if sent is not False else "فشل", "" if sent is not False else "تليجرام رفض الإرسال",
         item=first)
    if first is not None and first.note and first.kind != "photo":
        # ليه الجودة أقل؟ السبب يتقال مرة واحدة بعد الملف، مش يتسيب المستخدم يخمّن.
        bot.send_message(chat_id, first.note)

    # الفيديو/الصوت اللي اتبعت بيتحفظ (مش بيتمسح): الزراير بتشتغل منه من غير ما نرجع للمنصة.
    for item in items[1:]:
        if not settings.keep_files:
            item.path.unlink(missing_ok=True)
    if first is not None and not settings.keep_files and not _JOBS.get(token, {}).get("path"):
        first.path.unlink(missing_ok=True)
    prune_stored(settings)
    log.info("خلصت %s من %s في %.1f ثانية (%d ملف، وضع %s، fp=%s)", url, platform.key,
             time.time() - started, len(items), mode, _fp(settings, chat_id))


# --------------------------------------------------------------------------- الأوامر
def _allowed(settings, user_id) -> bool:
    """قايمة فاضية = البوت مقفول.

    القايمة الفاضية كانت بتفتح البوت لأي حد على تليجرام: أي شخص يقدر يخلّي
    البوت ينزّل ويرفع ملفات على حساب صاحبه. الأمان هنا إن الفاضي يقفل، مش يفتح.
    """
    return bool(settings.allowed_users) and user_id in settings.allowed_users


def _fp(settings, user_id) -> str:
    """بصمة قصيرة للحساب بدل رقمه.

    الريبو عام ولوجات الأكشنز بتاعته مقروءة لأي حد، فممنوع رقم شات أو رقم حساب يظهر فيها.
    البصمة (هاش من التوكن + الرقم) بتخلي الواحد يعدّ المستخدمين المختلفين ويقارنهم ببعض
    من غير ما ينشر رقم حد، ومش ممكن ترجع للرقم من غير التوكن.
    """
    key = ("video-bot-fp:" + str(getattr(settings, "token", ""))).encode("utf-8")
    return hmac.new(key, str(user_id).encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def handle(bot: tg.Bot, settings, message: dict, status_id: int | None = None) -> None:
    """كل رسالة محمية: أي استثناء بيتقال للعميل، واللوب بيكمل.

    status_id: رسالة الإقرار اللي اتبعتت في لوب الاستقبال قبل الطابور (لو فيه).
    """
    try:
        _handle(bot, settings, message, status_id)
    except Exception:  # noqa: BLE001
        log.exception("رسالة فشلت من غير ما اللوب يقف")
        chat_id = (message.get("chat") or {}).get("id")
        if chat_id is not None:
            try:
                if status_id:
                    # فيه إقرار معلّق: بنحوّله لرسالة الخطأ بدل ما نسيبه "جاري التنزيل" للأبد.
                    _close_status(bot, chat_id, status_id, "⚠️ حصل خطأ غير متوقع. جرّب تاني بعد شوية.")
                else:
                    bot.send_message(chat_id, "حصل خطأ غير متوقع. جرّب تاني بعد شوية.")
            except Exception:  # noqa: BLE001
                pass


def _handle(bot: tg.Bot, settings, message: dict, status_id: int | None = None) -> None:
    chat_id = message["chat"]["id"]
    user_id = (message.get("from") or {}).get("id")
    text = (message.get("text") or "").strip()

    if not _allowed(settings, user_id):
        bot.send_message(chat_id, "البوت ده مش متاح لحسابك.")
        return

    if _no_space(settings):
        bot.send_message(chat_id, NO_SPACE)
        return

    low = text.lower()
    if low.startswith("/start"):
        bot.send_message(chat_id, WELCOME)
        return
    if low.startswith("/help"):
        bot.send_message(chat_id, HELP)
        return
    if low.startswith("/id"):
        bot.send_message(chat_id, f"chat_id: {chat_id}\nuser_id: {user_id}")
        return
    if not text:
        bot.send_message(chat_id, "ابعتلي لينك في رسالة نصية.")
        return

    mode = "auto"
    body = text
    if low.startswith("/audio"):
        mode, body = "audio", text[len("/audio"):]

    url = extract_url(body)
    if not url:
        bot.send_message(chat_id, "مفيش لينك في الرسالة. ابعت اللينك لوحده.")
        return

    log.info("طلب fp=%s: %s", _fp(settings, user_id), url)
    limited = rate_limit_hit(user_id)
    if limited:
        if status_id:
            _close_status(bot, chat_id, status_id, limited)
        else:
            bot.send_message(chat_id, limited)
        return
    rate_note(user_id)
    deliver(bot, settings, chat_id, url, mode, status_id=status_id, user_id=user_id)


def handle_callback(bot: tg.Bot, settings, callback: dict) -> None:
    """زرار تحت الفيديو: تحميل بدقة أعلى، أو تحميل كصوت. محمي زي الرسايل."""
    try:
        _handle_callback(bot, settings, callback)
    except Exception:  # noqa: BLE001
        log.exception("زرار فشل من غير ما اللوب يقف")


def _handle_callback(bot: tg.Bot, settings, callback: dict) -> None:
    data = callback.get("data") or ""
    chat_id = ((callback.get("message") or {}).get("chat") or {}).get("id")
    user_id = (callback.get("from") or {}).get("id")
    try:
        bot.answer_callback_query(callback.get("id"), "")
    except tg.TelegramError as error:
        log.warning("answerCallbackQuery: %s", error)
    if chat_id is None:
        return
    if not _allowed(settings, user_id):
        bot.send_message(chat_id, "البوت ده مش متاح لحسابك.")
        return

    action, _, token = data.partition(":")
    job = _JOBS.get(token)
    if not job or action not in ("hd", "au", "rt"):
        bot.send_message(chat_id, "الزرار دي بقت قديمة واللينك مش محفوظ عندي. ابعت اللينك تاني.")
        return

    if _no_space(settings):
        bot.send_message(chat_id, NO_SPACE)
        return

    owner = job.get("user_id")
    if owner is not None and owner != user_id:
        bot.send_message(chat_id, "الزرار دي مش بتاعتك. ابعت اللينك بتاعك وأنا أنزّله لك.")
        return

    if action == "hd" and job.get("highest"):
        # لو الجودة نزلت بسبب الحد، الزرار يكرر السبب مش يقول "مفيش أعلى" بعد ما قال العكس.
        bot.send_message(chat_id, job.get("note") or "دي أعلى دقة متاحة للفيديو ده.")
        return

    if action == "rt":
        # جرّب تاني: نفس اللينك المحفوظ، من غير ما المستخدم يكتبه من الأول.
        # الفحص ده قبل فحص stored: التوكن في مسار الفشل مالوش path أصلًا،
        # فكان كل ضغط بيقول "الملف اتمسح عندي" لملف عمره ما اتنزّل.
        limited = rate_limit_hit(user_id)
        if limited:
            bot.send_message(chat_id, limited)
            return
        rate_note(user_id)
        deliver(bot, settings, chat_id, job["url"], "auto", user_id=user_id)
        return

    stored = job.get("path")
    if not stored or not Path(stored).is_file():
        # الملف المحفوظ راح (إعادة تشغيل أو انتهاء صلاحية): بنقولها صريحة بدل ما نرجع لمنصة بتحجبنا.
        bot.send_message(chat_id, "الملف اللي نزّلته قبل كده اتمسح عندي. ابعت اللينك تاني وأنا أنزّله من جديد.")
        return

    if action == "au":
        # الصوت من الملف اللي عندنا: مفيش أي نداء للمنصة.
        limited = rate_limit_hit(user_id)
        if limited:
            bot.send_message(chat_id, limited)
            return
        rate_note(user_id)
        source = Item(path=Path(stored), kind=job.get("kind") or "video",
                            title=job.get("title") or "", platform=job.get("platform") or "",
                            size=int(job.get("size") or 0), duration=job.get("duration"))
        # المستخدم لازم يشوف إن فيه شغل بيحصل، والتحويل بيتحسب على عمال التنزيل
        # (_TIMED) بسقف زمني، مش على عامل من الـ٨ يقعد محجوز ربع ساعة.
        status_id = _open_status(bot, chat_id, "استخراج الصوت")
        bot.send_chat_action(chat_id, "upload_voice")
        try:
            audio = _audio_with_timeout(source, settings)
        except MediaError as error:
            _close_status(bot, chat_id, status_id, f"⚠️ {error.user_message}")
            return
        _close_status(bot, chat_id, status_id)
        send_item(bot, chat_id, audio)
        if not settings.keep_files:
            audio.path.unlink(missing_ok=True)
        return

    limited = rate_limit_hit(user_id)
    if limited:
        bot.send_message(chat_id, limited)
        return
    rate_note(user_id)
    deliver(bot, settings, chat_id, job["url"], "hd" if action == "hd" else "audio",
            better_than=((int(job.get("height") or 0), int(job.get("size") or 0))
                         if action == "hd" else None))


def _ack_first(bot: tg.Bot, settings, message: dict) -> int | None:
    """إقرار قبل الطابور.

    العمال ممكن يكونوا كلهم مشغولين، والطلب يستنى دقيقة من غير أي رد — والمستخدم
    بيفتكر البوت ميت. الإقرار ده بيتبعت من لوب الاستقبال نفسه قبل ما الطلب يستنى دوره.
    """
    user_id = (message.get("from") or {}).get("id")
    text = (message.get("text") or "").strip()
    if not text or not _allowed(settings, user_id):
        return None
    audio = text.lower().startswith("/audio")
    body = text[len("/audio"):] if audio else text
    url = extract_url(body)
    if not url:
        return None
    chat_id = (message.get("chat") or {}).get("id")
    try:
        bot.send_chat_action(chat_id, "upload_voice" if audio else "upload_video")
    except tg.TelegramError as error:
        log.warning("sendChatAction فشل: %s", error)
    return _open_status(bot, chat_id, detect(url).name_ar)


def main() -> None:
    settings = load_settings()
    if not settings.allowed_users:
        log.error("ALLOWED_USERS فاضي: البوت مقفول ومش هيرد على أي حد. "
                  "حط رقم الحساب المسموح في ALLOWED_USERS.")
    bot = tg.Bot(settings.token, api_url=settings.api_url)
    me = bot.get_me()
    # السطر ده هو الدليل الوحيد على أي API البوت شغال عليه: لازم يقول الحقيقة دايمًا.
    where = "سيرفر محلي" if settings.is_local else "API عام"
    log.info("شغال باسم @%s عبر %s — %s، حد الإرسال %d ميجا", me.get("username"),
             settings.api_url, where, settings.max_bytes // 1048576)
    # القايمة بتتظبط مع كل تشغيل: أي أمر قديم مش موجود بيتشال، و/start بيفضل الأول.
    try:
        bot.set_my_commands(COMMANDS)
        log.info("قايمة الأوامر اتظبطت: %s", ", ".join("/" + item["command"] for item in COMMANDS))
    except tg.TelegramError as error:
        log.warning("setMyCommands فشل: %s", error)
    # مرة واحدة قبل اللوب: ساعتها مفيش تنزيل شغال، فمسح أي job-* قديم من رن اتقتل.
    cleanup(settings, all_jobs=True)

    # ٨ عمال: عاملين اتنين كانوا بيسيبوا المستخدم التالت من غير أي رد لحد ما واحد يخلص
    pool = ThreadPoolExecutor(max_workers=8)
    offset = 0
    while True:
        try:
            updates = bot.get_updates(offset=offset, timeout=50)
        except tg.TelegramError as error:
            log.warning("getUpdates: %s", error)
            time.sleep(3)
            continue
        except KeyboardInterrupt:
            break
        for update in updates:
            offset = max(offset, update["update_id"] + 1)
            callback = update.get("callback_query")
            if callback:
                pool.submit(handle_callback, bot, settings, callback)
                continue
            message = update.get("message") or update.get("edited_message")
            if not message:
                continue
            # الإقرار هنا (لوب الاستقبال) مش جوه العامل: عشان يتبعت قبل الطابور.
            pool.submit(handle, bot, settings, message, _ack_first(bot, settings, message))
        cleanup(settings)
        prune_stored(settings)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nقفلت.")
