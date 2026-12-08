"""Transcription quality layer: silence-aware cutting, strongest-model-first, context between parts, honest quality checks, safe cleanup."""
import os, re, subprocess, shutil, difflib, time

PROMPT = ("Transcribe this audio exactly as spoken, word for word, with no comments, explanation or summary. "
          "The speaker may mix Arabic and English in the same sentence. Write Arabic speech in Arabic script. "
          "Write every English word, term, name, acronym, brand and number that is spoken in English in Latin letters exactly as spoken "
          "(for example: machine learning, regression, SPSS, p-value). Never transliterate English words into Arabic letters and never translate them. "
          "Keep the speaker's own wording and dialect, and do not invent or merge words. Put a space between all words. "
          "Add punctuation and split the text into short clear paragraphs. "
          "If a part is not understandable write [غير واضح] and do not guess. Return the transcript only.")
CTX = ("\n\nThe previous part of the same recording ended with the text between the markers. Use it only to keep names, spelling and terms consistent. "
       "Do not repeat it and do not transcribe it again.\n<<<\n{ctx}\n>>>")
MODELS = ["gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest"]
PART_SECONDS = 480          # target length of one part
WINDOW = 90                 # search +- this many seconds around the target for a silence to cut in
MIN_PART = 120              # no part shorter than this: a short part gives the model no context to work with
TAIL = 60                   # the last part is never shorter than this: a few seconds of tail is noise, not a part
WIDE = 3                    # the cut search widens to +-WIDE*WINDOW, then to one more target, before it gives up
SINGLE_MAX_BYTES = 14 * 1048576
RETRY_WAIT = 25            # seconds to wait before retrying the strongest model after a busy/failed answer
STRONG_TRIES = 3
# English words written in Arabic letters (the old bug): -tion endings and common lecture terms
_TRANSLIT = re.compile(r"\S*(?:يشن|ايشن|اشن|ميجر|ستايز|سايز|سمول|إكس|اكس)\S*")

_FOREIGN = [(0x0370, 0x03FF), (0x0400, 0x04FF), (0x0590, 0x05FF), (0x0900, 0x097F), (0x0E00, 0x0E7F), (0x1100, 0x11FF),
            (0x3040, 0x30FF), (0x3130, 0x318F), (0x4E00, 0x9FFF), (0xAC00, 0xD7AF)]


def _foreign_chars(t):
    return [c for c in t if any(a <= ord(c) <= b for a, b in _FOREIGN)]


def ffmpeg_exe():
    w = shutil.which("ffmpeg")
    if w: return w
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception: return None


def silences(src, ff, timeout=1500):
    """[(start, end)] of silent stretches and the total duration in seconds, from one ffmpeg pass. (None, 0) when ffmpeg failed."""
    r = subprocess.run([ff, "-nostdin", "-i", src, "-vn", "-af", "silencedetect=noise=-32dB:d=0.35", "-f", "null", "-"],
                       capture_output=True, timeout=timeout)
    err = (r.stderr or b"").decode("utf-8", "ignore")
    if r.returncode != 0: return None, 0
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    sil = [(max(0.0, a), b) for a, b in zip(starts, ends)]
    tot = 0.0
    m = None
    for mm in re.finditer(r"time=(\d+):(\d+):([\d.]+)", err): m = mm
    if m: tot = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return sil, tot


def plan_cuts(sil, total, target=PART_SECONDS, window=WINDOW):
    """Cut points (seconds), each inside a detected silence whenever the recording has one near the boundary.
    A cut that lands in speech splits a word in two: each side then hears half a word, and the speech model writes a
    word nobody said. So the search widens in two steps (to +-WIDE*window, then to one more target ahead) and accepts a
    longer part before it cuts through speech. Only audio where no silence was detected at all is cut at the ideal
    point, and that is the same cut the old code made."""
    sil = [(a, b) for a, b in (sil or []) if b > a]
    cuts, prev, k = [], 0.0, 1
    while total - prev > target + window:
        ideal = prev + target
        lo, hi = prev + MIN_PART, total - TAIL
        cut = None
        for reach in (window * WIDE, target):
            cands = [(a, b) for a, b in sil if lo <= (a + b) / 2.0 <= min(hi, ideal + reach) and (a + b) / 2.0 >= ideal - reach]
            if cands:
                a, b = max(cands, key=lambda x: (x[1] - x[0]) - abs((x[0] + x[1]) / 2.0 - ideal) / 400.0)
                cut = (a + b) / 2.0
                break
        if cut is None: cut = min(max(ideal, lo), hi)
        cuts.append(round(cut, 2)); prev = cut; k += 1
        if k > 200: break
    return cuts


def make_parts(raw, mime, wd):
    """List of {"file", "bytes", "mime", "start", "end"} and total seconds; None when the audio cannot be prepared (no ffmpeg / bad file)."""
    ff = ffmpeg_exe()
    if not ff: return None
    ext = {"audio/mp4": ".m4a", "audio/mpeg": ".mp3", "audio/ogg": ".ogg", "audio/x-m4a": ".m4a", "audio/wav": ".wav"}.get(mime, ".bin")
    src = os.path.join(wd, "in" + ext); open(src, "wb").write(raw)
    sil, tot = silences(src, ff)
    if sil is None or tot <= 0: return None
    if tot <= PART_SECONDS + WINDOW and len(raw) <= SINGLE_MAX_BYTES and mime.startswith("audio/") and ext != ".bin":
        return [{"file": None, "bytes": raw, "mime": mime, "start": 0.0, "end": tot}], tot   # short: send the ORIGINAL audio, no re-encoding
    cuts = plan_cuts(sil, tot)
    bounds = [0.0] + cuts + [tot]
    parts = []
    for i in range(len(bounds) - 1):
        a, b = bounds[i], bounds[i + 1]
        out = os.path.join(wd, f"p_{i:03d}.mp3")
        r = subprocess.run([ff, "-nostdin", "-y", "-ss", f"{a:.2f}", "-to", f"{b:.2f}", "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", out],
                           capture_output=True, timeout=600)
        if r.returncode != 0 or not os.path.exists(out) or os.path.getsize(out) < 1000: return None
        parts.append({"file": out, "bytes": None, "mime": "audio/mpeg", "start": a, "end": b})
    return parts, tot


def mmss(sec):
    """A timestamp a person can cut an audio file at: 3:20:05, or 20:05 under an hour."""
    s = max(0, int(round(float(sec or 0))))
    h, r = divmod(s, 3600)
    m, s2 = divmod(r, 60)
    return ("%d:%02d:%02d" % (h, m, s2)) if h else ("%d:%02d" % (m, s2))


def cap_parts(parts, cap=30):
    """(kept, resume_at, dropped_seconds) for a recording longer than the free tier covers.

    The parts are cut at silences, so they are not all the target length: the time actually kept has to come from the
    last part that is kept, never from cap * target. resume_at is the second the user should cut the file at to send the
    rest, and it is None when nothing was dropped."""
    parts = list(parts or [])
    if len(parts) <= cap: return parts, None, 0.0
    kept = parts[:cap]
    resume = float(kept[-1].get("end") or 0.0)
    dropped = max(0.0, float(parts[-1].get("end") or 0.0) - resume)
    return kept, resume, dropped


def cap_notice(total, resume_at, dropped):
    """The one honest line for a recording longer than the free tier covers: the real time kept, and where to cut."""
    return ("⏳ التسجيل طويل جدًا (حوالي %d دقيقة). الخدمة المجانية بتغطي لحد %s منه بس، والباقي حوالي %d دقيقة. "
            "اقطع التسجيل من %s وابعتهولي لوحده وأكمّل من هناك."
            % (max(1, int(round((total or 0) / 60.0))), mmss(resume_at),
               max(1, int(round((dropped or 0) / 60.0))), mmss(resume_at)))


def _words(t):
    return re.findall(r"[\u0600-\u06FFA-Za-z0-9]+", t or "")


_FILLER_TXT = {
    "شكرا لكم على مشاهدة الفيديو", "شكرا على المشاهدة", "شكرا للمشاهدة", "شكرا لمشاهدة الفيديو", "شكرا لكم",
    "اشتركوا في القناة", "لا تنسوا الاشتراك في القناة", "اشترك في القناة", "الموسيقى", "موسيقى",
    "thanks for watching", "thank you for watching", "subscribe to the channel", "please subscribe",
    "字幕", "ご視聴ありがとうございました", "ありがとうございました",
    # the same lines in the Arabic and English shapes the speech models actually produce on music and noise
    "ترجمة نانسي قنقر", "الترجمة نانسي قنقر", "ترجمة نانسي", "نانسي قنقر", "ترجمة: نانسي قنقر",
    "لا تنسوا الاشتراك", "لا تنسى الاشتراك في القناة", "لا تنسوا الاشتراك في القناة",
    "أهلاً بكم في قناتي", "مرحباً بكم في قناتي", "الموسيقى الهادئة", "موسيقى هادئة", "لايك واشتراك",
    "subscribe to my channel", "like and subscribe", "thanks for watching subscribe",
}
def _norm_filler(t):
    s = (t or "").strip().lower()
    s = re.sub(r"[\u064B-\u0652\u0670\u0640]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"[^\w\u0600-\u06FF ]+", " ", s)
    return " ".join(s.split())
_FILLER_NORM = {_norm_filler(x) for x in _FILLER_TXT}
def is_filler(t):
    """The whole text is one of the lines speech engines write when there is no speech in the audio. Never a transcript."""
    n = _norm_filler(t)
    if not n or len(n.split()) > 8: return False
    return n in _FILLER_NORM
def strip_filler(t):
    """Drop what an engine writes over music or noise and keep the rest, sentence by sentence: a caption sentence is
    removed even when real speech sits beside it in the same line, and everything else is left as it came.
    Returns (kept_text, dropped_units)."""
    kept, dropped = [], 0
    for ln in (t or "").split("\n"):
        s = ln.strip()
        if not s: kept.append(ln); continue
        segs = [x for x in re.split(r"(?<=[.!?\u061F\u2026])\s+", s) if x.strip()]
        keep = [x for x in segs if not is_filler(x)]
        dropped += len(segs) - len(keep)
        if keep: kept.append(" ".join(keep))
    return "\n".join(kept), dropped
def check(txt, dur):
    """Honest quality flags for one transcribed part. score 0 = nothing suspicious."""
    t = txt or ""
    fl = {}
    if not t.strip(): return {"empty": 1}, 99
    if is_filler(t): return {"filler": 1}, 99
    f = len(_foreign_chars(t))
    if f: fl["foreign"] = f
    u = t.count("[غير واضح]")
    if u >= 2: fl["unclear"] = u
    w = _words(t)
    if dur and dur >= 12 and len(w) <= 2: fl["sparse"] = len(w)     # a long clip with one or two words: usually engine filler
    if dur and dur >= 25:
        wps = len(w) / dur
        if wps < 0.5 or wps > 7: fl["rate"] = round(wps, 2)
    if len(w) >= 12:
        for n in (1, 3):
            grams = [" ".join(w[i:i + n]) for i in range(len(w) - n + 1)]
            run = best = 1
            for i in range(n, len(grams)):
                if grams[i] == grams[i - n]: run += 1; best = max(best, run)
                else: run = 1
            if (n == 1 and best >= 7) or (n == 3 and best >= 8): fl["loop"] = best
    tl = len(_TRANSLIT.findall(t))
    if tl >= 2: fl["translit"] = tl
    score = (min(tl, 5) * 2 if tl >= 2 else 0) + fl.get("foreign", 0) * 3 + (2 * fl.get("unclear", 0)) + (5 if "loop" in fl else 0) + (3 if "rate" in fl else 0) + (2 if "sparse" in fl else 0)
    return fl, score


def cleanup(txt):
    """Rule-based and content-preserving: drop foreign-script characters, collapse loops, fix spacing, build paragraphs."""
    t = txt or ""
    t = "".join(c for c in t if not any(a <= ord(c) <= b for a, b in _FOREIGN))
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r"[ \t]+([،,.؟?!:؛])", r"\1", t)
    w = t.split(" ")
    out = []
    for x in w:   # a word repeated more than 3 times in a row is a decoding loop
        if len(out) >= 3 and x and out[-1] == x and out[-2] == x and out[-3] == x: continue
        out.append(x)
    t = " ".join(out).strip()
    if len(t) > 350 and "\n" not in t:
        sents = re.split(r"(?<=[.؟?!])\s+", t)
        if len(sents) >= 4:
            paras, cur = [], []
            for s_ in sents:
                cur.append(s_)
                if len(" ".join(cur)) > 260: paras.append(" ".join(cur)); cur = []
            if cur: paras.append(" ".join(cur))
            t = "\n\n".join(paras)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t


def _strip_repeat(txt, ctx):
    """If the model re-transcribed the context at the start, cut it off."""
    if not ctx or not txt: return txt
    cw, tw = _words(ctx)[-25:], _words(txt)
    if len(cw) < 6 or len(tw) < 6: return txt
    head = tw[:len(cw) + 5]
    if difflib.SequenceMatcher(None, cw, head).ratio() < 0.6: return txt
    m = difflib.SequenceMatcher(None, cw, tw[:len(cw) + 15]).find_longest_match(0, len(cw), 0, min(len(tw), len(cw) + 15))
    cut = m.b + m.size
    toks = list(re.finditer(r"\S+", txt))
    if cut >= len(toks): return txt
    return txt[toks[cut].start():] if cut > 0 else txt


UNCLEAR = "[غير واضح]"
NO_SPEECH = 0.6          # the model's own probability that a segment is silence
LOW_LOGPROB = -0.8       # below this the words are a guess: keep them, mark the segment
BAD_COMPRESSION = 2.4    # a decoding loop


def stt_text(res, dur=0.0):
    """(text, flags, score) from a real speech-to-text answer. Segments the model itself calls silence or a decoding
    loop are dropped (never kept as words), and segments it is unsure about are kept and marked, never rewritten or
    guessed. The words themselves are never changed: no model touches this text."""
    segs = res.get("segments") or []
    keep, dropped, unsure = [], 0, 0
    for s in segs:
        if not isinstance(s, dict): continue
        t = (s.get("text") or "").strip()
        if not t: continue
        ns, cr, lp = s.get("no_speech_prob"), s.get("compression_ratio"), s.get("avg_logprob")
        if (isinstance(ns, (int, float)) and ns >= NO_SPEECH) or (isinstance(cr, (int, float)) and cr >= BAD_COMPRESSION):
            dropped += 1; continue
        if is_filler(t):
            dropped += 1; continue     # a caption line the engine wrote over music, not something the speaker said
        if isinstance(lp, (int, float)) and lp <= LOW_LOGPROB:
            unsure += 1
            if UNCLEAR not in t: t = (t + " " + UNCLEAR).strip()
        keep.append(t)
    txt = " ".join(keep).strip()
    if txt:
        # a caption line the engine wrote over the music can sit inside one segment next to real words: drop that line
        # and keep the rest, exactly as the generative branch does
        _kept, _d2 = strip_filler(txt)
        if _d2:
            dropped += _d2
            txt = _kept.strip()
    if not txt and not dropped:
        # a provider that answered with words but no segment detail (some return only {"text"}) still transcribed the
        # clip: keep its words, minus any caption line, instead of calling a real recording silent
        _kept, _d = strip_filler((res.get("text") or "").strip())
        if _kept.strip(): txt = _kept.strip()
    fl = {}
    if dropped: fl["silent"] = dropped
    if unsure: fl["unsure"] = unsure
    return txt, fl, min(unsure, 9)


def transcribe_part(llm, part, ctx="", models=None, timeout=150):
    """Strongest model first. A weaker model is tried only when the result has quality flags, and the cleanest result wins.
    Returns (text, flags, score, model) or (None, {}, 99, None) when every model failed."""
    models = models or MODELS
    raw = part["bytes"]
    if raw is None: raw = open(part["file"], "rb").read()
    dur = part["end"] - part["start"]
    prompt = PROMPT + (CTX.format(ctx=ctx[-400:]) if ctx else "")
    stt_answered, stt_model = False, ""
    # A dedicated speech model first: it writes what it hears and never fills a gap with a guess.
    if hasattr(llm, "stt_transcribe") and getattr(llm, "stt_ready", lambda: False)():
        try: res = llm.stt_transcribe((part["mime"], raw), timeout=timeout)
        except Exception: res = None
        if res: stt_answered, stt_model = True, str(res.get("model") or "")
        if res and res.get("no_speech"):
            # the speech engine answered and heard no words: say so, never ask a generative model to fill the silence
            return "", {"empty": 1}, 99, "stt:" + stt_model
        if res and (res.get("text") or "").strip():
            txt, fl, sc = stt_text(res, dur)
            if not txt.strip():
                # the engine answered and every line it wrote was its music/noise caption: that is no speech, and a
                # generative model must never be asked to fill it
                return "", ({"filler": 1} if fl.get("silent") else {"empty": 1}), 99, "stt:" + stt_model
            if txt:
                fl2, sc2 = check(txt, dur)
                for k, v in fl2.items(): fl.setdefault(k, v)
                if fl.get("unsure") or fl.get("silent"): sc2 = max(sc2, fl.get("unsure") or 0, 1)
                return cleanup(txt), fl, sc2, "stt:" + str(res.get("model") or "")
    best = (None, {}, 99, None)
    tried = 0
    for mi, m in enumerate(models):
        if tried >= 3: break
        txt = None
        for attempt in range(STRONG_TRIES if mi == 0 else 1):    # the strongest model is retried after a pause before any weaker one is used
            try: txt = llm.audio_try(m, prompt, (part["mime"], raw), timeout, fc=True); break
            except Exception:
                if mi == 0 and attempt < STRONG_TRIES - 1: time.sleep(RETRY_WAIT)
        if txt is None: continue
        tried += 1
        txt = _strip_repeat(txt, ctx)
        fl, sc = check(txt, dur)          # judged BEFORE cleanup, so removed junk still counts as a warning sign
        txt = cleanup(txt)
        if sc < best[2] or best[0] is None: best = (txt, fl, sc, m)
        if sc == 0: break
    if best[0] is None and hasattr(llm, "audio_fallback"):    # every main audio model failed: try the free speech-to-text providers
        try: ftxt = llm.audio_fallback((part["mime"], raw), timeout, fc=True)
        except Exception: ftxt = None
        if ftxt:
            ftxt = _strip_repeat(ftxt, ctx); fl, sc = check(ftxt, dur); best = (cleanup(ftxt), fl, sc, "fallback")
    txt, fl, sc, m = best
    if txt:
        _kept, _dropped = strip_filler(txt)
        if _dropped:
            if not _kept.strip(): return "", {"filler": 1}, 99, m     # nothing but engine filler: no speech to hand over
            txt = _kept
            fl, sc = check(txt, dur)
            best = (txt, fl, sc, m)     # what is returned below is `best`: it has to carry the stripped text
    if not txt and stt_answered:
        # the speech engine answered and had nothing to write: that is a recording with no speech, not a broken service
        return "", {"empty": 1}, 99, "stt:" + stt_model
    if txt and ("translit" in fl or _low_latin(txt)):
        new, repl = relatinize(llm, txt)
        if new:
            fl2, sc2 = check(new, dur)
            fl2["relatinized"] = repl
            best = (new, fl2, sc2, m)
    return best

RELAT_PROMPT = ("The text below is a transcript of Egyptian Arabic speech from a university lecture. Some English words and terms were wrongly written in Arabic letters. "
                "Rewrite the text and change ONLY those words: write each of them in Latin letters with its correct English spelling (a clear English word or term only). "
                "Do not change, add, remove, translate or reorder any other word. Keep the punctuation, the line breaks and the paragraphs exactly. "
                "If you are not sure which English word it was, leave that word exactly as it is. Return only the text.\n\n<<<\n{t}\n>>>")
_LAT = re.compile(r"[A-Za-z]")
_ARB = re.compile(r"[\u0600-\u06FF]")


def _low_latin(t):
    """Mostly-Arabic text with almost no Latin words: English terms may be hiding in Arabic letters (the check can not list them all)."""
    w = t.split()
    return len(w) >= 40 and sum(1 for x in w if _LAT.search(x)) / len(w) < 0.08


_AR_RUN = re.compile(r"[\u0600-\u06FF]+")
_PUNCT = "،,.؟?!:؛;\"'\u2019\u2018\u201c\u201d()[]{}«»…-\u2013\u2014"
VIOL_MAX = 2          # words a rewrite may still change outside an English term: two is drift, three is a rewrite


def _toks(t):
    """Tokens with the punctuation around them stripped, so adding a comma is not counted as changing a word."""
    return [x.strip(_PUNCT) for x in (t or "").split() if x.strip(_PUNCT)]


_AR_PREFIX = {"ب", "و", "ف", "ل", "ك", "ال", "بال", "وال", "فال", "كال", "لل", "بل", "ول"}
_TATWEEL = "\u0640" + "".join(chr(c) for c in range(0x064B, 0x0653))


def _ar_cores(toks):
    """How many times each Arabic word appears. The rewrite may remove these (an English term becomes Latin) but it may
    never add one or repeat one: that is a reworded transcript, not a transliteration. A particle glued to a Latin term
    ("بالـ harmonics") is not a new word, so a known one or two part prefix on a mixed token is not counted."""
    out = {}
    for x in toks:
        for m in _AR_RUN.finditer(x or ""):
            w = m.group(0)
            if w.strip(_TATWEEL) in _AR_PREFIX: continue      # a particle glued to a Latin term is not a new word
            out[w] = out.get(w, 0) + 1
    return out


def relat_guard(old, new):
    """Accept the rewrite only if it changed nothing except turning short runs of Arabic-letter words into Latin words.
    Returns (ok, violations_ratio, replaced_count). The old rule allowed a violation ratio of 10%, which on a 300-word
    part let thirty words be reworded and still called the same transcript. The cap is absolute now (VIOL_MAX words,
    whatever the part length), and no Arabic word may appear that the transcript did not have."""
    a, b = _toks(old), _toks(new)
    if not a or not b: return False, 1.0, 0
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    viol = repl = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal": continue
        o, n = a[i1:i2], b[j1:j2]
        if tag == "replace" and 1 <= len(o) <= 3 and 1 <= len(n) <= 4 and any(_LAT.search(x) for x in n) and sum(1 for x in n if _ARB.search(x)) <= 2:
            repl += 1
        else: viol += max(len(o), len(n))
    ratio = viol / max(1, len(a))
    ca, cb = _ar_cores(a), _ar_cores(b)
    added = {w: cb[w] - ca.get(w, 0) for w in cb if cb[w] > ca.get(w, 0)}
    return (viol <= VIOL_MAX and not added and _foreign_chars(new) == [] and repl > 0), round(ratio, 3), repl


def relatinize(llm, txt, models=None, timeout=120):
    """Second pass for a part that still has English in Arabic letters. Text only, strongest model, guarded. Returns (new_text, replaced) or (None, 0)."""
    if not txt or len(txt) > 14000: return None, 0
    for m in (models or MODELS)[:2]:
        for attempt in range(2):
            try: out = llm.text_try(m, RELAT_PROMPT.format(t=txt), timeout, fc=True)
            except Exception:
                time.sleep(RETRY_WAIT); continue
            ok, ratio, repl = relat_guard(txt, out or "")
            if ok: return out.strip(), repl
            break
    return None, 0
