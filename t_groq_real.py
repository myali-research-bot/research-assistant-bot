import os, json, time, requests, pathlib
import llm
out = pathlib.Path("testout_groq"); out.mkdir(exist_ok=True)
log = []
def L(s): print(s, flush=True); log.append(str(s))
K = os.environ.get("GROQ_API_KEY", "").strip()
H = {"Authorization": f"Bearer {K}"}
L(f"key present: {bool(K)} len={len(K)}")
r = requests.get("https://api.groq.com/openai/v1/models", headers=H, timeout=30)
L(f"models list: {r.status_code}")
try: L("ids: " + ", ".join(sorted(m["id"] for m in r.json()["data"])))
except Exception as e: L(f"list parse fail {e} {r.text[:200]}")
def chat(model, content, **kw):
    body = {"model": model, "messages": [{"role": "user", "content": content}], "temperature": 0.5}
    body.update(kw); t = time.time()
    r = requests.post("https://api.groq.com/openai/v1/chat/completions", headers=H, json=body, timeout=(10, 90))
    rl = {k: v for k, v in r.headers.items() if k.lower().startswith("x-ratelimit") or k.lower() == "retry-after"}
    return r, round(time.time() - t, 1), rl
AR = "اكتب فقرة أكاديمية قصيرة (4 جمل) بالعربية الفصحى عن أثر النوم على التحصيل الدراسي لدى طلاب الجامعة، دون أي ادعاء بإحصاءات."
for m in ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]:
    r, dt, rl = chat(m, AR, reasoning_effort="low")
    L(f"\n== {m} Arabic: {r.status_code} {dt}s {rl}")
    if r.status_code == 200:
        L(r.json()["choices"][0]["message"]["content"]); L("usage: " + json.dumps(r.json().get("usage")))
    else: L(r.text[:300])
    r, dt, rl = chat(m, 'أعد JSON فقط بالشكل {"title": "...", "points": ["...","..."]} عن موضوع: القلق الدراسي.', reasoning_effort="low", response_format={"type": "json_object"})
    L(f"-- {m} native JSON mode: {r.status_code} {dt}s")
    if r.status_code == 200:
        t = r.json()["choices"][0]["message"]["content"]; L(t)
        try: json.loads(t); L("JSON valid")
        except Exception: L("JSON INVALID")
    else: L(r.text[:300])
# large prompt (~12k chars Arabic) vs 8K TPM
big = ("هذه فقرة مرجعية عن التعلم والذاكرة. " * 330) + "\nلخّص ما سبق في جملتين."
r, dt, rl = chat("openai/gpt-oss-120b", big, reasoning_effort="low")
L(f"\n== big prompt {len(big)} chars: {r.status_code} {dt}s {rl}")
L(r.text[:400] if r.status_code != 200 else "usage: " + json.dumps(r.json().get("usage")))
# through llm fallback layer exactly as the bot would use it
llm.KEY = "invalid"
llm.MODELS = []
t = time.time()
res = llm._fallback("اشرح بجملتين ما هو الاقتباس الأكاديمي.", None, False, None, 0.5, 60)
L(f"\n== llm._fallback text: {res!r} via {llm.last_provider[0]} {round(time.time()-t,1)}s")
res = llm._fallback("أعد كائن JSON فيه مفتاح keywords وقيمته قائمة من 3 كلمات عن التعليم.", None, True, None, 0.3, 60)
L(f"== llm._fallback json: {res!r} via {llm.last_provider[0]}")
(out / "groq.log").write_text("\n".join(log), encoding="utf-8")
