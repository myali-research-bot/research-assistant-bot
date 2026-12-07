"""Smart intent understanding for free text typed outside any step.
One short, fast AI call maps the user's words (any dialect or language) to the REAL menu buttons.
Never raises: any failure returns None and the caller keeps today's behavior (the menu).
Measures its own latency (LAT) so the owner/harness can report real numbers."""
import re, time, threading, requests, llm, router

LAT = []                       # (provider:model, seconds, ok)
_CACHE = {}                    # normalized text -> (ts, result)
_LAST = {}                     # cid -> last call ts
_LOCK = threading.Lock()
MIN_GAP = 4.0                  # seconds between AI calls per user
CACHE_TTL = 600
POPULAR = ["o:convert", "o:sum", "o:trans", "t:research"]
FAST_ORDER = ["groq", "mistral", "openrouter", "cloudflare"]   # fastest free providers first; Gemini is the last quick try

SYS = ("You are the intent router of an Arabic academic-services Telegram bot. The user wrote free text in any dialect "
       "(Egyptian, Gulf, Levantine, Maghrebi, formal Arabic) or any language, instead of tapping a button. "
       "Pick the buttons that match what they want. Reply with JSON only. The 'ask' text must be written in the SAME language and dialect "
       "as the user's message (Egyptian stays Egyptian, Saudi/Gulf stays Gulf, English stays English, any other language stays in that language), "
       "warm, natural and polished, like a helpful person talking, never robotic. If the user wrote dialect, answer in that same dialect, "
       "not in formal Modern Standard Arabic. Never mix English words into an Arabic sentence or Arabic into an English one.")


_CTX = {}                      # cid -> [(ts, "user"|"bot", text)] last few turns, memory only
CTX_TTL = 600
def note(cid, role, text):
    """Remember the last few turns (in memory) so a short reply is read as an answer to what was just said."""
    try:
        t = (text or "").strip()
        if not t: return
        with _LOCK:
            L = _CTX.setdefault(cid, []); L.append((time.time(), role, t[:500])); del L[:-6]
            if len(_CTX) > 3000: _CTX.clear()
    except Exception: pass
def _recent(cid):
    now = time.time()
    with _LOCK: L = [x for x in _CTX.get(cid, []) if now - x[0] < CTX_TTL]
    return L
def last_bot(cid):
    for ts, role, t in reversed(_recent(cid)):
        if role == "bot": return t
    return ""
def _norm(t):
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u0600-\u06FF ]", " ", (t or "").lower())).strip()


def gate(text, has_media=False):
    """True only for plain short free text. Cheap local checks, no AI."""
    t = (text or "").strip()
    if has_media or not t or t.startswith("/"): return False
    if not 2 <= len(t) <= 400: return False
    if not re.search(r"[\w\u0600-\u06FF]", t): return False
    if re.fullmatch(r"[\d\s.,+\-]+", t): return False     # numbers only
    return True


def _quick_call(prompt, timeout=7):
    """One quick try per provider in FAST_ORDER, then one quick Gemini try. Returns parsed JSON or None."""
    order = [p for p in sorted(llm.PROVIDERS, key=lambda p: FAST_ORDER.index(p["name"]) if p["name"] in FAST_ORDER else 99)
             if llm._provider_key(p) and router.allowed(p["name"])]
    for p in order:
        model = p["models"][-1] if p["name"] == "groq" else p["models"][0]
        if llm.PFAIL.get((p["name"], model), 0) > time.time(): continue
        body = {"model": model, "temperature": 0.1, "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": prompt}]}
        body.update({k: v for k, v in p.get("extra", {}).items() if k != "max_completion_tokens"})
        body["max_tokens"] = 400
        t0 = time.time()
        try:
            r = requests.post(llm._provider_url(p), headers={"Authorization": "Bearer " + llm._provider_key(p)}, json=body, timeout=(4, timeout))
            if r.status_code == 200:
                out = llm._json_loose(r.json()["choices"][0]["message"]["content"] or "")
                router.rec(p["name"], model, "intent", round(time.time() - t0, 2), True, kind="primary")
                LAT.append((p["name"] + ":" + model, round(time.time() - t0, 2), True))
                if isinstance(out, dict): return out
            else:
                router.rec(p["name"], model, "intent", round(time.time() - t0, 2), False, err=r.status_code, kind="primary")
                LAT.append((p["name"] + ":" + model, round(time.time() - t0, 2), False))
                if r.status_code == 429 or r.status_code >= 500: llm.PFAIL[(p["name"], model)] = time.time() + 60
                else: llm.PFAIL[(p["name"], model)] = time.time() + 900   # 400/401/402/403/404: bad key, no plan or retired model
        except Exception:
            router.rec(p["name"], model, "intent", round(time.time() - t0, 2), False, err="network", kind="primary")
            LAT.append((p["name"] + ":" + model, round(time.time() - t0, 2), False))
    t0 = time.time()
    try:
        r = llm._call(llm.MODELS[0], [{"text": prompt}], SYS, True, 0.1, timeout)
        if r.status_code == 200:
            import json
            t = "".join(x.get("text", "") for x in r.json()["candidates"][0]["content"]["parts"])
            router.rec("gemini", llm.MODELS[0], "intent", round(time.time() - t0, 2), True, kind="primary")
            LAT.append(("gemini:" + llm.MODELS[0], round(time.time() - t0, 2), True))
            o = json.loads(t)
            if isinstance(o, dict): return o
    except Exception:
        router.rec("gemini", llm.MODELS[0], "intent", round(time.time() - t0, 2), False, err="fail", kind="primary")
        LAT.append(("gemini", round(time.time() - t0, 2), False))
    return None


def route(cid, text, catalog):
    """catalog: list of (label, callback_data). Returns {"buttons": [(label, cb)], "text": str} or None.
    Only callback ids that exist in the catalog can come back (a hallucinated id is dropped)."""
    try:
        key = _norm(text) + "|" + str(len(catalog))   # catalog size: a per-user pseudo-button (va:again) must not share a cached answer
        now = time.time()
        with _LOCK:
            hit = _CACHE.get(key) if not _CTX.get(cid) else None
            if hit and now - hit[0] < CACHE_TTL: return hit[1]
            if now - _LAST.get(cid, 0) < MIN_GAP: return None
            _LAST[cid] = now
        valid = {cb: lab for lab, cb in catalog}
        lines = "\n".join("%s = %s" % (cb, re.sub(r"[^\w\u0600-\u06FF ]", "", lab).strip()) for lab, cb in catalog)
        rec = _recent(cid)
        conv = ("Recent conversation (oldest first, the user's new text comes after it):\n" + "\n".join("%s: %s" % ("USER" if r == "user" else "BOT", t[:300]) for _ts, r, t in rec[-5:]) + "\n\n") if rec else ""
        prompt = ("Buttons (id = label):\n" + lines + "\n\n" + conv + "User text:\n" + text.strip()[:400] +
                  '\n\nReturn JSON: {"intent":"match|ambiguous|unclear|chat|unavailable|clarify|answer","best":[up to 3 button ids, best first],'
                  '"ask":"one or two short warm sentences in the user\'s own language and dialect (at most 25 words)"}. '
                  'Use "match" when one button clearly fits: say what you understood and invite them to tap it. '
                  'Use "ambiguous" with 2 or 3 ids when several fit: ask which one they mean. '
                  'Use "chat" for greetings, thanks or small talk: reply naturally and invite them to say what they need, best may list the 2 or 3 most popular buttons. '
                  'Use "unclear" when you cannot tell: ask one friendly clarifying question and put the 2 or 3 most likely buttons in best. '
                  'Use "unavailable" only when they clearly want something none of the buttons offers: say kindly, in the user\'s own dialect (never formal Arabic when they wrote dialect), that it is not there yet and the team will add it, best may be empty. '
                  'Short replies are answers to the conversation above, not new requests: a university, faculty, topic, page count or name right after a request or a question from the BOT is "answer" (put the button of the service they were doing in best, and say in one warm line that you got it). '
                  'Use "clarify" when the user asks what the previous BOT message means, why, or how ("يعني ايه", "مش فاهم", "what do you mean"): put NOTHING in best and in "ask" explain the previous BOT message in very simple words in the user\'s dialect (at most 60 words). '
                  'A button with id "va:again", when present in the list, means the user already received a research and wants one more clearly different version of it on the same topic (another copy, another name): pick it for exactly that kind of request. '
                  'Always fill "ask".')
        j = _quick_call(prompt)
        router.count("intent", "served" if j else "failed")   # the owner screen and the cost plan read this split
        if not j: return None
        ids = [b for b in (j.get("best") or []) if isinstance(b, str) and b in valid][:3]
        ask = str(j.get("ask") or "").strip()[:(420 if str(j.get("intent") or "") == "clarify" else 200)]
        kw = keyword_ids(text, valid)
        if kw: ids = list(dict.fromkeys(kw[:2] + ids))[:3]       # a clear keyword always gets its button, first
        if not ids and str(j.get("intent") or "") in ("unclear", "chat"): ids = [b for b in POPULAR if b in valid][:3]
        res = {"intent": str(j.get("intent") or ""), "buttons": [(valid[b], b) for b in ids], "text": ask}
        with _LOCK:
            if rec or res["intent"] in ("clarify", "answer"): pass      # depends on the conversation: never cached
            else: _CACHE[key] = (time.time(), res)
            if len(_CACHE) > 500: _CACHE.clear()
        return res
    except Exception:
        return None


_KW = [("va:again", ("نفس الموضوع", "نفس البحث", "نسخة تانية", "نسخه تانيه", "نسخة ثانية", "نسخه ثانيه", "تاني بنفس", "واحد تاني بنفس", "same topic", "another version", "another copy")),
       ("o:convert", ("حول", "تحويل", "convert", "pdf", "بي دي اف", "وورد", "word")), ("o:sum", ("لخص", "تلخيص", "summar")),
       ("o:trans", ("ترجم", "ترجمة", "translat")), ("o:grammar", ("تدقيق", "املا", "اخطاء", "grammar", "spelling")),
       ("o:cv", ("سيرة", "سيفي", "cv", "resume", "resum")), ("o:pptx", ("بوربوينت", "عرض", "powerpoint", "slides", "ppt")),
       ("o:quiz", ("اسئلة", "أسئلة", "quiz", "مذاكر")), ("o:sim", ("تشابه", "سرقة", "plagiar", "similar")),
       ("o:cite", ("مراجع", "توثيق", "cite", "apa", "reference")), ("o:format", ("نسق", "تنسيق", "هوامش", "format")), ("o:rewrite", ("صياغة", "rewrite", "paraphras")),
       ("o:transcribe", ("تفريغ", "فرغ", "transcri")), ("o:history", ("سجل", "شغلي", "history", "اعمالي", "أعمالي")), ("t:research", ("بحث", "research", "paper")), ("cm:prices", ("سعر", "اسعار", "price", "cost"))]


def keyword_ids(text, valid):
    t = (text or "").lower()
    return [cb for cb, kws in _KW if cb in valid and any(k in t for k in kws)]


def local_guess(text, catalog):
    """No-AI fallback: keyword match against the real buttons; always returns something useful, never None."""
    valid = {cb: lab for lab, cb in catalog}
    t = (text or "").lower(); ids = []
    if re.search(r"(يعني\s*(اي|ايه|إيه|أيه)|مش\s*فاهم|ايه\s*ده|إيه\s*ده|اشرح|what do you mean|i don.?t understand|explain)", t):
        return {"intent": "clarify", "buttons": [], "text": ""}
    for cb, kws in _KW:
        if cb in valid and any(k in t for k in kws): ids.append(cb)
    if not ids: ids = [b for b in POPULAR if b in valid]
    ar = bool(re.search(r"[\u0600-\u06FF]", t))
    msg = ("أكيد، قولّي تقصد أنهي واحدة من دول وأنا أبدأ معاك فوراً 👇" if ar else "Sure, tell me which of these you mean and I will start right away 👇")
    return {"intent": "local", "buttons": [(valid[b], b) for b in ids[:3]], "text": msg}
