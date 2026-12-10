#!/usr/bin/env python3
"""بوت تليجرام لتنزيل الميديا من أي لينك (فيديو / صوت / صورة / ملف).

التشغيل: python bot.py
"""
from __future__ import annotations

import datetime
import hashlib
import hmac
import inspect
import json
import logging
import re
import secrets
import shutil
import subprocess
import threading
import sys
import time
from urllib.parse import quote
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

import record_delivery
import tg
import users_store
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
بيشتغل مع تيك توك، انستجرام، فيسبوك، إكس، ريديت، ثريدز، سناب، بنترست، وأي موقع فيه ميديا.
(يوتيوب مش مدعوم حاليًا)
تحت كل فيديو زرارين: تحميل بدقة أعلى، وتحميل كصوت.

لو حاجة مش شغالة، اضغط 🛠 بلّغ عن مشكلة واكتب اللي حصل — البلاغ بيوصل لصاحب البوت.

/help للأوامر."""

HELP = """الأوامر:
• ابعت اللينك لوحده — أنزّل الفيديو أو الصور أو الملف اللي فيه.
• /audio <اللينك> — الصوت بس.
• /ref — لينكك الخاص للمشاركة: كل نقطة = جنيه، والسحب بيبدأ من 1000 نقطة. مفيش سقف، والنقط مش بتنتهي.
• /id — رقم محادثتك.
• /help — الرسالة دي.

لينكات تيك توك ساعات بنجيبها من خدمة خارجية (tikwm.com): يعني اللينك اللي بتبعته
بيروح لسيرفر تالت عشان نجيب الفيديو، مش لمنصة تيك توك بس.

لو الموقع رفض السيرفر أو اللينك مفيهوش ميديا، هقولك السبب بالظبط."""

# قايمة الأوامر في زرار ☰: **/start بس** (محمد طلبها كده). /help و/audio و/id شغالة
# لو حد كتبها، بس مش بتظهر في اللستة.
COMMANDS = [
    {"command": "start", "description": "ابدأ من الأول: البوت بيعمل إيه"},
    {"command": "ref", "description": "لينكك الخاص: شارك البوت واكسب 1000 جنيه"},
]

# يوتيوب متوقف مؤقتًا بقرار محمد: أي لينك يوتيوب يترد عليه بالرسالة دي فورًا.
YOUTUBE_UNSUPPORTED = "يوتيوب مش مدعوم حاليًا"

# زر «بلّغ عن مشكلة»: بيتحط تحت رسالة /start. الضغط عليه بيفتح باب البلاغ،
# والرسالة اللي بعدها بتتحوّل لصاحب البوت زي ما هي.
REPORT_BUTTON = "🛠 بلّغ عن مشكلة"
SHARE_BUTTON = "📤 شارك البوت"
# كيبورد ثابت تحت الرسايل: كل زرار بيبعت نص، والبوت بيترجمه لنفس الوظيفة.
BTN_START = "▶️ بدء"
BTN_REPORT = "🛠 الإبلاغ عن مشكلة"
BTN_SHARE = "📤 شارك البوت"
BTN_STATS = "📊 إحصائيات"
BTN_SEND = "📣 إرسال رسالة"
BTN_BC_OK = "✅ ابعت للكل"
BTN_BC_NO = "❌ إلغاء"

# نظام المشاركة: كل مستخدم ليه لينك دعوة، والحساب الجديد بيتحسب لصاحب اللينك بعد أول
# تنزيل ناجح. مخفي بالكامل (مفيش زرار في القايمة ولا إعلان ولا بث) لحد ما محمد يوافق.
REF_PREFIX = "ref_"
# المكافأة الظاهرة في كل النصوص: ١٠٠٠ جنيه مقابل ١٠٠٠ نقطة (قرار محمد ١٠ ديسمبر،
# اترفعت من ٥٠٠ لـ١٠٠٠ في نفس اليوم). الهدف نفسه ١٠٠٠ نقطة مااتغيّرش.
REWARD_EGP = 1000
REF_INTRO = ("🤝 شارك البوت واكسب 1000 جنيه\n"
             "\n"
             "شروط الاحتساب:\n"
             "أولًا: أن يكون الحساب جديدًا ولم يستخدم البوت من قبل.\n"
             "ثانيًا: أن ينزّل فيديو واحد بنجاح.\n"
             "ثالثًا: كل حساب يستوفي الشرطين يمنحك نقاطًا. كل نقطة = جنيه، و1000 نقطة تعادل 1000 جنيه.\n"
             "النقط بتكمل تزيد بعد الـ1000 بنفس نسبة الإحالة، وبتتحول جنيه جنيه — مفيش سقف.\n"
             "رابعًا: الشرط إنك تكون بتنشر البوت على السوشيال ميديا باستمرار — مش بوست\n"
             "واحد وخلاص. وقت طلب السحب بنطلب لينك آخر مشاركة.\n"
             "\n"
             "مفيش سقف شهري ولا سقف كلي، ونقطك مش بتنتهي: بتفضل معاك لحد ما تستلم الفلوس.\n"
             "وقت السحب بتختار فودافون كاش أو إنستاباي.\n"
             "\n"
             "لينكك الخاص:")
# النقط والسحب: ١٠٠٠ نقطة = ١٠٠٠ جنيه (REWARD_EGP). النسب وقاعدة الإقفال في users_store
# (POINT_PCT / POINT_MIN_REST) عشان تبقى في مكان واحد.
BTN_PAYOUT = "💰 طلب سحب"
PAYOUT_RESET = True          # بعد ما صاحب البوت يوافق: النقط تتصفّر ويبدأ من جديد
WALLET_WAIT = 600            # ثانية: سؤال رقم المحفظة بيبطل بعد ١٠ دقايق
# طريقة الصرف: المستخدم بيختار فودافون كاش أو إنستاباي، وكل واحدة ليها سؤالها.
PAY_METHODS = {"vcash": "فودافون كاش", "instapay": "إنستاباي"}
PAY_ASK = "تحب تستلم الفلوس إزاي؟ اختار طريقة الصرف."
PAY_ASK_MARKUP = json.dumps({"inline_keyboard": [[
    {"text": "📱 فودافون كاش", "callback_data": "wd:m:vcash"},
    {"text": "🏦 إنستاباي", "callback_data": "wd:m:instapay"}]]}, ensure_ascii=False)
WALLET_ASK = {"vcash": ("اكتب رقم فودافون كاش اللي تحب التحويل عليه.\n"
                        "رقم موبايل مصري ١١ رقم. /cancel للإلغاء."),
              "instapay": ("اكتب عنوان إنستاباي اللي تحب التحويل عليه.\n"
                           "مثال: 01012345678 أو name@instapay. /cancel للإلغاء.")}
WALLET_BAD = {"vcash": "الرقم مش مظبوط. اكتب رقم موبايل مصري ١١ رقم يبدأ بـ 010 أو 011 أو 012 أو 015.",
              "instapay": "العنوان مش مظبوط. اكتب رقم موبايل مصري ١١ رقم أو عنوان زي name@instapay."}
SHARE_ASK = ("قبل السحب لازم تكون بتنشر البوت على السوشيال ميديا باستمرار\n"
             "(بوستات أو ريلز أو ستوريز)، مش بوست واحد وخلاص.\n"
             "ابعت لينك آخر مشاركة.")
SHARE_BAD = "ده مش لينك. ابعت لينك آخر بوست أو ريل أو ستوري فيه البوت."
SHARE_NEEDED = "لازم تكون بتنشر البوت على السوشيال قبل طلب السحب.\n" + SHARE_ASK
REJECT_CAN_RESEND = "\nلو السبب إن المشاركة مش موجودة أو مش مستمرة، ابعت لينك مشاركة جديد وابعت الطلب تاني."
SHARE_URL = re.compile(r"^https?://[^\s/]+\.[^\s]+$", re.I)
WALLET_SAVED = "تم. طلبك وصل لصاحب البوت وهيراجعه، وهيجيلك رد هنا."
WALLET_DUP = "عندك طلب سحب لسه تحت المراجعة. استنى رد صاحب البوت."
PAYOUT_APPROVED_WAIT = ("عندك طلب اتوافق عليه ولسه ما اتحولش. استنى التحويل،\n"
                        "وبعد ما توصلك الفلوس تقدر تطلب تاني.")
WALLET_RE = re.compile(r"^01[0125]\d{8}$")
INSTAPAY_RE = re.compile(r"^[\w.\-]{2,64}@instapay(\.eg)?$", re.I)
# وضع التجربة (لصاحب البوت بس): نفس شاشة /ref والدورة كاملة بأرقام وهمية، من غير
# ما يلمس الستور. الحالة في ذاكرة الرنة، فبتتمسح مع أول رن جديد.
DEMO_INTRO = ("🧪 وضع تجربة — الأرقام هنا وهمية.\n"
              "مفيش أي نقط ولا طلبات بتتسجل في الستور، ومفيش حد غيرك بيشوف ده.")
DEMO_REF_BTN = "➕ إحالة تجريبية"
DEMO_WALLET_ASK = ("(تجربة) اكتب رقم محفظة تجريبي — أي رقم موبايل مصري شكله صح.\n"
                   "/cancel للإلغاء.")
DEMO_SAVED = "تم. (تجربة) الطلب وصل، ورسالة الموافقة هتوصلك زي الحقيقي بالظبط."
DEMO_MARK = "🧪 تجربة — دي نفس رسالة الطلب الحقيقية بالظبط، بس بأرقام وهمية."
_DEMO: dict[int, dict] = {}
_DEMO_WALLET: dict[int, float] = {}
_WALLET_PENDING: dict[int, float] = {}
_SHARE_PENDING: dict[int, float] = {}   # مستني لينك مشاركة قبل رقم المحفظة
_SHARE_LINK: dict[int, str] = {}        # لينك المشاركة المقبول للطلب الحالي
_PAY_METHOD: dict[int, str] = {}        # طريقة الصرف اللي اختارها (vcash/instapay)
try:                          # توقيت القاهرة في التواريخ اللي المستخدم بيشوفها
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("Africa/Cairo")
except Exception:             # noqa: BLE001 - لو مفيش tzdata: نفس التوقيت بدون DST
    _TZ = datetime.timezone(datetime.timedelta(hours=2))
BROADCAST_TTL = 600          # ثانية: معاينة البث بتبطل بعد ١٠ دقايق لو محدش أكّد
CANCEL_WORDS = {"cancel", "الغاء", "إلغاء", "لا", "لأ", "وقف"}
BTN_REPLY = "↩️ رد على بلاغ"
BTN_REF = "💰 كسب المال"
# اسم البوت الرسمي: بيتحدّث من getMe مع كل تشغيل، والثابت ده بديل لو النداء فشل.
BOT_USERNAME = "nazzel_vid_bot"
SHARE_TEXT = "بوت ينزّل أي فيديو أو صوت من لينك 👇"
# رسالة «مفيش لينك»: نفس النص بيتقال لأي حد يكتب أمر مش موجود (زي /ref لحساب
# مش صاحب البوت)، عشان مايبانش إن فيه نظام إحالة أصلًا.
NO_LINK = "مفيش لينك في الرسالة. ابعت اللينك لوحده."
REPORT_ASK = ("اكتب مشكلتك في رسالة واحدة وأنا هوصلها لصاحب البوت.\n"
              "لو غيّرت رأيك اكتب /cancel.")
REPORT_SENT = "وصل، هنبص عليه. شكرًا 🙏"
REPORT_WAIT = 600          # ثانية: البلاغ المعلّق بيسقط لو المستخدم ساب الشات
REPORT_NOT_READY = "البلاغات مش متظبطة دلوقتي (مفيش صاحب بوت متحدد). هبلغك أول ما تتظبط."

# حد الاستخدام: البوت للعامة، وواحد بيسيء الاستخدام بيوقف البوت للكل.
# حد سخي في الدقيقة، ومن غير سقف يومي — الهدف يمنع الإغراق مش يمنع الاستخدام.
DOWNLOAD_TIMEOUT = 300          # ثانية: تنزيل واقف مش هيمنع البوت من الرد
_TIMEOUT_SLACK = 30             # ثانية زيادة قبل ما نسيب الـfuture (شبكة أمان لو المهلة نفسها فشلت)
STATUS = "⏳ جاري التنزيل من {platform}…"
STATUS_AUDIO = "🎵 بستخرج الصوت من {platform}…"   # التنزيل مش حاصل هنا: بنحوّل ملف عندنا
_JOB_TTL = 12 * 3600            # الزراير شغالة طول ما البوت شغال (نوبة واحدة ~٦ ساعات)
_KEEP_MAX_BYTES = 3 * 1024 ** 3  # سقف مكان الملفات المحفوظة (keep/): الأقدم بيتشال الأول
MIN_FREE_BYTES = 1536 * 1024 ** 2   # أرضية دنيا: أقل من كده مفيش تنزيل جديد
FREE_MARGIN = 256 * 1024 ** 2       # هامش فوق أكبر ملف ممكن، عشان الفحص مايعديش وبعدها ENOSPC
NO_SPACE = ("⚠️ المساحة على السيرفر قربت تخلص، مش هقدر أنزّل دلوقتي. "
            "جرّب تاني بعد شوية.")


def _min_free(settings) -> int:
    """الأرضية = أكبر ملف ممكن + هامش: ١.٥ جيجا لوحدها كانت بتعدّي تنزيل ٢ جيجا وتوقع ENOSPC."""
    return max(MIN_FREE_BYTES, int(getattr(settings, "max_bytes", 0) or 0) + FREE_MARGIN)


def _no_space(settings) -> bool:
    """القرص قرب يتمتلي؟ الرنر بيمتلئ فيخرب كل الطلبات اللي بعده بـENOSPC."""
    try:
        free = shutil.disk_usage(str(settings.work_dir)).free
    except OSError:
        return False
    return free < _min_free(settings)

_JOBS: dict[str, dict] = {}

# مستخدم ضغط «بلّغ عن مشكلة» ومستني يكتب: user_id => وقت الضغط.
_REPORT_PENDING: dict[int, float] = {}
# بلاغات اتبعتت للمالك: توكن => {user_id, chat_id, ts}. كل بلاغ ليه زرّ رد بتوكنه.
_REPORTS: dict[str, dict] = {}
REPORTS_PER_DAY = 3             # سقف بلاغات المستخدم في اليوم
REPORTS_PER_HOUR_GLOBAL = 20    # سقف كل البلاغات في الساعة (البوت مفتوح للعامة)
_REPORT_HOUR: list[float] = []
_REPORT_WARNED: dict[int, float] = {}
# المالك مستني يكتب: owner_id => ("send" | "reply", token)
_OWNER_PENDING: dict[int, tuple[str, str]] = {}
MAX_PARALLEL_DOWNLOADS = 4      # عدد سلوتات الناس (والسلوت المحجوز للمالك زيادة عليه)
# عمال التنزيل: واحد أكتر من السلوتات، عشان السلوت المحجوز للمالك يلاقي عامل يشتغل عليه.
_TIMED = ThreadPoolExecutor(max_workers=MAX_PARALLEL_DOWNLOADS + 1)
# مش بنستنى دور: لو السلوتات مشغولة، الطلب بيترفض فورًا برسالة مفهومة.
# قبل كده كان الـfuture بيستنى سلوت فاضي، والمهلة بتتحسب وهو مستني، فيطلع "مهلة" كاذبة.
# سعة الناس تفضل ٤ لو مفيش مالك متظبط، والمالك بياخد سلوت محجوز زيادة عليها
# (_OWNER_BUSY). قبل كده كانت سعة الناس ٣ حتى لو مفيش مالك خالص.
_BUSY = threading.Semaphore(MAX_PARALLEL_DOWNLOADS)
_OWNER_BUSY = threading.Semaphore(1)
# تنزيلات كل مستخدم شغالة دلوقتي: مستخدم واحد ماياخدش كل السلوتات.
_ACTIVE: dict[int, int] = {}
_ACTIVE_LOCK = threading.Lock()
USER_BUSY = "⏳ عندك تنزيلين شغالين بالفعل. استنى واحد يخلص وجرّب تاني."
BUSY = "⏳ البوت مشغول دلوقتي (فيه تنزيلات شغالة). جرّب تاني بعد شوية."
QUEUE = "⏳ في الطابور — فيه تنزيلات شغالة قدامك، هستنى دورك…"


# --------------------------------------------------------------------------- الحدود
PER_HOUR = 10                # حد الساعة لكل مستخدم
PER_DAY = 30                 # حد اليوم لكل مستخدم
MAX_PER_USER_ACTIVE = 2      # مستخدم واحد مايشغلش الأربع سلوتات كلهم


def _when(seconds: float) -> str:
    """صياغة بسيطة للوقت الباقي: «٤٥ دقيقة» أو «٣ ساعات»."""
    minutes = max(1, int(seconds // 60) + 1)
    if minutes < 60:
        return f"{minutes} دقيقة"
    hours = int(minutes // 60) + 1
    return f"{hours} ساعة" if hours < 24 else "بكرة"


def rate_limit_hit(user_id) -> str | None:
    """رسالة الحد لو المستخدم عدّى حده، وإلا None.

    العدّاد في ستور المستخدمين مش في الذاكرة: الرن بيقوم كل ~٦ ساعات،
    ولو الحد كان في الذاكرة أي حد ياخده من الأول مع كل رن.
    """
    if not user_id:
        return None
    hour, day, back = users_store.window(user_id)
    if hour >= PER_HOUR:
        return (f"وصلت لحد {PER_HOUR} لينك في الساعة 🙂 — تقدر ترجع بعد {_when(back['hour'])}.")
    if day >= PER_DAY:
        return (f"وصلت لحد {PER_DAY} لينك في اليوم 🙂 — تقدر ترجع بعد {_when(back['day'])}.")
    return None


def rate_note(settings, user_id) -> None:
    if not user_id:
        return
    users_store.note_download(settings, user_id)


def quota_hit(settings, user_id) -> str | None:
    """رسالة سقف الميجا اليومي، أو None لو المستخدم لسه في حده.

    السقف ده مش حد لينكات: ده حد حجم. حد اللينكات بيمنع السبام، والسقف ده بيمنع
    حساب واحد يسحب ٢٠ جيجا في الساعة من سيرفر واحد (١٠ طلبات × ٢ جيجا).
    """
    cap = int(getattr(settings, "max_mb_per_day", 0) or 0)
    if not cap or not user_id:
        return None
    owner = _owner(settings)
    if owner and int(user_id) == owner:
        return None          # صاحب البوت مش محجوز على نفسه
    used, back = users_store.bytes_today(user_id)
    if used < cap:
        return None
    return (f"وصلت لحد {cap} ميجا في اليوم 🙂 — نزّلت النهارده {used:.0f} ميجا. "
            f"تقدر ترجع بعد {_when(back)}.")


def _queue_note(bot: tg.Bot, chat_id: int, status_id: int | None) -> None:
    """يقول للمستخدم إنه في الطابور: تعديل رسالة الحالة لو فيه، أو رسالة لوحده."""
    try:
        if status_id:
            _close_status(bot, chat_id, status_id, QUEUE)
        else:
            bot.send_message(chat_id, QUEUE)
    except Exception:  # noqa: BLE001 - إشعار الطابور مش بيوقف الطلب
        pass


def _warn_text(text: str) -> str:
    """علامة تحذير واحدة بس: الرسالة اللي جاية بعلمها مش محتاجة ⚠️ زيادة."""
    text = (text or "").strip()
    if not text:
        return "⚠️ حصل خطأ."
    return text if text.startswith(("⚠️", "⏳", "🎵")) else "⚠️ " + text


def _user_slot(user_id) -> bool:
    """بيحجز سلوت للمستخدم، ويرجع False لو عنده تنزيلين شغالين بالفعل."""
    key = int(user_id or 0)
    with _ACTIVE_LOCK:
        running = _ACTIVE.get(key, 0)
        if running >= MAX_PER_USER_ACTIVE:
            return False
        _ACTIVE[key] = running + 1
        return True


def _user_slot_free(user_id) -> None:
    key = int(user_id or 0)
    with _ACTIVE_LOCK:
        running = _ACTIVE.get(key, 0) - 1
        if running <= 0:
            _ACTIVE.pop(key, None)
        else:
            _ACTIVE[key] = running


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
def _open_status(bot: tg.Bot, chat_id: int, platform_name: str,
                 template: str = STATUS) -> int | None:
    """رسالة حالة قبل التنزيل، بترجع id بتاعها عشان تتعدّل أو تتشال بعد النتيجة."""
    try:
        message = bot.send_message(chat_id, template.format(platform=platform_name))
    except tg.TelegramError as error:
        log.warning("رسالة الحالة فشلت: %s", error)
        return None
    return (message or {}).get("message_id")


def _reply_status(bot: tg.Bot, chat_id: int, status_id: int | None, text: str) -> None:
    """رد على المستخدم: بيقفل «جاري التنزيل» لو كانت معلّقة، مش يسيبها للأبد."""
    if status_id:
        _close_status(bot, chat_id, status_id, text)
    else:
        bot.send_message(chat_id, text)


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
def _slot(settings, user_id):
    """السلوت اللي الطلب ده بيحجز عليه: صاحب البوت عنده سلوت محجوز له لوحده."""
    owner = _owner(settings)
    if owner and int(user_id or 0) == owner:
        return _OWNER_BUSY
    return _BUSY


def _download_with_timeout(url: str, settings, mode: str, user_id=None,
                           on_start=None, on_wait=None):
    """تنزيل بمهلة حقيقية.

    المهلة بتتحسب جوّه التنزيل نفسه (media.download) وبتوقف الاتصال؛ `future.result`
    لوحده مش بيلغي الشغل، فسايبناه كشبكة أمان بعد المهلة بشوية.
    """
    deadline = DOWNLOAD_TIMEOUT
    if "deadline_seconds" in inspect.signature(download).parameters:
        call = lambda: download(url, settings, mode, deadline_seconds=deadline)  # noqa: E731
    else:
        call = lambda: download(url, settings, mode)  # noqa: E731
    busy = _slot(settings, user_id)
    if not busy.acquire(blocking=False):
        # مفيش سلوت فاضي: بنستنى دور بدل ما نقول «مشغول» في وش المستخدم على طول.
        if on_wait is not None:
            try:
                on_wait()
            except Exception:  # noqa: BLE001 - إشعار الطابور مش بيوقف الطلب
                pass
        wait = float(getattr(settings, "queue_wait", 0) or 0)
        if wait <= 0 or not busy.acquire(timeout=wait):
            raise MediaError(BUSY)
    if on_start is not None:
        # الحد بيتحسب لما التنزيل يبدأ فعلًا: الطلب اللي اترفض مالوش دعوة ياكل من رصيد المستخدم.
        try:
            on_start()
        except Exception:  # noqa: BLE001
            log.warning("on_start فشل", exc_info=True)
    try:
        future = _TIMED.submit(call)
    except Exception:
        busy.release()
        raise
    # السلوت بيرجع لما الشغل نفسه يخلص، مش لما المستدعي يبطل يستنى:
    # بعد مهلة الخيط لسه بينزّل، ولو رجّعنا السلوت بدري العدّاد بيفضى والتنزيلات معلّقة.
    future.add_done_callback(lambda _f: busy.release())
    try:
        return future.result(timeout=deadline + _TIMEOUT_SLACK)
    finally:
        future.cancel()      # لو لسه في الطابور بيمنعها؛ السلوت بيرجع من الـcallback


AUDIO_TIMEOUT = 300             # ثانية: نفس سقف استخراج الصوت في media


def _audio_with_timeout(source, settings, user_id=None, on_start=None, on_wait=None):
    """استخراج الصوت بمهلة، على عمال _TIMED — مش على عامل من عمال الاستقبال."""
    busy = _slot(settings, user_id)
    if not busy.acquire(blocking=False):
        if on_wait is not None:
            try:
                on_wait()
            except Exception:  # noqa: BLE001
                pass
        wait = float(getattr(settings, "queue_wait", 0) or 0)
        if wait <= 0 or not busy.acquire(timeout=wait):
            raise MediaError(BUSY)
    if on_start is not None:
        try:
            on_start()
        except Exception:  # noqa: BLE001
            log.warning("on_start فشل", exc_info=True)
    try:
        future = _TIMED.submit(_to_audio, source, settings, True)
    except Exception:
        busy.release()
        raise
    future.add_done_callback(lambda _f: busy.release())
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
            user_id: int | None = None, on_start=None, on_wait=None) -> None:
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
        items = _download_with_timeout(url, settings, mode, user_id,
                                       on_start=on_start, on_wait=on_wait)
    except TooLarge as error:
        note("فشل", error.user_message)
        _close_status(bot, chat_id, status_id, _warn_text(error.user_message))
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
        _close_status(bot, chat_id, status_id, _warn_text(error.user_message))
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
    if sent is not False:
        # سقف الميجا اليومي بيتحسب من الحجم اللي اتبعت فعلًا، مش من عدد الطلبات.
        sent_mb = sum(int(getattr(item, "size", 0) or 0) for item in items) / 1048576.0
        try:
            users_store.note_bytes(settings, user_id or chat_id, sent_mb)
        except Exception:  # noqa: BLE001 - العدّاد عمره ما يوقف تسليم
            log.warning("تسجيل الميجا فشل", exc_info=True)
    if sent is not False:
        # الإحالة بتتأهل بأول تنزيل ناجح فعلًا، مش بمجرد ما الحساب يدخل. مفيش أي
        # رسالة بتطلع لصاحب اللينك من هنا: النظام مخفي لحد ما محمد يوافق عليه.
        try:
            users_store.note_ref_qualified(settings, user_id or chat_id)
        except Exception:  # noqa: BLE001 - العدّاد عمره ما يوقف تسليم
            log.warning("تسجيل إحالة مؤهلة فشل", exc_info=True)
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
    users_store.note_platform(settings, platform.key)
    log.info("خلصت %s من %s في %.1f ثانية (%d ملف، وضع %s، fp=%s)", url, platform.key,
             time.time() - started, len(items), mode, _fp(settings, chat_id))


# --------------------------------------------------------------------------- الأوامر
def _allowed(settings, user_id) -> bool:
    """مين يقدر يستخدم البوت.

    OPEN_TO_ALL=1 معناه البوت مفتوح لأي حد (القرار الحالي: البوت للناس كلها).
    من غيره القايمة الفاضية بتقفل البوت: القايمة الفاضية كانت زمان بتفتحه لأي حد،
    وأي شخص يقدر يخلّي البوت ينزّل ويرفع ملفات على حساب صاحبه.
    """
    if not user_id:
        return False
    if getattr(settings, "open_to_all", False):
        return True
    if user_id == _owner(settings):
        return True      # صاحب البوت داخل دايمًا: البلاغات والبث بيعتمدوا عليه.
    return bool(settings.allowed_users) and user_id in settings.allowed_users


def _fp(settings, user_id) -> str:
    """بصمة قصيرة للحساب بدل رقمه.

    الريبو عام ولوجات الأكشنز بتاعته مقروءة لأي حد، فممنوع رقم شات أو رقم حساب يظهر فيها.
    البصمة (هاش من التوكن + الرقم) بتخلي الواحد يعدّ المستخدمين المختلفين ويقارنهم ببعض
    من غير ما ينشر رقم حد، ومش ممكن ترجع للرقم من غير التوكن.
    """
    key = ("video-bot-fp:" + str(getattr(settings, "token", ""))).encode("utf-8")
    return hmac.new(key, str(user_id).encode("utf-8"), hashlib.sha256).hexdigest()[:12]


def _share_link() -> str:
    """رابط المشاركة الرسمي بتاع تليجرام: المستخدم بيبعته لأصحابه بنفسه."""
    target = quote("https://t.me/" + BOT_USERNAME, safe="")
    return "https://t.me/share/url?url=%s&text=%s" % (target, quote(SHARE_TEXT, safe=""))


def _ref_link(settings, user_id) -> str:
    """لينك دعوة خاص بكل مستخدم: t.me/<البوت>?start=ref_<كود>.

    الكود بصمة مش رقم الحساب: اللينك بيتشير بين الناس على واتساب وفي الجروبات،
    ولو رقم تليجرام كان جواه يبقى رقم حساب حقيقي منتشر. البصمة مش ممكن ترجع للرقم
    من غير توكن البوت، وهي نفسها اللي بتظهر في التقارير.
    """
    return "https://t.me/%s?start=%s%s" % (BOT_USERNAME, REF_PREFIX, _fp(settings, user_id))


def _ref_owner(settings, code: str):
    """صاحب اللينك من الكود، أو None لو الكود مش بتاع حد في الستور."""
    code = (code or "").strip().lower()
    if not code:
        return None
    for uid in users_store.all_ids():
        if _fp(settings, uid) == code:
            return uid
    return None


def _cairo_midnight(ts) -> float:
    """بداية اليوم بتوقيت القاهرة (بالثواني) لوقت معيّن."""
    moment = datetime.datetime.fromtimestamp(float(ts or 0), _TZ)
    start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return start.timestamp()


def _stamp(ts) -> str:
    """تاريخ مقروء بتوقيت القاهرة، و«—» لو مفيش قيمة."""
    try:
        return datetime.datetime.fromtimestamp(int(ts), _TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return "—"


def _ref_view(settings, user_id):
    """نص /ref وزرار طلب السحب (لو النقط وصلت الهدف)، من غير أي إعادة حساب للنقط."""
    st = users_store.ref_stats(user_id)
    if st["pts"] >= st["goal"]:
        balance = "رصيدك: %d نقطة = %d جنيه (عدّيت الهدف)" % (st["pts"], st["pts"])
    else:
        balance = "رصيدك: %d من %d نقطة — يعني %d جنيه" % (st["pts"], st["goal"], st["pts"])
    lines = [REF_INTRO, _ref_link(settings, user_id), "", balance,
             "المؤهلون: %d" % st["ok"]]
    if st["log"]:
        lines += ["", "آخر الإحالات:"]
        for ts, points in reversed(st["log"]):
            lines.append("• %s — %d نقطة" % (_stamp(ts), int(points)))
    markup = None
    if st["pts"] >= st["goal"]:
        payout = users_store.payout_get(user_id)
        if payout.get("state") == "pending":
            lines += ["", "طلب السحب بتاعك تحت المراجعة."]
        elif payout.get("state") == "approved":
            lines += ["", "تمت الموافقة على طلبك، والتحويل جاي خلال يومين.",
                      "نقطك معاك لحد ما توصلك الفلوس."]
        else:
            markup = json.dumps({"inline_keyboard": [[{"text": BTN_PAYOUT,
                                                       "callback_data": "wd:req"}]]},
                                ensure_ascii=False)
    return "\n".join(lines), markup


def _wallet_pending(user_id) -> bool:
    stamp = _WALLET_PENDING.get(int(user_id))
    if not stamp:
        return False
    if time.time() - stamp > WALLET_WAIT:
        _WALLET_PENDING.pop(int(user_id), None)
        return False
    return True


def _pay_address_clean(text: str, method: str) -> str:
    """عنوان التحويل حسب الطريقة: إنستاباي بيقبل رقم موبايل أو عنوان name@instapay."""
    if method == "instapay":
        raw = (text or "").strip()
        if INSTAPAY_RE.match(raw):
            return raw[:120]
        return _wallet_clean(raw)
    return _wallet_clean(text)


def _wallet_clean(text: str) -> str:
    """رقم المحفظة زي ما المستخدم كتبه: مسافات وشرطات و+20 بتتشال، والباقي 11 رقم."""
    digits = re.sub(r"[^\d]", "", text or "")
    if digits.startswith("0020"):
        digits = digits[4:]
    elif digits.startswith("20") and len(digits) == 12:
        digits = digits[2:]
    if len(digits) == 10 and digits.startswith("1"):
        digits = "0" + digits
    return digits if WALLET_RE.match(digits) else ""


def _payout_message(name, username, ok_count, first_ts, last_ts, points, goal, wallet,
                    ts, share="", method="") -> str:
    """شكل رسالة الطلب: نفس الشكل للحقيقي والتجربة، عشان اللي يشوف التجربة يشوف الحقيقي."""
    label = "عنوان إنستاباي" if method == "instapay" else "المحفظة"
    return ("💰 طلب سحب جديد\n"
            "الاسم: %s\n"
            "اليوزرنيم: %s\n"
            "عدد المؤهلين: %d\n"
            "أول إحالة: %s\n"
            "آخر إحالة: %s\n"
            "إجمالي النقط: %d من %d\n"
            "المبلغ: %d جنيه\n"
            "طريقة الصرف: %s\n"
            "%s: %s\n"
            "المشاركة: %s\n"
            "وقت الطلب: %s"
            % (name or "مفيش", username, ok_count, _stamp(first_ts), _stamp(last_ts),
               points, goal, points, PAY_METHODS.get(method or "vcash", "فودافون كاش"),
               label, wallet or "—", share or "—", _stamp(ts)))


def _payout_owner_text(user_id) -> str:
    """رسالة المالك: تفاصيل الطلب بس، ومن غير أي رقم حساب — البصمة بتظهر في التقارير."""
    st = users_store.ref_stats(user_id)
    who = users_store.profile(user_id)
    payout = users_store.payout_get(user_id)
    username = ("@" + who["username"]) if who.get("username") else "مفيش"
    return _payout_message(who["name"], username, st["ok"], st["first_ts"], st["last_ts"],
                           int(payout.get("pts") or st["pts"]), st["goal"],
                           payout.get("wallet"), payout.get("ts"), payout.get("share"),
                           payout.get("method"))


def _demo_start(user_id) -> dict:
    """بداية جلسة تجربة للمالك: الحالة في الذاكرة بس، مفيش أي كتابة في الستور."""
    demo = {"pts": 0, "ok": 0, "log": [], "payout": None}
    _DEMO[int(user_id)] = demo
    return demo


def _demo_view(user_id):
    demo = _DEMO.get(int(user_id)) or _demo_start(user_id)
    lines = [DEMO_INTRO, "",
             "النقط: %d من %d" % (demo["pts"], users_store.POINT_GOAL),
             "المؤهلين: %d" % demo["ok"]]
    if demo["log"]:
        lines += ["", "آخر الإحالات:"]
        for ts, points in reversed(demo["log"][-5:]):
            lines.append("• %s — %d نقطة" % (_stamp(ts), int(points)))
    rows = []
    if demo["pts"] < users_store.POINT_GOAL:
        rows = [[{"text": DEMO_REF_BTN, "callback_data": "dm:ref"}]]
    elif (demo.get("payout") or {}).get("state") == "pending":
        lines += ["", "طلب السحب (تجربة) تحت المراجعة."]
    else:
        rows = [[{"text": BTN_PAYOUT, "callback_data": "dm:req"}]]
    markup = json.dumps({"inline_keyboard": rows}, ensure_ascii=False) if rows else None
    return "\n".join(lines), markup


def _demo_referral(user_id) -> None:
    """إحالة وهمية بنفس معادلة النقط الحقيقية: نفس النسبة ونفس قاعدة الإقفال."""
    demo = _DEMO.get(int(user_id)) or _demo_start(user_id)
    points = users_store._points_award(users_store.POINT_GOAL - demo["pts"])
    demo["pts"] += points
    demo["ok"] += 1
    demo["log"].append([int(time.time()), points])


def _demo_wallet_pending(user_id) -> bool:
    stamp = _DEMO_WALLET.get(int(user_id))
    if not stamp:
        return False
    if time.time() - stamp > WALLET_WAIT:
        _DEMO_WALLET.pop(int(user_id), None)
        return False
    return True


def _demo_wallet_take(bot: tg.Bot, settings, chat_id: int, user_id, text: str) -> None:
    if (text or "").strip().lower() in CANCEL_WORDS:
        _DEMO_WALLET.pop(int(user_id), None)
        bot.send_message(chat_id, "تمام، طلب السحب (تجربة) اتلغى.")
        return
    wallet = _wallet_clean(text)
    if not wallet:
        _DEMO_WALLET[int(user_id)] = time.time()
        bot.send_message(chat_id, WALLET_BAD)
        return
    _DEMO_WALLET.pop(int(user_id), None)
    demo = _DEMO.get(int(user_id)) or _demo_start(user_id)
    demo["payout"] = {"id": "demo", "ts": int(time.time()), "wallet": wallet,
                      "pts": demo["pts"], "state": "pending"}
    bot.send_message(chat_id, DEMO_SAVED)
    owner = _owner(settings)
    if not owner:
        return
    log = demo.get("log") or []
    who = users_store.profile(user_id)
    username = ("@" + who["username"]) if who.get("username") else "مفيش"
    body = _payout_message(who["name"], username, demo["ok"],
                           log[0][0] if log else None, log[-1][0] if log else None,
                           demo["payout"]["pts"], users_store.POINT_GOAL,
                           wallet, demo["payout"]["ts"], "(تجربة)")
    markup = json.dumps({"inline_keyboard": [[
        {"text": "✅ موافقة", "callback_data": "dm:ok"},
        {"text": "❌ رفض", "callback_data": "dm:no"}]]}, ensure_ascii=False)
    bot.send_message(owner, DEMO_MARK + "\n\n" + body, reply_markup=markup)


def _share_pending(user_id) -> bool:
    stamp = _SHARE_PENDING.get(int(user_id))
    if not stamp:
        return False
    if time.time() - stamp > WALLET_WAIT:
        _SHARE_PENDING.pop(int(user_id), None)
        return False
    return True


def _share_clean(text: str) -> str:
    """لينك المشاركة: أول كلمة شكلها لينك http(s) فيه دومين. غير كده فاضي."""
    for chunk in (text or "").split():
        chunk = chunk.strip().strip("<>\"'")
        if SHARE_URL.match(chunk):
            return chunk[:400]
    return ""


def _share_take(bot: tg.Bot, settings, chat_id: int, user_id, text: str) -> None:
    """الخطوة الأولى في السحب: لينك مشاركة البوت على السوشيال، وبعدها رقم المحفظة."""
    if (text or "").strip().lower() in CANCEL_WORDS:
        _SHARE_PENDING.pop(int(user_id), None)
        bot.send_message(chat_id, "تمام، طلب السحب اتلغى.")
        return
    link = _share_clean(text)
    if not link:
        _SHARE_PENDING[int(user_id)] = time.time()
        bot.send_message(chat_id, SHARE_BAD)
        return
    _SHARE_PENDING.pop(int(user_id), None)
    _SHARE_LINK[int(user_id)] = link
    _PAY_METHOD.pop(int(user_id), None)
    bot.send_message(chat_id, PAY_ASK, reply_markup=PAY_ASK_MARKUP)


def _wallet_take(bot: tg.Bot, settings, chat_id: int, user_id, text: str) -> None:
    """اللي بعد زرار طلب السحب: رقم المحفظة، وبعده رسالة للمالك بالأزرار."""
    if (text or "").strip().lower() in CANCEL_WORDS:
        _WALLET_PENDING.pop(int(user_id), None)
        bot.send_message(chat_id, "تمام، طلب السحب اتلغى.")
        return
    method = _PAY_METHOD.get(int(user_id)) or "vcash"
    wallet = _pay_address_clean(text, method)
    if not wallet:
        # عنوان غلط: السؤال بيفضل مفتوح لحد ما يكتب حاجة صح أو يلغي — بدل ما يضطر
        # يدوس الزرار من الأول كل مرة.
        _WALLET_PENDING[int(user_id)] = time.time()
        bot.send_message(chat_id, WALLET_BAD[method])
        return
    _WALLET_PENDING.pop(int(user_id), None)
    share = _SHARE_LINK.pop(int(user_id), "")
    if not share:
        # مفيش مشاركة محفوظة: نرجع لخطوة اللينك بدل ما الطلب يتبعت ناقص.
        _SHARE_PENDING[int(user_id)] = time.time()
        bot.send_message(chat_id, SHARE_NEEDED)
        return
    method = _PAY_METHOD.pop(int(user_id), method)
    token = users_store.request_payout(settings, user_id, wallet, share, method)
    if not token:
        bot.send_message(chat_id, WALLET_DUP)
        return
    bot.send_message(chat_id, WALLET_SAVED)
    try:
        users_store.flush(settings, force=True)   # الطلب يعيش لو الرن اتقفل
    except Exception:  # noqa: BLE001
        log.warning("حفظ طلب السحب فورًا فشل", exc_info=True)
    owner = _owner(settings)
    if not owner:
        return
    markup = json.dumps({"inline_keyboard": [[
        {"text": "✅ موافقة", "callback_data": "wd:ok:" + token},
        {"text": "❌ رفض", "callback_data": "wd:no:" + token}]]}, ensure_ascii=False)
    try:
        bot.send_message(owner, _payout_owner_text(user_id), reply_markup=markup)
    except tg.TelegramError as error:
        log.warning("رسالة طلب السحب للمالك فشلت: %s", error)


def _payout_tell_user(bot: tg.Bot, settings, user_id, approved: bool,
                      demo: bool = False) -> None:
    """رد للمستخدم على قرار المالك. مفيش تحويل تلقائي: الموافقة رسالة، والفلوس بيده."""
    if approved:
        text = ("✅ تمت الموافقة على طلب السحب، والتحويل جاي خلال يومين.\n"
                "نقطك لسه معاك، وبتتصفّر بس بعد ما الفلوس توصلك.\n"
                "كل نقطة = جنيه، فأي إحالة جديدة قبل ما تستلم بتزيد المبلغ.")
    else:
        text = ("طلب السحب اتراجع دلوقتي. نقطك زي ما هي، وتقدر تطلب تاني بعدين."
                + REJECT_CAN_RESEND)
    if demo:
        text = "🧪 تجربة: " + text
    try:
        bot.send_message(int(user_id), text)
    except tg.TelegramError as error:
        log.warning("رسالة قرار السحب للمستخدم فشلت (fp=%s): %s", _fp(settings, user_id), error)


def _payout_tell_paid(bot: tg.Bot, settings, user_id, paid: int = 0, left: int = 0,
                      demo: bool = False) -> None:
    """بعد التحويل الفعلي بس: المبلغ المتحوّل بيتخصم، والباقي بيفضل في الرصيد."""
    text = "✅ تم تحويل %d جنيه." % int(paid)
    if int(left) > 0:
        text += "\nرصيدك المتبقي: %d نقطة = %d جنيه." % (int(left), int(left))
    else:
        text += "\nرصيدك بقى صفر، وممكن تبدأ تجمع من جديد."
    if demo:
        text = "🧪 تجربة: " + text
    try:
        bot.send_message(int(user_id), text)
    except tg.TelegramError as error:
        log.warning("رسالة التحويل للمستخدم فشلت (fp=%s): %s", _fp(settings, user_id), error)


def _ref_capture(settings, user_id, is_new, text: str) -> None:
    """لو الرسالة /start جواها كود لينك: بنربط الحساب الجديد بصاحب اللينك.

    الحساب القديم (اللي كان في الستور قبل كده) مابيتحسبش إحالة جديدة: هو مش «حساب
    جديد دخل من لينك»، ومحمد قال الكلام ده بالنص. عشان كده is_new شرط.
    """
    if not is_new:
        return
    parts = text.split(None, 1)
    if len(parts) < 2:
        return
    payload = parts[1].strip()
    if not payload.lower().startswith(REF_PREFIX):
        return
    referrer = _ref_owner(settings, payload[len(REF_PREFIX):])
    if not referrer:
        return
    if users_store.note_ref(settings, user_id, referrer):
        log.info("إحالة: حساب جديد اتربط بصاحب لينك (fp=%s)", _fp(settings, referrer))
        # كتابة فورية: الربط لازم يعيش لو الرن اتقفل قبل دورة الحفظ (٥ دقايق). من غير
        # كده حساب جديد يقدر يرجع بعد restart وياخد إحالة تانية.
        try:
            users_store.flush(settings, force=True)
        except Exception:  # noqa: BLE001 - الحفظ عمره ما يوقف رسالة
            log.warning("حفظ الإحالة فورًا فشل", exc_info=True)


def _keyboard(settings, user_id) -> str:
    """الكيبورد الثابت: ٣ زراير لكل مستخدم، و٣ زيادة لصاحب البوت بس."""
    rows = [[{"text": BTN_START}], [{"text": BTN_REF}],
            [{"text": BTN_REPORT}, {"text": BTN_SHARE}]]
    if _owner(settings) and user_id == _owner(settings):
        rows += [[{"text": BTN_STATS}, {"text": BTN_SEND}], [{"text": BTN_REPLY}]]
    return json.dumps({"keyboard": rows, "resize_keyboard": True}, ensure_ascii=False)


def _share_markup() -> str:
    return json.dumps({"inline_keyboard": [[{"text": SHARE_BUTTON, "url": _share_link()}]]},
                      ensure_ascii=False)


DAY = 86400
ACTIVE_NOW = 900          # «النشطين دلوقتي» = حركة على البوت في آخر ١٥ دقيقة
USERS_PER_PAGE = 20
BTN_ALL_USERS = "👥 إظهار جميع المستخدمين"
PLATFORM_NAMES = {"tiktok": "تيك توك", "instagram": "إنستجرام", "facebook": "فيسبوك",
                  "twitter": "إكس", "x": "إكس", "reddit": "ريديت", "threads": "ثريدز",
                  "snapchat": "سناب", "pinterest": "بنترست", "youtube": "يوتيوب"}


def _platform_name(key: str) -> str:
    return PLATFORM_NAMES.get((key or "").lower(), key or "—")


def _stats_rows(settings) -> list[tuple]:
    """صفوف قائمة المستخدمين: (تنزيلات، نقط، مشاركات، الاسم) مرتبة زي ما محمد طلب."""
    rows = []
    for uid in users_store.all_ids():
        st = users_store.stats(uid)
        ref = users_store.ref_stats(uid)
        who = users_store.profile(uid)
        rows.append((int(st.get("downloads") or 0), int(ref.get("pts") or 0),
                     int(ref.get("ok") or 0), who.get("name") or "بدون اسم"))
    rows.sort(key=lambda row: (-row[0], -row[1]))
    return rows


def _stats_text(settings) -> tuple[str, str | None]:
    """لوحة المالك: ستة أرقام بس، وزرار قائمة المستخدمين. مفيش أرقام حسابات."""
    ids = users_store.all_ids()
    now = time.time()
    today = _cairo_midnight(now)
    active = active_day = new_today = new_week = new_month = 0
    for uid in ids:
        st = users_store.stats(uid)
        first = float(st.get("first") or 0)
        last = float(st.get("last") or st.get("first") or 0)
        if last and now - last <= ACTIVE_NOW:
            active += 1
        if last and now - last <= DAY:
            active_day += 1
        if first >= today:
            new_today += 1
        if first >= now - 7 * DAY:
            new_week += 1
        if first >= now - 30 * DAY:
            new_month += 1
    top_key, top_count = users_store.top_platform(settings)
    lines = ["📊 إحصائيات البوت", "",
             "👥 عدد المستخدمين: %d" % len(ids),
             "🟢 النشطين دلوقتي (آخر ١٥ دقيقة): %d" % active,
             "🕐 آخر ٢٤ ساعة: %d" % active_day,
             "🆕 الجدد اليوم: %d" % new_today,
             "📅 الجدد خلال أسبوع: %d" % new_week,
             "🗓 الجدد خلال شهر: %d" % new_month,
             "🏆 المنصة الأكثر استخدامًا: %s (%d)" % (_platform_name(top_key), top_count)
             if top_count else "🏆 المنصة الأكثر استخدامًا: — (مفيش تنزيل مسجل لسه)"]
    markup = json.dumps({"inline_keyboard": [[{"text": BTN_ALL_USERS, "callback_data": "u:p:0"}]]},
                        ensure_ascii=False)
    return "\n".join(lines), markup


def _users_page(settings, page: int) -> tuple[str, str]:
    """صفحة من قائمة المستخدمين: الاسم الظاهر + مشاركات + نقط + تنزيلات."""
    rows = _stats_rows(settings)
    pages = max(1, (len(rows) + USERS_PER_PAGE - 1) // USERS_PER_PAGE)
    page = max(0, min(int(page or 0), pages - 1))
    chunk = rows[page * USERS_PER_PAGE:(page + 1) * USERS_PER_PAGE]
    lines = ["👥 كل المستخدمين (%d) — صفحة %d من %d" % (len(rows), page + 1, pages), ""]
    if not chunk:
        lines.append("مفيش مستخدمين لسه.")
    for index, (downloads, points, refs, name) in enumerate(chunk, page * USERS_PER_PAGE + 1):
        lines.append("%d. %s\n   مشاركات: %d · نقط: %d · تنزيلات: %d"
                     % (index, name, refs, points, downloads))
    nav = []
    if page > 0:
        nav.append({"text": "⬅️ السابق", "callback_data": "u:p:%d" % (page - 1)})
    if page + 1 < pages:
        nav.append({"text": "التالي ➡️", "callback_data": "u:p:%d" % (page + 1)})
    markup = json.dumps({"inline_keyboard": [nav] if nav else []}, ensure_ascii=False)
    return "\n".join(lines), markup


def _report_pending(user_id) -> bool:
    stamp = _REPORT_PENDING.get(user_id)
    if not stamp:
        return False
    if time.time() - stamp > REPORT_WAIT:
        _REPORT_PENDING.pop(user_id, None)
        return False
    return True


def _owner(settings) -> int:
    return int(getattr(settings, "owner_id", 0) or 0)


def _warn_owner_once(bot: tg.Bot, settings, owner: int, user_id) -> None:
    """إشعار واحد بس للمالك إن المستخدم عدّى حد البلاغات — مش إشعار مع كل محاولة."""
    last = _REPORT_WARNED.get(int(user_id))
    if last and time.time() - last < 86400:
        return
    _REPORT_WARNED[int(user_id)] = time.time()
    try:
        bot.send_message(owner, "⚠️ المستخدم %s عدّى حد البلاغات (%d في اليوم)."
                         % (_fp(settings, user_id), REPORTS_PER_DAY))
    except tg.TelegramError as error:
        log.warning("إشعار حد البلاغات فشل: %s", error)


def _new_report_token(user_id, chat_id) -> str:
    """توكن قصير لكل بلاغ: بيه المالك يرد على البلاغ ده بالذات."""
    token = secrets.token_hex(4)
    _REPORTS[token] = {"user_id": user_id, "chat_id": chat_id, "ts": time.time()}
    if len(_REPORTS) > 200:                     # الأحدث بس، مش سجل دايم
        for old in sorted(_REPORTS, key=lambda k: _REPORTS[k]["ts"])[:-200]:
            _REPORTS.pop(old, None)
    return token


def _send_owner_reply(bot: tg.Bot, chat_id: int, token: str, text: str) -> None:
    """رد المالك بيروح لصاحب البلاغ ده لوحده. مفيش أي حد تاني بيشوفه."""
    report = _REPORTS.get(token)
    if not report:
        bot.send_message(chat_id, "البلاغ ده قديم ومش محفوظ عندي. اطلب من المستخدم يبعت تاني.")
        return
    # الخاص مش الشات اللي جه منه البلاغ: بلاغ من جروب لو اتبعت على chat_id
    # هيقراه الجروب كله، وصاحب البلاغ نفسه ممكن مايشوفوش.
    target = report.get("user_id") or report.get("chat_id")
    try:
        bot.send_message(target, "✉️ رد من صاحب البوت:\n\n" + text)
    except tg.TelegramError as error:
        log.warning("الرد على بلاغ فشل: %s", error)
        bot.send_message(chat_id, "مش قادر أوصل الرد للمستخدم ده.")
        return
    bot.send_message(chat_id, "اتبعت لصاحب البلاغ.")
    log.info("رد على بلاغ اتبعت")


def _send_report(bot: tg.Bot, settings, chat_id: int, user_id, message: dict,
                 status_id: int | None = None) -> None:
    """بلاغ المستخدم بيوصل لصاحب البوت هو بس. مفيش أي بيانات لمستخدم تاني بتتبعت."""
    _REPORT_PENDING.pop(user_id, None)
    owner = _owner(settings)
    body = (message.get("text") or "").strip()
    if not owner:
        log.warning("بلاغ من fp=%s اتضاع: مفيش owner_id", _fp(settings, user_id))
        _reply_status(bot, chat_id, status_id, REPORT_NOT_READY)
        return
    who = message.get("from") or {}
    name = " ".join(str(x) for x in (who.get("first_name"), who.get("last_name")) if x) or "بدون اسم"
    username = ("@" + who["username"]) if who.get("username") else "بدون يوزر"
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime())
    count, back = users_store.reports_window(user_id)
    if count >= REPORTS_PER_DAY:
        _warn_owner_once(bot, settings, owner, user_id)
        _reply_status(bot, chat_id, status_id,
                      f"وصلت لحد {REPORTS_PER_DAY} بلاغات في اليوم. جرّب بعد {_when(back)}.")
        return
    now = time.time()
    _REPORT_HOUR[:] = [t for t in _REPORT_HOUR if now - t < 3600]
    if len(_REPORT_HOUR) >= REPORTS_PER_HOUR_GLOBAL:
        _reply_status(bot, chat_id, status_id, "البلاغات كتير دلوقتي، جرّب بعد شوية.")
        return
    _REPORT_HOUR.append(now)
    users_store.note_report(settings, user_id)
    head = "🛠 بلاغ جديد\nمن: %s (%s)\nid: %s\nالوقت: %s\n\n" % (name, username, user_id, stamp)
    token = _new_report_token(user_id, chat_id)
    reply_markup = json.dumps({"inline_keyboard": [[{"text": BTN_REPLY,
                                                     "callback_data": "rep:" + token}]]},
                              ensure_ascii=False)
    try:
        bot.send_message(owner, head + body, reply_markup=reply_markup)
    except tg.TelegramError as error:
        log.warning("البلاغ مش راح لصاحب البوت: %s", error)
        _reply_status(bot, chat_id, status_id,
                      "مش قادر أوصل البلاغ دلوقتي. جرّب تاني بعد شوية.")
        return
    log.info("بلاغ من fp=%s اتبعت لصاحب البوت", _fp(settings, user_id))
    _reply_status(bot, chat_id, status_id, REPORT_SENT)


# بث مستني تأكيد صاحب البوت: owner_id => {text, targets, ts}
_BROADCAST_PENDING: dict[int, dict] = {}


def _broadcast_targets(settings, user_id) -> list[int]:
    """اللي البث هيروحلهم: المسموحين بس، من غير صاحب البوت نفسه."""
    # المسموحين بس: اللستة فيها ناس اتشالت من ALLOWED_USERS، والبوت بيرفضهم دلوقتي.
    return [uid for uid in users_store.all_ids()
            if uid != user_id and _allowed(settings, uid)]


def _broadcast(bot: tg.Bot, settings, chat_id: int, user_id, text: str) -> None:
    """/broadcast <الرسالة>: معاينة وتأكيد — مش بيبعت حاجة لوحده.

    محمد طلب إن البث مايتبعتش بمجرد ما يكتب الرسالة: لازم يشوف النص وعدد اللي
    هيوصلهم ويأكّد بنفسه. مفيش رسالة بتطلع لحد قبل ضغطة التأكيد.
    """
    if not _owner(settings) or user_id != _owner(settings):
        bot.send_message(chat_id, "الأمر ده لصاحب البوت بس.")
        return
    body = text[len("/broadcast"):].strip() if text.lower().startswith("/broadcast") else text.strip()
    if not body:
        bot.send_message(chat_id, "اكتب: /broadcast <الرسالة>")
        return
    targets = _broadcast_targets(settings, user_id)
    _BROADCAST_PENDING[user_id] = {"text": body, "targets": targets, "ts": time.time()}
    markup = json.dumps({"inline_keyboard": [[
        {"text": BTN_BC_OK, "callback_data": "bc:ok"},
        {"text": BTN_BC_NO, "callback_data": "bc:no"}]]}, ensure_ascii=False)
    bot.send_message(
        chat_id,
        "📣 معاينة البث — هيتبعت لـ%d حساب:\n\n%s\n\n"
        "مفيش حاجة اتبعتت. «%s» يبعته، و«%s» يلغيه." % (len(targets), body, BTN_BC_OK, BTN_BC_NO),
        reply_markup=markup)
    log.info("بث: معاينة لـ%d حساب — مستني تأكيد صاحب البوت", len(targets))


def _broadcast_cancel(bot: tg.Bot, chat_id: int, user_id) -> bool:
    """بيلغي البث المعلّق لو فيه. بيرجع True لو كان فيه حاجة اتلغت."""
    if _BROADCAST_PENDING.pop(user_id, None) is None:
        return False
    bot.send_message(chat_id, "تمام، مفيش حاجة اتبعتت.")
    return True


def _broadcast_send(bot: tg.Bot, settings, chat_id: int, user_id) -> None:
    """التأكيد نفسه: هنا بس الرسالة بتطلع للناس."""
    pending = _BROADCAST_PENDING.pop(user_id, None)
    if not pending:
        bot.send_message(chat_id, "مفيش بث مستني تأكيد. اكتب الرسالة من الأول.")
        return
    if time.time() - float(pending.get("ts") or 0) > BROADCAST_TTL:
        bot.send_message(chat_id, "المعاينة دي قعدت أكتر من %d دقايق، فمش هبعت حاجة. "
                                  "اكتب الرسالة من الأول." % (BROADCAST_TTL // 60))
        return
    body = pending.get("text") or ""
    targets = [uid for uid in (pending.get("targets") or []) if _allowed(settings, uid)]
    ok = fail = 0
    for target in targets:
        try:
            bot.send_message(target, body)
            ok += 1
        except tg.TelegramError as error:
            fail += 1
            log.warning("بث فشل لمستخدم fp=%s: %s", _fp(settings, target), error)
    # الأرقام مش بتظهر في الرد: صاحب البوت بياخد عدّاد، مش لستة حسابات.
    bot.send_message(chat_id, "البث خلص: وصل %d، فشل %d (من %d)." % (ok, fail, len(targets)))
    log.info("بث: وصل %d فشل %d", ok, fail)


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

    who = message.get("from") or {}
    name = " ".join(str(x) for x in (who.get("first_name"), who.get("last_name")) if x)
    low = text.lower()
    # الترحيب مرة واحدة بس. قبل كده أول رسالة كانت بتاخد ترحيب "أول مرة" وبعده ترحيب
    # /start على طول، فنفس الرسالة كانت بتنزل مرتين ورا بعض في الشات. اللي بيبعت
    # الترحيب بنفسه (/start أو زرار ▶️ بدء) مابياخدش ترحيب زيادة من هنا.
    greets_itself = low.startswith("/start") or text == BTN_START
    is_new = users_store.remember(settings, user_id, name, who.get("username") or "")
    if is_new and not greets_itself:
        # أول مرة: الكيبورد لازم يبان من غير ما نطلب منه /start
        try:
            bot.send_message(chat_id, WELCOME, reply_markup=_keyboard(settings, user_id))
        except tg.TelegramError as error:
            log.warning("كيبورد الترحيب فشل: %s", error)
    if low.startswith("/start"):
        _ref_capture(settings, user_id, is_new, text)
        bot.send_message(chat_id, WELCOME, reply_markup=_keyboard(settings, user_id))
        return
    if low.startswith("/ref"):
        # مفتوح لكل المستخدمين من ١١:٤٣ م (محمد وافق على الإطلاق للكل).
        text_out, markup = _ref_view(settings, user_id)
        bot.send_message(chat_id, text_out, reply_markup=markup)
        return
    if low.startswith("/demo"):
        # وضع التجربة: لصاحب البوت بس، وحالته في الذاكرة مش في الستور.
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, NO_LINK)
            return
        _demo_start(user_id)
        text_out, markup = _demo_view(user_id)
        bot.send_message(chat_id, text_out, reply_markup=markup)
        return
    if low.startswith("/help"):
        bot.send_message(chat_id, HELP)
        return
    if low.startswith("/id"):
        bot.send_message(chat_id, f"chat_id: {chat_id}\nuser_id: {user_id}")
        return
    if low.startswith("/cancel"):
        had_report = bool(_REPORT_PENDING.pop(user_id, None))
        had_owner = bool(_OWNER_PENDING.pop(user_id, None))
        had_broadcast = bool(_BROADCAST_PENDING.pop(user_id, None))
        had_wallet = bool(_WALLET_PENDING.pop(user_id, None))
        had_share = bool(_SHARE_PENDING.pop(user_id, None))
        _SHARE_LINK.pop(user_id, None)
        if had_report or had_owner or had_broadcast or had_wallet or had_share:
            bot.send_message(chat_id, "تمام، لغيت اللي كان معلّق.")
        else:
            bot.send_message(chat_id, "مفيش حاجة معلّقة تلغيها.")
        return
    if low.startswith("/broadcast"):
        _broadcast(bot, settings, chat_id, user_id, text)
        return
    # كلمة إلغاء وأنا مستني تأكيد بث: مفيش حاجة تتبعت.
    if _BROADCAST_PENDING.get(user_id) and low.strip() in CANCEL_WORDS:
        _broadcast_cancel(bot, chat_id, user_id)
        return
    # المالك مستني يكتب: رسالة بث، أو رد على بلاغ
    owner_waiting = _OWNER_PENDING.get(user_id)
    if owner_waiting and _owner(settings) and user_id == _owner(settings):
        kind, token = owner_waiting
        if extract_url(text):
            # لينك = تنزيل عادي. من غير كده أول رسالة للمالك كانت هتتبعت
            # للمستخدم كأنها رد، والتنزيل مايحصلش.
            _OWNER_PENDING.pop(user_id, None)
            bot.send_message(chat_id, "ده لينك، فنزّلته عادي. الرد اتلغى — اضغط ↩️ رد على بلاغ من الكيبورد لو لسه عايز.")
        else:
            _OWNER_PENDING.pop(user_id, None)
            if kind == "reply":
                _send_owner_reply(bot, chat_id, token, text)
                return
            if kind == "send":
                if text.strip().lower() in CANCEL_WORDS:
                    bot.send_message(chat_id, "تمام، مفيش حاجة اتبعتت.")
                    return
                _broadcast(bot, settings, chat_id, user_id, "/broadcast " + text)
                return
    if _report_pending(user_id):
        # اللي بعد زر البلاغ هو البلاغ نفسه — حتى لو فيه لينك جواه.
        _send_report(bot, settings, chat_id, user_id, message, status_id)
        return
    if _share_pending(user_id):
        _share_take(bot, settings, chat_id, user_id, text)
        return
    if _wallet_pending(user_id):
        # اللي بعد زرار طلب السحب هو رقم المحفظة: مش لينك، ومش بلاغ.
        _wallet_take(bot, settings, chat_id, user_id, text)
        return
    if _demo_wallet_pending(user_id):
        _demo_wallet_take(bot, settings, chat_id, user_id, text)
        return

    # زراير الكيبورد الثابت: الضغط بيبعت نص، وبنترجمه لنفس الوظيفة
    if text == BTN_START:
        bot.send_message(chat_id, WELCOME, reply_markup=_keyboard(settings, user_id))
        return
    if text == BTN_REF:
        text_out, markup = _ref_view(settings, user_id)
        bot.send_message(chat_id, text_out, reply_markup=markup)
        return
    if text == BTN_SHARE:
        bot.send_message(chat_id, "ابعت البوت لأصحابك 👇", reply_markup=_share_markup())
        return
    if text == BTN_REPORT:
        if _owner(settings) and user_id == _owner(settings):
            bot.send_message(chat_id, "البلاغات بتروح لك إنت. جرّب الزرار من حساب تاني.")
            return
        _REPORT_PENDING[user_id] = time.time()
        bot.send_message(chat_id, REPORT_ASK)
        return
    if text in (BTN_STATS, BTN_SEND, BTN_REPLY):
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        if text == BTN_STATS:
            stats_text, stats_markup = _stats_text(settings)
            bot.send_message(chat_id, stats_text, reply_markup=stats_markup)
            return
        if text == BTN_SEND:
            _OWNER_PENDING[user_id] = ("send", "")
            bot.send_message(chat_id, "اكتب الرسالة اللي عايز تبعتها لكل اللي استخدموا البوت. "
                                      "/cancel للإلغاء.")
            return
        # BTN_REPLY: آخر البلاغات كأزرار
        recent = sorted(_REPORTS.items(), key=lambda kv: -kv[1]["ts"])[:5]
        if not recent:
            bot.send_message(chat_id, "مفيش بلاغات محفوظة دلوقتي.")
            return
        buttons = [[{"text": "↩️ بلاغ %d" % (index + 1),
                     "callback_data": "rep:" + token}] for index, (token, _) in enumerate(recent)]
        bot.send_message(chat_id, "اختار البلاغ اللي عايز ترد عليه:",
                         reply_markup=json.dumps({"inline_keyboard": buttons}, ensure_ascii=False))
        return
    # فحص المساحة بعد الأوامر: /start و/help و/id لازم يردوا حتى لو القرص مليان.
    # ولو فيه إقرار معلّق بيتقفل برسالة المساحة، مش يفضل "جاري التنزيل" للأبد.
    if _no_space(settings):
        if status_id:
            _close_status(bot, chat_id, status_id, NO_SPACE)
        else:
            bot.send_message(chat_id, NO_SPACE)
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
        bot.send_message(chat_id, NO_LINK)
        return

    # يوتيوب متوقف مؤقتًا: بنقولها من أول لحظة بدل ما نجرّب yt-dlp ونقع في bot-check
    # ونطلّع رسالة مضللة أو نوعد بميعاد مش مضمون.
    if detect(url).key == "youtube":
        if status_id:
            _close_status(bot, chat_id, status_id, YOUTUBE_UNSUPPORTED)
        else:
            bot.send_message(chat_id, YOUTUBE_UNSUPPORTED)
        return

    log.info("طلب fp=%s: %s", _fp(settings, user_id), url)
    limited = rate_limit_hit(user_id)
    if limited:
        if status_id:
            _close_status(bot, chat_id, status_id, limited)
        else:
            bot.send_message(chat_id, limited)
        return
    over = quota_hit(settings, user_id)
    if over:
        if status_id:
            _close_status(bot, chat_id, status_id, over)
        else:
            bot.send_message(chat_id, over)
        return
    if not _user_slot(user_id):
        if status_id:
            _close_status(bot, chat_id, status_id, USER_BUSY)
        else:
            bot.send_message(chat_id, USER_BUSY)
        return
    try:
        deliver(bot, settings, chat_id, url, mode, status_id=status_id, user_id=user_id,
                on_start=lambda: rate_note(settings, user_id),
                on_wait=lambda: _queue_note(bot, chat_id, status_id))
    finally:
        _user_slot_free(user_id)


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

    if data.startswith("rep:"):
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        _OWNER_PENDING[user_id] = ("reply", data[4:])
        bot.send_message(chat_id, "اكتب الرد وأنا هبعته لصاحب البلاغ ده لوحده. /cancel للإلغاء.")
        return
    if data.startswith("u:p:"):
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        try:
            page = int(data[len("u:p:"):] or 0)
        except ValueError:
            page = 0
        text_out, markup = _users_page(settings, page)
        bot.send_message(chat_id, text_out, reply_markup=markup)
        return
    if data == "report":
        _REPORT_PENDING[user_id] = time.time()
        bot.send_message(chat_id, REPORT_ASK)
        return
    if data in ("dm:ref", "dm:req", "dm:ok", "dm:no", "dm:paid"):
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        if data == "dm:ref":
            _demo_referral(user_id)
            text_out, markup = _demo_view(user_id)
            bot.send_message(chat_id, text_out, reply_markup=markup)
            return
        demo = _DEMO.get(int(user_id)) or {}
        if data == "dm:req":
            if int(demo.get("pts") or 0) < users_store.POINT_GOAL:
                bot.send_message(chat_id, "لسه مكملتش الهدف (تجربة).")
                return
            _DEMO_WALLET[int(user_id)] = time.time()
            bot.send_message(chat_id, DEMO_WALLET_ASK)
            return
        payout = demo.get("payout") or {}
        if data == "dm:paid":
            if payout.get("state") != "approved":
                bot.send_message(chat_id, "مفيش طلب موافق عليه مستني تحويل (تجربة).")
                return
            paid = int(payout.get("pts") or 0)
            left = max(0, int(demo.get("pts") or 0) - paid)
            payout["state"] = "paid"
            demo["payout"] = payout
            demo["pts"] = left
            _payout_tell_paid(bot, settings, user_id, paid, left, demo=True)
            bot.send_message(chat_id, "تم. (تجربة) اتخصم %d والباقي %d زي الحقيقي بالظبط."
                             % (paid, left))
            return
        if payout.get("state") != "pending":
            bot.send_message(chat_id, "مفيش طلب سحب (تجربة) مستني قرار.")
            return
        approved = data == "dm:ok"
        payout["state"] = "approved" if approved else "rejected"
        demo["payout"] = payout
        _payout_tell_user(bot, settings, user_id, approved, demo=True)
        if approved:
            bot.send_message(chat_id, "تم. (تجربة) النقط فضلت زي ما هي لحد ما تأكد التحويل.",
                             reply_markup=json.dumps({"inline_keyboard": [[
                                 {"text": "💸 تم التحويل", "callback_data": "dm:paid"}]]},
                                 ensure_ascii=False))
        else:
            bot.send_message(chat_id, "تم. (تجربة) النقط فضلت زي ما هي.")
        return
    if data == "wd:req":
        st = users_store.ref_stats(user_id)
        if st["pts"] < st["goal"]:
            bot.send_message(chat_id, "لسه مكملتش الهدف. لما توصل %d نقطة هيظهرلك الزرار ده."
                             % st["goal"])
            return
        state = users_store.payout_get(user_id).get("state")
        if state == "pending":
            bot.send_message(chat_id, WALLET_DUP)
            return
        if state == "approved":
            bot.send_message(chat_id, PAYOUT_APPROVED_WAIT)
            return
        _SHARE_LINK.pop(int(user_id), None)
        _SHARE_PENDING[int(user_id)] = time.time()
        bot.send_message(chat_id, SHARE_ASK)
        return
    if data.startswith("wd:m:"):
        method = data.split(":", 2)[2]
        if method not in PAY_METHODS:
            return
        _PAY_METHOD[int(user_id)] = method
        _WALLET_PENDING[int(user_id)] = time.time()
        bot.send_message(chat_id, WALLET_ASK[method])
        return
    if data.startswith("wd:ok:") or data.startswith("wd:no:"):
        # زراير الموافقة والرفض لمحمد بس: مفيش فلوس بتتحرك من غير قراره.
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        approved = data.startswith("wd:ok:")
        token = data.split(":", 2)[2] if data.count(":") >= 2 else ""
        target = users_store.payout_find(token)
        if not target:
            bot.send_message(chat_id, "الطلب ده مش موجود أو اتقفل خلاص.")
            return
        if not users_store.payout_close(settings, target, "approved" if approved else "rejected",
                                        reset=False):
            bot.send_message(chat_id, "الطلب ده اتقفل قبل كده.")
            return
        if not approved:
            _SHARE_LINK.pop(int(target), None)   # لازم لينك مشاركة جديد لو هيبعت تاني
        _payout_tell_user(bot, settings, target, approved)
        bot.send_message(chat_id, "تم. المستخدم اتبعتله رسالة بالقرار.")
        if approved:
            markup = json.dumps({"inline_keyboard": [[
                {"text": "💸 تم التحويل", "callback_data": "wd:paid:" + token}]]},
                ensure_ascii=False)
            bot.send_message(chat_id, "لما تحوّل الفلوس اضغط هنا: عندها بس نقط المستخدم تتصفّر.",
                             reply_markup=markup)
        return
    if data.startswith("wd:paid:"):
        # التحويل الفعلي: محمد بيأكده بنفسه، وعندها بس النقط تتصفّر.
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        token = data.split(":", 2)[2] if data.count(":") >= 2 else ""
        target = users_store.payout_find(token)
        if not target:
            bot.send_message(chat_id, "الطلب ده مش موجود أو اتقفل خلاص.")
            return
        paid = int(users_store.payout_get(target).get("pts") or 0)
        if not users_store.payout_close(settings, target, "paid", reset=PAYOUT_RESET,
                                        allow_from=("pending", "approved")):
            bot.send_message(chat_id, "الطلب ده اتقفل قبل كده.")
            return
        left = users_store.ref_stats(target)["pts"]
        _payout_tell_paid(bot, settings, target, paid, left)
        bot.send_message(chat_id, "تم. اتخصم %d جنيه من رصيده، والباقي %d جنيه." % (paid, left))
        return
    if data in ("bc:ok", "bc:no"):
        if not (_owner(settings) and user_id == _owner(settings)):
            bot.send_message(chat_id, "الزرار دي لصاحب البوت بس.")
            return
        if data == "bc:no":
            if not _broadcast_cancel(bot, chat_id, user_id):
                bot.send_message(chat_id, "مفيش بث مستني تأكيد.")
            return
        _broadcast_send(bot, settings, chat_id, user_id)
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
        over = quota_hit(settings, user_id)
        if over:
            bot.send_message(chat_id, over)
            return
        if not _user_slot(user_id):
            bot.send_message(chat_id, USER_BUSY)
            return
        try:
            deliver(bot, settings, chat_id, job["url"], "auto", user_id=user_id,
                    on_start=lambda: rate_note(settings, user_id))
        finally:
            _user_slot_free(user_id)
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
        over = quota_hit(settings, user_id)
        if over:
            bot.send_message(chat_id, over)
            return
        if not _user_slot(user_id):
            bot.send_message(chat_id, USER_BUSY)
            return
        source = Item(path=Path(stored), kind=job.get("kind") or "video",
                            title=job.get("title") or "", platform=job.get("platform") or "",
                            size=int(job.get("size") or 0), duration=job.get("duration"))
        # المستخدم لازم يشوف إن فيه شغل بيحصل، والتحويل بيتحسب على عمال التنزيل
        # (_TIMED) بسقف زمني، مش على عامل من الـ٨ يقعد محجوز ربع ساعة.
        status_id = _open_status(bot, chat_id, job.get("platform") or "الفيديو",
                                 template=STATUS_AUDIO)
        bot.send_chat_action(chat_id, "upload_voice")
        try:
            try:
                audio = _audio_with_timeout(
                    source, settings, user_id,
                    on_start=lambda: rate_note(settings, user_id),
                    on_wait=lambda: _close_status(bot, chat_id, status_id, QUEUE))
            except MediaError as error:
                _close_status(bot, chat_id, status_id, f"⚠️ {error.user_message}")
                return
            _close_status(bot, chat_id, status_id)
            send_item(bot, chat_id, audio)
            if not settings.keep_files:
                audio.path.unlink(missing_ok=True)
            return
        finally:
            _user_slot_free(user_id)

    limited = rate_limit_hit(user_id)
    if limited:
        bot.send_message(chat_id, limited)
        return
    # user_id لازم يتبعت هنا كمان: من غيره التوكن بيتسجل بـNone، وفحص الصاحب
    # في _handle_callback بيتخطاه، فأي حساب تاني يقدر يضغط الزرار وياخد ملف الأول.
    over = quota_hit(settings, user_id)
    if over:
        bot.send_message(chat_id, over)
        return
    if not _user_slot(user_id):
        bot.send_message(chat_id, USER_BUSY)
        return
    try:
        deliver(bot, settings, chat_id, job["url"], "hd" if action == "hd" else "audio",
                user_id=user_id, on_start=lambda: rate_note(settings, user_id),
                better_than=((int(job.get("height") or 0), int(job.get("size") or 0))
                             if action == "hd" else None))
    finally:
        _user_slot_free(user_id)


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
    # السطر القديم كان بيكدب: مع OPEN_TO_ALL=1 القائمة فاضية والبوت مفتوح للناس،
    # وكان بيطبع «البوت مقفول» وهو بيخدم. دلوقتي بنقول الحقيقة في الحالتين،
    # وبنقول صريح لو صاحب البوت مش متظبط (البلاغات بتتضيع وزرايره مابتشتغلش).
    if settings.open_to_all:
        if settings.owner_id:
            log.info("البوت مفتوح للناس كلها · صاحب البوت معروف (fp=%s) · سلوت محجوز له",
                     _fp(settings, settings.owner_id))
        else:
            log.warning("البوت مفتوح للناس كلها بس OWNER_ID مش متظبط: البلاغات هتضيع "
                        "وزراير المالك مش هتشتغل. ظبط OWNER_ID.")
    elif not settings.allowed_users:
        log.error("ALLOWED_USERS فاضي: البوت مقفول ومش هيرد على أي حد. "
                  "حط رقم الحساب المسموح في ALLOWED_USERS.")
    bot = tg.Bot(settings.token, api_url=settings.api_url)
    me = bot.get_me()
    global BOT_USERNAME
    BOT_USERNAME = (me or {}).get("username") or BOT_USERNAME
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
    # لستة المستخدمين: الستور الأول (بتفضل بين الرنات)، والكاش المحلي بديل.
    known = users_store.load(settings)
    log.info("لستة المستخدمين: %d معروفين", len(known))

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
        users_store.flush(settings)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nقفلت.")
