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
                                  put=lambda p, d: (MEM.__setitem__(p, d) or True),
                                  get_checked=lambda p: (True, MEM.get(p)))
bot._HOUT = {}
SENT = []
bot.send = lambda cid, txt="", **k: SENT.append((cid, txt))
bot.menu = lambda cid, *a, **k: SENT.append((cid, "MENU"))
U = 909


def commit(title):
    """A delivered file, the way sendfile records one."""
    return bot.followup_note(U, title)


# 1. off by default: nothing is recorded and nothing is sent
ok(bot._followup_cfg()["on"] is False, "the follow-up is off until he approves the words")
commit("وثيقة أولى")
ok(not bot._fu_items(U), "with the switch off no follow-up is remembered")
bot._FU_LAST[0] = 0
bot.followup_tick()
ok(not SENT, "and nothing is sent")

# 2. turned on: a finished job is remembered, nothing goes out before the delay
MEM.clear(); SENT.clear()
bot.store.put("config/followup.json", {"on": True, "hours": 6, "text": "وصل الملف؟ لو محتاج تعديل ابعتلي."})
commit("وثيقة أولى")
ok(len(bot._fu_items(U)) == 1 and not bot._fu_items(U)[0]["sent"], "a delivered job leaves one follow-up waiting")
bot._FU_LAST[0] = 0
bot.followup_tick()
ok(not SENT, "nothing is sent before the delay is over")

# 3. after the delay: exactly the configured words, exactly once
items = bot._fu_items(U)
MEM["followups/%d.json" % U]["items"] = [dict(items[0], ts=time.time() - 7 * 3600)]
bot._FU_LAST[0] = 0
bot.followup_tick()
ok(len(SENT) == 1 and SENT[0] == (U, "وصل الملف؟ لو محتاج تعديل ابعتلي."), "the customer gets exactly his words once", SENT)
bot._FU_LAST[0] = 0
bot.followup_tick()
ok(len(SENT) == 1, "and never twice", SENT)

# 4. two files delivered together: one message, not two
MEM.clear(); SENT.clear()
bot.store.put("config/followup.json", {"on": True, "hours": 2})
commit("ملف أ"); commit("ملف ب")
its = bot._fu_items(U)
MEM["followups/%d.json" % U]["items"] = [dict(x, ts=time.time() - 3 * 3600) for x in its]
bot._FU_LAST[0] = 0
bot.followup_tick()
ok(len(SENT) == 1, "two deliveries make one follow-up message, not two", SENT)
ok(all(x["sent"] for x in bot._fu_items(U)), "both are marked done")

# 5. a bad config never sends anything unexpected
MEM.clear(); SENT.clear()
bot.store.put("config/followup.json", {"on": True, "hours": "abc", "text": "   "})
c = bot._followup_cfg()
ok(c["hours"] == 6 and c["text"] == bot.FOLLOWUP_DEFAULT["text"], "a malformed config falls back to the defaults", c)
bot.store.put("config/followup.json", "not a dict")
ok(bot._followup_cfg()["on"] is False, "a broken config switches it off")

# 6. the owner sees where it stands, and customers cannot
MEM.clear(); SENT.clear()
bot.store.put("config/followup.json", {"on": True, "hours": 6})
commit("وثيقة")
bot.followups_cmd(bot.OWNER)
ok(SENT and "مستنيين" in SENT[-1][1], "the owner sees how many are waiting", SENT)
SENT.clear()
bot.followups_cmd(777)
ok(any(s[1] == "MENU" for s in SENT), "a customer gets the menu instead")
MEM["config/followup.json"] = {"on": False}
SENT.clear()
bot.followups_cmd(bot.OWNER)
ok("مقفولة" in SENT[-1][1], "and he sees when it is off", SENT)

# 7. wiring
import inspect
ok("followup_note" in inspect.getsource(bot.sendfile), "every delivered file feeds it")
ok("followup_tick" in inspect.getsource(bot.main), "the loop runs it")
hs = inspect.getsource(bot.handle)
ok('text.startswith("/followups")' in hs and "uid != OWNER" in hs, "the /followups command is owner-only")

print("\n%s" % ("t_followup: PASS" if not FAIL else "t_followup: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
