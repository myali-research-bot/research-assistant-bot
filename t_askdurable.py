"""The question a chat is on must survive a restart, and the menu must clear it.
Run: python3 t_askdurable.py"""
import os, sys, time, tempfile
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import bot, store
db = {}
store.ON = True
store.get = lambda p, default=None: db.get(p, default)
store.put = lambda p, d: db.__setitem__(p, d) or True
store.delete = lambda p: db.pop(p, None)
bot.send = lambda cid, t, **k: None
bot._ask_send = lambda cid, text, rows, fresh=False: None
bot._kb_ensure = lambda cid: None
CID = 777
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

# 1. a real question is remembered, in memory and in the store
bot.ask(CID, "اكتب اسم الجامعة", [[("تخطي", "cv:skip")]])
key = f"ask/{CID}.json"
chk("a real question is saved durably", isinstance(db.get(key), dict) and db[key]["t"] == "اكتب اسم الجامعة")
chk("its buttons are saved", db[key]["r"][0][0] == ["تخطي", "cv:skip"])

# 2. a restart (memory gone) still re-draws the same question instead of the menu
bot._LAST_ASK.clear(); bot.CURRENT.pop(CID, None)
bot._reask_or_menu(CID)
chk("after a restart the same question comes back", bot.CURRENT.get(CID, ("", []))[0] == "اكتب اسم الجامعة", bot.CURRENT.get(CID))
chk("and its buttons come back", ["تخطي", "cv:skip"] in [list(x) for r in bot.CURRENT[CID][1] for x in r])

# 3. the menu clears it: an explicit menu request must not resurrect an old step
bot.menu(CID)
chk("menu clears the saved question", key not in db and CID not in bot._LAST_ASK)

# 4. the main menu and section lists are never remembered
bot.ask(CID, "اختار من القائمة", [[("🏠 القائمة", "m:menu")]])
chk("a menu-only screen is not remembered", key not in db)
bot.ask(CID, "اختار القسم", [[("بحث", "t:research")]])
chk("a section list is not remembered", key not in db)

# 5. an old question is not brought back (6h)
db[key] = {"t": "سؤال قديم", "r": [[["x", "x:1"]]], "ts": int(time.time()) - 7 * 3600}
bot._LAST_ASK.clear(); bot.CURRENT.pop(CID, None)
bot._reask_or_menu(CID)
chk("a question older than 6h does not come back", bot.CURRENT.get(CID, ("", []))[0] != "سؤال قديم")

# 6. no store configured (tests, first run): still works from memory, no crash
store.ON = False
bot.ask(CID, "سؤال بدون مخزن", [[("أ", "x:a")]])
chk("works with the store off", CID in bot._LAST_ASK)
bot._LAST_ASK.clear(); bot.CURRENT.pop(CID, None)
bot._reask_or_menu(CID)
chk("with the store off and no memory it falls back to the menu, no crash", CID in bot.CURRENT)
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
