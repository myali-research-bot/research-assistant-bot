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
MEM = {"users.json": {"1": {"name": "a"}, "2": {"name": "b"}}}
bot.store = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d),
                                  put=lambda p, d: (MEM.__setitem__(p, d) or True))
SENT = []
bot.send = lambda cid, txt="", **k: SENT.append((cid, txt))
bot.menu = lambda cid, *a, **k: SENT.append((cid, "MENU"))

TODAY = bot._stats_day()
YEST = bot._report_day()

# 1. the per-day counters now say what was asked, not only how many
bot._STATS = {"v": 2, "features": {}, "days": {}}
bot._stats_touch(1, "job"); bot._stats_touch(2, "job"); bot._stats_touch(1, "translate")
d = bot._STATS["days"][TODAY]
ok(d["feats"] == {"job": 2, "translate": 1} and d["uses"] == 3, "counts are kept per service per day", d)

# 2. the report itself
bot._STATS["days"][YEST] = {"new": {"1", "2"}, "active": {"1", "2", "3"}, "uses": 5,
                            "feats": {"job": 3, "translate": 2, "format": 1}}
txt = bot._report_text(YEST)
ok("تقرير يوم" in txt, "the report names the day", txt[:60])
ok(bot._ar(5) in txt and bot._ar(3) in txt and bot._ar(2) in txt, "the numbers are in the report", txt)
ok(txt.index("🔬") < txt.index("🌐"), "the most asked service comes first", txt)
ok("عملاء نشطين" in txt and "إجمالي المستخدمين" in txt, "people are in the report", txt)
ok(all(ord(c) < 128 or True for c in txt) and "\n" in txt, "multi-line")

# 3. once per day, after the hour, and never twice
MEM["config/report.json"] = {"on": True, "hour": 0}
bot._RPT_LAST[0] = 0
SENT.clear()
bot.report_tick()
ok(len(SENT) == 1 and SENT[0][0] == bot.OWNER, "the report goes to the owner", SENT)
bot._RPT_LAST[0] = 0
SENT.clear()
bot.report_tick()
ok(not SENT, "a second run the same day sends nothing", SENT)
ok(MEM.get("report_state.json", {}).get("last") == YEST, "the day it reported is remembered", MEM.get("report_state.json"))

# 4. the hour is respected, and the switch turns it off
MEM.pop("report_state.json", None)
bot._RPT_LAST[0] = 0
MEM["config/report.json"] = {"on": True, "hour": 23}
SENT.clear()
bot.report_tick()
ok(not SENT, "nothing is sent before the configured hour", SENT)
MEM["config/report.json"] = {"on": False, "hour": 0}
bot._RPT_LAST[0] = 0
SENT.clear()
bot.report_tick()
ok(not SENT, "the switch turns the report off", SENT)
ok(bot._report_cfg()["on"] is False, "the config is read", bot._report_cfg())

# 5. /report shows the same numbers now, owner only
bot._RPT_LAST[0] = 0
SENT.clear()
bot.report_preview(7)
ok(any(s[1] == "MENU" for s in SENT), "a non-owner gets the menu instead")
SENT.clear()
bot.report_preview(bot.OWNER)
ok(len(SENT) == 1 and "تقرير يوم" in SENT[0][1], "the owner sees today's numbers on demand", SENT)
import inspect
hs = inspect.getsource(bot.handle)
ok('text.startswith("/report")' in hs and "uid != OWNER" in hs, "the /report command is owner-only")

# 6. an empty day still produces a readable report, never a crash
bot._STATS["days"].pop(YEST, None)
t = bot._report_text(YEST)
ok("الطلبات" in t and "مفيش طلبات" in t, "a quiet day still reports", t)

print("\n%s" % ("t_report: PASS" if not FAIL else "t_report: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
