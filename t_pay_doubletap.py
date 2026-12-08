"""Two taps on the pay button of the same price screen, at the same instant: one hold, one job, one deduction.
Live path: bot.on_callback -> _on_callback_run -> step -> CU.gate price screen -> cm:go -> _start -> start_or_queue
-> _exec_item -> CU.before (the hold)."""
import os, sys, json, time, threading, io, contextlib
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, commerce as C, commerce_ui as CU

FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)

class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]
import store as _store
def _install(fake):
    for _n, _m in list(sys.modules.items()):
        if _m is None: continue
        for _a in ("store", "S"):
            try:
                if getattr(_m, _a, None) is _store: setattr(_m, _a, fake)
            except Exception: pass
F = Fake(); C._cfg["v"] = None
_install(F); bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})
F.put("config/commerce.json", dict(C.DEFAULT_CFG, owner_test_mode=False))   # charging on, as it is when students pay
C._cfg["v"] = None
bot.RL_MAX = 10 ** 9; bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
OUT, BUILT = [], []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.llm.ask = lambda *a, **k: (_ for _ in ()).throw(bot.llm.LLMError("no ai in test"))
for _k in list(bot.BUILDERS):
    bot.BUILDERS[_k] = (lambda kk: (lambda cid, spec: BUILT.append(kk)))(_k)
CID = 779901
CU.set_role(CID, "s")
W = "s%d" % CID
C.append(W, "topup", 100000, key="seed-dt", pack="B", exp=None, ref="seed-dt", egp=100000)
JOB = {"type": "research", "pages": "10", "language": "ar", "university": "-", "faculty": "-", "field": "حاسبات",
       "topic": "الذكاء الاصطناعي", "c_student": "-", "c_section": "-", "c_dept": "-", "c_sup": "-"}
def card():
    bot.state[CID] = {"job": dict(JOB), "confirmed": False}
    OUT.clear(); bot.step(CID); time.sleep(0.2)
def cb(data):
    bot.on_callback({"id": "x", "message": {"chat": {"id": CID}, "message_id": 1}, "from": {"id": CID}, "data": data})
    time.sleep(0.15)

# the card -> the confirm tap -> the price screen (this is the screen whose button charges)
card(); cb("go:1")
shown = [k.get("text", "") for m, k in OUT if k.get("text")]
ok(any("السعر" in t for t in shown), "the price screen is shown before any charge", shown[:1])
bal_before = C.balance(W); rows_before = len(C.entries(W))

t1 = threading.Thread(target=cb, args=("cm:go",)); t2 = threading.Thread(target=cb, args=("cm:go",))
t1.start(); time.sleep(0.01); t2.start(); t1.join(); t2.join()
for _ in range(60):
    time.sleep(0.1)
    if BUILT and len(C.entries(W)) > rows_before: break
rows = C.entries(W)[rows_before:]
print("   row keys:", sorted(rows[0].keys()) if rows else None, rows[:1])
holds = [r for r in rows if str(r.get("kind") or r.get("type") or r.get("typ")) in ("hold", "h")]
spent = bal_before - C.balance(W)
print("   spent=%s new_rows=%s built=%s" % (spent, [r.get("typ") for r in rows], BUILT))
ok(len(rows) == 1, "two simultaneous taps write exactly one ledger row", rows[:1])
ok(len(BUILT) == 1, "and start exactly one job", BUILT)
ok(spent == 30, "the wallet is deducted once, by the one price", spent)
print("FAILED:", FAIL) if FAIL else print("ALL PAY-DOUBLETAP CHECKS PASSED")
sys.exit(1 if FAIL else 0)
