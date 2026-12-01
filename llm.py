import os, json, time, base64, re, requests
KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODELS = ["gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-flash-latest", "gemini-3.5-flash"]
class LLMError(Exception): pass
def _call(model, parts, system=None, json_mode=False, temperature=0.6):
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": temperature}}
    if system: body["systemInstruction"] = {"parts": [{"text": system}]}
    if json_mode: body["generationConfig"]["responseMimeType"] = "application/json"
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      headers={"x-goog-api-key": KEY}, json=body, timeout=90)
    return r
def ask(prompt, system=None, json_mode=False, media=None, temperature=0.6):
    parts = [{"text": prompt}]
    if media: parts.append({"inline_data": {"mime_type": media[0], "data": base64.b64encode(media[1]).decode()}})
    last = None
    for model in MODELS:
        for attempt in range(3):
            r = _call(model, parts, system, json_mode, temperature)
            if r.status_code == 200:
                try:
                    t = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
                    return json.loads(t) if json_mode else t
                except Exception as e: last = f"parse {e}"; break
            last = f"{model} {r.status_code}"
            if r.status_code == 429: 
                if "per day" in r.text.lower() or "PerDay" in r.text: break
                time.sleep(8 * (attempt + 1)); continue
            if r.status_code >= 500: time.sleep(3); continue
            break
    raise LLMError(last)
