# -*- coding: utf-8 -*-
"""مرحلة الطلب بتتغير في مكانها: كارت واحد لكل طلب بيتعدّل مع كل انتقال.

اللي السويت دي بتحميه: الطلب المستني بيعمل كارت واحد بحالته، ولما يبدأ بيتعدّل نفس الكارت مش بيتبعت واحد جديد، ولو خلص
بقى «مكتمل»، ولو فشل بقى «متعذر» وسببه على نفس الكارت، ولو اتلغى الكارت بيقول اتلغى. ومفيش رقم طابور في أي نص.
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

def sends(cid):
    return [(k.get("text", ""), k.get("message_id")) for m, k in OUT if m == "sendMessage" and str(k.get("chat_id")) == str(cid)]
def edits(cid):
    return [(k.get("text", ""), k.get("message_id")) for m, k in OUT if m == "editMessageText" and str(k.get("chat_id")) == str(cid)]
def card_by_id(cid, mid):
    """The text of one specific message: the order's own card, whatever else the chat got after it."""
    t = ""
    for m, k in OUT:
        if str(k.get("chat_id")) == str(cid) and m in ("sendMessage", "editMessageText") and k.get("message_id") == mid:
            t = k.get("text", "")
        if str(k.get("chat_id")) == str(cid) and m == "sendMessage" and mid is None and k.get("message_id") == mid:
            t = k.get("text", "")
    return t
def card(cid):
    """The current text of the order card: the last thing sent or edited to this chat."""
    allm = [(m, k) for m, k in OUT if str(k.get("chat_id")) == str(cid) and m in ("sendMessage", "editMessageText")]
    return allm[-1][1].get("text", "") if allm else ""

C = 777
STARTED = []
bot._start_item = lambda cid, item: STARTED.append(item)
bot.BUILDERS["fake"] = lambda cid, spec: None

# 1) a queued order gets exactly one card, in its first state
bot.active[C] = {}          # the chat is busy: the next request has to wait
bot.start_or_queue(C, "fake", {"tag": "t"}, "تلخيص ملف: محاضرة 3.pdf")
chk("a queued order opens one card", len(sends(C)) == 1, sends(C))
chk("the card says the order was received", "تم الاستلام" in card(C), card(C))
chk("the card carries the cancel button and the way to the orders screen", "qcx:" in json.dumps([k for _m, k in OUT]), card(C))
qid = (bot.QUEUE[C][0]["qid"])

# 2) when the queue starts it, the same card moves to running: no second message
OUT.clear(); bot.active.pop(C, None); bot._pump_queue(C)
chk("starting the order sends nothing new", not sends(C), sends(C))
chk("the order's own card moves to «جاري التنفيذ»", edits(C) and "جاري التنفيذ" in card(C), (edits(C), card(C)))
chk("the card it edits is the one it created", bot.ORDER_MSG.get((C, qid)) == 1, bot.ORDER_MSG)

# 3) a finished order: the same card ends as «مكتمل»
item = {"qid": qid, "fn": "fake", "spec": {}, "label": "تلخيص ملف: محاضرة 3.pdf", "ts": time.time()}
OUT.clear(); bot._exec_item(C, item)
chk("a finished order ends as «مكتمل» on its card", "مكتمل" in card(C), (sends(C), edits(C)))
chk("finishing sends no extra message", not sends(C), sends(C))

# 4) a failed order: «متعذر» with the reason, on the same card
OUT.clear()
bot.QUEUE[C] = [{"qid": "q2", "fn": "boom", "spec": {}, "label": "ترجمة ملف: contract.docx", "ts": time.time()}]
bot.ORDER_MSG.pop((C, "q2"), None)
bot._order_note(C, "q2", "ترجمة ملف: contract.docx", "received")
def _boom(cid, spec):
    raise RuntimeError("provider down")
bot.BUILDERS["boom"] = _boom
bot.QUEUE.pop(C, None)   # the runtime takes the item out of the queue before it runs it
OUT.clear(); bot._exec_item(C, {"qid": "q2", "fn": "boom", "spec": {}, "label": "ترجمة ملف: contract.docx"})
_fc = card_by_id(C, bot.ORDER_MSG.get((C, "q2"))) or card(C)
chk("a failed order ends as «متعذر»", "متعذر" in _fc, _fc)
chk("and the card carries the reason", "السبب:" in _fc, _fc)
chk("the failure is also in the chat's record", any(x.get("label") == "ترجمة ملف: contract.docx" for x in bot._fail_items(C)), bot._fail_items(C))

# 5) a cancelled order: its card says so instead of staying «في انتظار المعالجة»
bot.QUEUE[C] = [{"qid": "q3", "fn": "fake", "spec": {}, "label": "تدقيق: فصل.docx", "ts": time.time()}]
bot.ORDER_MSG.pop((C, "q3"), None)
bot._order_note(C, "q3", "تدقيق: فصل.docx", "received")
OUT.clear()
bot.on_callback({"id": "x", "message": {"chat": {"id": C}, "message_id": 1}, "data": "qcx:q3"})
chk("a cancelled order's card says it was cancelled", "اتلغى" in card(C), card(C))
chk("and it no longer says it is waiting", "في انتظار المعالجة" not in card(C), card(C))
chk("the queue is empty again", not bot.QUEUE.get(C), bot.QUEUE.get(C))

# 6) nothing about a queue position ever reaches the customer
for t in [x for x, _m in sends(C) + edits(C)]:
    chk("no queue number in a card: " + t.split("\n")[0][:28], "طابور" not in t and "رقم" not in t, t)

# 7) a card that telegram no longer has: the notice is not lost
bot.ORDER_MSG[(C, "q4")] = 999999
def _fail_edit(m, **k):
    OUT.append((m, k))
    if m == "editMessageText" and k.get("message_id") == 999999: return {"ok": False, "description": "message to edit not found"}
    if m == "sendMessage":
        MID[0] += 1
        return {"ok": True, "result": {"message_id": MID[0]}}
    return {"ok": True, "result": True}
bot.tg = _fail_edit
OUT.clear(); bot._order_note(C, "q4", "تلخيص: ورقة.pdf", "running")
chk("an uneditable card is replaced by a fresh one, not dropped", sends(C) and "جاري التنفيذ" in card(C), (sends(C), edits(C)))
chk("the new card is the one the order keeps from now on", bot.ORDER_MSG.get((C, "q4")) not in (None, 999999), bot.ORDER_MSG)

print("ALL PASS", n)
