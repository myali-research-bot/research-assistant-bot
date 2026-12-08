"""Offline harness for router.py + llm.py (no network: requests.post is mocked). Run: python3 t_router.py"""
import os, sys, ast, json, time, importlib, importlib.util, subprocess, tempfile, itertools
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
ALLKEYS = {"GEMINI_API_KEY": "g-key-1234567890", "GROQ_API_KEY": "groq-key", "CF_API_TOKEN": "cf-key", "CF_ACCOUNT_ID": "acct1",
           "NVIDIA_API_KEY": "nv-key", "OPENROUTER_API_KEY": "or-key", "MISTRAL_API_KEY": "mi-key"}
FAILS = []; N = [0]
def check(name, ok, extra=""):
    N[0] += 1; print(("PASS " if ok else "FAIL ") + name + (" " + extra if extra and not ok else ""))
    if not ok: FAILS.append(name)

class Resp:
    def __init__(s, code, js=None, text=""): s.status_code = code; s._js = js; s.text = text or json.dumps(js or {})
    def json(s): return s._js
def gem_ok(t="ok"): return Resp(200, {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 7}})
def oai_ok(t="ok"): return Resp(200, {"choices": [{"message": {"content": t}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 3}})

def host(url): return url.split("/")[2]
def load(path_llm, mode, env):
    """fresh import of llm (+router) from a given llm file with env set; returns module and call log"""
    for k in list(ALLKEYS) + ["GROQ_ZDR_CONFIRMED", "ROUTER_LOG", "ROUTER_FILES"]: os.environ.pop(k, None)
    os.environ.update(env)
    for m in ("llm", "router"): sys.modules.pop(m, None)
    if path_llm != "patched": sys.path.insert(0, os.path.dirname(path_llm))
    spec = importlib.util.spec_from_file_location("llm", path_llm if path_llm != "patched" else os.path.join(HERE, "llm.py"))
    llm = importlib.util.module_from_spec(spec); sys.modules["llm"] = llm
    if path_llm != "patched": sys.path.pop(0)
    spec.loader.exec_module(llm)
    calls = []; ticks = [0]
    def post(url, headers=None, json=None, data=None, files=None, timeout=None):
        key = (headers or {}).get("x-goog-api-key") or (headers or {}).get("Authorization", "")
        model = (json or {}).get("model") or url.split("/models/")[-1].split(":")[0] if "/models/" in url else (json or data or {}).get("model")
        calls.append((host(url), model, key)); return mode(host(url), model, len(calls), json)
    llm.requests.post = post
    llm.time.sleep = lambda s: None
    llm.on_wait[0] = None
    return llm, calls

BAD = ("googleapis.com", "nvidia.com", "openrouter.ai", "mistral.ai")
def bad_hosts(calls): return [c for c in calls if any(h in c[0] for h in BAD)]
ALLOFF = dict(ALLKEYS)
ALL = dict(ALLKEYS, ROUTER_FILES="1")
ZDR = dict(ALLKEYS, GROQ_ZDR_CONFIRMED="1", ROUTER_FILES="1")
IMG = ("image/png", b"\x89PNGfake")

def ok_all(h, m, n, body): return gem_ok() if "googleapis" in h else oai_ok()
# ---------------- tagged: a customer's file only ever reaches an allowed provider, and never Gemini
def allowed_only(calls): return set(c[0] for c in calls) <= {"api.groq.com", "api.cloudflare.com"}
llm, calls = load("patched", ok_all, ALL)
r = llm.ask("hello", fc=True)
check("tagged text, ZDR flag off: served by Cloudflare only", [c[0] for c in calls] == ["api.cloudflare.com"] and r == "ok", str(calls))
llm, calls = load("patched", ok_all, ZDR)
llm.ask("hello", fc="x")
check("tagged text, ZDR on: Groq first", [c[0] for c in calls] == ["api.groq.com"], str(calls))
def groq429(h, m, n, b): return Resp(429, text="rate") if "groq" in h else oai_ok()
llm, calls = load("patched", groq429, ZDR)
r = llm.ask("hello", fc=True)
check("tagged text, Groq 429: fails over to Cloudflare, nothing else", [c[0] for c in calls][-1] == "api.cloudflare.com" and allowed_only(calls), str(calls))
def allfail(h, m, n, b): return Resp(503, text="down")

# no provider may see an image: the call waits instead of leaving
llm, calls = load("patched", ok_all, ZDR)
try: llm.ask("describe", media=IMG, fc=True); ok = False
except llm.CapacityError: ok = True
check("tagged image: no allowed provider for images -> CapacityError, nothing sent", ok and not calls, str(calls))

# every allowed provider down, Gemini healthy: the file still does not leave
llm, calls = load("patched", lambda h, m, n, b: Resp(503, text="x") if ("groq" in h or "cloudflare" in h) else gem_ok("from-gemini"), ZDR)
try: llm.ask("hello", fc="tx"); ok = False
except llm.CapacityError: ok = True
check("tagged text, allowed providers down, Gemini up: CapacityError, Gemini never asked",
      ok and len(calls) > 0 and not [c for c in calls if "googleapis" in c[0]], str(calls))

# nothing configured at all (the master switch off, or no keys)
llm, calls = load("patched", ok_all, {"GEMINI_API_KEY": "g"})
try: llm.ask("p", fc="nokeys"); ok = False
except llm.CapacityError: ok = True
check("nothing allowed configured at all: CapacityError, Gemini not called", ok and not calls, str(calls))
for media in (("audio/ogg", b"x"), ("application/pdf", b"x")):
    llm, calls = load("patched", ok_all, ALL)
    try: llm.ask("p", media=media, fc="tagx"); ok = False
    except llm.CapacityError: ok = True
    check("no allowed provider for %s: CapacityError, nothing sent" % media[0], ok and not calls, str(calls))
for env, nm in ((ALLOFF, "all keys + ZDR flag but ROUTER_FILES unset"), (dict(ALLOFF, GROQ_ZDR_CONFIRMED="1"), "ZDR flag only")):
    llm, calls = load("patched", ok_all, env)
    try: llm.ask("p", fc="sw"); ok = False
    except llm.CapacityError: ok = True
    check("master switch off (%s): a tagged call waits, nothing sent" % nm, ok and not calls, str(calls))

# a photo without the file tag: never Gemini, only a provider that is allowed to see files (or it waits)
llm, calls = load("patched", ok_all, ALLOFF)
llm.ask("p", media=IMG)
check("untagged media: answered by an allowed provider only, never Gemini",
      len(calls) > 0 and allowed_only(calls) and not [c for c in calls if "googleapis" in c[0]], str(calls))
llm, calls = load("patched", ok_all, {"GEMINI_API_KEY": "g"})
try: llm.ask("p", media=IMG); ok = False
except llm.CapacityError: ok = True
check("untagged media with nothing allowed: waits, Gemini not called", ok and not calls, str(calls))

# audio_try / text_try carry a file when fc: no allowed route means waiting, never Gemini
llm, calls = load("patched", ok_all, {"GEMINI_API_KEY": "g"})
for fn, nm in ((lambda: llm.audio_try("gemini-3.5-flash", "p", ("audio/ogg", b"x"), fc=True), "audio_try"),
               (lambda: llm.text_try("gemini-3.5-flash", "p", fc=True), "text_try")):
    try: fn(); ok = False
    except llm.CapacityError: ok = True
    check("no allowed route: %s with fc waits, Gemini not called" % nm, ok and not calls, str(calls))
llm, calls = load("patched", ok_all, ZDR)
for fn, nm in ((lambda: llm.audio_try("gemini-3.5-flash", "p", ("audio/ogg", b"x"), fc=True), "audio_try"),
               (lambda: llm.text_try("gemini-3.5-flash", "p", fc=True), "text_try")):
    try: fn(); ok = False
    except llm.LLMError: ok = True
    check("allowed route exists: %s with fc hands over to it and calls nothing itself" % nm, ok and not calls, str(calls))

# every host, every kind, many fault patterns, tagged: never an excluded provider
import random
random.seed(7)
viol = 0; total = 0
for env in (ALL, ZDR):
    for seed in range(40):
        rnd = random.Random(seed)
        def chaos(h, m, n, b, rnd=rnd): return rnd.choice([oai_ok(), Resp(429, text="x"), Resp(500, text="x"), Resp(401, text="x"), gem_ok()])
        llm, calls = load("patched", chaos, env)
        try: llm.ask("p", fc="chaos", json_mode=(seed % 2 == 0))
        except Exception: pass
        total += len(calls); viol += len(bad_hosts(calls))
check("chaos: %d tagged calls over 80 runs, 0 to Gemini/NVIDIA/OpenRouter/Mistral" % total, viol == 0 and total > 0)
# ---------------- config
import router
router.DEFAULT  # noqa
cfg = router._clean({"files": {"text": ["groq", "nvidia", "openrouter", "gemini", "mistral", "cloudflare"], "image": ["gemini_files", "nvidia"]}})
check("config cannot add excluded providers", all(x in ("groq", "cloudflare") for k in cfg["files"].values() for x in k), str(cfg))
try: bad = router._clean({"groq": {"zdr_env": "gsk_" + "a" * 40}}); rej = bad["groq"]["zdr_env"] != "GROQ_ZDR_CONFIRMED" and "gsk_" in bad["groq"]["zdr_env"]
except Exception: rej = False
check("config holding a key-like string is not accepted", not rej)
try: bad = router._clean({"cloudflare": {"vision_models": ["x"]}, "groq": {"zdr_env": "AIzaSy" + "b" * 30}}); rej2 = "AIza" in json.dumps(bad)
except Exception: rej2 = False
check("config holding a Gemini-style key is not accepted", not rej2)
# ---------------- log
tmp = tempfile.mktemp(); llm, calls = load("patched", ok_all, dict(ZDR, ROUTER_LOG=tmp))
llm.ask("SECRETPROMPT-12345 student essay", fc="translate:file"); llm.ask("SECRETPROMPT-67890")
txt = open(tmp, encoding="utf-8").read(); rows = [json.loads(l) for l in txt.splitlines()]
check("log: one real JSON line per call, newline-separated", len(rows) == 2 and "\\n" not in txt, txt)
check("log: provider/model/tag/latency/tokens/ok present", all(k in rows[0] for k in ("provider", "model", "tag", "latency_s", "tokens_in", "tokens_out", "ok")) and rows[0]["tokens_in"] == 5 and rows[0]["ok"] is True and rows[1]["provider"] == "gemini" and rows[1]["tokens_in"] == 11)
check("log holds no prompt, response or key text", "SECRETPROMPT" not in txt and "key" not in txt.lower().replace("tokens", "") and "ok" in txt)
# ---------------- untagged equivalence with the ORIGINAL llm.py
def _git(*a):
    return subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True).stdout.strip()
_head = _git("rev-parse", "HEAD")
_base = None
for _ref in ("origin/main", "HEAD^"):     # the commit this one is built on; never HEAD itself, or the file is compared with itself
    _sha = _git("rev-parse", "--verify", "--quiet", _ref + "^{commit}")
    if _sha and _sha != _head: _base = _sha; break
orig_dir = tempfile.mkdtemp()
src = _git("show", _base + ":llm.py") if _base else ""
if not _base or "def ask" not in src or "requests" not in src:
    print("STOP: this harness needs the commit it was built on (origin/main or HEAD^) to compare llm.py against; "
          "without it the comparison would be against an empty llm.py or against the file itself. Fetch the history "
          "(actions/checkout with fetch-depth: 0) and run again.")
    sys.exit(2)
open(os.path.join(orig_dir, "llm.py"), "w", encoding="utf-8").write(src); ORIG = os.path.join(orig_dir, "llm.py")
def seqs(env, mode, kw, ask_args=("hello",)):
    out = []
    for path in (ORIG, "patched"):
        llm, calls = load(path, mode, env)
        try: res = llm.ask(*ask_args, **kw)
        except Exception as e: res = "ERR:" + type(e).__name__
        out.append(([(c[0], c[1], c[2]) for c in calls], res))
    return out
def gem_down(h, m, n, b): return Resp(503, text="x") if "googleapis" in h else oai_ok()
def gem_day(h, m, n, b): return Resp(429, text="quota PerDay") if "googleapis" in h else oai_ok("from-fallback")
def mixed(h, m, n, b): return [Resp(429, text="slow"), gem_ok("late"), Resp(500, text="e")][n % 3] if "googleapis" in h else Resp(429, text="x")
def trunc(h, m, n, b): return Resp(200, {"candidates": [{"content": {"parts": [{"text": "cut"}]}, "finishReason": "MAX_TOKENS"}]}) if n < 3 else gem_ok()
def jsonok(h, m, n, b): return gem_ok('{"a":1}') if "googleapis" in h else oai_ok('{"b":2}')
scen = [("Gemini healthy", ALL, ok_all, {}), ("Gemini outage, Groq answers", ALL, gem_down, {}), ("Gemini per-day 429", ALL, gem_day, {}),
        ("mixed faults", ALL, mixed, {}), ("truncated then ok", ALL, trunc, {}), ("json_mode", ALL, jsonok, {"json_mode": True}),
        ("only Gemini key", {"GEMINI_API_KEY": "g"}, gem_down, {"budget": 1}), ("no fallback keys, healthy", {"GEMINI_API_KEY": "g"}, ok_all, {}),
        ("all down", ALL, allfail, {"budget": 5}), ("system+temperature", ALL, gem_down, {"system": "s", "temperature": 0.1, "timeout": 30})]
for nm, env, mode, kw in scen:
    a, b = seqs(env, mode, kw)
    check("untagged identical to main: " + nm + " (%d calls)" % len(a[0]), a == b, "\n orig=%s\n new =%s" % (a, b))
for pref in (1, 2):
    res = []
    for path in (ORIG, "patched"):
        llm, calls = load(path, gem_down, ALL); llm.set_pref(pref)
        try: llm.ask("x")
        except Exception: pass
        res.append(list(calls))
    check("untagged identical with thread rotation pref=%d" % pref, res[0] == res[1])
# untagged audio paths identical
res = []
for path in (ORIG, "patched"):
    llm, calls = load(path, gem_down, ALL)
    llm.requests.post = lambda url, **k: (calls.append((host(url), None, "")), Resp(503, text="x"))[1]
    try: llm.audio_try("gemini-3.5-flash", "p", ("audio/ogg", b"x"))
    except Exception: pass
    llm.audio_fallback(("audio/ogg", b"x"))
    res.append(list(calls))
check("untagged audio_try/audio_fallback identical to main", res[0] == res[1] and any("googleapis" in c[0] for c in res[0]))
# ---------------- structure
for fn in ("router.py", "llm.py"):
    tree = ast.parse(open(os.path.join(HERE, fn), encoding="utf-8").read()); imps = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import): imps |= {a.name.split(".")[0] for a in n.names}
        if isinstance(n, ast.ImportFrom): imps.add((n.module or "").split(".")[0])
    check("%s imports no commerce/store/payment module (%s)" % (fn, ",".join(sorted(imps))), not any(w in i for i in imps for w in ("commerce", "store", "pay", "price", "perm", "bot", "points")))
print("\nTOTAL %d checks, %d failed" % (N[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
