"""router.py - routing policy and call log for the AI layer. Imported by llm.py.

Two kinds of call (no paid service is used anywhere):
  * general  : untagged. Routed exactly as before (llm.py keeps its own order). This module only logs them.
  * files    : tagged with llm.ask(..., fc=True | "label"). The call carries content taken from a file the user uploaded
               (Word, PDF, scan, audio) or text extracted from one. Only the providers in FILE_PROVIDERS may serve it, and each one
               only when its own conditions hold (see available()). Nothing else is ever tried, whatever the config says.

Keys never live here: the config holds environment-variable NAMES only. No network, no store, no commerce, no payments here."""
import os, re, json, time, threading, collections, hashlib

# Providers that may serve file content, in the default order (free compliant first, paid Gemini last).
FILE_PROVIDERS = ("groq", "cloudflare")
# Never serve file content, whatever the config says: they train on or look at submitted content on their free tiers.
DENY = frozenset({"gemini", "gemini_files", "nvidia", "openrouter", "mistral"})   # "gemini" = the Gemini key (unpaid)

DEFAULT = {
    "files": {
        "text":  ["groq", "cloudflare"],
        "image": [],                         # scanned pages: Cloudflare vision answered 403 on a real call (Meta licence not accepted); none until retested
        "other": [],                          # audio and documents sent as media: no compliant free provider can take them through ask()
    },

    "groq": {"zdr_env": "GROQ_ZDR_CONFIRMED"},                      # must be "1": Zero Data Retention switched on in the Groq console
    "cloudflare": {"vision_models": ["@cf/meta/llama-3.2-11b-vision-instruct"]},   # configured, NOT yet answered a real call
}
# List prices, USD per million tokens (input, output). Estimates for the log only; a free allocation costs 0 in practice.
PRICES = {
    "openai/gpt-oss-120b": (0.33, 0.71), "openai/gpt-oss-20b": (None, None),
    "@cf/openai/gpt-oss-120b": (0.35, 0.75), "@cf/meta/llama-3.2-11b-vision-instruct": (0.049, 0.676),
}
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,60}$")
_SECRETISH = re.compile(r"(AIza[0-9A-Za-z_\-]{20,}|gsk_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z\-_]{16,}|nvapi-[0-9A-Za-z\-_]{16,}|[0-9a-f]{32,})")
warnings = []
_cfg = {"v": None, "src": None}


def _clean(cfg):
    """Returns a validated copy of cfg. Anything not allowed is dropped and noted in `warnings`; never raises."""
    out = json.loads(json.dumps(DEFAULT))
    try:
        if not isinstance(cfg, dict): return out
        if _SECRETISH.search(json.dumps(cfg)):
            warnings.append("config rejected: it contains something that looks like a key (config holds env names only)"); return out
        f = cfg.get("files")
        if isinstance(f, dict):
            for kind in ("text", "image", "other"):
                lst = f.get(kind)
                if isinstance(lst, list):
                    keep = [x for x in lst if x in FILE_PROVIDERS and x not in DENY]
                    if len(keep) != len(lst): warnings.append("files.%s: dropped providers not allowed for file content" % kind)
                    out["files"][kind] = list(dict.fromkeys(keep))
        for prov, fields in (("groq", ("zdr_env",)),):
            c = cfg.get(prov)
            if isinstance(c, dict):
                for k in fields:
                    if k in c:
                        if isinstance(c[k], str) and _ENV_NAME.match(c[k]): out[prov][k] = c[k]
                        else: warnings.append("%s.%s ignored: not an environment variable name" % (prov, k))
        cv = (cfg.get("cloudflare") or {}).get("vision_models") if isinstance(cfg.get("cloudflare"), dict) else None
        if isinstance(cv, list) and all(isinstance(x, str) and re.match(r"^[@\w./:\-]{3,80}$", x) for x in cv): out["cloudflare"]["vision_models"] = cv
    except Exception: pass
    return out


def config():
    """The active config: defaults, overridden by the JSON file named in env ROUTER_CONFIG (re-read when the file changes). No rebuild needed."""
    p = os.environ.get("ROUTER_CONFIG", "").strip()
    try:
        mt = os.path.getmtime(p) if p else None
    except Exception: mt = None
    if _cfg["v"] is not None and _cfg["src"] == (p, mt): return _cfg["v"]
    raw = None
    if p and mt is not None:
        try: raw = json.load(open(p, encoding="utf-8"))
        except Exception: warnings.append("config unreadable, defaults used")
    _cfg["v"], _cfg["src"] = _clean(raw), (p, mt)
    return _cfg["v"]


def _env(name): return os.environ.get(name or "", "").strip()


def groq_ok():
    return _env(config()["groq"]["zdr_env"]) == "1"




def vision_models(name):
    return list(config().get(name, {}).get("vision_models", [])) if name == "cloudflare" else []


# Customer content (typed text or an image) may not go to a provider whose free tier trains on what it is given. Derived
# from DENY so a newly denied provider is covered automatically; the primary model providers are never in this filter.
NEVER_CONTENT = frozenset(DENY - {"gemini", "gemini_files", "mistral"})

def allowed(name):
    """False for a provider that must never receive a customer's own text or image. Never raises: use it as a loop filter."""
    return name not in NEVER_CONTENT

def assert_allowed(name):
    """Last line of defence at the network call: a tagged call may only be served by a FILE_PROVIDERS member."""
    if name in DENY or name not in FILE_PROVIDERS: raise PermissionError("provider %r may not serve file content" % name)


def available(kind, providers=None):
    """Providers that may serve a tagged call of this kind right now (configured AND conditions met), in order.
    `providers` is llm.PROVIDERS (passed in to keep this module free of an llm import)."""
    if _env("ROUTER_FILES") != "1": return []      # master switch, off by default: every tagged call takes the old route
    order = config()["files"].get(kind) or []
    by = {p["name"]: p for p in (providers or [])}
    out = []
    for n in order:
        if n in DENY or n not in FILE_PROVIDERS: continue
        if n == "groq":
            p = by.get("groq")
            if p and _env(p["env"]) and groq_ok() and kind == "text": out.append(n)
        elif n == "cloudflare":
            p = by.get("cloudflare")
            if p and _env(p["env"]) and _env(p.get("env2")) and (kind == "text" or (kind == "image" and vision_models("cloudflare"))): out.append(n)
    return out


# ---------------------------------------------------------------- call log (never holds prompt or response text)
_lock = threading.Lock()
RING = collections.deque(maxlen=5000)
STATS = {}


def _est(model, tin, tout):
    pi, po = PRICES.get(model, (None, None))
    if pi is None or po is None or tin is None or tout is None: return None
    return round((tin * pi + tout * po) / 1e6, 6)


_CTX = threading.local()


def uhash(user):
    """The short, stable hash of an account or chat id: the only form of it that may be written down."""
    return _uhash(user)


def _uhash(user):
    """A short, stable hash of the account or chat id. The raw id is never written to the log."""
    try: return hashlib.sha256(str(user).encode("utf-8")).hexdigest()[:12]
    except Exception: return None


def set_job(job=None, user=None, service=None):
    """Tag every row written from this thread with a job id and a hashed user id. Never raises, never stores the raw id.
    The raw chat id is kept in memory only, for the consumption counter (usage.py) which is written to the private
    store: it never reaches the log line, the ring buffer or summary().
    `service` names the work (research, translate, cv...): a call that carries no tag of its own is filed under it,
    so the counter separates a research request from a translation instead of calling everything "general"."""
    try:
        _CTX.job = (str(job)[:40] if job else None)
        _CTX.user = (_uhash(user) if user else None)
        _CTX.cid = (str(user)[:32] if user else None)
        _CTX.service = (str(service)[:24] if service else None)
    except Exception: pass


# Cloudflare Workers AI: neurons per million tokens, from the published per-model rates.
NEURONS = {"@cf/openai/gpt-oss-120b": (31818, 68182),
           "@cf/meta/llama-3.2-11b-vision-instruct": (4410, 61493)}


def _neurons(model, tin, tout):
    """Derived neurons for one Cloudflare call. None when the model's rate is unknown: never a made-up number."""
    pi, po = NEURONS.get(model, (None, None))
    if pi is None or tin is None: return None
    return round((tin * pi + (tout or 0) * po) / 1e6, 1)


def rec(provider, model, tag, latency, ok, tin=None, tout=None, err=None,
        kind="primary", images=None, pages=None, audio=None, extra=None):
    """Append one outcome. Never raises, never stores content.
    kind: primary | retry | fallback | files. images/pages/audio are counts, never the content itself.
    extra carries live quota signals (Groq's remaining-requests and remaining-tokens headers)."""
    try:
        if str(tag or "") == "general" and getattr(_CTX, "service", None):
            tag = _CTX.service      # the job named its service: its untagged calls belong to it
        e = {"ts": round(time.time(), 2), "provider": provider, "model": model, "tag": tag, "latency_s": round(latency, 2), "ok": bool(ok),
             "kind": kind, "tokens_in": tin, "tokens_out": tout, "images": images, "pages": pages, "audio": audio,
             "neurons": _neurons(model, tin, tout) if provider == "cloudflare" else None,
             "rem_requests": (extra or {}).get("remaining_requests"), "rem_tokens": (extra or {}).get("remaining_tokens"),
             "job": getattr(_CTX, "job", None), "user": getattr(_CTX, "user", None),
             "est_usd": _est(model, tin, tout), "err": (str(err)[:60] if err else None)}
        with _lock:
            RING.append(e)
            s = STATS.setdefault((provider, tag.split(":")[0]), {"calls": 0, "ok": 0, "lat": 0.0, "tin": 0, "tout": 0, "usd": 0.0})
            s["calls"] += 1; s["ok"] += 1 if ok else 0; s["lat"] += latency
            s["tin"] += tin or 0; s["tout"] += tout or 0; s["usd"] += e["est_usd"] or 0.0
        p = os.environ.get("ROUTER_LOG", "").strip()
        if p:
            with _lock, open(p, "a", encoding="utf-8") as f: f.write(json.dumps(e, ensure_ascii=False) + "\n")
    except Exception: pass
    try:      # the consumption counter (per client, per service, per provider). Imported late: this module stays store-free
        import usage
        usage.bump(provider, model, tag, getattr(_CTX, "cid", None), tin, tout, ok, kind=kind, extra=extra, usd=e.get("est_usd"))
    except Exception: pass


def summary():
    with _lock:
        return {"%s/%s" % k: {"calls": v["calls"], "success_rate": round(v["ok"] / v["calls"], 3) if v["calls"] else None,
                              "avg_latency_s": round(v["lat"] / v["calls"], 2) if v["calls"] else None,
                              "tokens_in": v["tin"], "tokens_out": v["tout"], "est_usd": round(v["usd"], 4)} for k, v in STATS.items()}


# ---------------------------------------------------------------- per-tag counter (measures the real split from day one)
TAGS = {}


def count(tag, outcome):
    """outcome: served | failed | legacy (no compliant provider available: the call ran as before). Never raises."""
    try:
        with _lock:
            d = TAGS.setdefault(str(tag), {"served": 0, "failed": 0, "legacy": 0}); d[outcome] = d.get(outcome, 0) + 1
    except Exception: pass


def legacy(tag, kind, reason):
    """No compliant provider is available for this tagged call: it runs the old way. Loud on purpose."""
    count(tag, "legacy")
    rec("LEGACY", "-", "%s:%s" % (tag, kind), 0.0, False, err=reason)
    try: print("[router] LEGACY ROUTE: tagged call %r (%s) has no compliant provider (%s); using the old route" % (tag, kind, reason), flush=True)
    except Exception: pass


def tag_summary():
    with _lock: return {k: dict(v) for k, v in TAGS.items()}
