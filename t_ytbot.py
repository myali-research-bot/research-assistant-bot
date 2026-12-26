# -*- coding: utf-8 -*-
"""بوت الأرقام (@tagropa_2026_bot): أمر واحد بس، وباقي البوتات زي ما هي.

What this suite protects:
  محمد طلب (٢٣ ديسمبر ٢٠٢٦) إن بوت يوتيوب يبقى فيه أمر واحد بس: «أرقام». أي رسالة تانية
  على البوت ده ترد رد قصير يقول إنه بوت أرقام، وما تشغّلش أي خدمة (تنزيل فيديو، بحث، …).
  وبشرط تاني: نفس الكود بيشغّل بوت تنزيل الفيديوهات — فالقصر على مستوى البوت نفسه
  (اسم البوت من getMe، أو YT_ONLY=1)، مش على مستوى الكود المشترك.
  السويت بتشتغل على bot.py نفسه بمكالمات تليجرام متعمولها stub — مفيش شبكة.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
os.environ.pop("STORE_TOKEN", None)

import bot  # noqa: E402
import ytstats  # noqa: E402

FAILS = []
SENT = []          # كل رسالة اتبعتت (method, kwargs)


def chk(name, cond, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("   << " + str(extra)[:300]) if not cond and extra else ""))
    if not cond:
        FAILS.append(name)


# ---------------------------------------------------------------- stubs
def fake_tg(method, **kw):
    SENT.append((method, kw))
    return {"ok": True, "result": {"username": bot._ME["user"] or ""}}


def msg(text, uid=7):
    return {"message_id": 1, "text": text, "chat": {"id": 7}, "from": {"id": uid}}


def setup():
    SENT.clear()
    bot.tg = fake_tg
    bot.register_user = lambda m: None
    bot.CRM.on_text = lambda *a, **k: False
    bot.CRM.maybe_onboard = lambda *a, **k: False
    bot.CRM.touch = lambda *a, **k: None
    bot.CU.handle_msg = lambda *a, **k: True        # أي حاجة تعدّي البوابة تقف هنا: مفيش خدمة بتشتغل
    bot.menu = lambda cid: None
    bot.state.clear(); bot.active.clear()
    bot.HANDLED.clear() if hasattr(bot, "HANDLED") else None


def texts():
    return [kw.get("text", "") for m, kw in SENT if m == "sendMessage"]


def refuse_sent():
    return any("بوت أرقام" in t for t in texts())


# ---------------------------------------------------------------- 1) بوت الأرقام
def t_yt_bot():
    os.environ["YT_ONLY"] = "1"
    setup()
    seen = []
    real = bot.ytstats.handle
    bot.ytstats.handle = lambda cid, text, send, store=None: seen.append((cid, text)) or True
    try:
        bot.handle(msg("أرقام"))
        chk("numbers reaches the numbers handler", seen == [(7, "أرقام")], seen)

        SENT.clear(); seen.clear()
        bot.handle(msg("يوتيوب كام"))
        chk("a numbers variant reaches the handler", seen == [(7, "يوتيوب كام")], seen)

        SENT.clear(); seen.clear()
        bot.handle(msg("اعمل بحث عن الذكاء الاصطناعي"))
        chk("a research request is refused", seen == [] and refuse_sent(), (seen, texts()))
        chk("the refusal says it is a YouTube numbers bot", any("أرقام قناة يوتيوب" in t for t in texts()), texts())

        SENT.clear(); seen.clear()
        bot.handle(msg("نزل الفيديو ده https://www.tiktok.com/@x/video/1"))
        chk("a download request is refused", seen == [] and refuse_sent(), (seen, texts()))

        SENT.clear(); seen.clear()
        bot.handle(msg("/start"))
        chk("/start is refused (no service menu on this bot)", seen == [] and refuse_sent(), (seen, texts()))

        SENT.clear(); seen.clear()
        bot.handle(msg("/stats", uid=1))
        chk("the owner's admin command is not refused", not refuse_sent(), texts())

        SENT.clear(); seen.clear()
        bot.handle(msg("/stats", uid=99))
        chk("a non-owner /stats is refused", refuse_sent(), texts())
    finally:
        bot.ytstats.handle = real


# ---------------------------------------------------------------- 1b) أزرار تحت الشات
def t_buttons():
    os.environ["YT_ONLY"] = "1"
    setup()
    seen = []
    real = bot.ytstats.handle_section
    bot.ytstats.handle_section = lambda cid, sec, send, store=None: seen.append(sec) or True
    try:
        for text, want in (("📊 الإحصائيات", "stats"), ("🎬 الفيديوهات", "videos"), ("👥 المتابعين", "followers")):
            seen.clear()
            bot.handle(msg(text))
            chk(f"button «{text}» => {want}", seen == [want], seen)
        SENT.clear()
        bot.handle(msg("/start"))
        chk("/start welcomes and shows the buttons", any("أهلاً" in t for t in texts()), texts())
        kb = [kw.get("reply_markup", "") for m, kw in SENT if m == "sendMessage"]
        chk("every numbers-bot message carries the three buttons",
            kb and all("📊 الإحصائيات" in k and "🎬 الفيديوهات" in k and "👥 المتابعين" in k for k in kb), kb[:2])
    finally:
        bot.ytstats.handle_section = real
    os.environ.pop("YT_ONLY", None)


# ---------------------------------------------------------------- 2) البوت التاني مايتأثرش
def t_other_bot():
    os.environ.pop("YT_ONLY", None)
    bot._ME["user"] = "nazzel_vid_bot"
    chk("the download bot is not scoped", bot.yt_only() is False)
    setup()
    bot.handle(msg("نزل الفيديو ده"))
    chk("the download bot does not send the numbers refusal", not refuse_sent(), texts())

    bot._ME["user"] = "tagropa_2026_bot"
    chk("the numbers bot is scoped by its own username", bot.yt_only() is True)

    bot._ME["user"] = "Office_Master_2026_bot"
    chk("the live bot is not scoped", bot.yt_only() is False)

    # البوت الحي مايعرفش «أرقام» خالص: الهوك مقصور على بوت الأرقام
    setup()
    seen = []
    real = bot.ytstats.handle
    bot.ytstats.handle = lambda cid, text, send, store=None: seen.append((cid, text)) or True
    try:
        bot.handle(msg("أرقام"))
        chk("the live bot does not answer «أرقام»", seen == [], seen)
        bot.handle(msg("كام مشترك عندي"))
        chk("the live bot does not answer a numbers variant", seen == [], seen)
    finally:
        bot.ytstats.handle = real
    chk("the live bot has no /numbers command",
        all(c[0] != "numbers" for c in bot.CMDS))

    os.environ["YT_ONLY"] = "1"
    chk("YT_ONLY=1 forces the numbers bot", bot.yt_only() is True)
    os.environ.pop("YT_ONLY", None)


# ---------------------------------------------------------------- 3) قائمة الأوامر
def t_menu():
    os.environ["YT_ONLY"] = "1"
    SENT.clear()
    bot.tg = fake_tg
    bot.setup_menu()
    calls = [kw for m, kw in SENT if m == "setMyCommands"]
    chk("the numbers bot clears the command list", len(calls) == 1 and calls[0]["commands"] == "[]", calls)
    btn = [kw for m, kw in SENT if m == "setChatMenuButton"]
    chk("the menu button is not a command list", btn and '"default"' in btn[0]["menu_button"], btn)
    os.environ.pop("YT_ONLY", None)


# ---------------------------------------------------------------- 4) الأزرار
def t_callbacks():
    os.environ["YT_ONLY"] = "1"
    setup()
    bot.handle = bot.handle  # noqa
    cq = {"id": "cb1", "data": "t:research", "from": {"id": 99},
          "message": {"message_id": 1, "chat": {"id": 7}}}
    before = len(SENT)
    bot.on_callback(cq)
    chk("a non-owner button press on the numbers bot does nothing", len(SENT) == before, SENT[before:])
    os.environ.pop("YT_ONLY", None)


# ---------------------------------------------------------------- 6) خيوط الإنتاج مابتشتغلش في بوت الأرقام
def t_threads():
    """النسخ الاحتياطي والتقرير اليومي والهاندوفر خيوط بوت العملاء. في بوت الأرقام مالهاش لازمة:
    النسخ الاحتياطي بيبعت «فشل عمل النسخة الاحتياطية» لصاحب البوت، والهاندوفر بيعلن «تحديث كامل
    للنظام» ويوقف الرن ويطلق رن من bot.yml (البوت الحي). الاتنين حصلوا فعلًا مع أول تشغيل."""
    os.environ.pop("YT_ONLY", None)
    hits = []
    real = (bot.backup_now, bot.store.ON, bot.BK_HOUR, bot._broadcast, bot._notice_targets,
            bot._notice_cids, bot._flag, bot._local_file, bot.requests.post,
            bot.store.get, bot.store.put, bot.store.delete, bot._report_cfg)
    bot.backup_now = lambda: hits.append("backup")
    bot.store.ON = True
    bot.BK_HOUR = 0
    bot._broadcast = lambda cids, text: hits.append("broadcast")
    bot._notice_targets = lambda: [1]
    bot._notice_cids = lambda set_=None, clear=False: None
    bot._flag = lambda: ""
    bot._local_file = lambda name: "9" if name == "RESTART_RUN" else "8"
    bot.requests.post = lambda *a, **k: type("R", (), {"status_code": 500})()
    bot.store.get = lambda *a, **k: None
    bot.store.put = lambda *a, **k: True
    bot.store.delete = lambda *a, **k: None
    real_cfg = bot._report_cfg
    bot._report_cfg = lambda: {"on": True, "hour": 0}   # التقرير اليومي مالوش علاقة بالساعة الحقيقية في الفحص
    try:
        bot._ME["user"] = "tagropa_2026_bot"          # بوت الأرقام
        bot._BK_LAST[0] = 0; bot._RPT_LAST[0] = 0
        SENT.clear(); hits.clear()
        bot.backup_tick(); bot.report_tick(); bot.handover_check()
        chk("the numbers bot runs no backup, no daily report and no handover",
            hits == [] and texts() == [], (hits, texts()))

        real_cfg = bot._report_cfg
        bot._report_cfg = lambda: {"on": True, "hour": 0}   # الساعة مش جزء من الاختبار: قبل ٩ الصبح التقرير مابيتبعتش
        bot._ME["user"] = "Office_Master_2026_bot"    # البوت الحي: نفس النداءات لازم توصل لمساراتها
        bot._BK_LAST[0] = 0; bot._RPT_LAST[0] = 0
        SENT.clear(); hits.clear()
        bot.backup_tick(); bot.report_tick(); bot.handover_check()
        chk("the live bot still reaches its backup, report and handover paths",
            hits.count("backup") == 1 and hits.count("broadcast") == 1 and len(texts()) >= 1,
            (hits, texts()[:2]))
    finally:
        (bot.backup_now, bot.store.ON, bot.BK_HOUR, bot._broadcast, bot._notice_targets, bot._report_cfg,
         bot._notice_cids, bot._flag, bot._local_file, bot.requests.post,
         bot.store.get, bot.store.put, bot.store.delete) = real
        bot._report_cfg = real_cfg


# ---------------------------------------------------------------- 7) رسالة «رجعت أشتغل»
def t_boot_notice():
    """محمد زهق من رسالة «✅ بوت الأرقام رجع يشتغل» اللي كانت بتيجي كل ما العملية تعيد
    تشغيل نفسها (كل ~٥ ساعات) أو الرن يسلّم النوبة (كل ~٦ ساعات) — ٦ مرات في ليلة.
    دلوقتي بوت الأرقام مابيبعتهاش بنفسه خالص، والـworkflow بيبعتها بعد وقفة حقيقية بس."""
    chk("وقفة ١٠ دقايق هي الحد: ٢ دقيقة مش وقفة", bot.yt_boot_gap_ok(1000, 1120) is False)
    chk("١٠ دقايق بالظبط مش وقفة", bot.yt_boot_gap_ok(1000, 1600) is False)
    chk("١١ دقيقة وقفة حقيقية", bot.yt_boot_gap_ok(1000, 1660) is True)
    chk("مفيش نبضة سابقة => وقفة حقيقية", bot.yt_boot_gap_ok(None, 1660) is True)
    chk("قيمة مش رقم => وقفة حقيقية", bot.yt_boot_gap_ok("x", 1660) is True)

    os.environ["YT_ONLY"] = "1"
    SENT.clear()
    out = bot.boot_notify()
    chk("بوت الأرقام مايبعتش رسالة إقلاع بنفسه", out is False and texts() == [], texts())
    os.environ.pop("YT_ONLY", None)
    bot._ME["user"] = "tagropa_2026_bot"
    SENT.clear()
    out = bot.boot_notify()
    chk("ولا حتى لما يتعرف من اسم البوت", out is False and texts() == [], texts())

    # البوت الحي: مساره زي ما هو — لسه بيبعت رسالة الإقلاع
    real = (bot.send, bot.back_notice, bot.store.ON, bot.store._get, bot.store.put)
    bot.send = lambda cid, text: SENT.append(("sendMessage", {"text": text}))
    bot.back_notice = lambda: False
    bot.store.ON = True
    bot.store._get = lambda *a, **k: (None, None)
    bot.store.put = lambda *a, **k: True
    try:
        bot._ME["user"] = "Office_Master_2026_bot"
        SENT.clear()
        chk("البوت الحي لسه بيبعت رسالة الإقلاع", bot.boot_notify() is True and len(texts()) == 1, texts())
    finally:
        bot.send, bot.back_notice, bot.store.ON, bot.store._get, bot.store.put = real


def main():
    for fn in (t_yt_bot, t_buttons, t_other_bot, t_menu, t_callbacks, t_threads, t_boot_notice):
        print("\n--- " + fn.__name__)
        fn()
    print("\n%d failure(s)" % len(FAILS))
    if FAILS:
        print("FAILED: " + ", ".join(FAILS))
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
