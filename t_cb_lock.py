"""Two button taps on the same chat must not run their handlers at the same time, and a message handler
(a long transcription, a stop request) must never wait behind a tap.
Live path: bot.dispatch."""
import os, sys, json, types, time, threading, shutil, itertools
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "5550669288")
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_TOKEN"] = ""; os.environ["STORE_REPO"] = ""
os.environ["STORE_LOCAL_DIR"] = "/tmp/store_cblock"
shutil.rmtree("/tmp/store_cblock", ignore_errors=True)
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
SPANS = []
_real_ask = bot.ask
def slow_ask(cid, text, rows, **k):
    t0 = time.time(); time.sleep(0.40); r = _real_ask(cid, text, rows, **k)
    SPANS.append((cid, t0, time.time())); return r
bot.ask = slow_ask
_real_send = bot.send
def slow_send(cid, text, **k):
    t0 = time.time(); time.sleep(0.60); r = _real_send(cid, text, **k)
    SPANS.append((cid, t0, time.time())); return r
bot.send = slow_send
_CNT = itertools.count(1)
def fire_cb(cid, data):
    n = next(_CNT)
    bot.dispatch({"update_id": 95000 + n, "callback_query": {"id": "c", "from": {"id": cid}, "data": data,
                 "message": {"message_id": 900 + n, "chat": {"id": cid, "type": "private"}}}})
def fire_msg(cid, text):
    n = next(_CNT)
    bot.dispatch({"update_id": 96000 + n, "message": {"message_id": 900 + n, "chat": {"id": cid, "type": "private"},
                 "from": {"id": cid, "first_name": "u"}, "text": text}})
CID = 779001
fire_cb(CID, "m:menu"); time.sleep(1.2)
# 1. two different taps at the same instant
SPANS.clear()
t1 = threading.Thread(target=fire_cb, args=(CID, "cm:bal"))
t2 = threading.Thread(target=fire_cb, args=(CID, "cm:prices"))
t1.start(); time.sleep(0.02); t2.start()
t1.join(); t2.join()
for _ in range(60):
    time.sleep(0.05)
    if len([s for s in SPANS if s[0] == CID]) >= 2: break
sp = [s for s in SPANS if s[0] == CID]
print("taps recorded:", [("%.2f-%.2f" % (a - sp[0][1], b - sp[0][1])) for _c, a, b in sp] if sp else [])
if len(sp) >= 2:
    a1, b1, a2, b2 = sp[0][1], sp[0][2], sp[1][1], sp[1][2]
    overlap = (a1 < b2 - 0.001) and (a2 < b1 - 0.001)
    ok(not overlap, "two taps on the same chat do not run at the same time", "spans: %s" % [("%.2f-%.2f" % (a - sp[0][1], b - sp[0][1])) for _c, a, b in sp])
else:
    ok(False, "two taps on the same chat do not run at the same time", "only %d handler runs recorded" % len(sp))
# 2. a message must not wait behind a tap that is still running
SPANS.clear()
th = threading.Thread(target=fire_cb, args=(CID, "cm:prices"))
th.start(); time.sleep(0.05)
fire_msg(CID, "مرحبا")          # a plain message while the tap is still inside its slow handler
th.join()
for _ in range(60):
    time.sleep(0.05)
    if len([s for s in SPANS if s[0] == CID]) >= 2: break
sp = [s for s in SPANS if s[0] == CID]
if len(sp) >= 2:
    tap = next((s for s in sp if s[2] - s[1] > 0.5), sp[0])
    msg = next((s for s in sp if s is not tap), sp[1])
    ok(msg[1] < tap[2] - 0.001, "a message does not wait for a running tap", "tap %.2f-%.2f msg %.2f-%.2f" % (tap[1] - tap[1], tap[2] - tap[1], msg[1] - tap[1], msg[2] - tap[1]))
else:
    ok(False, "a message does not wait for a running tap", "only %d runs recorded" % len(sp))
# 3. anything that raises between taking the chat's lock and the handler body must still release it,
#    or every later tap on that chat waits forever
_real_ack = bot.watchdog.ack
def _boom_ack(*a, **k): raise RuntimeError("ack boom")
bot.watchdog.ack = _boom_ack
FRESH = 991234                     # a chat this test has not touched, so no earlier run can hold its lock
try:
    bot._run_then_save(bot.on_callback, {"id": 1, "data": "cm:prices", "message": {"chat": {"id": FRESH}, "message_id": 1}}, FRESH)
except Exception:
    pass
bot.watchdog.ack = _real_ack
_lk = bot._CB_LOCKS.get(FRESH)
ok(_lk is None or not _lk.locked(), "an exception right after the acquire still releases the chat's lock", _lk)
got = []
def _take():
    acq = getattr(bot, "_cb_lock_acquire", None)
    if acq is not None:
        acq(FRESH).release(); got.append(1); return
    lk = bot._cb_lock(FRESH)                 # the old tree: the same object the handler took
    if lk.acquire(False): lk.release(); got.append(1)
_t = threading.Thread(target=_take); _t.start(); _t.join(1.5)
ok(bool(got), "the chat's lock can be taken again right after that exception", got)

# 4. a slow tap in one chat must never hold up another chat's button: the registry lock is not held across the
#    blocking acquire, so one hung handler cannot stall every button in the bot
SLOW, OTHER = 991301, 991302
held = threading.Event()
def _slow():
    lk = bot._cb_lock_acquire(SLOW)
    held.set(); time.sleep(1.0); lk.release()
def _second():                      # a second tap on the same chat: it waits behind the slow one
    lk = bot._cb_lock_acquire(SLOW); lk.release()
_ts = threading.Thread(target=_slow); _ts.start(); held.wait(2)
_t2 = threading.Thread(target=_second); _t2.start(); time.sleep(0.15)
_t0 = time.time(); _lo = bot._cb_lock_acquire(OTHER); _dt = time.time() - _t0; _lo.release()
ok(_dt < 0.3, "a second tap waiting on one chat does not hold up another chat's button", "waited %.2fs" % _dt)
_ts.join(3); _t2.join(3)

# 5. two taps waiting on one chat count themselves, so the registry can never trim the lock they are waiting for
SLOW2 = 991303
_held = bot._cb_lock_acquire(SLOW2)
_ws = []
def _waiter(): bot._cb_lock_acquire(SLOW2).release(); _ws.append(1)
for _ in range(2):
    _w = threading.Thread(target=_waiter); _w.start(); _ws.append(_w)
time.sleep(0.25)
_busy = getattr(bot, "_CB_BUSY", None)
ok(isinstance(_busy, dict) and _busy.get(SLOW2) == 2,
   "two taps waiting on one chat are both counted while they wait", _busy)
_held.release()
for _w in _ws:
    if isinstance(_w, threading.Thread): _w.join(3)
ok(not getattr(bot, "_CB_BUSY", None), "and the count clears when the last of them has the lock", getattr(bot, "_CB_BUSY", None))

print()
print("ALL CALLBACK LOCK CHECKS PASSED" if not FAIL else ("FAILED: %d" % len(FAIL)))
sys.exit(1 if FAIL else 0)
