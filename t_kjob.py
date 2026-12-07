"""A chat whose session is not a research job (the commerce screens keep {"await": ...} with no "job" key) and a stale
research button from an older screen: the tap must land somewhere, not die with KeyError 'job'.
Live path: bot.on_callback -> _on_callback_run -> step."""
import os, sys, json, io, time, contextlib
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, commerce as C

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
bot.RL_MAX = 10 ** 9; bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.llm.ask = lambda *a, **k: (_ for _ in ()).throw(bot.llm.LLMError("no ai in test"))
CID = 779801

def tap(data, st):
    """One stale tap on a chat whose session is `st`. Returns (said, crashed)."""
    bot.state[CID] = st; OUT.clear(); buf = io.StringIO(); exc = ""
    try:
        with contextlib.redirect_stderr(buf):
            bot.on_callback({"id": "x", "message": {"chat": {"id": CID}, "message_id": 1}, "from": {"id": CID}, "data": data})
    except Exception as e:
        exc = "%s: %s" % (type(e).__name__, e)
    time.sleep(0.25)
    crashed = ("KeyError" in buf.getvalue()) or exc.startswith("KeyError")
    return [k.get("text", "") for m, k in OUT if k.get("text")], crashed

for data, st, label in (("cf:skip", {"await": "cf:pages"}, "the skip button of a field question"),
                        ("cs:skip", {"await": "custom"}, "the skip button of the method question"),
                        ("cs:refs_end", {"await": "custom"}, "a reference-layout button"),
                        ("cf:pages", {"await": "cf:pages"}, "a page-count button in the field flow"),
                        ("c:p:10", {"await": "pages"}, "a page-count button from an older screen")):
    said, crashed = tap(data, dict(st))
    ok(not crashed and bool(said), "no dead tap on " + label, "crashed=%s said=%r" % (crashed, said[:1]))

print("FAILED:", FAIL) if FAIL else print("ALL KJOB CHECKS PASSED")
sys.exit(1 if FAIL else 0)
