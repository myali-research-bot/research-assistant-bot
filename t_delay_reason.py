# -*- coding: utf-8 -*-
"""سبب التأخير: بيتقال بس لما التنفيذ نفسه يشوفه.

اللي السويت دي بتحميه: سبب حقيقي (مزوّد بطيء، إعادة محاولة) بيظهر على كارت الطلب وفي سطر الحالة، ونفس السبب مش بيتكرر
مع كل نبضة، وطلب مابلّغش بأي سبب مايتقالش عليه سبب ولا يتخترع له نص عام.
"""
import os, sys, json, tempfile, time

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["DEB_WIN"] = "0"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot, ui_theme as UI, llm

bot.RL_MAX = 10 ** 9

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
MID = [0]
def tg(m, **k):
    OUT.append((m, k))
    if m == "sendMessage":
        MID[0] += 1
        return {"ok": True, "result": {"message_id": MID[0]}}
    return {"ok": True, "result": True}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.send_banner = lambda cid, caption="": False
bot.CU.gate = lambda cid, fn, spec, label: False
bot.CU.before = lambda cid, paid: True
bot.CU.finish = lambda cid, paid, ok: True

def edits(cid):
    return [k.get("text", "") for m, k in OUT if m == "editMessageText" and str(k.get("chat_id")) == str(cid)]
def texts(cid):
    return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid)]

C = 888

# 1) the live status line says the reason only when there is one
base = {"last": "أكتب الأجزاء", "parts": (1, 5), "tw0": time.time() - 120}
t_plain = bot.status_text(dict(base), time.time() - 200, 0)
chk("a status with no reported reason carries no reason line", "السبب" not in t_plain, t_plain)
t_why = bot.status_text(dict(base, why="مفيش رد من المزوّد، بحاول تاني"), time.time() - 200, 0)
chk("a reported reason appears in the status line", "السبب: مفيش رد من المزوّد، بحاول تاني" in t_why, t_why)

# 2) a queued order that starts and then waits: the reason lands on its own card
bot.BUILDERS["slow"] = lambda cid, spec: None
bot.active[C] = {}
bot.start_or_queue(C, "slow", {"tag": "t"}, "تلخيص ملف: محاضرة 3.pdf")
qid = bot.QUEUE[C][0]["qid"]
OUT.clear()
bot.active.pop(C, None)
bot._start_item = lambda cid, item: None
bot._pump_queue(C)
chk("the order's card is running before any delay", any("جاري التنفيذ" in t for t in texts(C)), texts(C))
chk("an order that has not reported a delay shows no reason", not any("السبب" in t for t in texts(C)), texts(C))

OUT.clear()
bot._delay_why(C, "المزوّد بطيء في الرد، ومستني منه")
chk("a reported delay appears on the order's card", any("المزوّد بطيء في الرد" in t for t in edits(C)), edits(C))
chk("the card stays in «جاري التنفيذ» while it waits", any("جاري التنفيذ" in t for t in edits(C)), edits(C))
chk("no queue number or percentage joins the reason", not any(("طابور" in t or "%" in t) for t in edits(C)), edits(C))

# 3) the same reason is not repeated on every heartbeat
OUT.clear()
for _ in range(4): bot._delay_why(C, "المزوّد بطيء في الرد، ومستني منه")
chk("the same reason is said once, not on every beat", len(edits(C)) == 0, edits(C))

# 4) a different, real reason replaces it
OUT.clear(); bot._delay_why(C, "مفيش رد من المزوّد، بحاول تاني")
chk("a new reason replaces the old one on the card", edits(C) and "بحاول تاني" in edits(C)[-1], edits(C))

# 5) the provider hook is what reports it, not the clock: a builder that waits sets the reason itself
bot.BUILDERS["waits"] = lambda cid, spec: llm.on_wait[0] and llm.on_wait[0]("waiting for provider")
bot.ORDER_OF[C] = ("q5", "تدقيق: فصل.docx")
bot.ORDER_MSG.pop((C, "q5"), None)
bot.active[C] = {}
bot._order_note(C, "q5", "تدقيق: فصل.docx", "received")
OUT.clear()
bot._exec_item(C, {"qid": "q5", "fn": "waits", "spec": {}, "label": "تدقيق: فصل.docx"})
chk("a provider wait reported by the run reaches the card", any("المزوّد بطيء" in t for t in edits(C)), edits(C))

# 6) a builder that never waits: no reason anywhere, and nothing invented
bot.BUILDERS["quick"] = lambda cid, spec: None
bot.ORDER_OF[C] = ("q6", "تلخيص: ورقة.pdf")
bot.ORDER_MSG.pop((C, "q6"), None)
bot.active[C] = {}
bot._order_note(C, "q6", "تلخيص: ورقة.pdf", "received")
OUT.clear()
bot._exec_item(C, {"qid": "q6", "fn": "quick", "spec": {}, "label": "تلخيص: ورقة.pdf"})
chk("an order that never reported a delay gets no reason line", not any("السبب" in t for t in texts(C)), texts(C))
chk("and its card ends as done, not as a delay", any("مكتمل" in t for t in texts(C)), texts(C))
chk("the delay state is cleared when the order leaves the queue", bot.ORDER_OF.get(C) is None, bot.ORDER_OF)

print("ALL PASS", n)
