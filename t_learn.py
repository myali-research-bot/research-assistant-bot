import os, sys, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


import learn
MEM = {}
learn.store = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d),
                                    put=lambda p, d: (MEM.__setitem__(p, d) or True))

# 1. what he corrects is kept, once, however many times he says it
ok(learn.add("الغلاف لازم يكون في صفحة لوحده"), "a correction is stored")
ok(learn.add("الغلاف لازم يكون في صفحة لوحده"), "the same correction again is accepted")
rs = learn.rules()
ok(len(rs) == 1 and rs[0]["n"] == 2, "but stored once, with a count", rs)
ok(not learn.add("  "), "an empty correction is refused")
ok("الغلاف" in learn.prompt_block("ar"), "the correction reaches the instruction", learn.prompt_block("ar"))
ok(learn.prompt_block("en").startswith("The supervisor"), "and in English for an English document")

# 2. the most repeated comes first, and the block stays small
MEM.clear()
for i in range(3):
    learn.add("قاعدة متكررة")
for i in range(2):
    learn.add("قاعدة أقل تكرارا")
learn.add("قاعدة مرة واحدة")
blk = learn.prompt_block()
ok(blk.index("قاعدة متكررة") < blk.index("قاعدة أقل تكرارا"), "the most repeated comes first", blk)
for i in range(12):
    learn.add("ملاحظة طويلة جدا رقم " + str(i) + " " + "ك" * 200)
blk = learn.prompt_block()
ok(len(blk) <= learn.BLOCK_MAX + 120, "the block never grows past its limit", len(blk))
ok(blk.count("\n- ") <= learn.IN_PROMPT, "and never carries more rules than the limit", blk.count("\n- "))
ok(len(learn.rules()) <= learn.MAX_RULES, "the stored list stays bounded", len(learn.rules()))

# 3. he can read them back, delete one, and wipe them
txt = learn.list_text()
ok("1." in txt and "ملاحظات" in txt, "he can read the list", txt[:80])
first = learn.rules()[0]["t"]
ok(learn.remove(1) and all(x["t"] != first for x in learn.rules()), "delete one by its number")
ok(not learn.remove(999), "a wrong number changes nothing")
ok(learn.clear() and learn.rules() == [], "and he can wipe them all")

# 4. nothing is learned when there is no store, and nothing crashes
learn.store = types.SimpleNamespace(ON=False, get=lambda p, d=None: d, put=lambda p, d: True)
ok(learn.add("أي حاجة") is False and learn.rules() == [] and learn.prompt_block() == "",
   "with no store it stays quiet")
learn.store = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d),
                                    put=lambda p, d: (MEM.__setitem__(p, d) or True))

# 5. the document writer carries it, and is unchanged when there is nothing
import pipeline
MEM.clear()
ok(pipeline._learned("ar") == "", "no corrections: the instruction is exactly as before")
learn.add("المقدمة تبدأ بسطر تعريف بالبحث")
ok("المقدمة" in pipeline._learned("ar"), "a correction is added to the instruction", pipeline._learned("ar"))

# 6. the owner command
import bot
bot.learn = learn
SENT = []
bot.send = lambda cid, txt="", **k: SENT.append((cid, txt))
bot.menu = lambda cid, *a, **k: SENT.append((cid, "MENU"))
MEM.clear()
import inspect
hs = inspect.getsource(bot.handle)
ok('text.startswith("/learn")' in hs and "uid != OWNER" in hs, "the /learn command is owner-only")
ok("learn.add(t[:400]" in hs and "cid == OWNER" in hs, "the owner's own instruction on a job is remembered")

print("\n%s" % ("t_learn: PASS" if not FAIL else "t_learn: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
