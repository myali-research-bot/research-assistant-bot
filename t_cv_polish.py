"""Happy-path CV polish: model returns valid JSON -> polished wording shown at confirm, facts kept."""
import os, sys, json, types, time

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")
sent, files = [], []

RAW_EDU = "بكالوريوس محاسبة جامعة القاهرة 2024"
POLISHED_EDU = "بكالوريوس المحاسبة - جامعة القاهرة، 2024"

llm = types.ModuleType("llm")
class LLMError(Exception): pass
llm.LLMError = LLMError
def _ask(p, *a, **k):
    if "format a student's CV data" in p:
        return json.dumps({"name": "سارة حسن علي", "target": "محاسب مبتدئ",
                           "contact": ["01001234567", "sara@example.com"],
                           "summary": "محاسبة حديثة التخرج من جامعة القاهرة تجيد إكسل وتحليل البيانات.",
                           "education": [{"title": "بكالوريوس المحاسبة", "org": "جامعة القاهرة", "years": "2024", "bullets": []}],
                           "experience": [], "skills": ["إكسل", "تحليل بيانات"],
                           "languages": ["العربية (لغة أم)", "الإنجليزية (جيد)"], "courses": []}, ensure_ascii=False)
    if "cover letter" in p: return "Dear Hiring Manager,\nI apply.\nSara"
    return "not json"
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
class Cache(dict):
    def __init__(self, *a, **k): super().__init__()
    def flush_now(self): pass
store.Cache = Cache
sys.modules["llm"] = llm; sys.modules["pipeline"] = pipeline; sys.modules["store"] = store
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bot
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.send = lambda cid, t, **k: sent.append(("send", str(t)))
bot.ask = lambda cid, t, rows, **k: sent.append(("ask", str(t), rows))
bot.sendfile = lambda cid, p, c="": files.append(p)

CID = 5550669288
ok = 0
def check(c, msg):
    global ok
    print(("PASS " if c else "FAIL ") + msg); ok += bool(c)
    if not c: sys.exit(1)
_MID=[100]
def cb(data):
    _MID[0]+=1
    bot.on_callback({"message": {"chat": {"id": CID}, "message_id": _MID[0]}, "from": {"id": CID}, "id": "q1", "data": data})
def msg(text):
    bot.handle({"chat": {"id": CID}, "from": {"id": CID}, "text": text})

cb("o:cv"); cb("cvl:ar")
msg("سارة حسن علي"); msg("01001234567"); msg("sara@example.com"); msg("محاسب مبتدئ")
cb("cvskip")              # objective
msg(RAW_EDU)              # education
for _ in range(3): cb("cvskip")   # experience, projects, activities
msg("إكسل، تحليل بيانات")          # skills
msg("العربية أم، الإنجليزية جيد")   # languages
for _ in range(4): cb("cvskip")   # courses, extra, city, job_post

t0 = time.time()
while time.time() - t0 < 30 and not any(s[0] == "ask" and any("cvok" == c for r in s[2] for _, c in r) for s in sent):
    time.sleep(0.3)
check(any(s[0] == "ask" and any("cvok" == c for r in s[2] for _, c in r) for s in sent), "polish succeeded -> confirm shown directly (no unpolished prompt)")
check(not any("مشغولة" in s[1] for s in sent if s[0] == "ask"), "no unpolished warning on the happy path")
summary = [s for s in sent if s[0] == "ask"][-1][1]
check("جامعة القاهرة" in summary, "fact kept: جامعة القاهرة")
check("2024" in summary, "fact kept: 2024")
check("سارة حسن علي" in summary, "name kept verbatim")
check("بكالوريوس المحاسبة" in summary, "polished education wording shown")
sent.clear(); cb("cvok")
_t0 = time.time()
while time.time() - _t0 < 60 and not any(str(f).endswith(".docx") for f in files): time.sleep(0.3)   # the build runs on a worker thread
check(any(str(f).endswith(".docx") for f in files), "files built from polished data")
print(f"ALL {ok} POLISH CHECKS PASSED")
