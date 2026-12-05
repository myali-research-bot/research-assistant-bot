"""An incomplete callback press must be ignored, not raise: no original message at all, and a message with no id."""
import os, sys, tempfile, types
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "5550669288"; os.environ["NO_SELF_UPDATE"] = "1"
os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
_llm = types.ModuleType("llm"); _llm.LLMError = Exception; _llm.ask = lambda *a, **k: "{}"; _llm.health = lambda: {}
_pl = types.ModuleType("pipeline"); _pl.SYS_AR = "s"; _pl.llm = _llm; _pl.classify = lambda t, m=None: {"text": t}
sys.modules["llm"] = _llm; sys.modules["pipeline"] = _pl
import store; store.ON = True
import bot
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)), {"ok": True, "result": {"message_id": len(OUT)}})[1]
bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
CID = 930001
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ("" if c else " :: " + str(extra)))
    if not c: FAILS.append(n)
# 1. no original message at all
OUT.clear(); bot.EDIT.pop(CID, None)
try:
    bot.on_callback({"from": {"id": CID}, "id": "q1", "data": "o:cv"})
    chk("a press with no original message is ignored", True)
except Exception as ex:
    chk("a press with no original message is ignored", False, repr(ex))
chk("and it changes nothing", CID not in bot.EDIT and not OUT, (bot.EDIT.get(CID), OUT[:1]))
# 2. a message with no message_id
OUT.clear(); bot.EDIT.pop(CID, None)
try:
    bot.on_callback({"message": {"chat": {"id": CID}}, "from": {"id": CID}, "id": "q1", "data": "o:cv"})
    chk("a press with no message_id is ignored", True)
except Exception as ex:
    chk("a press with no message_id is ignored", False, repr(ex))
chk("and it does not poison the edit target", bot.EDIT.get(CID) is None, bot.EDIT.get(CID))
# 3. a normal press still works exactly as before
OUT.clear(); bot.EDIT.pop(CID, None)
bot.on_callback({"message": {"chat": {"id": CID}, "message_id": 4242}, "from": {"id": CID}, "id": "q1", "data": "o:cv"})
chk("a normal press is still answered", bool(OUT), len(OUT))
# the debounce itself is covered by the CV flow test; here only the incomplete-payload guard is at stake
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
