import os, sys, tempfile
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
import bot, store
sent = []; db = {}
bot.send = lambda cid, t: sent.append(t)
store.ON = True
store._get = lambda p: (db.get(p), None)
store.put = lambda p, d: db.__setitem__(p, d)
store.delete = lambda p: db.pop(p, None)
files = {}
bot._local_file = lambda n: files.get(n, "")
bad = 0
def chk(n, c):
    global bad; print(("PASS " if c else "FAIL ") + n); bad += (not c)
# no RESTART_RUN file -> nothing
bot.handover_check(); chk("no marker -> silent", not sent)
# marker differs from env (old run) -> announce once, with ETA
files["RESTART_RUN"] = "2"; files["RESTART_ETA"] = "6"; os.environ["RUN_VER"] = ""
bot.handover_check(); chk("announces once", len(sent) == 1 and "6 دقايق" in sent[0] and db.get("handover.txt") == "full")
bot.handover_check(); chk("no re-announce (flag)", len(sent) == 1)
chk("old run: no back notice yet", bot.back_notice() is True and len(sent) == 1)
# new run: RUN_VER matches -> back notice, flag cleared
os.environ["RUN_VER"] = "2"
chk("new run: back notice sent", bot.back_notice() is True and len(sent) == 2 and "رجع" in sent[1] and "handover.txt" not in db)
chk("back notice only once", bot.back_notice() is False and len(sent) == 2)
bot.handover_check(); chk("matching version -> silent", len(sent) == 2)
print("FAILURES:", bad); sys.exit(1 if bad else 0)
