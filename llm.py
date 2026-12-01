import os, json, time, base64, re, requests
KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODELS = ["gemini-flash-lite-latest", "gemini-2.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash", "gemini-flash-latest", "gemini-3.5-flash"]
class LLMError(Exception): pass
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
def _call(model, parts, system=None, json_mode=False, temperature=0.6, timeout=60):
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": temperature}}
    if _nothink["on"]: body["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
    if system: body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode: body["generationConfig"]["responseMimeType"] = "application/json"
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      headers={"x-goog-api-key": KEY}, json=body, timeout=(10, timeout))
    if r.status_code == 400 and "thinking" in r.text.lower() and _nothink["on"]:
        _nothink["on"] = False; return _call(model, parts, system, json_mode, temperature, timeout)
    return r
def ask(prompt, system=None, json_mode=False, media=None, temperature=0.6, timeout=60):
    parts = [{"text": prompt}]
    if media: parts.append({"inline_data": {"mime_type": media[0], "data": base64.b64encode(media[1]).decode()}})
    last = None; t0 = time.time()
    for rnd in range(5):
        order = [m for m in MODELS if FAIL.get(m, 0) < time.time()] or MODELS
        for model in order:
            for attempt in range(2):
                if time.time() - t0 > 480: raise LLMError(last or "timeout")
                try: r = _call(model, parts, system, json_mode, temperature, timeout)
                except requests.exceptions.RequestException as e:
                    last = f"{model} timeout"; FAIL[model] = time.time() + 90; break   # slow model: move to the next one
                if r.status_code == 200:
                    try:
                        t = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
                        return json.loads(t) if json_mode else t
                    except Exception as e: last = f"parse {e}"; break
                last = f"{model} {r.status_code}"
                if r.status_code == 429:
                    if "per day" in r.text.lower() or "PerDay" in r.text: break
                    _note("وصلنا لحد السرعة المجاني، بستنى ثواني وأكمل"); time.sleep(8 * (attempt + 1)); continue
                if r.status_code >= 500: _note("خدمة جوجل عليها ضغط عالي دلوقتي، بستنى وأعيد المحاولة تلقائياً"); time.sleep(4 * (attempt + 1)); FAIL[model] = time.time() + 20; continue
                FAIL[model] = time.time() + 600; break
        _note("كل النماذج مشغولة لحظياً، بحاول تاني بعد شوية"); time.sleep(8 * (rnd + 1))
    raise LLMError(last)
