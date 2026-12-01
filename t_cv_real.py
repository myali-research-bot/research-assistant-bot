# -*- coding: utf-8 -*-
"""Real-key CV polish test: colloquial Egyptian input -> structure() with the live Gemini key.
Writes before/after artifacts to testout_cvreal/. Never raises; records throttle as environment."""
import os, sys, json, traceback

os.makedirs("testout_cvreal", exist_ok=True)
OUT = "testout_cvreal"

RAW = {
    "name": "محمد علي احمد",
    "target": "محاسب حديث التخرج",
    "education": "بكالوريوس تجارة جامعة الزقازيق 2026 بتقدير جيد جدا",
    "experience": "اشتغلت سنة تدريب في مكتب محاسبة في الزقازيق وكنت بعمل قيود اليومية وبساعد في الضرايب",
    "skills": "اكسل كويس جدا وبعرف اشتغل على الاكسس وشوية ورد، وبحب الشغل في تيم",
    "languages": "عربي طبعا وانجليزي كويس",
    "courses": "كورس محاسبة مالية من يوديمي وكورس ايكسل متقدم",
    "contact": "القاهرة - 01012345678 - mohamed@example.com",
}

result = {"unpolished": None, "error": None, "notes": []}

with open(os.path.join(OUT, "before.txt"), "w", encoding="utf-8") as f:
    for k, v in RAW.items():
        f.write(f"{k}: {v}\n")

try:
    import modE_cv
    notes = []
    data = modE_cv.structure(dict(RAW), lang="ar", notes=notes)
    result["unpolished"] = bool(data.pop("_unpolished", False))
    result["notes"] = [str(n) for n in notes]
    with open(os.path.join(OUT, "polished.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "after.txt"), "w", encoding="utf-8") as f:
        f.write(modE_cv.format_summary(data, "ar"))
    # groundedness spot-check: every polished fact must trace to raw
    src = "\n".join(str(v) for v in RAW.values())
    leaks = []
    for k in ("experience", "education", "skills", "courses"):
        v = data.get(k) or ""
        if v and not modE_cv.grounded(v, src, 0.35):
            leaks.append(k)
    result["grounding_leaks"] = leaks
except Exception as e:
    result["error"] = f"{type(e).__name__}: {e}"
    with open(os.path.join(OUT, "error.txt"), "w", encoding="utf-8") as f:
        f.write(traceback.format_exc())

with open(os.path.join(OUT, "result.json"), "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=1)
print(json.dumps(result, ensure_ascii=False))
