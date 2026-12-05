"""Mocked end-to-end test of the CV flow through bot.py handlers. Real modE_cv, stub llm."""
import os, sys, json, types, time, threading

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")
sent = []
files = []

llm = types.ModuleType("llm")
class LLMError(Exception): pass
llm.LLMError = LLMError
def _ask(p, *a, **k):
    if "cover letter" in p: return "Dear Hiring Manager,\nI apply.\nSara"
    return "not json"   # forces heuristic fallback inside modE_cv.structure
llm.ask = _ask
llm.health = lambda: {}
pipeline = types.ModuleType("pipeline")
pipeline.SYS_AR = "sys"; pipeline.llm = llm
pipeline.classify = lambda t, m=None: {"text": "نص"}
store = types.ModuleType("store")
store.ON = False
store.get = lambda p, default=None: default   # the mock must match the store contract bot._state_load calls
store.get_checked = lambda p: (True, None)
store._get = lambda p: (None, None)
store.put = lambda p, d: True
store.delete = lambda p: None
store.list_jobs = lambda: []
class Cache(dict):
    def __init__(self, *a, **k): super().__init__()
    def flush_now(self): pass
store.Cache = Cache
sys.modules["llm"] = llm; sys.modules["pipeline"] = pipeline; sys.modules["store"] = store
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bot
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.send = lambda cid, t, **k: sent.append(("send", t))
bot.ask = lambda cid, t, rows, **k: sent.append(("ask", t, rows))
bot.sendfile = lambda cid, p, c="": files.append(p)

CID = 5550669288
ok = 0
def check(c, msg):
    global ok
    print(("PASS " if c else "FAIL ") + msg); ok += bool(c)
    if not c: sys.exit(1)

def cb(data):
    bot.on_callback({"message": {"chat": {"id": CID}, "message_id": 5}, "from": {"id": CID}, "id": "q1", "data": data})
def skip():
    """Press the skip button at a human pace. The bot ignores a repeat of the same button on the same message
    inside DEB_WIN (0.7 s): that is what stops a real double tap or a duplicated Telegram update from doing two
    things. A person cannot press the same button twice inside 0.7 s on purpose, so the test waits."""
    time.sleep(0.75); cb("cvskip")
def msg(text):
    bot.handle({"chat": {"id": CID}, "from": {"id": CID}, "text": text})

# the menu is organised in sections: the CV service must be reachable from one of them
bot.menu(CID)
_found = False
for _i in range(1, 9):
    sent.clear(); cb(f"sec:{_i}")
    if sent and any(d == "o:cv" for r in sent[-1][2] for _b, d in r): _found = True; break
check(_found, "the CV service is reachable from the menu")

# start flow
sent.clear(); cb("o:cv")
check(sent and sent[-1][1].startswith("📄 عمل CV"), "o:cv asks language")
cb("cvl:ar")
import modE_cv as _m
check(_m.questions("ar")[1]["text"][:10] in sent[-1][1], "first question = name")
check("سؤال 1 من" in sent[-1][1], "step counter shown")

# invalid name re-asked
import modE_cv as modE
QS = {q["key"]: q for q in modE.questions("ar")}
def qcheck(key, label):
    check(QS[key]["text"][:12] in sent[-1][1], "next = " + label)

msg("سارة")
check(any("كلمتين" in s[1] for s in sent if s[0] == "send"), "short name rejected")
msg("سارة حسن علي")
qcheck("phone", "phone")
msg("abc")   # invalid phone
check(any("الهاتف غير واضح" in s[1] for s in sent), "bad phone rejected")
msg("01001234567")
qcheck("email", "email")
msg("not-an-email")
check(any("البريد غير صحيح" in s[1] for s in sent), "bad email rejected")
msg("sara@example.com")
qcheck("target", "target")
msg("محاسب مبتدئ")
qcheck("objective", "objective (optional)")
skip()   # no objective
qcheck("education", "education")
msg("بكالوريوس محاسبة جامعة القاهرة 2024")
qcheck("experience", "experience (optional)")

# skip remaining optional questions until skills (required): experience, projects, activities
for _ in range(3):
    skip()
qcheck("skills", "skills")
msg("إكسل، تحليل بيانات")
qcheck("languages", "languages")
msg("العربية أم، الإنجليزية جيد")
qcheck("courses", "courses (optional)")
for _ in range(4):   # courses, extra, city, job_post
    skip()
# after last optional (job_post) the polish thread runs; mock model always fails ->
# the bot must NOT silently build raw text: it must show the honest unpolished prompt
t0 = time.time()
while time.time() - t0 < 90 and not any(s[0] == "ask" and any("cvpolish" == c for r in s[2] for _, c in r) for s in sent):
    time.sleep(0.3)
check(any(s[0] == "ask" and any("cvpolish" == c for r in s[2] for _, c in r) for s in sent), "unpolished prompt shown (no silent raw build)")
check(any("مش متاح" in s[1] for s in sent if s[0] == "ask"), "unpolished message is honest about the cause")
cb("cvraw")   # user chooses: continue with the text as written
check(any(s[0] == "ask" and any("cvok" == c for r in s[2] for _, c in r) for s in sent), "summary shown with Confirm button after cvraw")
summary = [s for s in sent if s[0] == "ask"][-1][1]
check("سارة حسن علي" in summary, "summary contains the name (facts kept)")

# edit a field
cb("cvedit")
check(any("cve:phone" == c for r in sent[-1][2] for _, c in r), "edit field list shown")
cb("cve:phone")
msg("01099998888")
t0 = time.time()
while time.time() - t0 < 90 and not any(s[0] == "ask" and any("cvpolish" == c for r in s[2] for _, c in r) for s in sent):
    time.sleep(0.3)
cb("cvraw")
check("01099998888" in [s for s in sent if s[0] == "ask"][-1][1], "edited phone in summary")

# confirm -> build. The build runs as a queued job on its own thread (start_or_queue), so the test waits for it
# the same way t_queue does instead of reading the result the instant the button returns.
sent.clear()
cb("cvok")
_t0 = time.time()
while time.time() - _t0 < 150 and (CID in bot.active or bot.QUEUE.get(CID)):
    time.sleep(0.2)
time.sleep(0.5)
check(len(files) >= 2, f"CV files built and sent ({len(files)} files)")
check(any(f.endswith(".docx") for f in files) and any(f.endswith(".pdf") for f in files), "both docx and pdf delivered")
print(f"ALL {ok} CV-FLOW CHECKS PASSED")
