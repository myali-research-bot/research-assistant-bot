"""t_routerlog: the call log must carry the five fields the capacity plan needs (kind, images, Groq quota headers,
Cloudflare neurons, hashed user + job id), and must never carry content."""
import json, os, sys, tempfile
os.environ.setdefault("TELEGRAM_TOKEN", "x"); os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.setdefault("GROQ_API_KEY", "x"); os.environ.setdefault("CF_API_TOKEN", "x"); os.environ.setdefault("CF_ACCOUNT_ID", "x")
os.environ.setdefault("GEMINI_API_KEY", "x")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
log = tempfile.mktemp(suffix=".jsonl"); os.environ["ROUTER_LOG"] = log
import llm, router
fails = []
if not hasattr(router, "set_job"):
    print("t_routerlog: FAIL\n  - the call log carries none of the five fields: no job context, kind, images, quota headers or neurons")
    sys.exit(1)

def rows():
    if not os.path.exists(log): return []
    return [json.loads(l) for l in open(log, encoding="utf-8") if l.strip()]

class R:
    def __init__(self, code, body, headers=None):
        self.status_code = code; self._b = body; self.text = json.dumps(body); self.headers = headers or {}
    def json(self): return self._b

router.set_job("job-77", "chat-12345")

def fake(url, **kw):
    if "generativelanguage" in url:
        return R(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                       "usageMetadata": {"promptTokenCount": 21, "candidatesTokenCount": 4}})
    if "cloudflare" in url:
        return R(200, {"choices": [{"message": {"content": "cf"}}], "usage": {"prompt_tokens": 20000, "completion_tokens": 5000}})
    return R(200, {"choices": [{"message": {"content": "g"}}], "usage": {"prompt_tokens": 900, "completion_tokens": 100}},
             {"x-ratelimit-remaining-requests": "4321", "x-ratelimit-remaining-tokens": "7654"})
llm.requests.post = fake

# the image row is produced by the call itself: a customer image has no route to Gemini any more (t_filepolicy, t_router),
# so this checks the log fields on the one call that still carries an image part, without going through ask()
llm._call("gemini-flash-lite-latest", [{"text": "SECRET-DOC-TEXT what is in this scan"},
                                       {"inline_data": {"mime_type": "image/png", "data": "iVBORw0KGgo="}}])
r = rows()
if not r: fails.append("1: the image call left no row")
else:
    e = r[0]
    if e.get("kind") != "primary": fails.append(f"1: kind not recorded: {e.get('kind')!r}")
    if e.get("images") != 1: fails.append(f"1: image not counted: {e.get('images')!r}")
    if e.get("tokens_in") != 21: fails.append(f"1: tokens lost: {e.get('tokens_in')!r}")
    if "SECRET-DOC-TEXT" in open(log, encoding="utf-8").read(): fails.append("1: content leaked into the log")

open(log, "w").close()
llm.FAIL.clear(); llm.PFAIL.clear()
llm._fallback("x" * 40, None, False, None, 0.2, 30)
r = rows()
g = [x for x in r if x.get("provider") == "groq"]
if not g: fails.append(f"2: the Groq fallback left no row: {[x.get('provider') for x in r]}")
else:
    e = g[0]
    if e.get("kind") != "fallback": fails.append(f"2: kind not recorded: {e.get('kind')!r}")
    if e.get("rem_requests") != "4321" or e.get("rem_tokens") != "7654": fails.append(f"2: Groq quota headers not captured: {e.get('rem_requests')!r}/{e.get('rem_tokens')!r}")

open(log, "w").close()
router.rec("cloudflare", "@cf/openai/gpt-oss-120b", "files", 1.0, True, 20000, 5000)
r = rows()
if not r or not r[0].get("neurons"): fails.append(f"3: Cloudflare neurons not derived: {r[0].get('neurons') if r else None!r}")
elif abs(r[0]["neurons"] - 977.3) > 1: fails.append(f"3: neurons wrong: {r[0]['neurons']} (expected 977.3)")

open(log, "w").close()
router.rec("gemini", "gemini-3.5-flash", "general", 0.5, True, 10, 2)
r = rows()
if not r: fails.append("4: no row")
else:
    if r[0].get("job") != "job-77": fails.append(f"4: job id not carried: {r[0].get('job')!r}")
    u = r[0].get("user")
    if not u or len(u) != 12: fails.append(f"4: user id not hashed: {u!r}")
    if "chat-12345" in open(log, encoding="utf-8").read(): fails.append("4: the raw chat id is in the log")

os.environ["ROUTER_LOG"] = "/proc/nope/x.jsonl"
try: router.rec("gemini", "m", "general", 0.1, True, 1, 1)
except Exception as ex: fails.append(f"5: logging raised: {ex}")

print("t_routerlog:", "PASS" if not fails else "FAIL")
for f in fails: print("  -", f)
sys.exit(0 if not fails else 1)
