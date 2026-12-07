"""t_router_tags: every call carries the name of the work it does, and nothing about the customer's words.

Before this, every call that was not about a file was logged as "general": the research writer, the review pass, the
intent classifier and the intake parser all landed in one bucket, so the log could not say what anything cost or
which service was failing. The intent call wrote no row at all.

Checked here:
  1. a label reaches the log, and an unlabelled call still says general
  2. the intent call writes a row per attempt and counts served/failed for the owner screen
  3. the file guard is untouched: a tag still blocks the Gemini key, and a label never replaces a file tag
  4. the price table matches what the providers charge today
  5. every service the labels can produce has an Arabic name, so /usage never shows a raw English key
  6. the job label carries the hashed id, never the raw chat id
Run: python3 t_router_tags.py
"""
import json, os, sys, tempfile
os.environ.setdefault("TELEGRAM_TOKEN", "x"); os.environ.setdefault("NO_SELF_UPDATE", "1")
for k in ("OPENROUTER_API_KEY", "NVIDIA_API_KEY", "MISTRAL_API_KEY", "CF_API_TOKEN", "CF_ACCOUNT_ID", "ROUTER_FILES"):
    os.environ.pop(k, None)
os.environ["GROQ_API_KEY"] = "x"; os.environ["GEMINI_API_KEY"] = "x"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
log = tempfile.mktemp(suffix=".jsonl"); os.environ["ROUTER_LOG"] = log
import llm, router, intent, usage

fails, N = [], [0]
def check(name, ok, extra=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(extra)) if extra and not ok else ""))
    if not ok: fails.append(name)

def rows():
    return [json.loads(l) for l in open(log, encoding="utf-8") if l.strip()] if os.path.exists(log) else []

class R:
    def __init__(s, code, body): s.status_code = code; s._b = body; s.text = json.dumps(body); s.headers = {}
    def json(s): return s._b

def fake(url, **kw):
    if "generativelanguage" in url:
        return R(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 2}})
    return R(200, {"choices": [{"message": {"content": "{\"intent\":\"chat\",\"best\":[],\"ask\":\"hi\"}"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}})
llm.requests.post = fake
intent.requests.post = fake

# 1 - the label is the service name in the log
llm.ask("اكتب مبحث", tag="research:write")
check("a labelled call reaches the log with its label", rows() and rows()[-1]["tag"] == "research:write", rows()[-1:])
llm.ask("تدقيق", tag="integrity:claims")
check("a second label is its own row", rows()[-1]["tag"] == "integrity:claims", rows()[-1:])
llm.ask("بلا وسم")
check("an unlabelled call still says general", rows()[-1]["tag"] == "general", rows()[-1:])

# 2 - the intent call used to write nothing
n0 = len(rows())
intent.route("chat-1", "عايز بحث عن الذكاء الاصطناعي", [("بحث", "t:research"), ("تلخيص", "o:sum")])
new = rows()[n0:]
check("the intent call writes rows now", any(x["tag"] == "intent" for x in new), new)
check("the intent row names the provider and the model", any(x["provider"] == "groq" and x["model"] for x in new), new)
check("the intent split is counted for the owner screen", router.tag_summary().get("intent", {}).get("served", 0) >= 1, router.tag_summary())

# 3 - the file guard is untouched
try:
    llm._call("gemini-3.5-flash", [{"text": "x"}], tag="translate:file")
    check("_call still refuses a tagged call at the Gemini key", False)
except llm.LLMError:
    check("_call still refuses a tagged call at the Gemini key", True)
n0 = len(rows())
raised = None
try:
    llm.ask("x", fc="translate:file", tag="research:write")     # ROUTER_FILES is off: nothing may serve a customer's file
except llm.CapacityError as e:
    raised = e
new = rows()[n0:]
check("a file call with no allowed provider waits for capacity instead of leaving", isinstance(raised, llm.CapacityError), raised)
check("and the log says NO_PROVIDER under the file tag",
      any(x["provider"] == "NO_PROVIDER" and str(x["tag"]).startswith("translate:file") for x in new), new)
check("a label passed with a file call never replaces the file tag", not any(x["tag"] == "research:write" for x in new), new)
check("and the file call is never answered by Gemini", not any(x["provider"] == "gemini" for x in new), new)

# 4 - the price table the cost estimates come from
check("Groq gpt-oss-120b is priced 0.33 / 0.71 per M", router._est("openai/gpt-oss-120b", 1000000, 1000000) == 1.04, router._est("openai/gpt-oss-120b", 1000000, 1000000))
check("Cloudflare gpt-oss-120b is priced 0.35 / 0.75 per M", router._est("@cf/openai/gpt-oss-120b", 1000000, 1000000) == 1.1, router._est("@cf/openai/gpt-oss-120b", 1000000, 1000000))
check("an unpriced model estimates nothing instead of a made-up number", router._est("openai/gpt-oss-20b", 1000, 1000) is None)

# 5 - every service the new labels produce has an Arabic name in /usage
LABELS = ("research:write", "research:plan", "research:refs", "integrity:rewrite", "integrity:claims", "integrity:names",
          "classify", "intake", "multijob", "engine:write", "transcribe", "intent", "general")
missing = sorted({usage._svc_key(t) for t in LABELS} - set(usage.SERVICE_AR))
check("every labelled service has an Arabic name for /usage", not missing, missing)

# 6 - the job label carries the hash, never the chat id
CID = "5123456789"
router.set_job("f-1-%s" % router.uhash(CID), CID)
router.rec("groq", "openai/gpt-oss-120b", "research:write", 0.2, True, 100, 50)
row = rows()[-1]
check("the job label holds a 12-character hash, not the chat id", CID not in json.dumps(row) and router.uhash(CID) in row["job"], row)
check("the account field is a hash too", row["user"] == router.uhash(CID) and CID not in str(row["user"]), row)

print("\nTOTAL %d checks, %d failed" % (N[0], len(fails)))
sys.exit(1 if fails else 0)
