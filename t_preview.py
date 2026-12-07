# -*- coding: utf-8 -*-
"""معاينة الطلب قبل الإرسال: البوت يقول اللي يعرفه، ويقول «مش محدد» في اللي ميعرفهوش، ومفيش تنفيذ قبل التأكيد.

اللي السويت دي بتحميه: أي خدمة بتستقبل نص أو ملف بتعرض معاينة أول (نوع الخدمة، الملف وامتداده وحجمه، الموضوع، عدد
الصفحات، التكلفة)، والقيم المجهولة بتتكتب «مش محدد» مش رقم مخترع، ومفيش حاجة بتبدأ ولا بتتحاسب قبل زر التأكيد، والزر
بيقول بصراحة إنه هيتخصم من الرصيد لما يكون فيه سعر.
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
STARTED = []
bot._start_item = lambda cid, item: STARTED.append((cid, item["fn"], item.get("label")))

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
def send_text(cid, text, **extra):
    m = {"chat": {"id": cid}, "from": {"id": cid}, "message_id": 50, "text": text}
    m.update(extra)
    bot.handle(m)

C = 4242
chk("the store is on for this suite", bot.store.ON)

# 1) text input: a preview first, and nothing starts
bot.state[C] = {"await": "other:trans", "job": {}}
OUT.clear(); STARTED.clear()
send_text(C, "نص عربي محتاج ترجمة إنجليزية")
t = last_text(C)
chk("a request shows a confirmation before anything runs", "تأكيد الطلب" in t, t)
chk("nothing started before the customer confirmed", not STARTED, STARTED)
chk("the preview names the service", "نوع الخدمة" in t and "الترجمة" in t, t)
chk("the preview says how much text it is", "كلمة" in t, t)
chk("an unknown subject says «مش محدد», not a guess", "الموضوع: مش محدد" in t, t)
chk("a service that does not ask for pages says «مش محدد»", "عدد الصفحات: مش محدد" in t, t)
chk("the preview always carries a cost line", "التكلفة" in t or "السعر" in t, t)
chk("the customer can confirm, edit or cancel", {"pv:go", "pv:edit", "pv:no"} <= set(btns(C)), btns(C))

# 2) a file: its own name, extension and size, as the bot actually received them
bot.state[C] = {"await": "other:trans", "job": {}}
OUT.clear(); STARTED.clear()
send_text(C, "", document={"file_name": "contract.docx", "file_size": 3 * 1048576, "file_id": "f1"})
t = last_text(C)
chk("a file request previews the file name with its extension", "contract.docx" in t, t)
chk("and its real size", "٣ ميجا" in t, t)
chk("still nothing started", not STARTED, STARTED)

# 3) the confirm button says when it will charge, and only then does the request start
labels = btn_labels(C)
go = [x for x in labels if x.startswith("✅")][0]
priced = bool(bot.CU.price_line(C, "translate", {"text": "x"}).strip())
chk("the confirm button says plainly when it charges", ("هيتخصم" in go) == priced, (go, priced))

# confirming a text request starts it (a file translation prepares the file first, which has its own suites)
bot.state[C] = {"await": "other:trans", "job": {}}
OUT.clear(); STARTED.clear()
send_text(C, "نص عربي محتاج ترجمة")
chk("a text request previews before it runs", "تأكيد الطلب" in last_text(C) and not STARTED, (last_text(C), STARTED))
OUT.clear(); cb(C, "pv:go")
chk("confirming starts the request", STARTED and STARTED[-1][1] == "translate", STARTED)
chk("the pending preview is cleared once used", C not in bot.PV, bot.PV)

# 4) cancel: nothing starts, and nothing is left pending
bot.state[C] = {"await": "other:sum:medium", "job": {}}
OUT.clear(); STARTED.clear()
send_text(C, "نص للتلخيص")
chk("a second request previews too", "تأكيد الطلب" in last_text(C))
OUT.clear(); cb(C, "pv:no")
chk("cancelling starts nothing", not STARTED, STARTED)
chk("and leaves nothing pending", C not in bot.PV, bot.PV)

# 5) edit: nothing starts, and the same input is asked for again
bot.state[C] = {"await": "other:grammar", "job": {}}
OUT.clear(); STARTED.clear()
send_text(C, "نص فيه أخطاء")
OUT.clear(); cb(C, "pv:edit")
chk("edit starts nothing", not STARTED, STARTED)
chk("edit keeps the same service waiting for new input", (bot.state.get(C) or {}).get("await") == "other:grammar", bot.state.get(C))

# 6) a research request carries the page count, because that service asks for pages
bot.PV.pop(C, None)
OUT.clear()
bot.ask_preview(C, "job", {"job": {"topic": "أثر التعلم المدمج", "pages": 20}}, "🔬 بحث")
t = last_text(C)
chk("a service that asks for pages shows the page count", "عدد الصفحات: ٢٠" in t, t)
chk("and the subject it was given", "الموضوع: أثر التعلم المدمج" in t, t)
chk("a research request with no file says there is no text, not a size", "مفيش نص مرفق" in t, t)

# 7) a real delay on the order running now is shown; with no reported delay there is no line at all
bot.PV.pop(C, None)
def texts(cid):
    return [k.get("text", "") for m, k in OUT
            if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid)]
bot.active[C] = {"why": "المزوّد بطيء في الرد، ومستني منه"}
OUT.clear(); bot.ask_preview(C, "translate", {"text": "نص"}, "🌐 الترجمة")
T = texts(C)
chk("the delay on the running order reaches the customer", any("المزوّد بطيء في الرد" in x for x in T), T)
chk("but never inside the confirmation card", "تأكيد الطلب" in (T[0] if T else "") and not any("المزوّد بطيء" in x for x in T if "تأكيد الطلب" in x), T)
allcbs = []
for m, k in OUT:
    if m in ("sendMessage", "editMessageText") and k.get("reply_markup"):
        try: allcbs += [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
        except Exception: pass
chk("the card keeps its buttons while a delay is shown", "pv:go" in allcbs and "pv:no" in allcbs, allcbs)
bot.active[C] = {}
OUT.clear(); bot.ask_preview(C, "translate", {"text": "نص"}, "🌐 الترجمة")
chk("no delay line when nothing was reported", not any("متأخر" in x for x in texts(C)), texts(C))

# 8) the price on the preview is written in Arabic digits, like every other number on the same screen
_pl = bot.CU.price_line(C, "translate", {"text": "نص"})
if _pl.strip():
    chk("the price line uses Arabic digits", not (set(_pl) & set("0123456789")), _pl)

print("ALL PASS", n)
