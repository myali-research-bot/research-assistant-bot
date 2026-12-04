"""A batch must survive a restart: the jobs, the job being asked about, and the answers already given.
Run: python3 t_batchrestart.py"""
import os, sys, tempfile
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import bot, store
db = {}
store.ON = True
store.get = lambda p, default=None: db.get(p, default)
store.put = lambda p, d: db.__setitem__(p, d) or True
store.delete = lambda p: db.pop(p, None)
store.listdir = lambda d: [v for k, v in db.items() if k.startswith(d + "/")]
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)
CID = 909
jobs = [{"topic": "الذكاء الاصطناعي", "pages": 10, "student_name": "أحمد"},
        {"topic": "الطاقة الشمسية", "pages": 8}]
bot.state[CID] = {"batch": {"jobs": jobs, "cur": 1}, "await": "cover:university"}
bot._state_save(CID)
saved = db.get(f"state/{CID}.json") or {}
chk("the open batch is written to the store", isinstance(saved.get("batch"), dict) and len(saved["batch"]["jobs"]) == 2, saved)
chk("the answers already given are written too", (saved["batch"]["jobs"][0].get("topic") == "الذكاء الاصطناعي"))
chk("the job being asked about is written", saved["batch"].get("cur") == 1)
chk("the step is written", saved.get("await") == "cover:university")

# a restart: memory is gone, only the store is left
bot.state.pop(CID, None)
bot._states_preload()
st = bot.state.get(CID) or {}
chk("after a restart the batch is back", len(((st.get("batch") or {}).get("jobs")) or []) == 2, st)
chk("with the same topics", [j.get("topic") for j in st["batch"]["jobs"]] == ["الذكاء الاصطناعي", "الطاقة الشمسية"])
chk("and the same position", st["batch"].get("cur") == 1)

# a batch is never treated as a finished request: the menu must not be reached by accident
chk("batch is one of the saved keys", "batch" in bot._STATE_KEYS)
chk("no phantom mj_text key is required", "mj_text" not in bot._STATE_KEYS)
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
