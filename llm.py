import os, json, time, base64, re, requests, threading
import router
_tls = threading.local()
def set_pref(i):
    """Rotate which model/provider this thread tries FIRST (parallel batches spread over the free capacity). 0 = the default order."""
    _tls.off = int(i or 0)
def get_pref():
    return int(getattr(_tls, "off", 0) or 0)
def _rot(seq):
    o = get_pref() % (len(seq) or 1)
    return list(seq[o:]) + list(seq[:o])
KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODELS = ["gemini-flash-lite-latest", "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-3.5-flash"]
class LLMError(Exception): pass
class CapacityError(LLMError):
    """No capacity for this call right now: the quota is spent, every provider that may answer refused, or no provider is
    allowed to see this content. The work itself is fine, so the request is kept and tried again later (bot._defer_item);
    it is not a failed request and the customer is never asked to send it again."""
    pass
class NoRouteError(CapacityError):
    """No provider is allowed or configured for this kind of content at all: waiting will not change it. It is still a
    CapacityError (nothing is wrong with the work), but it is marked permanent and carries the kind, so the caller says
    so plainly instead of keeping the request forever."""
    permanent = True
    def __init__(self, msg, kind=""):
        super().__init__(msg)
        self.kind = kind
on_wait = [None]
def _note(msg):
    f = on_wait[0]
    if f:
        try: f(msg)
        except Exception: pass
FAIL = {}
def health():
    out = {}
    for m in MODELS:
        t = time.time()
        try:
            r = _call(m, [{"text": "قل: تمام"}], timeout=25); out[m] = (r.status_code, round(time.time() - t, 1))
        except Exception: out[m] = ("timeout", round(time.time() - t, 1))
    return out
_nothink = {"on": False}   # thinkingConfig breaks some models (400/429): never send it
def _quota_headers(name, r):
    """Live distance to the cap, from the provider's own response headers. Groq only: nobody else publishes it."""
    if name != "groq" or r is None: return None
    out = {}
    for h, k in (("x-ratelimit-remaining-requests", "remaining_requests"), ("x-ratelimit-remaining-tokens", "remaining_tokens"),
                 ("x-ratelimit-limit-requests", "limit_requests"), ("x-ratelimit-limit-tokens", "limit_tokens")):
        v = getattr(r, "headers", {}).get(h) if getattr(r, "headers", None) is not None else None
        if v is not None: out[k] = v
    return out or None


def _quota_fail(r):
    """The cap the provider itself enforced, read from its own 429 body (Gemini names the quota and its value in a
    QuotaFailure violation). None when the body does not say: never a guessed number."""
    try:
        det = (r.json().get("error") or {}).get("details") or []
        for d in det:
            for v in (d.get("violations") or []):
                qid, qv = v.get("quotaId"), v.get("quotaValue")
                if qid and qv: return {"quota_id": str(qid)[:80], "quota_value": str(qv)[:40]}
    except Exception:
        return None
    return None


def _usage(r):
    try:
        u = r.json().get("usageMetadata") or r.json().get("usage") or {}
        return (u.get("promptTokenCount", u.get("prompt_tokens")), u.get("candidatesTokenCount", u.get("completion_tokens")))
    except Exception: return (None, None)
def _call(model, parts, system=None, json_mode=False, temperature=0.6, timeout=60, tag="general", pages=None, label=None):
    if tag != "general": raise LLMError("tagged call may not use the Gemini key")   # file content never goes to unpaid Gemini. `label` only names the work in the log; `tag` is what blocks.
    _lbl = label or tag
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": temperature}}
    if _nothink["on"]: body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
    if system: body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode: body["generationConfig"]["responseMimeType"] = "application/json"
    _t = time.time(); _imgs = sum(1 for p in parts if "inline_data" in p) or None
    try:
        r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                          headers={"x-goog-api-key": KEY}, json=body, timeout=(10, timeout))
    except Exception as e:
        router.rec("gemini", model, _lbl, time.time() - _t, False, err=type(e).__name__, kind="primary", images=_imgs, pages=pages); raise
    _ti, _to = _usage(r) if r.status_code == 200 else (None, None)
    router.rec("gemini", model, _lbl, time.time() - _t, r.status_code == 200, _ti, _to, None if r.status_code == 200 else r.status_code,
               kind="primary", images=_imgs, pages=pages, extra=_quota_fail(r) if r.status_code == 429 else None)
    if r.status_code == 400 and "thinking" in r.text.lower() and _nothink["on"]:
        _nothink["on"] = False; return _call(model, parts, system, json_mode, temperature, timeout, label=label)
    return r

# ---------------------------------------------------------------- free fallback providers (OpenAI-compatible chat API)
# Used only when every Gemini model failed twice over. Order = preference. A provider is active only if its key env var is set.
# max_chars guards per-minute token caps (Groq free: 8K TPM). An image only ever goes to a provider the router allows
# for file content (router.assert_allowed), and only the ones that list a vision model.
PROVIDERS = [
    {"name": "groq", "env": "GROQ_API_KEY", "url": "https://api.groq.com/openai/v1/chat/completions",
     "models": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"], "vision": ["meta-llama/llama-4-scout-17b-16e-instruct"], "max_chars": 12000, "extra": {"reasoning_effort": "low", "max_completion_tokens": 3500}},
    {"name": "mistral", "off": True, "env": "MISTRAL_API_KEY", "url": "https://api.mistral.ai/v1/chat/completions",
     "models": ["mistral-large-latest", "mistral-small-latest"], "max_chars": 200000, "extra": {}},
    {"name": "openrouter", "env": "OPENROUTER_API_KEY", "url": "https://openrouter.ai/api/v1/chat/completions",
     "models": ["nvidia/nemotron-3-ultra-550b-a55b:free", "nvidia/nemotron-3.5-lightning:free"], "max_chars": 60000, "extra": {}},
    {"name": "nvidia", "env": "NVIDIA_API_KEY", "url": "https://integrate.api.nvidia.com/v1/chat/completions",
     "models": ["openai/gpt-oss-120b", "meta/llama-3.3-70b-instruct"], "max_chars": 60000, "extra": {}},
    {"name": "cloudflare", "env": "CF_API_TOKEN", "env2": "CF_ACCOUNT_ID", "url": "https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1/chat/completions",
     "models": ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"], "vision": [], "max_chars": 30000, "extra": {}},
]
PFAIL = {}          # (provider, model) -> retry-after timestamp
last_provider = [None]


def _provider_key(p):
    if p.get("off"): return ""      # dropped provider: never called (no paid plan; Mohamed 12/3)
    k = os.environ.get(p["env"], "").strip()
    if p.get("env2") and not os.environ.get(p["env2"], "").strip(): return ""   # needs both values
    return k
def _provider_url(p):
    return p["url"].replace("{acct}", os.environ.get(p.get("env2") or "", "").strip())


def providers_with_keys():
    """Names of the fallback providers that have a key set right now. Names only, never a value: for the boot log."""
    return [p["name"] for p in PROVIDERS if _provider_key(p)]
def active_providers():
    return [p["name"] for p in PROVIDERS if _provider_key(p)]


def _json_loose(t):
    t = (t or "").strip()
    try: return json.loads(t)
    except Exception: pass
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        try: return json.loads(m.group(1))
        except Exception: pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a: return json.loads(t[a:b + 1])
    raise ValueError("no json")


def _fallback(prompt, system, json_mode, media, temperature, timeout, tag="general"):
    """Try each configured free provider once per model. Returns text/json, or None when nothing answered."""
    img = None
    if media:
        if not str(media[0]).startswith("image/"): return None    # audio / documents stay on the main service
        img = "data:%s;base64,%s" % (media[0], base64.b64encode(media[1]).decode())
    for p in _rot(PROVIDERS):
        key = _provider_key(p)
        if not key: continue
        if not router.allowed(p["name"]): continue    # a free tier that trains on what it is given never sees a customer's content
        if img:
            try: router.assert_allowed(p["name"])   # a customer's image is file content: a denied provider never sees it
            except PermissionError: continue
        if len(prompt) + len(system or "") > p["max_chars"]: continue
        for model in (p.get("vision", []) if img else p["models"]):
            if PFAIL.get((p["name"], model), 0) > time.time(): continue
            sysm = (system or "")
            if re.search(r"[\u0600-\u06FF]", prompt): sysm += ("\n" if sysm else "") + "Write in pure Arabic script only: do not insert English or other Latin-script words into Arabic sentences (use the Arabic term). Keep citations and DOIs exactly as given."
            umsg = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": img}}] if img else prompt
            msgs = ([{"role": "system", "content": sysm}] if sysm else []) + [{"role": "user", "content": umsg}]
            body = {"model": model, "messages": msgs, "temperature": temperature}
            body.update(p["extra"])
            if json_mode:
                if img: body["messages"][-1]["content"][0]["text"] += "\n\nReturn ONLY valid JSON, no markdown fences."
                else: body["messages"][-1]["content"] += "\n\nReturn ONLY valid JSON, no markdown fences."
            try:
                _t = time.time()
                r = requests.post(_provider_url(p), headers={"Authorization": f"Bearer {key}"}, json=body, timeout=(10, timeout))
            except requests.exceptions.RequestException:
                router.rec(p["name"], model, tag, time.time() - _t, False, err="network",
                           kind="fallback", images=1 if img else None)
                PFAIL[(p["name"], model)] = time.time() + 90; continue
            _ti, _to = _usage(r) if r.status_code == 200 else (None, None)
            router.rec(p["name"], model, tag, time.time() - _t, r.status_code == 200, _ti, _to, None if r.status_code == 200 else r.status_code,
                       kind="fallback", images=1 if img else None, extra=_quota_headers(p["name"], r))
            if r.status_code == 200:
                try:
                    ch = r.json()["choices"][0]; t = ch["message"]["content"] or ""
                    if ch.get("finish_reason") == "length": continue   # cut off at the token cap: never hand a truncated text on as finished, try the next model
                    out = _json_loose(t) if json_mode else t
                    if json_mode or t.strip():
                        last_provider[0] = f"{p['name']}:{model}"
                        return out
                except Exception:
                    pass
                PFAIL[(p["name"], model)] = time.time() + 60; continue
            if r.status_code == 429 or r.status_code >= 500:
                PFAIL[(p["name"], model)] = time.time() + (120 if r.status_code == 429 else 30)
            else:
                PFAIL[(p["name"], model)] = time.time() + 900   # 400/401/403/404: bad key or model id, stop hammering
    return None

AUDIO_MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest"]
def audio_try(model, prompt, media, timeout=150, temperature=0.1, fc=False, tag="transcribe"):
    """One audio transcription call on ONE chosen model (no silent model switching). Returns text; raises LLMError on any failure.
    With fc, the audio is a customer's file: it is never sent to a model that may keep it (Gemini), so no compliant route
    means waiting for capacity."""
    if fc and router._env("ROUTER_FILES") == "1" and router.groq_ok() and os.environ.get("GROQ_API_KEY", "").strip(): raise LLMError("file audio: Groq Whisper route")
    if fc: raise NoRouteError("no provider may serve file audio", "other")
    parts = [{"text": prompt}, {"inline_data": {"mime_type": media[0], "data": base64.b64encode(media[1]).decode()}}]
    last = ""
    for attempt in range(2):
        try: r = _call(model, parts, None, False, temperature, timeout, label=tag)
        except requests.exceptions.RequestException: raise LLMError(f"{model} timeout")
        if r.status_code == 200:
            try: return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]).strip()
            except Exception as e: raise LLMError(f"{model} parse {e}")
        last = f"{model} {r.status_code}"
        if r.status_code in (429, 500, 503) and attempt == 0:
            if "per day" in r.text.lower() or "PerDay" in r.text: break
            time.sleep(12); continue
        break
    raise LLMError(last)

def text_try(model, prompt, timeout=120, temperature=0.0, fc=False, tag="transcribe"):
    """One text-only call on ONE chosen model. Raises LLMError on any failure.
    With fc, the text came out of a customer's file: never sent to a model that may keep it.
    Only the transcription path calls this without fc, so the log label defaults to transcribe."""
    if fc and router.available("text", PROVIDERS): raise LLMError("file text: compliant route only")
    if fc: raise NoRouteError("no provider may serve file text", "text")
    r = None
    for attempt in range(2):
        try: r = _call(model, [{"text": prompt}], None, False, temperature, timeout, label=tag)
        except requests.exceptions.RequestException: raise LLMError(f"{model} timeout")
        if r.status_code == 200:
            try: return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]).strip()
            except Exception as e: raise LLMError(f"{model} parse {e}")
        if r.status_code in (429, 500, 503) and attempt == 0 and "per day" not in r.text.lower():
            time.sleep(10); continue
        break
    raise LLMError(f"{model} {r.status_code if r is not None else 'none'}")

def _files_post(p, model, body, key, timeout):
    router.assert_allowed(p["name"])
    return requests.post(_provider_url(p), headers={"Authorization": f"Bearer {key}"}, json=body, timeout=(10, timeout))
def _ask_files(prompt, system, json_mode, media, temperature, timeout, budget, tag, pages=None):
    """Tagged call (content derived from a user's file). Only router.FILE_PROVIDERS, fixed order, never Gemini. Waits, then raises."""
    img = None; kind = "text"
    if media:
        if str(media[0]).startswith("image/"): img = "data:%s;base64,%s" % (media[0], base64.b64encode(media[1]).decode()); kind = "image"
        else: kind = "other"
    allowed = router.available(kind, PROVIDERS)
    if not allowed:
        # nothing is allowed to see a customer's file: the call waits for capacity instead of leaving for a provider that
        # may keep or train on it. Never the old route: that one ends at Gemini, and a file never goes there.
        router.count(tag, "no_provider")
        router.rec("NO_PROVIDER", "-", "%s:%s" % (tag, kind), 0.0, False, err="no compliant provider")
        raise NoRouteError("no provider may serve file content (%s)" % kind, kind)
    by = {p["name"]: p for p in PROVIDERS}; last = None; t0 = time.time(); _budget = budget or 480
    def _text_gate(why):
        """Every compliant provider failed. The text of a customer's file has no other route: waiting for capacity is the
        honest answer, and it is never answered on the old route (Gemini)."""
        router.count(tag, "failed")
        router.rec("NO_CAPACITY", "-", "%s:%s" % (tag, kind), 0.0, False, err=why)
        raise CapacityError(why)
    for rnd in range(5):
        for name in allowed:
            p = by[name]; key = _provider_key(p)
            if not key or len(prompt) + len(system or "") > p["max_chars"]: continue
            models = (router.vision_models(name) if name == "cloudflare" else p.get("vision", [])) if img else p["models"]
            for model in models:
                if PFAIL.get((name, model), 0) > time.time(): continue
                if time.time() - t0 > _budget: return _text_gate(last or "timeout")
                sysm = system or ""
                if re.search(r"[\u0600-\u06FF]", prompt): sysm += ("\n" if sysm else "") + "Write in pure Arabic script only: do not insert English or other Latin-script words into Arabic sentences (use the Arabic term). Keep citations and DOIs exactly as given."
                umsg = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": img}}] if img else prompt
                msgs = ([{"role": "system", "content": sysm}] if sysm else []) + [{"role": "user", "content": umsg}]
                body = {"model": model, "messages": msgs, "temperature": temperature}; body.update(p["extra"])
                if json_mode:
                    if img: body["messages"][-1]["content"][0]["text"] += "\n\nReturn ONLY valid JSON, no markdown fences."
                    else: body["messages"][-1]["content"] += "\n\nReturn ONLY valid JSON, no markdown fences."
                _t = time.time()
                try: r = _files_post(p, model, body, key, timeout)
                except requests.exceptions.RequestException:
                    router.rec(name, model, tag, time.time() - _t, False, err="network", kind="files", images=1 if img else None, pages=pages); PFAIL[(name, model)] = time.time() + 90; last = f"{name} timeout"; continue
                _ti, _to = _usage(r) if r.status_code == 200 else (None, None)
                router.rec(name, model, tag, time.time() - _t, r.status_code == 200, _ti, _to, None if r.status_code == 200 else r.status_code,
                           kind="files", images=1 if img else None, pages=pages, extra=_quota_headers(name, r))
                if r.status_code == 200:
                    try:
                        ch = r.json()["choices"][0]; t = ch["message"]["content"] or ""
                        if ch.get("finish_reason") != "length":
                            out = _json_loose(t) if json_mode else t
                            if json_mode or t.strip(): last_provider[0] = f"{name}:{model}"; router.count(tag, "served"); return out
                    except Exception: pass
                    PFAIL[(name, model)] = time.time() + 60; last = f"{name} bad answer"; continue
                last = f"{name} {r.status_code}"
                PFAIL[(name, model)] = time.time() + (120 if r.status_code == 429 else 30 if r.status_code >= 500 else 900)
        if kind == "text": return _text_gate(last or "no compliant provider answered")   # one pass over the compliant providers, then fall back: no waiting for text
        _note("⏳ جاري التجهيز، لسه شوية بسيطة"); time.sleep(8 * (rnd + 1))
    return _text_gate(last or "no compliant provider answered")

def ask(prompt, system=None, json_mode=False, media=None, temperature=0.6, timeout=60, budget=None, fc=False, pages=None, tag=None):
    """tag: what kind of work this call is (research:write, integrity:claims, intake...). It only names the call in the
    log, so cost and failures can be read per service instead of one bucket called general. `fc` (file content) is still
    the only thing that decides which providers may serve the call."""
    if fc: return _ask_files(prompt, system, json_mode, media, temperature, timeout, budget, fc if isinstance(fc, str) else "files", pages=pages)
    _tag = tag or "general"
    if media:   # a photo, a scan, a recording: a customer's file, so it takes the file route (allowed providers only,
                # never Gemini) even when the caller forgot the tag. If no allowed provider is configured for that kind,
                # the free-provider fallback gets one turn - it also refuses every denied provider - and otherwise the
                # call waits for capacity. Nothing that may keep a customer's file is called.
        try:
            return _ask_files(prompt, system, json_mode, media, temperature, timeout, budget, "files:media", pages=pages)
        except CapacityError:
            got = _fallback(prompt, system, json_mode, media, temperature, timeout, _tag)
            if got is not None: return got
            raise
    parts = [{"text": prompt}]
    last = None; t0 = time.time(); _budget = budget or 480; _quota = [False]
    for rnd in range(5):
        order = _rot([m for m in MODELS if FAIL.get(m, 0) < time.time()] or MODELS)
        for model in order:
            for attempt in range(2):
                if time.time() - t0 > _budget: raise LLMError(last or "timeout")
                try: r = _call(model, parts, system, json_mode, temperature, timeout, pages=pages, label=_tag)
                except requests.exceptions.RequestException as e:
                    last = f"{model} timeout"; FAIL[model] = time.time() + 90; break   # slow model: move to the next one
                if r.status_code == 200:
                    try:
                        _c0 = r.json()["candidates"][0]
                        t = "".join(p.get("text", "") for p in _c0["content"]["parts"])
                        if _c0.get("finishReason") == "MAX_TOKENS":   # cut off at the token cap: never hand a truncated text on as finished
                            last = f"{model} truncated"; print("[llm] truncated by MAX_TOKENS on", model, flush=True); break
                        return json.loads(t) if json_mode else t
                    except Exception as e: last = f"parse {e}"; break
                last = f"{model} {r.status_code}"
                quick = bool(active_providers())   # another provider is ready: move on at once instead of waiting here
                if r.status_code == 429:
                    _quota[0] = True
                    if "per day" in r.text.lower() or "PerDay" in r.text: FAIL[model] = time.time() + 3600; break
                    if quick: FAIL[model] = time.time() + 45; break
                    _note("⏳ جاري التجهيز، لسه شوية بسيطة"); time.sleep(8 * (attempt + 1)); continue
                if r.status_code >= 500:
                    FAIL[model] = time.time() + 20
                    if quick: break
                    _note("⏳ جاري التجهيز، لسه شوية بسيطة"); time.sleep(4 * (attempt + 1)); continue
                FAIL[model] = time.time() + 600; break
        if True:   # every Gemini model failed this round: ask the other providers right away
            got = _fallback(prompt, system, json_mode, media, temperature, timeout, _tag)
            if got is not None: return got
        _note("⏳ جاري التجهيز، لسه شوية بسيطة"); time.sleep(8 * (rnd + 1))
    # every model and every fallback refused for quota: this is capacity, not a broken request
    raise CapacityError(last) if _quota[0] else LLMError(last)


# ---------------------------------------------------------------- audio fallback (speech to text), used only when every Gemini audio model failed
AUDIO_PROVIDERS = [
    {"name": "groq", "env": "GROQ_API_KEY", "url": "https://api.groq.com/openai/v1/audio/transcriptions", "models": ["whisper-large-v3", "whisper-large-v3-turbo"]},
    {"name": "mistral", "off": True, "env": "MISTRAL_API_KEY", "url": "https://api.mistral.ai/v1/audio/transcriptions", "models": ["voxtral-mini-latest"]},
]
def audio_fallback(media, timeout=150, fc=False):
    """Transcribe audio on a free provider. Returns the text, or None when no provider is set up or none answered. Never raises."""
    mime, raw = media[0], media[1]
    ext = {"audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/wav": "wav", "audio/x-wav": "wav", "audio/ogg": "ogg", "audio/webm": "webm", "audio/flac": "flac"}.get(str(mime).split(";")[0], "mp3")
    for p in AUDIO_PROVIDERS:
        key = os.environ.get(p["env"], "").strip()
        if not key: continue
        if fc and router._env("ROUTER_FILES") == "1" and router.groq_ok() and p["name"] != "groq": continue   # ZDR on: Groq only. ZDR off: the old route, unchanged
        for model in p["models"]:
            if PFAIL.get(("audio-" + p["name"], model), 0) > time.time(): continue
            _t = time.time()
            try:
                r = requests.post(p["url"], headers={"Authorization": f"Bearer {key}"}, data={"model": model, "response_format": "json"},
                                  files={"file": (f"audio.{ext}", raw, mime)}, timeout=(10, timeout))
            except requests.exceptions.RequestException:
                router.rec(p["name"], model, "files:audio" if fc else "general", time.time() - _t, False, err="network",
                           kind="files" if fc else "fallback", audio=1)
                PFAIL[("audio-" + p["name"], model)] = time.time() + 90; continue
            router.rec(p["name"], model, "files:audio" if fc else "general", time.time() - _t, r.status_code == 200, err=None if r.status_code == 200 else r.status_code,
                       kind="files" if fc else "fallback", audio=1, extra=_quota_headers(p["name"], r))
            if r.status_code == 200:
                try:
                    t = (r.json().get("text") or "").strip()
                    if t:
                        last_provider[0] = f"{p['name']}:{model}"
                        if fc: router.count("audio", "served")
                        return t
                except Exception: pass
                PFAIL[("audio-" + p["name"], model)] = time.time() + 60; continue
            PFAIL[("audio-" + p["name"], model)] = time.time() + (120 if r.status_code == 429 else 600 if r.status_code < 500 else 30)
    return None


# ---------------------------------------------------------------- real speech-to-text, used FIRST for audio
# A dedicated speech model writes what it hears and reports how sure it is per segment. A generative model asked to
# "transcribe" fills gaps with plausible words, which is what produced invented sentences. This is the primary path;
# the Gemini route above stays only as a last resort when no speech model is configured or every one of them fails.
STT_PROVIDERS = [
    {"name": "groq", "env": "GROQ_API_KEY", "url": "https://api.groq.com/openai/v1/audio/transcriptions",
     "models": ["whisper-large-v3", "whisper-large-v3-turbo"]},
]
STT_EXT = {"audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/wav": "wav",
           "audio/x-wav": "wav", "audio/ogg": "ogg", "audio/webm": "webm", "audio/flac": "flac"}


def stt_ready():
    """True when a dedicated speech-to-text provider is configured. No generative model is used on this path."""
    try: return any(os.environ.get(p["env"], "").strip() for p in STT_PROVIDERS)
    except Exception: return False


def stt_transcribe(media, timeout=180, language=None):
    """Verbatim transcription on a speech model, with the segments it reports (start/end/avg_logprob/no_speech_prob/
    compression_ratio). Returns {"text","segments","provider","model"}, or {"text":"","no_speech":True} when every
    speech model that answered heard nothing, or None when no speech model could answer at all. Never raises.
    language=None lets the model detect the language, so an English or mixed recording is not forced into Arabic."""
    silent = None
    try:
        mime, raw = media[0], media[1]
        ext = STT_EXT.get(str(mime).split(";")[0], "mp3")
        for p in STT_PROVIDERS:
            key = os.environ.get(p["env"], "").strip()
            if not key: continue
            for model in p["models"]:
                if PFAIL.get(("stt-" + p["name"], model), 0) > time.time(): continue
                data = {"model": model, "response_format": "verbose_json", "temperature": "0"}
                if language: data["language"] = language
                _t = time.time()
                try:
                    r = requests.post(p["url"], headers={"Authorization": f"Bearer {key}"}, data=data,
                                      files={"file": (f"audio.{ext}", raw, mime)}, timeout=(10, timeout))
                except requests.exceptions.RequestException:
                    router.rec(p["name"], model, "files:stt", time.time() - _t, False, err="network", kind="files", audio=1)
                    PFAIL[("stt-" + p["name"], model)] = time.time() + 90; continue
                router.rec(p["name"], model, "files:stt", time.time() - _t, r.status_code == 200,
                           err=None if r.status_code == 200 else r.status_code, kind="files", audio=1,
                           extra=_quota_headers(p["name"], r))
                if r.status_code != 200:
                    PFAIL[("stt-" + p["name"], model)] = time.time() + (120 if r.status_code == 429 else 30 if r.status_code >= 500 else 900)
                    continue
                try: j = r.json()
                except Exception: j = None
                if not isinstance(j, dict): PFAIL[("stt-" + p["name"], model)] = time.time() + 60; continue
                txt = (j.get("text") or "").strip()
                if not txt:
                    # one engine hearing nothing is not proof the clip is silent: a quiet recording, or one with
                    # background noise, is exactly what a second engine may still write. Remember it, try the rest,
                    # and answer "no speech" only when every model that answered said the same. A generative model is
                    # still never asked to fill the silence.
                    silent = {"text": "", "segments": j.get("segments") or [], "provider": p["name"],
                              "model": model, "no_speech": True}
                    continue
                last_provider[0] = f"{p['name']}:{model}"
                try: router.count("audio", "served")
                except Exception: pass
                return {"text": txt, "segments": j.get("segments") or [], "provider": p["name"], "model": model}
    except Exception:
        pass
    if silent is not None:
        try: router.count("audio", "served")
        except Exception: pass
        return silent
    return None
