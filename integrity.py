# -*- coding: utf-8 -*-
"""Source integrity + originality guard for generated research text.

What it measures (honestly): word n-gram overlap between the generated text and the abstracts of the sources we
retrieved, citation <-> reference-list consistency, and (best effort, model judged) whether a cited claim is supported
by the cited source's abstract. It cannot see external detector databases (Turnitin, iThenticate...): 0% there is not
something any tool can guarantee."""
import re, json, threading
import llm

import academic.claims as claims

N = 5                    # shingle size (words)
MAX_FRAC = 0.05          # a paragraph above 5% shared 5-grams is rewritten
MAX_RUN = 8              # or sharing a run of 8+ consecutive words with one abstract
_AR_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_YEAR = r"(?:19|20)\d{2}"


def _norm(s):
    s = (s or "").translate(_AR_DIG).lower()
    s = re.sub(r"[\u064b-\u0652\u0640]", "", s)
    s = re.sub("[أإآ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    return s


def tokens(s):
    return re.findall(r"\w+", _norm(s))


def _sh(tk, n=N):
    return [tuple(tk[i:i + n]) for i in range(len(tk) - n + 1)]


def overlap(par, abstracts):
    """Returns (fraction of the paragraph's 5-grams found in any abstract, longest shared run in words, shared text or '')."""
    tk = tokens(par)
    ps = _sh(tk)
    if not ps:
        return 0.0, 0, ""
    src = set()
    for a in abstracts:
        src.update(_sh(tokens(a)))
    hit = [p in src for p in ps]
    frac = sum(hit) / len(ps)
    best = cur = 0; best_end = -1
    for i, h in enumerate(hit):
        cur = cur + 1 if h else 0
        if cur > best: best, best_end = cur, i
    run = best + N - 1 if best else 0
    text = " ".join(tk[best_end - best + 1: best_end + N]) if best else ""
    return frac, run, text


def abstract_of(r):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.get("abstract") or "")).strip()


# ---------------------------------------------------------------- citations
_PAREN = re.compile(r"\(([^()\n]{2,160}?)\)")
_NARR = re.compile(r"([A-Z][\w'’\-]+(?:\s+et\s+al\.?)?)\s*\(\s*(" + _YEAR + r")[a-z]?\s*\)")


def _surnames(r):
    return {_norm(a[1]) for a in r.get("authors", []) if len(a) > 1 and a[1]}


def _match(name, year, refs):
    """Index of the reference a (name, year) citation points to, or None. Arabic-script names fall back to a unique year match."""
    nm = _norm(name)
    cand = [i for i, r in enumerate(refs) if str(r.get("year")) == str(year)]
    for i in cand:
        for s in _surnames(refs[i]):
            if s and s in nm:
                return i
    if cand and re.search(r"[\u0600-\u06FF]", name) and len(cand) == 1:
        return cand[0]
    return None


def find_citations(text):
    """List of dicts {span, name, year} for every parenthetical or narrative citation in text."""
    out = []
    for m in _PAREN.finditer(text):
        inner = m.group(1)
        if not re.search(_YEAR, inner):
            continue
        parts = re.split(r"[;؛]", inner)
        for p in parts:
            y = re.search(r"(" + _YEAR + r")", p)
            if y and not p[:y.start()].strip(" ,،"):
                # bare "(2021)": narrative citation, the name is the word just before the bracket
                pm = re.search(r"([\w'’\-]+)\s*$", text[:m.start()])
                if pm:
                    out.append({"span": (pm.start(), m.end()), "whole": text[pm.start():m.end()], "name": pm.group(1), "year": y.group(1), "paren": False, "multi": False})
            elif y:
                out.append({"span": m.span(), "whole": m.group(0), "name": p[:y.start()].strip(" ,،"), "year": y.group(1), "paren": True, "multi": len(parts) > 1})
    for m in _NARR.finditer(text):
        if any(o["span"][0] <= m.start() < o["span"][1] or m.start() <= o["span"][0] < m.end() for o in out):
            continue
        out.append({"span": m.span(), "whole": m.group(0), "name": m.group(1), "year": m.group(2), "paren": False, "multi": False})
    return out


_SENT_END = re.compile(r"[.!?؟…]")


def _sentence_span(text, pos):
    """(start, end) of the sentence containing pos: from after the previous sentence-ender
    to the next one (inclusive), so a removed narrative citation leaves no dangling fragment."""
    s = 0
    for m in _SENT_END.finditer(text, 0, pos):
        s = m.end()
    while s < len(text) and text[s] in " \t\n":
        s += 1
    e = _SENT_END.search(text, pos)
    return s, (e.end() if e else len(text))


def check_citations(text, refs):
    """Strip citations that point to no listed reference. Returns (clean_text, stats).
    A bad parenthetical citation loses just its bracket; inside a multi bracket "(A, 2020; B, 2021)"
    only the unmatched parts are dropped and the bracket is rebuilt around the verified ones, so a bad
    part can never survive next to a good one; a bad narrative citation loses its whole sentence,
    so text never ends in a fragment like "...سعت دراسة M."""
    cites = find_citations(text)
    ok, bad, used = 0, 0, set()
    dels, edits, brackets = [], [], {}
    for c in cites:
        i = _match(c["name"], c["year"], refs)
        if i is None:
            bad += 1
            if c["multi"]:
                brackets.setdefault(c["span"], True)
            else:
                dels.append(c["span"] if c["paren"] else _sentence_span(text, c["span"][0]))
        else:
            ok += 1; used.add(i)
    for span in brackets:
        s, e = span
        inner = text[s + 1:e - 1]
        kept = []
        for p in re.split(r"[;؛]", inner):
            y = re.search(r"(" + _YEAR + r")", p)
            if y and _match(p[:y.start()].strip(" ,،"), y.group(1), refs) is not None:
                kept.append(p.strip())
        if not kept:
            dels.append(span)            # every part of the bracket is bogus: the bracket goes
        elif len(kept) < len([p for p in re.split(r"[;؛]", inner) if re.search(_YEAR, p)]):
            sep = "؛ " if re.search(r"[\u0600-\u06FF]", inner) else "; "
            edits.append((s, e, "(" + sep.join(kept) + ")"))
    dels = sorted(set(dels))
    edits = [ed for ed in edits if not any(s <= ed[0] and ed[1] <= e for s, e in dels)]
    ops = [(s, e, None) for s, e in dels] + edits
    for s, e, r in sorted(ops, key=lambda o: -o[0]):
        text = text[:s] + ("" if r is None else r) + text[e:]
    text = re.sub(r"\s+([.,،؛:])", r"\1", re.sub(r"[ \t]{2,}", " ", text))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text, {"found": len(cites), "matched": ok, "removed": bad, "used": used}


# ---------------------------------------------------------------- originality
def _rewrite(par, shared, lang):
    p = ("Rewrite this paragraph completely in your own words and sentence structure. Keep every fact, number and every "
         "citation like (Surname, year) exactly as is. Do not add facts. " +
         (f"Do not reuse this phrase from a source: \"{shared}\". " if shared else "") +
         ("Write in formal Modern Standard Arabic. " if lang == "ar" else "Write in formal English. ") +
         "Output ONLY the rewritten paragraph.\n\n" + par)
    return llm.ask(p, temperature=0.8, tag="integrity:rewrite").replace("*", "").replace("#", "").strip()


def enforce_text(text, refs, lang="ar", stats=None):
    """Paragraph-wise: drop dangling citations, rewrite paragraphs that copy abstracts. Returns the cleaned text."""
    stats = stats if stats is not None else {}
    lock = stats.setdefault("_lock", threading.Lock())
    abstracts = [abstract_of(r) + " " + (r.get("title") or "") for r in refs]
    text, cs = check_citations(text, refs)
    with lock:
        for k in ("found", "matched", "removed"):
            stats["cit_" + k] = stats.get("cit_" + k, 0) + cs[k]
    out = []
    for par in re.split(r"\n\s*\n", text):
        cur = par
        frac, run, shared = overlap(cur, abstracts)
        tries = 0
        while (frac > MAX_FRAC or run >= MAX_RUN) and tries < 2:
            tries += 1
            try:
                new = _rewrite(cur, shared, lang)
            except Exception:
                break
            f2, r2, s2 = overlap(new, abstracts)
            if (f2, r2) < (frac, run):
                cur, frac, run, shared = new, f2, r2, s2
        with lock:
            stats["paras"] = stats.get("paras", 0) + 1
            if tries:
                stats["rewritten"] = stats.get("rewritten", 0) + 1
            if frac > MAX_FRAC or run >= MAX_RUN:
                stats["still_high"] = stats.get("still_high", 0) + 1
        out.append(cur)
    return "\n\n".join(out)


def support_check(text, refs, stats=None):
    """Remove a citation whose claim the cited source does not support. Never raises.

    Two filters, in this order of authority:
    1. deterministic: a number the cited source does not contain cannot be supported by it, whatever a model says
       (this one works with no model at all);
    2. the model, for what is left: a doubted claim that carries a number loses its sentence.
    A source that was never reached is counted as unchecked, never as support.
    """
    stats = stats if stats is not None else {}
    lock = stats.setdefault("_lock", threading.Lock())
    sents = re.split(r"(?<=[.؟!])\s+", text)
    items = []
    for si, s in enumerate(sents):
        if not s.strip():
            continue
        for c in find_citations(s):
            i = _match(c["name"], c["year"], refs)
            if i is None:
                continue
            ab = abstract_of(refs[i])
            if not ab:
                # the source text was never fetched: this citation cannot be judged, and that is counted,
                # never reported as support (a number with no provenance is not a supported number)
                with lock:
                    stats["support_no_abstract"] = stats.get("support_no_abstract", 0) + 1
                continue
            items.append({"id": len(items), "si": si, "whole": c["whole"], "claim": s[:400],
                          "title": refs[i]["title"], "abstract": ab[:700], "abstract_full": ab})
    if not items:
        return text
    items = items[:12]
    verdict = {}
    try:
        prompt = ("For each item decide if the CLAIM could be reasonably supported by the cited source (title + abstract). "
                  "Answer supported=false only when the claim states a finding, number or topic the abstract clearly does not cover. "
                  "Return ONLY JSON: {\"results\":[{\"id\":0,\"supported\":true}]}\n" +
                  json.dumps([{k: it[k] for k in ("id", "claim", "title", "abstract")} for it in items], ensure_ascii=False))
        got = llm.ask(prompt, json_mode=True, temperature=0.0, tag="integrity:claims")
        verdict = {int(x["id"]): bool(x["supported"]) for x in got.get("results", [])}
    except Exception:
        verdict = {}
    ok = bad = unchecked = 0
    for it in items:
        s = sents[it["si"]]
        if not s.strip():
            continue                                     # an earlier citation in the same sentence already removed it
        gate_ok, missing, years = claims.claim_gate(s, it["abstract_full"])
        v = verdict.get(it["id"])
        if not gate_ok:
            sents[it["si"]] = ""
            bad += 1
            with lock:
                stats["support_number_removed"] = stats.get("support_number_removed", 0) + 1
                miss = stats.setdefault("support_numbers_missing", [])
                if len(miss) < 20:
                    miss.append(",".join(missing[:4]))
            continue
        if years:
            with lock:
                stats["support_year_context"] = stats.get("support_year_context", 0) + 1
        if v is True:
            ok += 1
        elif v is False and claims.claim_numbers(s):
            # the model's "no" removes a sentence that asserts a number of its own, in digits or in words.
            # Asking the whole sentence for a digit was true for every cited sentence, because the citation
            # carries a year, so a general claim lost its citation on the model's word alone.
            sents[it["si"]] = ""
            bad += 1
        elif v is None:
            unchecked += 1
    with lock:
        stats["support_ok"] = stats.get("support_ok", 0) + ok
        stats["support_removed"] = stats.get("support_removed", 0) + bad
        if unchecked:
            stats["support_unchecked"] = stats.get("support_unchecked", 0) + unchecked
    return re.sub(r"[ \t]{2,}", " ", " ".join(x for x in sents if x.strip()))




_ATTR_LAT = re.compile(r"(?:دراسة|دراسات|نتائج|بحث|ورقة|أشار|أشارت|أكد|أكدت|أظهر|أظهرت|وجد|وجدت|بين|بينت|study by|according to)\s+(?:الباحث\w*\s+)?([A-Z][A-Za-z'’\-]{2,}(?:\s+et\s+al\.?)?)")


def foreign_check(text, refs, stats=None):
    """Delete sentences that attribute something to a researcher/study that is NOT in the verified reference list
    (plain-word mentions the parenthetical citation checker cannot see). Regex for Latin names, model-judged for the rest. Never raises."""
    stats = stats if stats is not None else {}
    lock = stats.setdefault("_lock", threading.Lock())
    allowed = set()
    for r in refs:
        allowed |= _surnames(r)
    sents = re.split(r"(?<=[.؟!])\s+", text)
    kill = set()
    for si, snt in enumerate(sents):
        for m in _ATTR_LAT.finditer(snt):
            nm = _norm(m.group(1).split()[0])
            if not any(a and (a in nm or nm in a) for a in allowed):
                kill.add(si)
    try:
        if len(text) > 200:
            lst = "; ".join(sorted({(r["authors"][0][1] if r.get("authors") else "") + " " + str(r.get("year")) for r in refs})) or "(none)"
            got = llm.ask("Allowed studies (verified reference list): " + lst + "\nList every OTHER researcher name or specific named study/report that the TEXT attributes a finding or claim to "
                          "(not generic words like 'الدراسة' or 'الباحثون'). Copy each name exactly as written in the text. Return ONLY JSON: {\"names\":[\"...\"]}\nTEXT:\n" + text[:6000],
                          json_mode=True, temperature=0.0, timeout=40, tag="integrity:names")
            for nm in got.get("names", []) or []:
                nm = str(nm).strip()
                if len(nm) < 3: continue
                if any(a and a in _norm(nm) for a in allowed): continue
                for si, snt in enumerate(sents):
                    if nm in snt: kill.add(si)
    except Exception:
        with lock: stats["foreign_unchecked"] = stats.get("foreign_unchecked", 0) + 1
    if not kill: return text
    with lock: stats["foreign_removed"] = stats.get("foreign_removed", 0) + len(kill)
    keep = [snt for i, snt in enumerate(sents) if i not in kill]
    return re.sub(r"[ \t]{2,}", " ", " ".join(x for x in keep if x.strip())) or text


def process(text, refs, lang="ar", stats=None):
    """Full per-part pipeline used on every generated part."""
    t = enforce_text(text, refs, lang, stats)
    t = support_check(t, refs, stats)
    return foreign_check(t, refs, stats)


def final_report(parts, refs, listed):
    """Measure the FINAL text (after trimming/growth): overlap vs retrieved abstracts, citation consistency, uncited refs."""
    abstracts = [abstract_of(r) + " " + (r.get("title") or "") for r in refs]
    full = "\n\n".join(parts)
    pars = [p for p in re.split(r"\n\s*\n", full) if len(tokens(p)) >= N]
    fr = [overlap(p, abstracts) for p in pars]
    cites = find_citations(full)
    used, bad = set(), 0
    for c in cites:
        i = _match(c["name"], c["year"], listed)
        if i is None: bad += 1
        else: used.add(i)
    return {
        "max_overlap_pct": round(100 * max([f[0] for f in fr] or [0]), 1),
        "mean_overlap_pct": round(100 * (sum(f[0] for f in fr) / len(fr)) if fr else 0, 1),
        "longest_run": max([f[1] for f in fr] or [0]),
        "paras": len(pars),
        "paras_over": sum(1 for f in fr if f[0] > MAX_FRAC or f[1] >= MAX_RUN),
        "cites": len(cites), "cites_unmatched": bad,
        "refs_listed": len(listed), "refs_uncited": len(listed) - len(used),
        "abstracts_available": sum(1 for r in listed if abstract_of(r)),
    }


def used_indices(text, listed):
    used = set()
    for c in find_citations(text):
        i = _match(c["name"], c["year"], listed)
        if i is not None: used.add(i)
    return used
