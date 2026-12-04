"""t_pages: every OCR attempt must record that it cost one page, on the Gemini path and on the compliant path,
so the per-page cost of a scanned file can be computed from the log alone."""
import json, os, sys, tempfile
os.environ.setdefault("TELEGRAM_TOKEN", "x"); os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.setdefault("GEMINI_API_KEY", "x"); os.environ.setdefault("GROQ_API_KEY", "x")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
log = tempfile.mktemp(suffix=".jsonl"); os.environ["ROUTER_LOG"] = log
import llm, router, ocr_layout
fails = []

def rows():
    if not os.path.exists(log): return []
    return [json.loads(l) for l in open(log, encoding="utf-8") if l.strip()]

class R:
    def __init__(self, code, body):
        self.status_code = code; self._b = body; self.text = json.dumps(body); self.headers = {}
    def json(self): return self._b

def fake(url, **kw):
    return R(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                   "usageMetadata": {"promptTokenCount": 1200, "candidatesTokenCount": 300}})
llm.requests.post = fake

# 1) the OCR module's own ask wrapper must carry one page
seen = {}
def spy(*a, **k):
    seen.update(k); return "{}"
_real = llm.ask; llm.ask = spy
try: ocr_layout.extract(b"\x89PNG\r\n\x1a\n" + b"0" * 40, "image/png", prep=False, verify=False)
except Exception: pass
llm.ask = _real
if seen.get("pages") != 1: fails.append(f"1: ocr_layout did not mark one page per call: pages={seen.get('pages')!r}")

# 2) the Gemini path records the page
open(log, "w").close()
llm.ask("read this page", media=("image/png", b"\x89PNG\r\n\x1a\n" + b"0" * 40), pages=1)
r = rows()
if not r: fails.append("2: no row")
elif r[0].get("pages") != 1: fails.append(f"2: Gemini row has no page count: {r[0].get('pages')!r}")

# 3) per-page cost is answerable from the log: three pages, sum the tokens
open(log, "w").close()
for _ in range(3): llm.ask("read this page", media=("image/png", b"\x89PNG\r\n\x1a\n" + b"0" * 40), pages=1)
r = rows()
per = [x for x in r if x.get("pages")]
if len(per) != 3: fails.append(f"3: expected 3 page rows, found {len(per)}")
else:
    tot_in = sum(x.get("tokens_in") or 0 for x in per)
    print("  3 pages: %d input tokens, %d per page" % (tot_in, tot_in // 3))

print("t_pages:", "PASS" if not fails else "FAIL")
for f in fails: print("  -", f)
sys.exit(0 if not fails else 1)
