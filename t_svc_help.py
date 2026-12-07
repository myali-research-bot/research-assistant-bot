# -*- coding: utf-8 -*-
"""مساعدة قصيرة جوه كل خدمة: سطرين بالبلدي، وزر واحد على شاشة الخدمة نفسها.

What this suite protects: every service has a help screen reachable from that service's own screen without adding a
step; the help says only what the service does and exactly what it needs, in two lines, with no invented example and no
promise the code does not keep; asking for help starts nothing and charges nothing; and the way back lands in the
service again, not in the menu. (The general help menu keeps its own suite in t_help.py.)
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
def cb(cid, data):
    bot.on_callback({"id": None, "message": {"chat": {"id": cid}, "message_id": 1}, "data": data})

ASCII = set("0123456789")
C = 555

chk("every service has help", len(bot.SVC_HELP) >= 15, len(bot.SVC_HELP))
for fn, (does, needs) in bot.SVC_HELP.items():
    t = bot.help_text(C, fn)
    chk("help for %s is two lines" % fn, t.count("\n") == 1 and len(t.split("\n")) == 2, t)
    chk("help for %s says what it needs" % fn, needs.strip().startswith("محتاجة منك:"), needs)
    chk("help for %s invents no example" % fn, "مثال" not in t, t)
    chk("help for %s carries no latin digits" % fn, not (set(t) & ASCII), t)

OWNER_ONLY = getattr(bot, "OWNER_ONLY_CB", set())
for fn, entry in bot.SVC_CB_BACK.items():
    # a service the owner keeps to himself opens from HIS chat; from a customer's chat the same tap is refused
    cid = bot.OWNER if entry in OWNER_ONLY else C
    bot.state.pop(cid, None)
    OUT.clear(); STARTED.clear()
    cb(cid, entry)
    chk("the %s screen offers its help" % fn, ("h:" + fn) in btns(cid), (entry, btns(cid)))
    chk("opening %s starts nothing" % fn, not STARTED, STARTED)
    if entry in OWNER_ONLY:
        bot.state.pop(C, None); OUT.clear(); STARTED.clear()
        cb(C, entry)
        chk("and a customer's tap on %s opens the menu instead" % fn, btns(C) and not STARTED, (entry, btns(C)))

OUT.clear(); STARTED.clear()
cb(C, "o:sum")
cb(C, "h:summarize")
t = last_text(C)
chk("the help screen shows what the service does", bot.SVC_HELP["summarize"][0] in t, t)
chk("and what it needs", bot.SVC_HELP["summarize"][1] in t, t)
chk("asking for help starts nothing", not STARTED, STARTED)
chk("and the help screen offers the way back into the service", "h:b:summarize" in btns(C), btns(C))
chk("with a way home too", "m:menu" in btns(C), btns(C))
chk("and only one back button, not two", not any(b == "m:back" for b in btns(C)), btns(C))

OUT.clear()
cb(C, "h:b:summarize")
t = last_text(C)
chk("the way back reopens the service screen", "طول الملخص؟" in t, t)
chk("and it is the service that is waiting again", (bot.state.get(C) or {}).get("await") == "other:sum", bot.state.get(C))
chk("the service screen carries the help button again", "h:summarize" in btns(C), btns(C))

OUT.clear()
cb(C, "t:research")
chk("the research wizard opens with its help button", "h:job" in btns(C), btns(C))
OUT.clear()
cb(C, "h:job")
chk("research help says what it needs", bot.SVC_HELP["job"][1] in last_text(C), last_text(C))
OUT.clear()
cb(C, "h:b:job")
chk("and the way back reopens the research wizard", "h:job" in btns(C) or any(b.startswith("t:") for b in btns(C)), btns(C))

OUT.clear(); bot.menu(C)
chk("the main menu carries no help button", not any(b.startswith("h:") for b in btns(C)), btns(C))

t = bot.help_text(C, "no_such_service")
chk("an unknown service still gets a short honest answer", t.count("\n") == 1, t)

print("ALL PASS", n)
