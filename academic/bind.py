# -*- coding: utf-8 -*-
"""Binding every sentence of the produced text to the verified source it came from.

The engine may not print a sentence it cannot account for. This module answers, sentence by sentence:
 - which verified source the citation in this sentence points at (no citation is a status, not a pass);
 - whether every citation in it points at a verified source, not just one of them;
 - whether that source's own text carries the numbers the sentence asserts (the deterministic gate in
   claims.py, which never asks a model);
 - and when the source's text was never fetched it says "unchecked", never "supported".

A number the engine computed itself may not travel inside a sentence attributed to a source: the statistics the engine
produced are printed in its own sentences, and nowhere else. That is what stops the student's own t and p from being
read as a published study's finding.

The statuses are a closed set and only two of them may reach a document. A sentence that cites a work outside the
verified pool is the shape of an invented reference, so it is refused here rather than discovered by a reader.
"""
import re

from . import claims, refs as refparse
from .verify import norm_arabic

SUPPORTED = "supported"            # bound to a source whose own text carries every number the sentence asserts
UNCHECKED = "unchecked"            # bound to a real verified source, but no abstract exists to check the claim against
UNSUPPORTED = "unsupported"        # a number the cited source never reports
UNCITED = "uncited"                # no citation at all
UNKNOWN_SOURCE = "unknown_source"  # a citation that matches no source in the verified pool
ENGINE_NUMBER = "engine_number"    # a statistic the engine computed, inside a sentence attributed to a source
STATUSES = (SUPPORTED, UNCHECKED, UNSUPPORTED, UNCITED, UNKNOWN_SOURCE, ENGINE_NUMBER)
DELIVERABLE = (SUPPORTED, UNCHECKED)

WHY_AR = {
    SUPPORTED: "مستند لمصدره",
    UNCHECKED: "مستند لمصدر متحقق بس مفيش ملخص أتأكد منه",
    UNSUPPORTED: "فيه رقم مش موجود في ملخص المصدر المستشهد بيه",
    UNCITED: "الجملة من غير استشهاد",
    UNKNOWN_SOURCE: "الاستشهاد مش بيرجع لمصدر متحقق في القائمة",
    ENGINE_NUMBER: "فيه رقم حسبه المحرك، وأرقام المحرك مبتتنسبش لمصدر",
}
WHY_EN = {
    SUPPORTED: "bound to its source",
    UNCHECKED: "bound to a verified source with no abstract to check against",
    UNSUPPORTED: "a number the cited source does not report",
    UNCITED: "no citation",
    UNKNOWN_SOURCE: "the citation matches no verified source in the list",
    ENGINE_NUMBER: "a number the engine computed itself, which is never attributed to a source",
}

YEAR = r"(?:1[89]\d{2}|20\d{2})"
PAREN = re.compile(r"\(([^()\n]{1,200}?)\)")
NARRATIVE = re.compile(r"([A-Z][\w'\u2019\-]+(?:\s+(?:et\s+al\.?|and|&)\s*[A-Z]?[\w'\u2019\-]*)?)\s*\(\s*(" + YEAR + r")[a-z]?\s*\)")
YEAR_RE = re.compile(YEAR)
NAME_NOISE = re.compile(r"\b(?:et\s+al|and|see|e\.?g|i\.?e|cf|also)\b", re.I)
WS_RE = re.compile(r"\s+")


def split_sentences(text):
    """The sentences of a section, split with the reference parser's abbreviation-aware rule.

    "et al.", "U.S.", "Ph.D." and an author's initial do not end a sentence there, so a citation is never cut in
    half before it is read. Arabic's own question mark is a sentence end too.
    """
    return [s.strip() for s in refparse._sentences(str(text or "")) if s.strip()]


def _norm(s):
    s = norm_arabic(str(s or "")).lower()
    return WS_RE.sub(" ", re.sub(r"[^\w\u0600-\u06ff]+", " ", s)).strip()


def surnames(source):
    """Every surname a source can be cited by: the first author's name, in the shapes both lists use."""
    out = set()
    for a in (source.get("authors") or []):
        a = str(a or "").strip()
        if not a:
            continue
        fam = a.split(",")[0] if "," in a else a.split()[-1]
        n = _norm(fam)
        if n:
            out.add(n)
    if source.get("surname"):
        n = _norm(source["surname"])
        if n:
            out.add(n)
    return out


def _name_tokens(name):
    """The words of a citation's author part, with 'et al.', 'and', '&' and punctuation out."""
    s = NAME_NOISE.sub(" ", str(name or ""))
    return [t for t in _norm(s).split() if t]


def resolve(name, year, sources):
    """-> (matched sources, reason). A surname plus the same year is a match; a year one off is a flagged match.

    More than one source may share a surname and a year; all of them are returned and the sentence is bound to
    all of them, which is the honest answer when the text alone cannot tell them apart.
    """
    toks = _name_tokens(name)
    if not toks:
        return [], "the citation carries no author name"
    try:
        y = int(str(year)[:4])
    except Exception:
        y = 0
    hits, near = [], []
    for src in sources or []:
        fams = surnames(src)
        if not fams:
            continue
        if not any(f == t or f in toks or (" " in f and f in " ".join(toks)) for f in fams for t in toks):
            continue
        sy = 0
        try:
            sy = int(str(src.get("year") or 0)[:4])
        except Exception:
            sy = 0
        if y and sy and y == sy:
            hits.append(src)
        elif y and sy and abs(y - sy) == 1:
            near.append(src)
    if hits:
        return hits, ""
    if near:
        return near, "year_off"
    return [], "no source in the verified list has this author and year"


def citations_in(sentence):
    """Every citation in a sentence -> [{raw, name, year, span}]. Parenthetical, narrative and bare-year forms."""
    s = str(sentence or "")
    out = []
    for m in PAREN.finditer(s):
        inner = m.group(1)
        if not YEAR_RE.search(inner):
            continue
        for part in re.split(r"[;\u061b]", inner):
            y = YEAR_RE.search(part)
            if not y:
                continue
            name = part[:y.start()].strip(" ,\u060c")
            if name:
                out.append({"raw": part.strip(), "name": name, "year": y.group(0), "span": m.span()})
                continue
            pm = re.search(r"([\w'\u2019\-]+)\s*$", s[:m.start()])     # a narrative citation: "Hassan (2020)"
            if pm:
                out.append({"raw": pm.group(1) + m.group(0), "name": pm.group(1), "year": y.group(0),
                            "span": (pm.start(), m.end())})
    for m in NARRATIVE.finditer(s):
        if any(o["span"][0] <= m.start() < o["span"][1] for o in out):
            continue
        out.append({"raw": m.group(0), "name": m.group(1), "year": m.group(2), "span": m.span()})
    out.sort(key=lambda c: c["span"][0])
    return out


def engine_numbers_in(sentence, numbers):
    """The engine's own computed values that appear in this sentence, as they are written there.

    The comparison is by value over whole numeric tokens, so 4.00 in the prose is the 4.0 the engine computed and not
    a substring of 1945. A value the engine did not compute is not returned, whatever it looks like.
    """
    if not numbers:
        return []
    allowed = set()
    for v in numbers:
        try:
            f = float(v)
        except Exception:
            continue
        if f == f:                       # NaN is not a value anyone can point at
            allowed.add(round(f, 6))
    if not allowed:
        return []
    hits = []
    for m in claims.NUM_RE.finditer(claims.normalize_digits(str(sentence or ""))):
        v = claims._value(m.group(0))
        if v is not None and round(v, 6) in allowed:
            hits.append(m.group(0))
    return hits


def deliverable(record):
    return (record or {}).get("status") in DELIVERABLE


def why(status, lang="ar"):
    return (WHY_EN if str(lang).lower().startswith("en") else WHY_AR).get(status, status)


# a cited sentence describes the cited study only. Saying the study agrees with, is in line with or confirms this
# research is a claim about the comparison, and the abstract is not evidence for it: the student's own result lives in
# the engine's own sentences
COMPARES_WHY = {
    "ar": "جملة فيها استشهاد بتتكلم عن الدراسة المستشهد بيها بس: دي بتقول إن الدراسة متفقة مع نتيجة البحث نفسه (%s)، "
          "وملخص الدراسة مينفعش يشهد على المقارنة دي",
    "en": "a cited sentence describes the cited study only: this one says the study agrees with or is in line with the "
          "research's own result (%s), which the abstract cannot support",
}


# a cited sentence may only use the words the cited abstract uses: a paraphrase nobody can check is where a claim is
# smuggled, and no list of forbidden phrases can name every way of writing one
STRANGERS_WHY = {
    "ar": "الجملة فيها استشهاد وبتستخدم كلام مش موجود في الملخص المستشهد بيه: %s",
    "en": "a cited sentence uses words the cited abstract does not: %s",
}
PROPORTION_WHY = {
    "ar": "الجملة فيها استشهاد وبتدعي نسبة والملخص مش بيقولها: %s",
    "en": "a cited sentence claims a proportion the abstract does not state: %s",
}


def bind_sentence(sentence, sources, engine_numbers=None, lang="ar", results=None):
    """One sentence -> its binding record. Nothing is assumed about a source the sentence does not cite."""
    from . import stats as _stats
    s = str(sentence or "").strip()
    rec = {"text": s, "status": UNCITED, "sources": [], "citations": [], "missing": [], "years": [],
           "flags": [], "why": ""}
    cites = citations_in(s)
    rec["citations"] = [c["raw"] for c in cites]

    engine_hits = engine_numbers_in(s, engine_numbers)
    if engine_hits and not cites:
        rec["status"] = ENGINE_NUMBER
        rec["flags"].append("engine_numbers:" + ",".join(engine_hits[:4]))
        rec["why"] = ("the engine's own computed value(s) %s belong in the engine's own sentences, not in a sentence "
                      "attributed to a source" % ", ".join(engine_hits[:4]))
        return rec

    if not cites:
        rec["why"] = why(UNCITED)
        return rec

    bound, unmatched = [], []
    for c in cites:
        hits, note = resolve(c.get("name"), c.get("year"), sources)
        if not hits:
            unmatched.append(c["raw"])
            continue
        for src in hits:
            if src not in bound:
                bound.append(src)
        if note == "year_off":
            rec["flags"].append("year_off:%s" % c["raw"])
    rec["sources"] = [str(x.get("id") or x.get("doi") or "") for x in bound]

    # one citation to a work that is not in the verified pool is enough: the sentence now says something about a study
    # the engine cannot produce, whether or not its other citations are real
    if unmatched:
        rec["status"] = UNKNOWN_SOURCE
        rec["why"] = why(UNKNOWN_SOURCE) + ": " + "; ".join(unmatched[:3])
        return rec

    if engine_hits:
        # a number the cited abstract reports itself is the source's number, not the engine's: "Hassan (2020) studied 3
        # schools" says nothing about the engine's own mean of 3.00, and refusing it costs an honest sentence
        own = set()
        for src in bound:
            own |= claims.source_values(_stats.abstract_for(src, s))
        engine_hits = [h for h in engine_hits if claims._value(h) not in own]
        if engine_hits:
            rec["status"] = ENGINE_NUMBER
            rec["flags"].append("engine_numbers:" + ",".join(engine_hits[:4]))
            rec["why"] = ("the engine's own computed value(s) %s belong in the engine's own sentences, not in a "
                          "sentence attributed to a source" % ", ".join(engine_hits[:4]))
            return rec

    from . import stats as _stats
    # the same rules the results narrative uses, on the same sentence: a claim word has to be evidenced by the cited
    # abstract, about the group the sentence names, with the polarity the abstract has. Word coverage only says the
    # sentence is built from the abstract's words, which is necessary and not sufficient.
    problems = _stats.cited_claim_problems(s, sources, lang, results)
    if problems["reasons"]:
        rec["status"] = UNSUPPORTED
        for key, flag in (("compared", "compares"), ("vague", "proportion"), ("unsupported_words", "not_in_abstract"),
                          ("unevidenced", "unevidenced"), ("contradicted", "contradicted"),
                          ("polarity", "denied"), ("cross_script", "cross_language"), ("units", "units"),
                          ("labels", "groups"), ("no_content", "no_content")):
            if problems[key]:
                rec["flags"].append("%s:%s" % (flag, ",".join(str(x) for x in problems[key][:4])))
        lang_key = "en" if str(lang).lower().startswith("en") else "ar"
        if problems["compared"]:
            rec["why"] = COMPARES_WHY[lang_key] % ", ".join(problems["compared"][:3])
        elif problems["vague"]:
            rec["why"] = PROPORTION_WHY[lang_key] % ", ".join(problems["vague"][:3])
        elif problems["unsupported_words"]:
            rec["why"] = STRANGERS_WHY[lang_key] % ", ".join(problems["unsupported_words"][:6])
        else:
            rec["why"] = problems["reasons"][0]
        return rec

    with_text = [x for x in bound if str(_stats.abstract_for(x, s) or "").strip()]
    for src in with_text:
        ok, missing, years = claims.claim_gate(s, _stats.abstract_for(src, s))
        if ok:
            rec["status"] = SUPPORTED
            rec["years"] = list(years)
            rec["why"] = why(SUPPORTED)
            return rec
        rec["missing"] = list(dict.fromkeys(rec["missing"] + list(missing)))

    if with_text:
        rec["status"] = UNSUPPORTED
        rec["why"] = why(UNSUPPORTED) + (": " + ", ".join(rec["missing"][:6]) if rec["missing"] else "")
        return rec

    # no abstract anywhere for the cited work: a number with no provenance cannot pass, a claim with no number is
    # bound but unchecked, and the caller is told which of the two it has
    asserted = claims.claim_numbers(s)
    if asserted:
        rec["status"] = UNSUPPORTED
        rec["missing"] = asserted
        rec["why"] = "no abstract was fetched for the cited source, so the number it asserts cannot be checked: " + \
                     ", ".join(asserted[:6])
        return rec
    rec["status"] = UNCHECKED
    rec["why"] = why(UNCHECKED)
    return rec


def bind_text(text, sources, lang="ar", engine_numbers=None, results=None):
    """Bind a whole section -> {sentences, counts, ok, text, blocked, checked, contaminated}.

    `text` is what may be printed: only the sentences that are deliverable, in their original order. `ok` is True
    only when nothing was blocked and at least one sentence survived.

    A section that placed the engine's numbers in the writer's own prose is recorded as `contaminated` for the
    manifest: it is a fact about how the writer worked, not a verdict on the sentences. The sentences themselves are
    judged one by one, because a number in the writer's prose can never reach a reader anyway (uncited it is UNCITED,
    cited it is ENGINE_NUMBER), and the misleading case carries no number at all - which is what check_text is for.
    """
    recs = [bind_sentence(s, sources, engine_numbers, lang, results) for s in split_sentences(text)]
    leaked = [r["text"] for r in recs if r["status"] == ENGINE_NUMBER]
    counts = {k: 0 for k in STATUSES}
    for r in recs:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    blocked = [r for r in recs if not deliverable(r)]
    kept = " ".join(r["text"] for r in recs if deliverable(r))
    return {"sentences": recs, "counts": counts, "ok": bool(recs) and not blocked,
            "text": WS_RE.sub(" ", kept).strip(), "blocked": blocked, "contaminated": bool(leaked),
            "checked": counts[SUPPORTED] + counts[UNSUPPORTED], "lang": lang}


def note(counts, lang="ar"):
    """The one line a reply carries about support: what was checked, and what could not be."""
    counts = counts or {}
    n_ok = int(counts.get(SUPPORTED, 0))
    n_unchecked = int(counts.get(UNCHECKED, 0))
    n_bad = int(counts.get(UNSUPPORTED, 0))
    if lang == "en":
        bits = ["%d sentences checked against their source" % n_ok]
        if n_unchecked:
            bits.append("%d could not be checked for support (no abstract)" % n_unchecked)
        if n_bad:
            bits.append("%d refused because they did not hold up against the source" % n_bad)
        return "; ".join(bits)
    bits = ["%d جملة متأكدين من مصدرها" % n_ok]
    if n_unchecked:
        bits.append("%d جملة اتستشهد بمصدر متحقق بس مفيش ملخص نراجع بيه" % n_unchecked)
    if n_bad:
        bits.append("%d جملة اترفضت لأنها مش مطابقة للمصدر" % n_bad)
    return " · ".join(bits)
