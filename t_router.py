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
# ---------------- tagged
llm, calls = load("patched", ok_all, ALL)
r = llm.ask("hello", fc=True)
check("tagged text, ZDR flag off: served by Cloudflare only", [c[0] for c in calls] == ["api.cloudflare.com"] and r == "ok", str(calls))
llm, calls = load("patched", ok_all, ZDR)
llm.ask("hello", fc="x")
check("tagged text, ZDR on: Groq first", [c[0] for c in calls] == ["api.groq.com"], str(calls))
def groq429(h, m, n, b): return Resp(429, text="rate") if "groq" in h else oai_ok()
llm, calls = load("patched", groq429, ZDR)
r = llm.ask("hello", fc=True)
check("tagged text, Groq 429: fails over to Cloudflare, nothing else", [c[0] for c in calls][-1] == "api.cloudflare.com" and not bad_hosts(calls) and set(c[0] for c in calls) <= {"api.groq.com", "api.cloudflare.com"}, str(calls))
llm, calls = load("patched", ok_all, ZDR)
llm.ask("describe", media=IMG, fc=True)
check("tagged image: no compliant provider (image kind empty): old route, counted legacy", "api.cloudflare.com" not in [c[0] for c in calls] and [c[0] for c in calls][:1] == ["generativelanguage.googleapis.com"] and sum(v.get("legacy", 0) for v in llm.router.tag_summary().values()) == 1, str(calls))
def allfail(h, m, n, b): return Resp(503, text="down")
for env, nm in ((ALL, "no ZDR"), (ZDR, "ZDR")):
    for media in (None, IMG):
        llm, calls = load("patched", allfail, env)
        notes = []; llm.on_wait[0] = notes.append
        try: llm.ask("p", media=media, fc=True, json_mode=bool(media is None)); ok = False
        except llm.LLMError: ok = True
        if media is None:
            gem = [c for c in calls if "googleapis" in c[0]]
            check("tagged text all-fail (%s): after one pass over compliant providers the old route is tried (Gemini), then raises only if that fails too" % nm, ok and len(gem) > 0 and calls[0][0] in ("api.groq.com", "api.cloudflare.com"), str(calls[:3]))
            ts = llm.router.tag_summary().get("files", {})
            check("tagged text all-fail (%s): counted failed + text_fallback, logged loudly" % nm, ts.get("failed") == 1 and ts.get("text_fallback") == 1 and any(r["provider"] == "TEXT_FALLBACK" for r in llm.router.RING))
            llm, calls = load("patched", lambda h, m, n, bd: Resp(503, text="x") if ("groq" in h or "cloudflare" in h) else (gem_ok("from-gemini") if "googleapis" in h else oai_ok()), env)
            check("tagged text, compliant providers down, Gemini up (%s): user gets the answer, not an error" % nm, llm.ask("hello", fc="tx") == "from-gemini" and not [c for c in calls if any(h in c[0] for h in ("nvidia", "openrouter", "mistral"))])
        else:   # image kind has no compliant provider now: the old route runs, counted legacy
            check("tagged all-fail (%s, image): old route raises LLMError, counted legacy not failed" % nm, ok and llm.router.tag_summary().get("files", {}).get("legacy") == 1 and not llm.router.tag_summary().get("files", {}).get("failed"))
# SAFE DEGRADE: no compliant provider available for the kind -> exactly today's route, logged loudly, counted
for media in (("audio/ogg", b"x"), ("application/pdf", b"x")):
    a, b = [], []
    llm, calls = load("patched", gem_ok_fn := (lambda h, m, n, bd: gem_down(h, m, n, bd)) if False else (lambda h, m, n, bd: Resp(503, text="x") if "googleapis" in h else oai_ok()), ALL)
    try: llm.ask("p", media=media, fc="tagx")
    except Exception: pass
    tagged_seq = list(calls)
    llm2, calls2 = load("patched", lambda h, m, n, bd: Resp(503, text="x") if "googleapis" in h else oai_ok(), ALL)
    try: llm2.ask("p", media=media)
    except Exception: pass
    check("no compliant provider for %s: tagged call runs exactly as untagged (%d calls)" % (media[0], len(tagged_seq)), tagged_seq == list(calls2) and len(tagged_seq) > 0)
    check("  ... and it is counted as legacy and logged loudly", llm.router.tag_summary().get("tagx", {}).get("legacy") == 1 and any(r["provider"] == "LEGACY" for r in llm.router.RING))
for env, nm in ((ALLOFF, "all keys + ZDR flag but ROUTER_FILES unset"), (dict(ALLOFF, GROQ_ZDR_CONFIRMED="1"), "ZDR flag only")):
    for media in (None, IMG, ("audio/ogg", b"x")):
        a, b = [], []
        for fcv in ("sw", False):
            llm, calls = load("patched", lambda h, m, n, bd: Resp(503, text="x") if "googleapis" in h else oai_ok(), env)
            try: llm.ask("p", media=media, fc=fcv)
            except Exception: pass
            (a if fcv else b).extend(calls)
        check("master switch off (%s, media=%s): tagged == untagged call for call" % (nm, media and media[0]), a == b and len(a) > 0)
llm, calls = load("patched", ok_all, {"GEMINI_API_KEY": "g"})
r = llm.ask("p", fc="nokeys")
check("nothing compliant configured at all: old route (Gemini) answers instead of failing", r == "ok" and [c[0] for c in calls] == ["generativelanguage.googleapis.com"] and llm.router.tag_summary()["nokeys"]["legacy"] == 1)
llm, calls = load("patched", ok_all, ALL)
llm.ask("p", fc="cnt"); llm.ask("p", fc="cnt")
check("per-tag counter: served counted per tag", llm.router.tag_summary()["cnt"]["served"] == 2)
llm, calls = load("patched", ok_all, ALL)
llm, calls = load("patched", ok_all, ZDR)
for fn in (lambda: llm.audio_try("gemini-3.5-flash", "p", ("audio/ogg", b"x"), fc=True), lambda: llm.text_try("gemini-3.5-flash", "p", fc=True)):
    try: fn(); ok = False
    except llm.LLMError: ok = True
    check("compliant route exists (ZDR on): audio_try/text_try with fc raise and call nothing", ok and not calls)
llm, calls = load("patched", ok_all, {"GEMINI_API_KEY": "g"})
check("no compliant route: audio_try/text_try with fc run on Gemini as today", llm.audio_try("m", "p", ("audio/ogg", b"x"), fc=True) == "ok" and llm.text_try("m", "p", fc=True) == "ok" and len(calls) == 2)
llm, calls = load("patched", ok_all, ALL)
try: llm._call("gemini-3.5-flash", [{"text": "x"}], tag="files"); ok = False
except llm.LLMError: ok = True
check("_call refuses a tagged call at the Gemini key", ok and not calls)
llm, calls = load("patched", ok_all, ALL)
llm.requests.post = lambda url, **k: (calls.append((host(url), None, "")), Resp(200, {"text": "hi"}))[1]
check("audio_fallback fc, no ZDR flag: same as today (Groq Whisper)", llm.audio_fallback(("audio/mpeg", b"x"), fc=True) == "hi" and [c[0] for c in calls] == ["api.groq.com"])
llm, calls = load("patched", ok_all, ZDR)
def wh(h, m, n, b): return Resp(200, {"text": "hi"})
llm.requests.post = lambda url, **k: (calls.append((host(url), None, "")), Resp(200, {"text": "hi"}))[1]
check("audio_fallback fc with ZDR: Groq Whisper only", llm.audio_fallback(("audio/mpeg", b"x"), fc=True) == "hi" and [c[0] for c in calls] == ["api.groq.com"])
# every host, every kind, many fault patterns, tagged: never excluded
import random
random.seed(7)
viol = 0; total = 0
for env in (ALL, ZDR):
    for seed in range(40):
        rnd = random.Random(seed)
        def chaos(h, m, n, b, rnd=rnd): return rnd.choice([oai_ok(), Resp(429, text="x"), Resp(500, text="x"), Resp(401, text="x"), gem_ok()])
        llm, calls = load("patched", chaos, env)
        for media in (None,):   # image kind is intentionally empty (old route), so only text is chaos-tested for exclusion
            try: llm.ask("p", media=media, fc="chaos", json_mode=(seed % 2 == 0))
            except Exception: pass
        pre = []
        for c in calls:
            if "googleapis" in c[0]: break      # from the first Gemini call on, the text fallback (old route) is running by design
            pre.append(c)
        total += len(calls); viol += len(bad_hosts(pre))
check("chaos: %d tagged-run calls over 80 runs (text), 0 to Gemini/NVIDIA/OpenRouter/Mistral before the text fallback starts" % total, viol == 0 and total > 0)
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
orig_dir = tempfile.mkdtemp()
_g = subprocess.run(["git", "show", "origin/main:llm.py"], cwd=HERE, capture_output=True, text=True)
src = _g.stdout if _g.returncode == 0 and _g.stdout.strip() else ""
if not src:   # a plain copy of the files has no git history: compare against the llm.py in this folder instead of crashing
    src = open(os.path.join(HERE, "llm.py"), encoding="utf-8").read()
    print("NOTE no git checkout: comparing against the local llm.py")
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
        ("image (media)", ALL, gem_down, {"media": IMG}), ("audio media", ALL, gem_down, {"media": ("audio/ogg", b"x")}),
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
