import os, sys, base64, subprocess, re, json, time
sys.path.insert(0, ".")
import llm
raw = base64.b64decode(open("testdata/mix.ogg.b64").read())
os.makedirs("/tmp/m", exist_ok=True)
open("/tmp/m/in.ogg", "wb").write(raw)
def mp3(br):
    out = f"/tmp/m/p{br}.mp3"
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-i", "/tmp/m/in.ogg", "-vn", "-ac", "1", "-ar", "16000", "-b:a", f"{br}k", out], capture_output=True)
    return open(out, "rb").read()
AUD = {"ogg-original": ("audio/ogg", raw), "mp3-16k-32kbps(bot today)": ("audio/mpeg", mp3(32)), "mp3-16k-64kbps": ("audio/mpeg", mp3(64))}
OLD = ("فرّغ هذا التسجيل الصوتي حرفيًا كما قيل، بنفس لغة المتكلم (عربي أو إنجليزي أو خليط) وبدون أي تعليق أو شرح أو تلخيص. "
       "ضع علامات الترقيم والفقرات. لو في جزء غير مفهوم اكتب [غير واضح]. أعد النص فقط.")
NEW = open("prompt_new.txt", encoding="utf-8").read().strip()
def stats(t):
    w = t.split()
    lat = len(re.findall(r"[A-Za-z]{2,}", t)); ar = len(re.findall(r"[\u0600-\u06FF]+", t))
    glued = sum(1 for x in w if len(x) > 18)
    return f"chars={len(t)} arabic_words={ar} latin_words={lat} very_long_tokens={glued} paragraphs={len([p for p in t.split(chr(10)) if p.strip()])}"
def run(model, prompt, aud):
    mt, b = AUD[aud]
    parts = [{"text": prompt}, {"inline_data": {"mime_type": mt, "data": base64.b64encode(b).decode()}}]
    for attempt in range(3):
        try:
            r = llm._call(model, parts, None, False, 0.1, 150)
        except Exception as e:
            return f"EXC {e}"
        if r.status_code == 200:
            try: return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]).strip()
            except Exception as e: return f"PARSE {e} {r.text[:200]}"
        if r.status_code in (429, 500, 503): time.sleep(20); continue
        return f"HTTP {r.status_code} {r.text[:200]}"
    return "HTTP retries exhausted"
CASES = [("OLD", OLD, "mp3-16k-32kbps(bot today)", "gemini-flash-lite-latest")]
for m in llm.MODELS:
    for a in AUD:
        CASES.append(("NEW", NEW, a, m))
for tag, pr, a, m in CASES:
    t = run(m, pr, a)
    print(f"\n===== {tag} | model={m} | audio={a}\n{stats(t)}\n{t}\n", flush=True)
    time.sleep(5)
