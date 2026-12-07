# -*- coding: utf-8 -*-
"""Turn the lines a user pastes into reference dicts.

The rest of the engine speaks one shape: {title, authors[], year, venue, volume,
issue, pages, doi, url, ar}. This module is the only place that guesses, so every
guess is visible and testable. It never invents a value: anything it cannot read
stays empty, and a line with neither a title nor a DOI is handed back as unparsed
so the user hears about it instead of losing it.
"""
import re

AR_RE = re.compile(r"[\u0600-\u06FF]")
NUM_PREFIX = re.compile(r"^\s*(?:\[\s*\d+\s*\]|\(\s*\d+\s*\)|\d+\s*[.)]\s+|[\u0660-\u0669]+\s*[.)]\s+)\s*")
DOI_RE = re.compile(r"\b10\.\d{4,9}/[^\s\"'<>]+", re.I)
DOI_URL_RE = re.compile(r"(?:https?://)?(?:dx\.)?doi\.org/\S+", re.I)
YEAR_PAREN = re.compile(r"[\(\[]\s*((?:1[5-9]|20)\d{2})[a-z]?\s*[\)\]]")
YEAR_ANY = re.compile(r"\b((?:1[5-9]|20)\d{2})\b")
QUOTED = re.compile(r"[\"\u201c\u201d\u00ab\u00bb]([^\"\u201c\u201d\u00ab\u00bb]{6,300})[\"\u201c\u201d\u00ab\u00bb]")
VOL_ISSUE = re.compile(r"(?:^|[,;:،]\s*)(?:vol\.?\s*)?(\d{1,4})\s*(?:\(\s*([\w\-]{1,8})\s*\))?")
PAGES = re.compile(r"(?:pp?\.?\s*|[:،]\s*|[,;]\s*|\s)(\d{1,6})\s*[-\u2013\u2014]\s*(\d{1,6})")


def is_ar(s):
    return bool(AR_RE.search(s or ""))


def clean(s):
    s = re.sub(r"<[^>]+>", "", str(s or ""))
    return re.sub(r"\s+", " ", s).strip()


def _strip_edges(s):
    return clean(s).strip(" .,;:،؛")


def clean_doi(d):
    d = str(d or "").strip()
    d = DOI_URL_RE.sub(lambda m: m.group(0), d)
    d = re.sub(r"^(?:https?://)?(?:dx\.)?doi\.org/", "", d, flags=re.I)
    d = re.sub(r"^doi:\s*", "", d, flags=re.I)
    d = d.strip().strip(".,;:)]}>\"'\u201d\u00bb")
    return d


def parse_authors(chunk):
    """-> list of 'Surname, First' / 'Surname' strings. Order kept, nothing invented."""
    chunk = clean(chunk).strip(" .;\u060c")
    if not chunk:
        return []
    if is_ar(chunk):
        out = []
        for p in [x for x in re.split(r"[\u061b;]", chunk) if x.strip(" .\u060c")]:
            p = clean(p.strip(" .\u060c"))
            out.append(p.replace("\u060c", ", ") if "\u060c" in p else p)
        return out
    chunk = re.sub(r"\bet\s+al\b\.?", "", chunk, flags=re.I).strip(" .,")
    first_tok = re.split(r"[,;]", chunk)[0].strip()
    if re.match(r"^(?:[A-Z]\.\s*)+[A-Z]", first_tok):          # initials first (IEEE)
        out = []
        for piece in [x for x in re.split(r"[,;]|\band\b|&", chunk) if x.strip(" .")]:
            piece = piece.strip(" .")
            m = re.match(r"^((?:[A-Z]\.\s*)+)\s*(.+)$", piece)
            if m:
                out.append("%s, %s" % (m.group(2).strip(), clean(m.group(1))))
            elif piece:
                out.append(piece)
        return [a for a in out if a]
    pairs = re.findall(r"([A-Z][\w'\u2019\-]+(?:\s+[A-Z][\w'\u2019\-]+)*)\s*,\s*((?:[A-Z]\.(?:\s*[A-Z]\.)*)|[A-Z][a-z]+|[A-Z])", chunk)
    if pairs:
        return ["%s, %s" % (clean(a), clean(b).rstrip(".")) for a, b in pairs]
    out = []
    for piece in [x for x in re.split(r"[,;]|\band\b|&", chunk) if x.strip(" .")]:
        out.append(clean(piece.strip(" .")))
    return [a for a in out if a]


def _tail_fields(tail, ref):
    """volume(issue), pages, year, venue out of whatever follows the title."""
    tail = clean(tail)
    tail = re.sub(r"^https?:\s*$", "", tail)
    m = PAGES.search(tail)
    if m:
        ref["pages"] = "%s-%s" % (m.group(1), m.group(2))
        tail = tail[:m.start()] + " " + tail[m.end():]
    m = VOL_ISSUE.search(tail)
    if m:
        ref["volume"] = m.group(1)
        if m.group(2):
            ref["issue"] = m.group(2)
        tail = (tail[:m.start()] + " " + tail[m.end():])
    if not ref.get("year"):
        y = YEAR_ANY.search(tail)
        if y:
            ref["year"] = int(y.group(1))
    tail = re.sub(r"\b(?:vol|no|pp?)\.?\s*\d+\s*(?:\([\w\-]{1,8}\))?", " ", tail, flags=re.I)
    # a marker that lost its number is removed only when it really is a marker: the dot has to be there,
    # and a number, a separator or the end has to follow. Without that, this line ate the first letter of
    # every word starting with p, no or vol: PLOS ONE became LOS ONE, Public Health became ublic Health.
    tail = re.sub(r"\b(?:vol|no|pp?)\.(?=\s*(?:\d|[,;:\u060c]|$))", " ", tail, flags=re.I)
    tail = re.sub(r"\b\d{1,4}\s*\([\w\-]{1,8}\)", " ", tail)
    if ref.get("year"):
        tail = re.sub(r"\b%d\b" % int(ref["year"]), " ", tail)
    tail = re.sub(r"(?:\s*[,;:\u060c]\s*)+", ", ", tail)
    venue = _strip_edges(tail)
    venue = re.sub(r"[\s,;:\u060c]+$", "", venue)
    venue = clean(venue)
    if venue and len(venue) > 1 and not re.fullmatch(r"[\d\s,;:\-]+", venue):
        ref["venue"] = venue
    return ref


TAIL_START = re.compile(
    r"^(?:in\s|proceedings\b|journal\b|international\b|conference\b|transactions\b|annals\b|bulletin\b|"
    r"retrieved\b|available\b|doi\b|https?:|www\.|pp?\.?\s*\d|vol\.?\s*\d|no\.?\s*\d|"
    r"\u0627\u0644\u0645\u062c\u0644\u0629\b|\u0645\u062c\u0644\u0629\b|\u062f\u0627\u0631\b|\u062c\u0627\u0645\u0639\u0629\b|"
    r"\u0648\u0642\u0627\u0626\u0639\b|\u0645\u0624\u062a\u0645\u0631\b)", re.I)
TAIL_SHAPE = re.compile(
    r"(?:^|[,;:\u060c]\s*)(?:vol\.?\s*)?\d{1,4}\s*\(\s*[\w\-]{1,8}\s*\)"      # 12(3)
    r"|\b\d{1,6}\s*[-\u2013\u2014]\s*\d{1,6}\b"                                  # 45-67
    r"|^\s*(?:1[5-9]|20)\d{2}\b"                                                 # a leading year
    r"|\b(?:1[5-9]|20)\d{2}\b\s*[,;:\u060c]"                                     # 2020, ...
)
TITLE_MAX = 320


ABBREV_WORDS = re.compile(
    r"(?:et\s+al|e\.?g|i\.?e|etc|vs|cf|al|fig|figs|no|nos|vol|vols|pp|p|ed|eds|dr|mr|mrs|ms|mss|prof|jr|sr|"
    r"st|inc|ltd|co|univ|dept|approx|ca|trans|repr|ph\.?d|edn|ch|chap|sec|para|ref|refs|tab|eq|eqs|resp|"
    r"ibid|id|op|cit|nr|bd|hrsg|aufl|zugl|diss|phil|seq|fol|zugl|bzw|usw)", re.I)


def _is_abbrev(text, i):
    """True when the full stop at index i closes an abbreviation or an initial, not a sentence.

    "U.S.", "e.g.", "et al.", "Ph.D." and an author's initial ("J. Smith") all carry a full stop that is not the
    end of a sentence. Cutting a title there loses the rest of it, so the cut has to know the difference.
    """
    j = i
    while j > 0 and (text[j - 1].isalnum() or text[j - 1] in ".&'"):
        j -= 1
    word = text[j:i].strip()
    if not word:
        return False
    if re.fullmatch(r"(?:[A-Za-z]\.[A-Za-z]\.?){1,4}[A-Za-z]?", word):     # U.S / U.S.A / e.g / i.e
        return True
    if re.fullmatch(r"[A-Za-z\u0600-\u06FF]", word):                        # a single initial: J. Smith
        return True
    return bool(ABBREV_WORDS.fullmatch(word))


def _sentences(text):
    """Split at real sentence ends: never after U.S., e.g., et al., Ph.D. or an author's initial."""
    text = clean(text)
    out, start = [], 0
    for m in re.finditer(r"[.!?\u061F]\s+", text):
        if m.group(0)[0] == "." and _is_abbrev(text, m.start()):
            continue
        out.append(text[start:m.end()])
        start = m.end()
    out.append(text[start:])
    return [x for x in out if x.strip()]


PUBLISHER_END = re.compile(
    r"(?:press|publishers?|publications|verlag|university\s+press|"
    r"\u062f\u0627\u0631|\u062c\u0627\u0645\u0639\u0629|\u0645\u0637\u0628\u0639\u0629|\u0647\u064a\u0626\u0629|"
    r"\u0645\u0624\u0633\u0633\u0629)\.?$", re.I)


def _looks_like_tail(seg):
    """True when the sentence starting here opens the fields after the title, not more of the title.

    A whole sentence that is only a publisher ("Oxford University Press.", "دار النشر.") is the field after the
    title, never the second sentence of the title.
    """
    s = clean(seg)
    if not s:
        return True
    if TAIL_START.match(s):
        return True
    if PUBLISHER_END.search(s.strip(" .,;")):
        return True
    return bool(TAIL_SHAPE.search(s[:80]))


def _split_title(text, cut):
    """-> (the title as printed in the line, the text that follows it).

    A line like "Title. A systematic review. Journal of X, 12(3), 45-67." is cut at its first full stop, so the
    reference keeps "Title" and the subtitle lands in the venue. This walks forward while the next sentence still
    reads as title text and stops at the first one shaped like the venue/volume/pages block, so the caller gets the
    whole title and a tail that starts where the fields after it really begin. Nothing is invented: only text the
    line already carries is joined.
    """
    text, cut = clean(text), clean(cut)
    if not text or not cut or not text.startswith(cut):
        return "", text
    rest = text[len(cut):]
    m = re.match(r"^\s*([.!?\u061F])?\s*", rest)
    sep = (m.group(1) or ".") if m else "."
    rest = rest[m.end():] if m else rest
    out, tail = cut, rest
    for seg in _sentences(rest):
        if _looks_like_tail(seg) or len(out) + len(seg) > TITLE_MAX:
            break
        out = out + sep + " " + _strip_edges(seg)
        i = tail.find(seg)
        if i >= 0:
            tail = tail[i + len(seg):]
    return _strip_edges(out), tail.lstrip(" .;:\u060c")


def parse_line(line):
    """One reference line -> dict, or None when there is neither a title nor a DOI to go on."""
    raw = clean(line)
    if not raw:
        return None
    s = raw if DOI_RE.match(raw) else NUM_PREFIX.sub("", raw).strip()
    ref = {"authors": [], "title": "", "title_full": "", "venue": "", "year": 0, "volume": "",
           "issue": "", "pages": "", "doi": "", "url": "", "ar": is_ar(s), "raw": raw}

    m = DOI_URL_RE.search(s)
    if m:
        ref["url"] = m.group(0).strip(" .,;")
        ref["doi"] = clean_doi(m.group(0))
        s = (s[:m.start()] + " " + s[m.end():])
    else:
        m = DOI_RE.search(s)
        if m:
            ref["doi"] = clean_doi(m.group(0))
            s = (s[:m.start()] + " " + s[m.end():])
    s = clean(s)

    q = QUOTED.search(s)
    if q:
        # IEEE / MLA / Chicago: authors, "Title," rest
        ref["title"] = _strip_edges(q.group(1))
        before, after = s[:q.start()], s[q.end():]
        ref["authors"] = parse_authors(before)
        _tail_fields(after, ref)
    else:
        y = YEAR_PAREN.search(s)
        if y:
            before, after = s[:y.start()], s[y.end():]
            ref["year"] = int(y.group(1))
            ref["authors"] = parse_authors(before)
            after = re.sub(r"^[\s.,;:،]*", "", after)
            segs = _sentences(after)
            ref["title"] = _strip_edges(segs[0]) if segs else ""
            full, tail = _split_title(after, ref["title"])
            ref["title_full"] = full
            rest = tail if full else "".join(segs[1:])
            if rest.strip():
                _tail_fields(rest, ref)
        else:
            # no year and no quotes: authors up to the first sentence end, then title
            parts = re.split(r"(?<=[.!?\u061F])\s+", s, maxsplit=1)   # the authors boundary is the first full stop
            head = parts[0]
            if "," in head and len(head) < 80:
                ref["authors"] = parse_authors(head)
                ref["title"] = _strip_edges(parts[1]) if len(parts) > 1 else ""
                ref["title_full"] = ref["title"]
                if len(parts) > 1 and ref["title"]:
                    _tail_fields(parts[1], ref)
            else:
                segs = _sentences(s)
                ref["title"] = _strip_edges(segs[0]) if segs else ""
                full, tail = _split_title(s, ref["title"])
                ref["title_full"] = full
                rest = tail if full else "".join(segs[1:])
                if rest.strip():
                    _tail_fields(rest, ref)
    if not ref["title"] and not ref["doi"]:
        return None
    if not ref["authors"] and not ref["year"] and not ref["doi"]:
        return None
    if not ref["authors"] and ref.get("title") and ref["title"] != raw:
        pass
    return ref


def parse_lines(lines):
    """-> (refs, unparsed). unparsed is [(1-based index, raw line)]; nothing is dropped silently."""
    refs, bad = [], []
    for i, line in enumerate(lines or [], 1):
        if not str(line or "").strip():
            continue
        r = parse_line(line)
        if r is None:
            bad.append((i, clean(line)))
        else:
            refs.append(r)
    return refs, bad


def normalise(items):
    """Accept strings or dicts (both shapes the bot already produces) -> (refs, unparsed)."""
    refs, bad = [], []
    for i, it in enumerate(items or [], 1):
        if isinstance(it, dict):
            r = dict(it)
            r.setdefault("authors", [])
            r.setdefault("title", "")
            r.setdefault("year", 0)
            r.setdefault("doi", clean_doi(r.get("doi") or ""))
            r.setdefault("ar", is_ar(r.get("title") or ""))
            if not r.get("title") and not r.get("doi"):
                bad.append((i, str(it)))
            else:
                refs.append(r)
        else:
            r = parse_line(it)
            if r is None:
                bad.append((i, clean(it)))
            else:
                refs.append(r)
    return refs, bad
