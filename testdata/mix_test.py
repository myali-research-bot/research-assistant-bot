import sys, re, time
sys.path.insert(0, ".")
import llm, tq
txt = open("testdata/shot.txt", encoding="utf-8").read().strip()
def lat(t): return len(re.findall("[A-Za-z]{2,}", t))
print("BEFORE: words=%d latin_words=%d translit_flag=%s low_latin=%s" % (len(txt.split()), lat(txt), tq.check(txt, 60)[0], tq._low_latin(txt)), flush=True)
for m in tq.MODELS[:2]:
    try:
        out = llm.text_try(m, tq.RELAT_PROMPT.format(t=txt), 120)
    except Exception as e:
        print("MODEL", m, "ERROR", e, flush=True); continue
    ok, ratio, repl = tq.relat_guard(txt, out)
    print("MODEL %s guard_ok=%s violations=%s replaced_runs=%d latin_words_after=%d" % (m, ok, ratio, repl, lat(out)), flush=True)
    print(out, "\n", flush=True)
class L:
    text_try = staticmethod(llm.text_try)
    audio_try = staticmethod(lambda m, p, media, to: txt)
r = tq.transcribe_part(L, {"bytes": b"x", "file": None, "mime": "audio/ogg", "start": 0, "end": 60}, "")
print("FULL PATH (audio stub returns the bad text, real second pass): model=%s score=%s flags=%s latin_words=%d" % (r[3], r[2], r[1], lat(r[0])), flush=True)
