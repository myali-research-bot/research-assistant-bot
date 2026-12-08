"""A recording with no speech in it must be answered as "no speech", never as "the service is busy" and never with
invented text. A real short recording must still come through untouched.
Live path: bot._transcribe_audio (the function the voice handler calls), real tq quality layer, engine stubbed."""
import os, sys, json, types
os.environ.setdefault("TELEGRAM_TOKEN", "123:abc"); os.environ.setdefault("OWNER_ID", "5550669288")
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_TOKEN"] = ""; os.environ["STORE_REPO"] = ""
os.environ["STORE_LOCAL_DIR"] = "/tmp/store_audio"
import shutil; shutil.rmtree("/tmp/store_audio", ignore_errors=True)

FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)

# 0. the engine loop itself: one model hearing nothing is not the whole answer
import importlib.util
os.environ["GROQ_API_KEY"] = "test-key"      # a configured speech provider; the network below is stubbed
_spec = importlib.util.spec_from_file_location("llm_real", os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm.py"))
llm_real = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(llm_real)
CALLED, EMPTY = [], set()
def _fake_post(url, headers=None, data=None, files=None, timeout=None):
    m = (data or {}).get("model"); CALLED.append(m)
    class R:
        status_code = 200
        headers = {}
        def json(self): return {"text": "" if m in EMPTY else "كلام حقيقي من الموديل التاني", "segments": []}
    return R()
class _RQ:
    def __init__(self): self.post = _fake_post; self.get = llm_real.requests.get; self.exceptions = llm_real.requests.exceptions
llm_real.requests = _RQ()
MODELS = llm_real.STT_PROVIDERS[0]["models"]
CALLED.clear(); EMPTY.clear(); EMPTY.update(MODELS)   # every model hears nothing
r = llm_real.stt_transcribe(("audio/ogg", b"\x00" * 100))
ok(bool(r) and r.get("no_speech") and not (r.get("text") or "").strip() and CALLED == MODELS,
   "every configured speech model is asked before the clip is called silent", (CALLED, r))
CALLED.clear(); EMPTY.clear(); EMPTY.add(MODELS[0])
r = llm_real.stt_transcribe(("audio/ogg", b"\x00" * 100))
ok(len(CALLED) >= 2 and bool(r) and bool((r.get("text") or "").strip()) and not r.get("no_speech"),
   "a second engine still writes what the first one heard as silence", (CALLED, r))
CALLED.clear(); EMPTY.clear()

RET = {"text": "", "raise": False, "segs": None}
llm = types.ModuleType("llm")
class LLMError(Exception): pass
class CapacityError(Exception): pass
llm.LLMError = LLMError; llm.CapacityError = CapacityError
llm.ask = lambda *a, **k: "نص"
llm.health = lambda: {}
llm.on_wait = [None]
llm.stt_ready = lambda: True
def _stt(media, timeout=0):
    if RET["raise"]: raise RuntimeError("engine down")
    if RET.get("segs"):
        segs = [{"text": x, "no_speech_prob": 0.0, "avg_logprob": -0.2} for x in RET["segs"]]
        RET["text"] = " ".join(RET["segs"])
    else:
        segs = [{"text": RET["text"], "no_speech_prob": 0.0, "avg_logprob": -0.2}] if RET["text"] else [{"text": "", "no_speech_prob": 0.98}]
    return {"text": RET["text"], "model": "whisper-large", "segments": segs}
llm.stt_transcribe = _stt
llm.audio_try = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no generative engine in this test"))
llm.audio_fallback = lambda *a, **k: None
sys.modules["llm"] = llm
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, store as ST, commerce as C, tq
C._cfg["v"] = None
ST.put("config/commerce.json", C.DEFAULT_CFG); ST.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9; bot._stats_touch = lambda c, *a, **k: None; bot.register_user = lambda m: None
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
bot.sendfile = lambda *a, **k: True
tq.make_parts = lambda raw, mime, wd: ([{"file": None, "bytes": raw, "mime": mime, "start": 0.0, "end": 20.0}], 20.0)   # one 20-second part, no ffmpeg needed
tq.RETRY_WAIT = 0; tq.STRONG_TRIES = 1; tq.MODELS = ["engine-a"]   # no real waiting in a test

def run(text, raise_it=False, dur_note=""):
    RET["text"] = text; RET["raise"] = raise_it
    OUT.clear()
    n = bot._transcribe_audio(660010, b"\x00" * 4000, "audio/ogg")
    return n, [str(k.get("text", "")) for m, k in OUT if k.get("text")]

BUSY = "انشغال الخدمة"
NOSPEECH = "مفيش كلام مسموع"

# 1. the engine hears nothing at all
n, msgs = run("")
ok(not any(BUSY in m for m in msgs), "an empty result is not reported as a busy service", msgs)
ok(any(NOSPEECH in m for m in msgs), "an empty result says there is no speech in the recording", msgs)
ok(n == 0, "nothing is delivered for an empty result", n)

# 2. the engine invents the classic filler line over a 20-second clip
n, msgs = run("شكراً لكم على مشاهدة الفيديو")
ok(not any("شكراً لكم على مشاهدة" in m for m in msgs), "an invented filler line is never delivered as a transcript", msgs)
ok(any(NOSPEECH in m for m in msgs), "an invented filler line is answered as no speech", msgs)
ok(n == 0, "nothing is delivered for an invented filler line", n)

# 3. the same filler in Latin
n, msgs = run("Thanks for watching!")
ok(not any("Thanks for watching" in m for m in msgs), "the Latin filler line is never delivered", msgs)

# 4. a real short recording still comes through, with no no-speech claim
n, msgs = run("تمام يا دكتور، هبعتلك الفصل التاني بكرة الصبح")
ok(n == 1, "a real recording is delivered", (n, msgs))
ok(any("هبعتلك الفصل التاني" in m for m in msgs), "the real text reaches the customer unchanged", msgs)
ok(not any(NOSPEECH in m for m in msgs), "a real recording is not called silent", msgs)

# 5. a real engine failure is still reported as a failure
n, msgs = run("", raise_it=True)
ok(any(BUSY in m for m in msgs), "a real engine failure still says the service is busy", msgs)
ok(not any(NOSPEECH in m for m in msgs), "a real engine failure is not called a silent recording", msgs)

# 6. the engine itself answers "no speech": no generative model may be asked to fill the silence
CALLS = []
def _stt_ns(media, timeout=0):
    return {"text": "", "model": "whisper-large", "segments": [], "no_speech": True}
_real_stt, _real_try = llm.stt_transcribe, llm.audio_try
llm.stt_transcribe = _stt_ns
def _spy(*a, **k): CALLS.append(1); return "كلام متألف"
llm.audio_try = _spy
n, msgs = run("")
llm.stt_transcribe, llm.audio_try = _real_stt, _real_try
ok(not CALLS, "a no-speech answer from the engine never reaches a generative model", CALLS)
ok(any(NOSPEECH in m for m in msgs), "and it is answered as no speech", msgs)
ok(n == 0, "nothing is delivered for a no-speech answer", n)

# every line in the engine-filler list must actually be recognised: no entry may be in the list and unchecked
for _h in sorted(tq._FILLER_TXT):
    fl, sc = tq.check(_h, 30.0)
    ok(bool(fl.get("filler")), "a known engine hallucination is never a transcript: %s" % _h[:26], fl)
# and no entry may be longer than the 8-word ceiling `is_filler` enforces, or it would be ignored in silence
_too_long = [x for x in tq._FILLER_TXT if len(tq._words(x)) > 8]
ok(not _too_long, "no filler line is longer than the 8-word ceiling is_filler enforces", _too_long)
fl, sc = tq.check("السلام عليكم، عايز أعرف سعر البحث", 30.0)
ok(not fl.get("filler"), "real speech is still not called filler", fl)

# the matching is line by line: the filler goes, the real words stay, and only a part with nothing left is silent
_sf = getattr(tq, "strip_filler", lambda t: (t, 0))   # the old tree has no strip: the checks below must fail there, not crash
_kept, _dropped = _sf("الموسيقى الهادئة\nعايز أعرف سعر البحث بكرة")
ok(_dropped == 1 and _kept.strip() == "عايز أعرف سعر البحث بكرة", "a filler line is dropped and the real line stays", (_kept, _dropped))
_kept, _dropped = _sf("الموسيقى الهادئة\nلا تنسوا الاشتراك\nsubscribe to my channel")
ok(_dropped == 3 and not _kept.strip(), "a part of nothing but filler lines has nothing left", (_kept, _dropped))
_kept, _dropped = _sf("الموسيقى الهادئة. الموسيقى الهادئة")
ok(_dropped == 2 and not _kept.strip(), "the same filler repeated in one line is dropped too", (_kept, _dropped))
_kept, _dropped = _sf("الموسيقى الهادئة. عايز أعرف سعر البحث بكرة")
ok(_dropped == 1 and _kept.strip() == "عايز أعرف سعر البحث بكرة", "a caption sentence beside real speech is dropped and the speech stays", (_kept, _dropped))

# and the same through the live path: a caption segment over music never reaches the customer
RET["segs"] = ["الموسيقى الهادئة", "عايز أعرف سعر البحث بكرة الصبح"]
n, msgs = run("")
RET["segs"] = None
ok(not any("الموسيقى الهادئة" in m for m in msgs), "a caption segment is never delivered as the customer's words", msgs)
ok(any("عايز أعرف سعر البحث بكرة الصبح" in m for m in msgs), "the real segment in the same part is still delivered", msgs)
RET["segs"] = ["الموسيقى الهادئة", "لا تنسوا الاشتراك", "subscribe to my channel"]
n, msgs = run("")
RET["segs"] = None
ok(n == 0, "a part of nothing but caption segments delivers nothing", (n, msgs))
ok(any(NOSPEECH in m for m in msgs), "and it is answered as no speech, not as a failure", msgs)

# when the engine answered and every line it wrote was a caption, no generative model may be asked to fill the silence
CALLS.clear()
def _invent(*a, **k): CALLS.append(1); return "كلام محدش قاله"
llm.audio_try = _invent
RET["segs"] = ["الموسيقى الهادئة", "لا تنسوا الاشتراك"]
n, msgs = run("")
RET["segs"] = None
ok(not CALLS, "a caption-only answer from the engine never reaches a generative model", CALLS)
ok(any(NOSPEECH in m for m in msgs), "and it is answered as no speech", msgs)

# the generative path must return the STRIPPED text, not the text it started with
_real_ready = llm.stt_ready
llm.stt_ready = lambda: False
llm.audio_try = lambda *a, **k: "الموسيقى الهادئة\nعايز أعرف سعر البحث بكرة"
n, msgs = run("")
llm.stt_ready = _real_ready
ok(not any("الموسيقى الهادئة" in m for m in msgs), "a generative transcript keeps its caption stripped too", msgs)
ok(any("عايز أعرف سعر البحث بكرة" in m for m in msgs), "and its real line still reaches the customer", msgs)

class _NoSeg:
    def __init__(self, txt, segs=None): self.txt = txt; self.segs = segs
    def stt_ready(self): return True
    def stt_transcribe(self, media, timeout=180, language=None):
        segs = self.segs if self.segs is not None else [{"text": self.txt, "no_speech_prob": 0.0, "avg_logprob": -0.2}]
        return {"text": self.txt, "segments": segs, "provider": "p", "model": "m"}
    def audio_try(self, *a, **k): raise AssertionError("a generative model must not be asked for a real recording")
    def audio_fallback(self, *a, **k): return None
_PART = {"bytes": b"\x00" * 50, "mime": "audio/ogg", "start": 0.0, "end": 30.0}
_t, _f, _s, _m = tq.transcribe_part(_NoSeg("السلام عليكم عندي سؤال عن البحث", []), _PART)
ok("السلام عليكم" in (_t or ""), "words without segment detail are kept, not called silence", (_t, _f))
_t, _f, _s, _m = tq.transcribe_part(_NoSeg("ترجمة نانسي قنقر\nلا تنسوا الاشتراك", []), _PART)
ok(not (_t or "").strip() and bool(_f.get("filler") or _f.get("empty")), "a caption-only answer without segments is still no speech", (_t, _f))
_t, _f, _s, _m = tq.transcribe_part(_NoSeg("", []), _PART)
ok(not (_t or "").strip(), "an empty answer without segments is still no speech", (_t, _f))
_t, _f, _s, _m = tq.transcribe_part(_NoSeg("شكراً لكم على مشاهدة الفيديو\nعايز بحث عن الذكاء الاصطناعي"), _PART)
ok("شكراً لكم" not in (_t or "") and "عايز بحث" in (_t or ""),
   "a caption line inside one segment is dropped and the real words stay", (_t, _f))
_t, _f, _s, _m = tq.transcribe_part(_NoSeg("تمام يا دكتور، هبعتلك الفصل التاني بكرة الصبح"), _PART)
ok("هبعتلك الفصل التاني" in (_t or ""), "real speech in one segment is untouched", (_t, _f))

print()
print("ALL AUDIO NO-SPEECH CHECKS PASSED" if not FAIL else ("FAILED: %d" % len(FAIL)))
sys.exit(1 if FAIL else 0)
