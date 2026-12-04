"""Two different services in one message: the bot must ask which one, never silently drop the other.
Run: python3 t_multisvc.py"""
import os, sys, json, tempfile
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import bot, multijob as MJ
OUT = []; STARTED = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg; bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None; bot._state_load = lambda c: None
bot._start_item = lambda cid, item: STARTED.append((cid, item))
import chatintake
chatintake.read = lambda *a, **k: {"service": None, "slots": {}, "say": "", "ask": ""}   # no AI call in a unit test
CID = 4242
def texts(): return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText")]
def btns():
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and k.get("reply_markup"):
            return [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
    return []
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

chk("two services: translate then summarise", [s for s, _l, _c in MJ.services_in("ترجم الملف وبعدها لخصه")] == ["translate", "summarize"])
chk("two services without a conjunction", [s for s, _l, _c in MJ.services_in("ترجم الملف ولخصه")] == ["translate", "summarize"])
chk("pptx + quiz are two services", [s for s, _l, _c in MJ.services_in("ابعتلي عرض تقديمي وأسئلة مراجعة")] == ["pptx", "quiz"])
chk("one service stays one", len(MJ.services_in("ترجم الملف")) == 1)
chk("a research request is not a service list", MJ.services_in("عايز بحث عن الذكاء الاصطناعي وتأثيره على التعليم") == [])
chk("a question about a service is not a request", MJ.services_in("بتعملوا ترجمة وتلخيص؟") == [])
chk("an explanation request is not a request", MJ.services_in("يعني إيه توثيق APA؟") == [])

bot.state.pop(CID, None); OUT.clear(); STARTED.clear()
bot.handle({"chat": {"id": CID}, "from": {"id": CID}, "message_id": 1, "text": "ترجم الملف وبعدها لخصه"})
t = texts()
chk("the bot asks which service to start", any("أكتر من خدمة" in x for x in t), t[:3])
chk("both services are offered as buttons", "o:trans" in btns() and "o:sum" in btns(), btns())
chk("nothing is started before he picks", not STARTED and not bot.active.get(CID))

OUT.clear(); STARTED.clear()
bot.handle({"chat": {"id": CID}, "from": {"id": CID}, "message_id": 2, "text": "عايز بحث عن الذكاء الاصطناعي 10 صفحات"})
chk("a single-service message is not interrupted", not any("أكتر من خدمة" in x for x in texts()), texts()[:2])

OUT.clear(); STARTED.clear()
bot.handle({"chat": {"id": CID}, "from": {"id": CID}, "message_id": 3, "text": "بتعملوا ترجمة؟"})
chk("a question is not turned into a choice screen", not any("أكتر من خدمة" in x for x in texts()), texts()[:2])
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
