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
llm.on_wait = [None]   # bot._exec_item keeps the previous wait hook here, so the stub needs the slot
pipeline = types.ModuleType("pipeline")
pipeline.SYS_AR = "sys"; pipeline.llm = llm
pipeline.classify = lambda t, m=None: {"text": "نص"}
store = types.ModuleType("store")
store.ON = False
store._get = lambda p: (None, None)
store.put = lambda p, d: True
store.get = lambda p, default=None: default
store.get_checked = lambda p: (True, None)
store.delete = lambda p: None
store.list_jobs = lambda: []
store.create = lambda p, d: True      # crm.py:109 _next_no reads the id counter through it
store.walk = lambda: []
store.get_text = lambda p, default=None: default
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

_MID=[100]
def cb(data):
    _MID[0]+=1   # a fresh message id per press: the bot ignores the same button on the same message twice in a row
    bot.on_callback({"message": {"chat": {"id": CID}, "message_id": _MID[0]}, "from": {"id": CID}, "id": "q1", "data": data})
def msg(text):
    bot.handle({"chat": {"id": CID}, "from": {"id": CID}, "text": text})

# the menu is sectioned: the CV entry lives in the study section (4) and must be reachable from it
bot.menu(CID)
check(any(d == "m:all" for r in sent[-1][2] for _b, d in r), "menu offers every service (all sections) as one entry")
cb("m:all")
check(any(d == "sec:4" for r in sent[-1][2] for _b, d in r), "menu offers the study section")
sent.clear(); cb("sec:4")
check(any(d == "o:cv" for r in sent[-1][2] for _b, d in r) and any("سيرة ذاتية" in b for r in sent[-1][2] for b, _d in r), "study section has the CV entry")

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
cb("cvskip")   # no objective
qcheck("education", "education")
msg("بكالوريوس محاسبة جامعة القاهرة 2024")
qcheck("experience", "experience (optional)")

# skip remaining optional questions via the skip button until skills (required)
for _ in range(3):   # experience, projects, activities
    cb("cvskip")
qcheck("skills", "skills")
msg("إكسل، تحليل بيانات")
qcheck("languages", "languages")
msg("العربية أم، الإنجليزية جيد")
qcheck("courses", "courses (optional)")
for _ in range(4):   # courses, extra, city, job_post
    cb("cvskip")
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

# confirm -> build
sent.clear()
cb("cvok")
t0 = time.time()
while time.time() - t0 < 60 and len(files) < 2: time.sleep(0.3)   # the build runs on a worker thread
check(len(files) >= 2, f"CV files built and sent ({len(files)} files)")
check(any(f.endswith(".docx") for f in files) and any(f.endswith(".pdf") for f in files), "both docx and pdf delivered")
print(f"ALL {ok} CV-FLOW CHECKS PASSED")
