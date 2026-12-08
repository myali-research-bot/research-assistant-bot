#!/usr/bin/env python3
"""بوت تليجرام لتحميل الفيديوهات.

التشغيل: python bot.py
"""
from __future__ import annotations

import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import tg
from media import MediaError, TooLarge, cleanup, download
from platforms import detect, extract_url
from settings import load_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("bot")

WELCOME = """أهلًا 👋
ابعتلي لينك وأنا أنزّلك الفيديو أو الصور أو الصوت بأعلى جودة.

بيشتغل مع يوتيوب، تيك توك (من غير واترمارك)، انستجرام، فيسبوك، إكس، ريديت، ثريدز، سناب، بنترست، وأي موقع فيه فيديو.

حد تليجرام الرسمي ٥٠ ميجا. مع سيرفر Bot API المحلي الحد ٢٠٠٠ ميجا، والملف بيوصل زي ما هو.

/help للأوامر."""

HELP = """الأوامر:
• ابعت اللينك لوحده — بجيب الفيديو أو الصور.
• /audio <اللينك> — الصوت بس mp3.
• /id — رقم محادثتك.
• /help — الرسالة دي.

لو منصة رفضت السيرفر، البوت بيقول الحقيقة للعميل بدل ما يطلب منه ملف دخول."""


def send_item(bot: tg.Bot, chat_id: int, item) -> bool:
    """بيبعت الملف بنوعه، ولو تليجرام رفض النوع بيرجّع يبعته كملف عادي.

    الهدف: الملف يوصل. sendVideo بيرفض ملفات مش متوافقة مع تليجرام، ووقتها
    الطريق المسدود كان رسالة "رفض يستقبله" من غير أي حاجة توصل — دلوقتي الملف بيوصل كـdocument.
    """
    caption = item.caption()
    try:
        if item.kind == "photo":
            bot.send_photo(chat_id, item.path, caption)
        elif item.kind == "audio":
            bot.send_audio(chat_id, item.path, caption, duration=item.duration, title=item.title)
        elif item.kind == "video":
            bot.send_video(chat_id, item.path, caption, width=item.width, height=item.height,
                           duration=item.duration)
        else:
            bot.send_document(chat_id, item.path, caption)
        return True
    except tg.TelegramError as error:
        log.warning("إرسال %s فشل كنوع %s: %s", item.path.name, item.kind, error)

    if item.kind != "document":
        try:
            bot.send_document(chat_id, item.path, caption)
            return True
        except tg.TelegramError as error:
            log.warning("إرسال %s كملف فشل كمان: %s", item.path.name, error)
            bot.send_message(chat_id, f"الملف نزل بس تليجرام رفض يستقبله: {error}")
    return False


# --------------------------------------------------------------------------- رسالة الحالة
STATUS = "⏳ جاري التنزيل من {platform}…"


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
        # التعديل/المسح مش أساسي: لو فشل، رسالة النتيجة نفسها بتوصل بعده.
        log.warning("تعديل/مسح رسالة الحالة فشل: %s", error)


def handle(bot: tg.Bot, settings, message: dict) -> None:
    chat_id = message["chat"]["id"]
    user_id = (message.get("from") or {}).get("id")
    text = (message.get("text") or "").strip()

    if settings.allowed_users and user_id not in settings.allowed_users:
        bot.send_message(chat_id, "البوت ده مش متاح لحسابك.")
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

    platform = detect(url)
    bot.send_chat_action(chat_id, "upload_video")
    status_id = _open_status(bot, chat_id, platform.name_ar)

    started = time.time()
    try:
        items = download(url, settings, mode=mode)
    except TooLarge as error:
        _close_status(bot, chat_id, status_id, f"⚠️ {error.user_message}")
        return
    except MediaError as error:
        log.warning("فشل %s: %s", url, error.detail)
        _close_status(bot, chat_id, status_id, f"⚠️ {error.user_message}")
        return
    except Exception:  # noqa: BLE001
        log.exception("خطأ غير متوقع على %s", url)
        _close_status(bot, chat_id, status_id,
                      "⚠️ حصل خطأ غير متوقع وأنا بنزّل اللينك. جرّب تاني.")
        return

    # التنزيل نجح: رسالة الحالة تتشال قبل ما الملف يتبعت، ومفيش أي أثر ليها في الشات.
    _close_status(bot, chat_id, status_id)

    for item in items:
        send_item(bot, chat_id, item)
        if not settings.keep_files:
            item.path.unlink(missing_ok=True)

    log.info("خلصت %s من %s في %.1f ثانية (%d ملف)", url, platform.key,
             time.time() - started, len(items))


def main() -> None:
    settings = load_settings()
    bot = tg.Bot(settings.token, api_url=settings.api_url)
    me = bot.get_me()
    log.info("شغال باسم @%s عبر %s", me.get("username"), settings.api_url)
    cleanup(settings)

    pool = ThreadPoolExecutor(max_workers=2)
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
            message = update.get("message") or update.get("edited_message")
            if not message:
                continue
            pool.submit(handle, bot, settings, message)
        cleanup(settings)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nقفلت.")
