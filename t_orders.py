# -*- coding: utf-8 -*-
"""«📦 طلباتي»: every order this customer has, in its state, and nothing the bot cannot stand behind.

What this suite protects: the six states are the only words a customer sees about an order; «متعذر» always arrives with
its reason; a remaining time appears only when the job itself measured one; and no queue position, order number or
self-filling percentage ever reaches the screen.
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
bot.CU.gate = lambda cid, fn, spec, label: False

def texts(cid=None):
    return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and (cid is None or str(k.get("chat_id")) == str(cid))]
def last_text(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid):
            return k.get("text", ""), k.get("parse_mode")
    return "", None
def btns(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            try: return [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
            except Exception: return []
    return []
def cb(cid, data):
    bot.on_callback({"id": None, "message": {"chat": {"id": cid}, "message_id": 1}, "data": data})

ASCII = set("0123456789")
def no_ascii_digits(t):
    """Every number the customer reads goes through _ar: a bare 0-9 in a right-to-left line is a formatting bug."""
    return not (set(t) & ASCII)

C = 555
chk("the store is on for this suite", bot.store.ON)

# 1) «📦 طلباتي» is on the front page and opens the new screen, not the finished-works list
OUT.clear(); bot.menu(C)
chk("the front page carries «📦 طلباتي»", "o:orders" in btns(C), btns(C))
OUT.clear(); cb(C, "o:orders")
t, pm = last_text(C)
chk("an empty orders screen says there is nothing yet, and offers the way home", "مفيش طلبات" in t and "m:menu" in btns(C), (t, btns(C)))

# 2) a waiting order: its state, its cancel button, and no position number
bot.QUEUE[C] = [{"qid": "q1", "fn": "fake", "spec": {}, "label": "تلخيص ملف: محاضرة 3.pdf", "ts": time.time()}]
OUT.clear(); cb(C, "o:orders")
t, _pm = last_text(C)
chk("a waiting order shows its state", "في انتظار المعالجة" in t and "محاضرة 3.pdf" in t, t)
chk("a waiting order carries no queue number", "طابور" not in t and "رقم" not in t and "دورك" not in t, t)
chk("a waiting order can be cancelled from the screen", any(d.startswith("qcx:q1") for d in btns(C)), btns(C))

# 3) a running order: a remaining time only when the job measured its parts
bot.QUEUE.pop(C, None)
bot.active[C] = {"last": "أكتب الأجزاء: خلّصت 1 من 5", "parts": (1, 5), "tw0": time.time() - 120}
OUT.clear(); cb(C, "o:orders")
t, _pm = last_text(C)
chk("a running order shows its state", "جاري التنفيذ" in t, t)
chk("a measured job shows a remaining time and says where it came from", "المتبقي" in t and "سرعة التنفيذ الفعلية" in t, t)
chk("the running line carries no percentage the bot invented", "%" not in t and "٪" not in t, t)
chk("the bot writes its own numbers in Arabic-Indic digits, so no line flips",
    no_ascii_digits(UI.state("waiting") + UI.state("done") + UI.state("failed", "سبب") + str(bot._eta_measured({"parts": (1, 5), "tw0": time.time() - 120}))),
    UI.state("waiting") + str(bot._eta_measured({"parts": (1, 5), "tw0": time.time() - 120})))

# 4) a running order with no countable parts: no number at all, and the screen says why
bot.active[C] = {"last": "بترجم"}
OUT.clear(); cb(C, "o:orders")
t, _pm = last_text(C)
chk("an unmeasured job shows no remaining time", "المتبقي" not in t, t)
chk("and it says the time is not measured instead of guessing", "مش بتبلّغني بأجزاء" in t, t)

# 5) a failed order: «متعذر» with its reason, stored so it survives a restart
bot.active.pop(C, None)
bot._order_fail(C, "تدقيق: فصل أول.docx", "الملف مش مقروء")
chk("the failure is written to the durable store", bot._fail_items(C) and bot._fail_items(C)[-1]["why"] == "الملف مش مقروء", bot._fail_items(C))
OUT.clear(); cb(C, "o:orders")
t, _pm = last_text(C)
chk("a failed order shows «متعذر»", "متعذر" in t, t)
chk("a failed order always carries its reason", "السبب: الملف مش مقروء" in t, t)
bot._order_fail(C, "طلب من غير سبب")
chk("a failure with no recorded reason still explains itself", "السبب:" in UI.state("failed", bot._fail_items(C)[-1]["why"]), UI.state("failed", ""))

# 6) a finished order: «مكتمل», and it can be reopened from the same screen
bot.hist_commit(C, "summary", "محاضرة 3", "نتيجة التلخيص")
OUT.clear(); cb(C, "o:orders")
t, _pm = last_text(C)
chk("a finished order shows «مكتمل»", "مكتمل" in t, t)
chk("a finished order opens from the orders screen", any(d.startswith("hs:") for d in btns(C)), btns(C))

# 7) the screen stays short: the newest few finished orders, the rest stay in سجل أعمالي
for i in range(7): bot.hist_commit(C, "summary", "ملف %d" % i, "نتيجة")
OUT.clear(); cb(C, "o:orders")
t, _pm = last_text(C)
chk("only the newest finished orders are listed", t.count("مكتمل") == bot.ORDERS_DONE_SHOWN, t.count("مكتمل"))
chk("the full list is one tap away", "o:history" in btns(C), btns(C))

# 8) all six states can be said, and nothing outside them is said about an order
chk("exactly six order states exist", UI.ORDER == ["received", "waiting", "running", "review", "done", "failed"], UI.ORDER)
chk("every state renders with its own icon", len({UI.state(k)[0] for k in UI.ORDER}) == 6)
bot.BUILDERS["fake"] = lambda cid, spec: None
bot.active[9] = {}
OUT.clear(); bot.start_or_queue(9, "fake", {"tag": "t"}, "ترجمة: ملف.pdf")
chk("the queued card points at «📦 طلباتي»", "o:orders" in btns(9), btns(9))
bot.QUEUE.pop(9, None); bot.active.pop(9, None)

print("ALL PASS", n)
