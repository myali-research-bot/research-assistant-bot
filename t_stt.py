# -*- coding: utf-8 -*-
"""Mocked test: a dedicated speech model is the primary transcription path (no network, no keys).

The bug this covers: transcription used to be a generative model asked to "transcribe", so a silent or unclear
stretch was filled with plausible words. Here the speech model goes first, segments it calls silence or a decoding
loop are dropped, segments it is unsure about are kept and marked [غير واضح], and the words are never rewritten.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import tq

FAILS = []
CHECKS = [0]
def check(ok, msg):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)

def words(t):
    return tq._words(t)

def has_seq(text, phrase):
    """Every word of `phrase` appears in `text`, in order (paragraph breaks and spacing are ignored)."""
    a, b = words(text), words(phrase)
    if not b: return True
    for i in range(len(a) - len(b) + 1):
        if a[i:i + len(b)] == b: return True
    return False


class L:
    """A stand-in for llm.py: records which engine each part went to."""
    def __init__(s, res=None, boom=False, ready=True):
        s.res = res; s.boom = boom; s.ready = ready; s.calls = []
    def stt_ready(s): return s.ready
    def stt_transcribe(s, media, timeout=180, language=None):
        s.calls.append("stt")
        if s.boom: raise RuntimeError("speech provider down")
        return s.res
    def audio_try(s, m, p, media, timeout=150, fc=False):
        s.calls.append("gemini:" + m)
        return "كلام مخترع من نموذج توليدي"
    def text_try(s, m, p, timeout=120, fc=False):
        s.calls.append("text"); return ""
    def audio_fallback(s, media, timeout=150, fc=False):
        s.calls.append("fb"); return None


# about a minute of real Egyptian Arabic lecture speech (word rate of normal speech)
GOOD = ("النهاردة هنتكلم عن الالتهاب اللثوي واسبابه وازاي بنشخصه في العيادة، وبعد كده هنشرح خطة العلاج خطوة بخطوة، "
        "وهنشوف امثلة من الحالات اللي جت العيادة الشهر اللي فات، وكل حالة هنراجع معاها الاشعة والتحاليل، "
        "ومهم جدا انك تركز في تصنيف ٢٠١٨ لانه بييجي في الامتحان كل سنة، وبعده هنشرح العناية المنزلية بالفرشاة والخيط، "
        "والاسبوع الجاي هيبقى عندنا كويز قصير على الجزء ده")
PART = {"bytes": b"x", "file": None, "mime": "audio/ogg", "start": 0.0, "end": 60.0}
SILENT = "بسم الله الرحمن الرحيم"

def seg(t, lp=-0.2, ns=0.01, cr=1.2):
    return {"text": t, "avg_logprob": lp, "no_speech_prob": ns, "compression_ratio": cr}

# 1) a clean part: the speech model answers, no generative model is touched, the words are kept as spoken
res = {"text": GOOD, "model": "whisper-large-v3", "segments": [seg(GOOD)]}
L1 = L(res)
txt, fl, sc, m = tq.transcribe_part(L1, PART, "")
check(words(txt) == words(GOOD), "clean part: words kept exactly as the speech model wrote them")
check(m == "stt:whisper-large-v3", "clean part: engine reported as the speech model")
check("stt" in L1.calls and not any(c.startswith("gemini") for c in L1.calls), "clean part: no generative model called")
check(sc == 0 and not fl, "clean part: no quality flag (fl=%r sc=%r)" % (fl, sc))

# 2) a segment the model itself calls silence: dropped, never kept as words
res2 = {"text": SILENT + " " + GOOD, "model": "whisper-large-v3",
        "segments": [seg(SILENT, lp=-1.6, ns=0.92), seg(GOOD)]}
txt, fl, sc, m = tq.transcribe_part(L(res2), PART, "")
check(not has_seq(txt, SILENT), "silence segment: invented words dropped")
check(has_seq(txt, GOOD), "silence segment: real speech kept")
check(fl.get("silent") == 1, "silence segment: counted in the flags")

# 3) a decoding loop: dropped
res3 = {"text": GOOD + " " + "كلمة " * 12, "model": "whisper-large-v3",
        "segments": [seg(GOOD), seg("كلمة " * 12, cr=3.4)]}
txt, fl, sc, m = tq.transcribe_part(L(res3), PART, "")
check(words(txt).count("كلمة") == 0, "loop segment: repetition dropped")
check(has_seq(txt, GOOD), "loop segment: real speech kept")

# 4) an unsure segment: kept, marked, and flagged (never guessed away)
UNSURE = "الدكتور قال حاجة عن الاسبوع الجاي"
res4 = {"text": GOOD + " " + UNSURE, "model": "whisper-large-v3",
        "segments": [seg(GOOD), seg(UNSURE, lp=-1.4, ns=0.05)]}
txt, fl, sc, m = tq.transcribe_part(L(res4), PART, "")
check(has_seq(txt, UNSURE), "unsure segment: words kept, not deleted")
check(tq.UNCLEAR in txt, "unsure segment: marked with the unclear marker")
check(fl.get("unsure") == 1 and sc >= 1, "unsure segment: reported so the user is warned")

# 5) the speech provider returns nothing: the old route still answers, and the engine says it was not the speech model
L5 = L(None)
txt, fl, sc, m = tq.transcribe_part(L5, PART, "")
check(txt and not str(m).startswith("stt:"), "speech provider empty: falls back, engine not reported as stt")
check(any(c.startswith("gemini") for c in L5.calls), "speech provider empty: fallback really ran")

# 6) the provider raises: no crash, falls back
L6 = L(boom=True)
txt, fl, sc, m = tq.transcribe_part(L6, PART, "")
check(txt and not str(m).startswith("stt:"), "speech provider raises: no crash, falls back")

# 7) no speech provider configured at all: the old route, unchanged
L7 = L(ready=False)
txt, fl, sc, m = tq.transcribe_part(L7, PART, "")
check(txt and "stt" not in L7.calls, "no speech provider: old route used, never a stt call")

# 8) an empty speech answer (a silent clip): no words, and no retry on a guessing model
res8 = {"text": "", "model": "whisper-large-v3", "segments": [{"text": "", "no_speech_prob": 0.99}]}
L8 = L(res8)
txt, fl, sc, m = tq.transcribe_part(L8, PART, "")
check(not str(m).startswith("stt:"), "empty speech answer: never presented as a transcript")

# 9) cleanup keeps every word it was given
check(words(tq.cleanup(GOOD)) == words(GOOD), "cleanup: no word added, removed or reordered")

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
