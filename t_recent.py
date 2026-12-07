# -*- coding: utf-8 -*-
"""«آخر الخدمات»: وصول سريع للخدمات اللي العميل نفسه استخدمها — ومش خدمات حد تاني.

اللي السويت دي بتحميه: الزر مايظهرش لعميل جديد، والشاشة بتجيب خدمات الشات ده بس من سجله هو، الأحدث الأول، من غير تكرار،
وبحد أقصى، وكل زر بيفتح نفس الخدمة اللي بتفتحه القايمة. وخدمة استخدمها عميل تاني ماتظهرش هنا أبدًا.
"""
import os, sys, json, tempfile, time

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["DEB_WIN"] = "0"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot, ui_theme as UI

bot.RL_MAX = 10 ** 9

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False

def last_text(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid):
            return k.get("text", "")
    return ""
def btns(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            try: return [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
            except Exception: return []
    return []
def btn_labels(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            try: return [b["text"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
            except Exception: return []
    return []
def cb(cid, data):
    bot.on_callback({"id": None, "message": {"chat": {"id": cid}, "message_id": 1}, "data": data})

A, B = 3101, 3102

# 1) a customer with no history sees no shortcut, and the screen says why it is empty
chk("the store is on for this suite", bot.store.ON)
OUT.clear(); bot.menu(A)
chk("no «آخر الخدمات» button for a customer who has used nothing", "m:recent" not in btns(A), btns(A))
OUT.clear(); cb(A, "m:recent")
chk("the empty screen says there is nothing yet and offers the way home", "لسه مستخدمتش خدمة" in last_text(A) and "m:menu" in btns(A), last_text(A))

# 2) after real use, the shortcut appears and the screen lists them newest first
bot.hist_commit(A, "translate", "ملف: contract.docx", "نتيجة")
time.sleep(0.01)
bot.hist_commit(A, "summarize", "محاضرة 3", "نتيجة")
OUT.clear(); bot.menu(A)
chk("the shortcut appears once the customer has used a service", "m:recent" in btns(A), btns(A))
OUT.clear(); cb(A, "m:recent")
labs = btn_labels(A)
chk("the screen lists the services the customer used", any("تلخيص" in x for x in labs) and any("الترجمة" in x for x in labs), labs)
chk("newest first", next(i for i, x in enumerate(labs) if "تلخيص" in x) < next(i for i, x in enumerate(labs) if "الترجمة" in x), labs)
chk("each service is one tap to its real screen", btns(A)[:2] == ["o:sum", "o:trans"], btns(A))

# 3) the same service twice is one button, not two
bot.hist_commit(A, "summarize", "محاضرة 4", "نتيجة")
chk("a service used twice is listed once", bot.recent_kinds(A).count("summarize") == 1, bot.recent_kinds(A))
OUT.clear(); cb(A, "m:recent")
chk("and the screen still shows one button for it", btns(A).count("o:sum") == 1, btns(A))

# 4) the list is capped, so the screen stays a shortcut and not a second history
for k in ("grammar", "cite", "pptx", "quiz", "cv", "rewrite", "format"):
    bot.hist_commit(A, k, "عمل", "نتيجة")
    time.sleep(0.005)
chk("the shortcut list is capped", len(bot.recent_kinds(A)) == bot.RECENT_MAX, bot.recent_kinds(A))
OUT.clear(); cb(A, "m:recent")
chk("the screen lists no more than the cap", len([d for d in btns(A) if d.startswith(("o:", "t:"))]) == bot.RECENT_MAX, btns(A))

# 5) another customer's services never appear here
bot.hist_commit(B, "transcribe", "تسجيل", "نص")
chk("another chat's service is not in this chat's list", "transcribe" not in bot.recent_kinds(A), bot.recent_kinds(A))
chk("this chat's list is built from its own record only", set(bot.recent_kinds(A)) <= set(bot.SVC_CB), bot.recent_kinds(A))
OUT.clear(); cb(A, "m:recent")
chk("nothing from the other chat is on the screen", not any("تفريغ" in x for x in btn_labels(A)), btn_labels(A))
OUT.clear(); bot.menu(B)
chk("the other customer has their own shortcut", "m:recent" in btns(B), btns(B))
chk("and their own list", bot.recent_kinds(B) == ["transcribe"], bot.recent_kinds(B))

# 6) every shortcut opens a destination the front page also offers, so nothing is invented
front = set()
for lab, d in bot.HOME_SERVICES + bot.HOME_ACCOUNT: front.add(d)
for sec in bot.SECTIONS: front.update(d for _l, d in sec[2])
missing = [d for d in set(bot.SVC_CB.values()) if d not in front]
chk("every service the shortcut can open is a real destination on the bot's own menus", not missing, missing)

print("ALL PASS", n)
