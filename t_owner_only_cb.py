"""Owner-only screens must not open from a customer's chat, even when the button is pressed directly
(a forwarded message keeps its buttons, and a stale screen keeps its callback data).
Live path: bot.dispatch."""
import os, sys, json, types, time, shutil
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "5550669288")
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_TOKEN"] = ""; os.environ["STORE_REPO"] = ""
os.environ["STORE_LOCAL_DIR"] = "/tmp/store_owneronly"
shutil.rmtree("/tmp/store_owneronly", ignore_errors=True)
FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)
llm = types.ModuleType("llm")
class LLMError(Exception): pass
class CapacityError(Exception): pass
llm.LLMError = LLMError; llm.CapacityError = CapacityError
llm.ask = lambda *a, **k: "نص"; llm.health = lambda: {}; llm.on_wait = [None]
sys.modules["llm"] = llm
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, store as ST, commerce as C
C._cfg["v"] = None
ST.put("config/commerce.json", C.DEFAULT_CFG); ST.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9; bot._stats_touch = lambda c, *a, **k: None; bot.register_user = lambda m: None
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.sendfile = lambda *a, **k: True
N = [0]
def fire(cid, text=None, cb=None):
    N[0] += 1; OUT.clear()
    if cb is not None:
        u = {"update_id": N[0], "callback_query": {"id": "c", "from": {"id": cid}, "data": cb, "message": {"message_id": 900, "chat": {"id": cid, "type": "private"}}}}
    else:
        u = {"update_id": N[0], "message": {"message_id": 900 + N[0], "chat": {"id": cid, "type": "private"}, "from": {"id": cid, "first_name": "u"}, "text": text}}
    bot.dispatch(u)
    last = -1
    for _ in range(40):
        time.sleep(0.05)
        if len(OUT) == last: break
        last = len(OUT)
    return [str(k.get("text", "")) for m, k in OUT if k.get("text")]
CUS = 772001
fire(CUS, "مرحبا"); fire(CUS, "محمد علي"); fire(CUS, "تخطي دلوقتي"); fire(CUS, "", cb="crm:mk:n")
CUS_REPLY = {}
for cb, marker in (("o:ask", "اسأل في الملف"), ("m:stats", "")):
    bot.state.pop(CUS, None)
    r = fire(CUS, "", cb=cb)
    CUS_REPLY[cb] = " ".join(r)
    if marker: ok(marker not in CUS_REPLY[cb], "a customer cannot open %s" % cb, CUS_REPLY[cb][:80])
    st = bot.state.get(CUS) or {}
    ok(st.get("await") != "other:askfile", "a customer is not put into the %s flow" % cb, st.get("await"))
bot.state.pop(CUS, None)
r = fire(bot.OWNER, "", cb="o:ask")
ok(any("اسأل في الملف" in t for t in r), "the owner still opens o:ask", [t[:40] for t in r])
r = fire(bot.OWNER, "", cb="m:stats")
ok(" ".join(r) != CUS_REPLY["m:stats"], "the owner still opens m:stats", [t[:40] for t in r])
print()
print("ALL OWNER-ONLY CHECKS PASSED" if not FAIL else ("FAILED: %d" % len(FAIL)))
sys.exit(1 if FAIL else 0)
