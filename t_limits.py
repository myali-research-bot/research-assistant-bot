import os, sys, time, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


import bot
MEM = {}
bot.store = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d),
                                  put=lambda p, d: (MEM.__setitem__(p, d) or True))
SENT = []
bot.send = lambda cid, txt="", **k: SENT.append((cid, txt))
bot.menu = lambda cid, *a, **k: SENT.append((cid, "MENU"))
U = 555


# 1. five requests an hour, the sixth is refused
ok([bot.usage_check(U) for _ in range(5)] == [None] * 5, "five requests in an hour are allowed")
ok(bot.usage_check(U) == "hour", "the sixth is refused")
ok(bot.usage_check(U) == "hour", "and stays refused")
ok(len([s for s in SENT if "وصلت لحد" in s[1]]) == 1, "the user is told once, not on every try", SENT)

# 2. the refusal is not a charge: a refused request must not count against him
n_before = len(MEM["usage/%d.json" % U]["hits"])
bot.usage_check(U)
ok(len(MEM["usage/%d.json" % U]["hits"]) == n_before, "a refused request is not recorded", n_before)

# 3. the hour rolls over
hits = MEM["usage/%d.json" % U]["hits"]
MEM["usage/%d.json" % U]["hits"] = [dict(h, ts=h["ts"] - 3601) for h in hits]
ok(bot.usage_check(U) is None, "an hour later it is allowed again")

# 4. the daily cap, when he sets one
MEM.clear(); SENT.clear()
bot.store.put("config/limits.json", {"per_hour": 0, "per_day": 3})
ok([bot.usage_check(U) for _ in range(3)] == [None] * 3, "with no hourly cap and a daily cap of three, three pass")
ok(bot.usage_check(U) == "day", "the fourth of the day is refused")

# 5. the owner is never limited
MEM.clear(); bot.store.put("config/limits.json", {"per_hour": 1, "per_day": 1})
ok([bot.usage_check(bot.OWNER) for _ in range(4)] == [None] * 4, "the owner is never limited")

# 6. a bad config never blocks everyone
MEM.clear(); bot.store.put("config/limits.json", {"per_hour": "abc", "per_day": -4})
ok(bot._limits_cfg() == bot.LIMITS_DEFAULT, "a malformed config falls back to the defaults", bot._limits_cfg())
ok(bot.usage_check(U) is None, "and requests still go through")

# 7. storage off: nothing is counted or blocked
bot.store = types.SimpleNamespace(ON=False, get=lambda p, d=None: d, put=lambda p, d: True)
ok([bot.usage_check(U) for _ in range(8)] == [None] * 8, "with no store nobody is blocked")

# 8. the owner command
bot.store = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d),
                                  put=lambda p, d: (MEM.__setitem__(p, d) or True))
MEM.clear(); SENT.clear()
bot.limits_cmd(bot.OWNER, "/limits 6 40")
ok(MEM.get("config/limits.json") == {"per_hour": 6, "per_day": 40}, "the owner sets both caps", MEM.get("config/limits.json"))
SENT.clear()
bot.limits_cmd(bot.OWNER, "/limits")
ok(SENT and "٦" in SENT[-1][1] and "٤٠" in SENT[-1][1], "he reads them back", SENT)
SENT.clear()
bot.limits_cmd(bot.OWNER, "/limits abc")
ok(MEM.get("config/limits.json") == {"per_hour": 6, "per_day": 40}, "a bad value changes nothing")
SENT.clear()
bot.limits_cmd(777, "/limits 99 99")
ok(any(s[1] == "MENU" for s in SENT) and MEM.get("config/limits.json") == {"per_hour": 6, "per_day": 40},
   "a customer cannot change the caps")

# 9. it is enforced where every request passes
import inspect
src = inspect.getsource(bot.start_or_queue)
ok("usage_check(cid" in src, "the limit is checked before a request starts")
ok("CU.gate" in src and src.index("CU.gate") < src.index("usage_check(cid"),
   "the price screen still comes first, so a refused request is never charged")

# 10. a re-run of the same request never uses up the cap; only new requests count
MEM.clear(); SENT.clear()
bot.store.put("config/limits.json", {"per_hour": 2, "per_day": 0})
A = bot._req_sig("job", {"job": {"topic": "أثر الذكاء الاصطناعي على التعليم", "type": "research"}}, "بحث")
B = bot._req_sig("job", {"job": {"topic": "موضوع آخر", "type": "research"}}, "بحث")
C = bot._req_sig("job", {"job": {"topic": "موضوع ثالث", "type": "research"}}, "بحث")
ok([bot.usage_check(U, A) for _ in range(3)] == [None] * 3, "the same request three times is never refused")
ok(bot.usage_check(U, B) is None, "one new request still fits a cap of two")
ok(bot.usage_check(U, C) == "hour", "the second new request fills the cap")
ok(len(MEM["usage/%d.json" % U]["hits"]) == 2, "re-runs are not written down at all", len(MEM["usage/%d.json" % U]["hits"]))
ok(bot._req_sig("job", {"job": {"topic": "  أثر   الذكاء الاصطناعي على التعليم ", "type": "research"}}, "") == A, "spacing does not change the signature")
ok(bot._req_sig("job", {"job": {"topic": "موضوع آخر", "type": "master"}}, "") != B, "a different kind of work is a different request")

print("\n%s" % ("t_limits: PASS" if not FAIL else "t_limits: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
