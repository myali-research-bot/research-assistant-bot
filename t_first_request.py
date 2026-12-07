"""A brand-new customer whose very first message is a request.
The request must run (not be swallowed by the signup gate), his real name must still be collected, and the request
must survive the signup so he never types it twice.
Live path: bot.dispatch -> bot.handle -> crm.maybe_onboard / crm.on_text / bot.menu / m:resume."""
import os, sys, json, time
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
    """Point every already-imported module's store reference at the fake (crm, commerce, multijob hold their own)."""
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
import multijob
multijob.parse = lambda text: [{"type": "research", "topic": "بحث غير محدد", "language": "ar"} for _ in range(3)]
bot.llm.ask = lambda *a, **k: (_ for _ in ()).throw(bot.llm.LLMError("no ai in test"))
_n = [0]
def say(cid, t):
    _n[0] += 1; OUT.clear()
    bot.dispatch({"update_id": 7000 + _n[0], "message": {"message_id": 60 + _n[0], "chat": {"id": cid, "type": "private"},
                 "from": {"id": cid, "first_name": "زائر"}, "text": t}})
    time.sleep(0.25)
    return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("text")]
def tap(cid, data):
    OUT.clear()
    bot.on_callback({"id": "x", "message": {"chat": {"id": cid}, "message_id": 1}, "from": {"id": cid}, "data": data})
    time.sleep(0.35)
    return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("text")]
def batch_n(cid): return len(((bot.state.get(cid) or {}).get("batch") or {}).get("jobs") or [])
def saved_batch(cid): return (F.get("state/%s.json" % cid) or {}).get("batch") or {}

REQ = "عاوز اعمل 3 ابحاث"
CID = 779501
bot.state.pop(CID, None); bot._HAS_STATE.pop(CID, None); crm.PEND.pop(CID, None)

r = say(CID, REQ)
rec = crm.get(CID) or {}
ok(batch_n(CID) == 3, "a new customer's first request runs instead of being swallowed", r)
ok(any("اسمك" in t for t in r), "and the signup still asks for his name in the same breath", r)
ok((rec.get("name") or "").strip() != REQ, "the request text is not stored as his name", rec.get("name"))

say(CID, REQ)
rec = crm.get(CID) or {}
ok((rec.get("name") or "").strip() != REQ, "a repeated request is not stored as the name", rec.get("name"))
ok(batch_n(CID) <= 3, "and the repeat does not pile a second batch on top of the first", batch_n(CID))

say(CID, "محمد علي")
say(CID, "تخطي دلوقتي")
r = tap(CID, "crm:mk:n")
rec = crm.get(CID) or {}
ok(bool(rec.get("onboarded")), "he finishes the signup afterwards", rec.get("onboarded"))
ok((rec.get("name") or "") == "محمد علي", "with the name he actually typed", rec.get("name"))
ok(len(saved_batch(CID).get("jobs") or []) == 3, "the request he sent before signing up is still saved, nothing to retype", saved_batch(CID))
ok("استكمال" in json.dumps([k.get("reply_markup") for m, k in OUT], ensure_ascii=False), "and the menu offers him the resume button", [k.get("reply_markup") for m, k in OUT][-1])
r = tap(CID, "m:resume")
ok(batch_n(CID) == 3 and any("صفحة" in t for t in r), "one tap brings his request back where he left it", r)
print("FAILED:", FAIL) if FAIL else print("ALL FIRST-REQUEST CHECKS PASSED")
sys.exit(1 if FAIL else 0)
