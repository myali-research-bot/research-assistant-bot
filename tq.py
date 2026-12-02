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
    """Cut points (seconds) that fall in silences near each target boundary. Never more than `window` away from the ideal point."""
    cuts, prev, k = [], 0.0, 1
    while total - prev > target + window:
        ideal = prev + target
        cands = [(a, b) for a, b in (sil or []) if ideal - window <= (a + b) / 2 <= ideal + window and (a + b) / 2 > prev + 120]
        if cands:
            a, b = max(cands, key=lambda x: (x[1] - x[0]) - abs((x[0] + x[1]) / 2 - ideal) / 400.0)
            cut = (a + b) / 2
        else: cut = ideal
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


def _words(t):
    return re.findall(r"[\u0600-\u06FFA-Za-z0-9]+", t or "")


def check(txt, dur):
    """Honest quality flags for one transcribed part. score 0 = nothing suspicious."""
    t = txt or ""
    fl = {}
    if not t.strip(): return {"empty": 1}, 99
    f = len(_foreign_chars(t))
    if f: fl["foreign"] = f
    u = t.count("[غير واضح]")
    if u >= 2: fl["unclear"] = u
    w = _words(t)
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
    score = (min(tl, 5) * 2 if tl >= 2 else 0) + fl.get("foreign", 0) * 3 + (2 * fl.get("unclear", 0)) + (5 if "loop" in fl else 0) + (3 if "rate" in fl else 0)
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


def transcribe_part(llm, part, ctx="", models=None, timeout=150):
    """Strongest model first. A weaker model is tried only when the result has quality flags, and the cleanest result wins.
    Returns (text, flags, score, model) or (None, {}, 99, None) when every model failed."""
    models = models or MODELS
    raw = part["bytes"]
    if raw is None: raw = open(part["file"], "rb").read()
    dur = part["end"] - part["start"]
    prompt = PROMPT + (CTX.format(ctx=ctx[-400:]) if ctx else "")
    best = (None, {}, 99, None)
    tried = 0
    for mi, m in enumerate(models):
        if tried >= 3: break
        txt = None
        for attempt in range(STRONG_TRIES if mi == 0 else 1):    # the strongest model is retried after a pause before any weaker one is used
            try: txt = llm.audio_try(m, prompt, (part["mime"], raw), timeout); break
            except Exception:
                if mi == 0 and attempt < STRONG_TRIES - 1: time.sleep(RETRY_WAIT)
        if txt is None: continue
        tried += 1
        txt = _strip_repeat(txt, ctx)
        fl, sc = check(txt, dur)          # judged BEFORE cleanup, so removed junk still counts as a warning sign
        txt = cleanup(txt)
        if sc < best[2] or best[0] is None: best = (txt, fl, sc, m)
        if sc == 0: break
    return best
