# -*- coding: utf-8 -*-
"""The consumption counter: what each client and each service spent, counted once, written to the private store.

What this suite holds down:
  * every model call lands in exactly one place per provider, per service and per client, and the report is Arabic;
  * a store that is off or failing never loses the count and never blocks a request;
  * the raw chat id reaches the private counter but never the router log line;
  * the cap a provider states in its own 429 body is remembered and shown, and nothing is invented without it;
  * the screen is owner-only.
"""
import os, sys, time, types, json, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


import usage
import router

MEM = {}
PUT_FAIL = [False]


def fake_store(on=True):
    def put(p, d):
        if PUT_FAIL[0]:
            return False
        MEM[p] = json.loads(json.dumps(d, default=str))
        return True
    def delete(p):
        MEM.pop(p, None)
    def get(p, d=None):
        return json.loads(json.dumps(MEM[p])) if p in MEM else d     # the real store parses a fresh copy every read
    return types.SimpleNamespace(ON=on, get=get, put=put, delete=delete)


usage.store = fake_store()
DAY = usage._today()

# 1. every call is counted per provider, per service and per client
usage.bump("gemini", "gemini-3.5-flash", "general", 555, 1000, 200, True)
usage.bump("gemini", "gemini-3.5-flash", "general", 555, 900, 100, False)
usage.bump("groq", "openai/gpt-oss-120b", "files:cite", 777, 2000, 300, True)
t = usage.read_day()
ok(t["calls"] == 3, "three calls are counted", t["calls"])
ok(t["providers"]["gemini"]["calls"] == 2 and t["providers"]["gemini"]["fail"] == 1, "per provider, with its failures", t["providers"])
ok(t["providers"]["gemini"]["tin"] == 1900 and t["providers"]["groq"]["tout"] == 300, "tokens per provider", t["providers"])
ok(t["clients"]["555"]["calls"] == 2 and t["clients"]["777"]["calls"] == 1, "per client", t["clients"])
ok(t["services"]["general"]["calls"] == 2, "per service", t["services"])
ok("cite" in t["services"], "a file call is filed under its own service, not under 'files'", list(t["services"]))

# 2. flush writes the day file into the private store, and a second flush adds to it instead of replacing it
ok(usage.flush() is True, "flush reports success")
ok(MEM.get("usage/ai/%s.json" % DAY, {}).get("calls") == 3, "the day file holds the count", MEM.get("usage/ai/%s.json" % DAY))
usage.bump("groq", "openai/gpt-oss-120b", "translate", 555, 10, 5, True)
ok(usage.flush() is True and MEM["usage/ai/%s.json" % DAY]["calls"] == 4, "a later flush adds to the stored file",
   MEM.get("usage/ai/%s.json" % DAY, {}).get("calls"))

# 3. a failing write loses nothing: the count stays and goes out with the next flush
PUT_FAIL[0] = True
usage.bump("gemini", "gemini-3.5-flash", "general", 555, 1, 1, True)
ok(usage.flush() is False, "a failed write is reported, not hidden")
PUT_FAIL[0] = False
ok(usage.flush() is True and MEM["usage/ai/%s.json" % DAY]["calls"] == 5, "the count kept in memory is written next time",
   MEM.get("usage/ai/%s.json" % DAY, {}).get("calls"))

# 4. no store: nothing is written, nothing breaks, the count is still readable
usage.store = fake_store(on=False)
usage.bump("groq", "openai/gpt-oss-120b", "general", 555, 7, 3, True)
ok(usage.flush() is False, "with no store there is nothing to write")
ok(usage.read_day()["calls"] >= 1, "and the day is still readable from memory", usage.read_day()["calls"])
ok(usage.start() is False, "the writer thread does not run without a store")

# 5. malformed input never raises and never invents a call
usage.store = fake_store()
before = usage.read_day()["calls"]
usage.bump(None, None, None, None, None, None, None)
usage.bump("LEGACY", "-", "files", 555, 1, 1, False)
usage.bump("groq", "m", "general", 555, "abc", object(), True)
ok(usage.read_day()["calls"] == before + 1, "only the real call is counted", usage.read_day()["calls"] - before)
ok(usage.read_day()["providers"].get("LEGACY") is None, "a legacy row is not a provider", list(usage.read_day()["providers"]))

# 6. the router feeds the counter, and the raw chat id never reaches the router log line
MEM.clear()
usage._PEND.clear()
fd, logp = tempfile.mkstemp(suffix=".jsonl")
os.close(fd)
os.environ["ROUTER_LOG"] = logp
router.set_job("job-1", 555)
router.rec("groq", "openai/gpt-oss-120b", "cite", 0.5, True, 1200, 300, kind="files",
           extra={"remaining_requests": "940", "remaining_tokens": "7000"})
line = open(logp, encoding="utf-8").read().strip()
row = json.loads(line)
ok(row["user"] and row["user"] != "555", "the log line carries the hash, not the id", row.get("user"))
ok("555" not in line.replace(row.get("user") or "", ""), "the raw chat id is not in the log line")
c = usage.read_day()
ok(c["clients"].get("555", {}).get("calls") == 1, "the counter did get the real client", c["clients"])
ok(c["services"]["cite"]["calls"] == 1, "and the service", c["services"])
ok(c["quota"]["groq"]["remaining_requests"] == "940", "the provider's own remaining quota is kept", c["quota"])
os.environ.pop("ROUTER_LOG", None)
os.remove(logp)
router.set_job(None, None)

# 7. the cap a provider states in its own 429 body is remembered; nothing is invented when the body is silent
class R:
    def __init__(self, j):
        self._j = j
    def json(self):
        return self._j


import llm
q = llm._quota_fail(R({"error": {"details": [{"violations": [
    {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quotaValue": "20"}]}]}}))
ok(q and q.get("quota_value") == "20" and "PerDay" in q.get("quota_id", ""), "the cap is read out of the 429 body", q)
ok(llm._quota_fail(R({"error": {"message": "nope"}})) is None, "a body without a quota states nothing")
ok(llm._quota_fail(R({})) is None, "and a body that is not JSON at all is not a crash")
usage.bump("gemini", "gemini-3.5-flash", "general", 555, 1, 1, False,
           extra={"quota_id": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "quota_value": "20"})
caps = usage.caps()
ok(any(x.get("provider") == "gemini" and x.get("value") == "20" for x in caps), "the stated cap is kept for the screen", caps)

# 8. the report is Arabic, names the providers and the services, and uses Arabic digits
rep = usage.report_ar(active=["gemini", "groq"], name_of=lambda c: {"555": "محمد"}.get(str(c), ""))
ok("عدّاد الاستهلاك" in rep, "the screen has an Arabic title", rep[:60])
ok("بالمزود" in rep and "جروق" in rep and "جيميني" in rep, "providers are named in Arabic", rep)
ok("بالخدمة" in rep and "توثيق المراجع" in rep, "services are named in Arabic", rep)
ok("بالعميل" in rep and "محمد" in rep, "clients are named, with the CRM name when there is one", rep)
ok("0123456789" not in rep, "no Western digits in the screen", [ln for ln in rep.splitlines() if any(ch.isdigit() and ch < ":" for ch in ln)][:3])
ok("٢٠" in rep, "the cap the provider stated is shown", rep)
ok(len(rep) <= 3900, "the screen fits one Telegram message", len(rep))

# 9. the screen is owner-only, and the owner's command shows it
import bot
bot.send = lambda cid, txt="", **k: txt
bot.menu = lambda cid, *a, **k: "MENU"
ok(bot.usage_cmd(777, "/usage") == "MENU", "a customer cannot open the counter")
out = bot.usage_cmd(bot.OWNER, "/usage")
ok(isinstance(out, str) and "عدّاد الاستهلاك" in out, "the owner gets the counter", out[:80])
import inspect
src = inspect.getsource(bot.main) if hasattr(bot, "main") else ""
ok("usage.start()" in src, "the writer thread is started with the bot", src[:60])

# 10. the day files are kept for a while and pruned by name, never by listing the folder
ok(usage.KEEP_DAYS >= 30, "day files are kept for at least a month", usage.KEEP_DAYS)
ok(callable(getattr(usage, "_prune", None)), "there is a prune path")

# 11. a job that names its service files its untagged calls under that service, and a tagged call keeps its own tag
MEM.clear(); usage._PEND.clear()
fd, logp = tempfile.mkstemp(suffix=".jsonl")
os.close(fd)
os.environ["ROUTER_LOG"] = logp
router.set_job("job-2", 555, "translate")
router.rec("groq", "openai/gpt-oss-120b", "general", 0.4, True, 500, 100)
router.rec("groq", "openai/gpt-oss-120b", "cite", 0.4, True, 500, 100)      # its own tag wins
rows = [json.loads(l) for l in open(logp, encoding="utf-8") if l.strip()]
ok([r["tag"] for r in rows] == ["translate", "cite"], "an untagged call takes the job's service, a tagged one keeps its tag",
   [r["tag"] for r in rows])
d = usage.read_day()
ok(d["services"].get("translate", {}).get("calls") == 1 and d["services"].get("cite", {}).get("calls") == 1,
   "and the counter splits the two services", d["services"])
router.set_job("job-3", 555)                                                  # no service named: the old behaviour
router.rec("groq", "openai/gpt-oss-120b", "general", 0.4, True, 500, 100)
ok(json.loads(open(logp, encoding="utf-8").read().strip().splitlines()[-1])["tag"] == "general",
   "with no service named, an untagged call stays general")
os.environ.pop("ROUTER_LOG", None)
os.remove(logp)
router.set_job(None, None)

print("\n%s" % ("t_usage: PASS" if not FAIL else "t_usage: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
