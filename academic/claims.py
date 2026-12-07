# -*- coding: utf-8 -*-
"""The deterministic half of the claim-support check: a number the cited source does not contain.

The model may say a claim "could be supported" by an abstract, and it may be wrong. A number that the
cited source never reports cannot be supported by it, whatever a model says. This module answers only
that question, with no model involved.

Three rules keep it from punishing correct sentences (each one was a reproduced defect):
1. Only the claim's own numbers are compared. Citation material is removed before any number is read,
   so a year or a page number in "(Hassan, 2020, p. 37)" can never delete a sentence.
2. Numbers match as whole tokens, never as substrings: 45% is not satisfied by 1945 or by 450.
3. A bare four-digit year (1900-2099) inside the claim is temporal context and is counted, not dropped.
"""
import re

AR_DIGITS = str.maketrans(
    "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9",
    "01234567890123456789")

# a numeric token, with a boundary on both sides so 45 never matches inside 1945 or 450
NUM_RE = re.compile(r"(?<![\d.,\u066b])(?:\d+(?:[.,\u066b]\d+)*|[.,]\d+)(?![\d])")
YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")

# "(Hassan, 2020)", "(Hassan & Ali, 2019, p. 37)", "(2020)", "(Hassan et al., 2020, pp. 12-19)", "[3]", "[3, 5]"
CITE_PAREN_RE = re.compile(
    r"\((?:[^()]{0,120}?)(?:\b(?:1[6-9]\d{2}|20\d{2})\b)[^()]{0,120}?\)"
    r"|\[\s*\d{1,3}(?:\s*[,\-\u2013]\s*\d{1,3})*\s*\]")
# a page marker that stands on its own: "p. 37", "pp. 12-19", "ص. 37", "ص 37"
PAGE_RE = re.compile(r"\b(?:pp?\.|p\.|ص\.?)\s*\d{1,4}(?:\s*[-\u2013]\s*\d{1,4})?", re.I)
# links and identifiers carry numbers that are not claims
URL_RE = re.compile(r"(?:https?://|doi:\s*|www\.)\S+", re.I)


def normalize_digits(s):
    """Arabic-Indic and Persian digits become ASCII, so ٤٥ and 45 are the same number."""
    return str(s or "").translate(AR_DIGITS)


def _canon(tok):
    """12,5 / 12.5 / 12٫5 -> '12.5' ; 1,250 -> '1250' ; formatting never hides or invents a match."""
    t = tok.replace("\u066b", ".").replace("\u066c", ",")
    if t[:1] in (".", ","):
        t = "0" + t                      # a leading separator is a decimal point
    if "," in t and "." in t:
        t = t.replace(",", "")
    elif t.count(",") == 1 and len(t.split(",")[-1]) == 3 and len(t.split(",")[0]) <= 3:
        t = t.replace(",", "")            # thousands separator: 1,250
    else:
        t = t.replace(",", ".")           # decimal comma: 12,5
    return t.strip(".")


def _value(tok):
    try:
        return float(_canon(tok))
    except Exception:
        return None


# ---- numbers written as words: "three schools", "أربعة أسابيع"
# A sentence that says "three schools" asserts 3 just as plainly as one that says "3 schools". The source may
# write it either way, so both sides are read the same way before they are compared.
EN_ONES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
           "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
           "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
           "eighty": 80, "ninety": 90}
EN_SCALE = {"hundred": 100, "thousand": 1000, "million": 1000000, "billion": 1000000000}
# a fraction is a number too: "half of the students" claims 0.5 as plainly as "50%" claims fifty
EN_FRACTION = {"half": 0.5, "quarter": 0.25, "dozen": 12}
AR_FRACTION = {"نصف": 0.5, "نصفين": 0.5, "ربع": 0.25, "ثلث": 1.0 / 3, "ثلثين": 2.0 / 3, "ثلثي": 2.0 / 3,
               "دزينة": 12}
# the hundreds written as one word: ثلاثمائة, خمسمائة, ثمانمائة. They are the ordinary way to write them, and a scanner
# that only knows مائة on its own misses every one
_AR_HUNDRED_STEMS = {"ثلاث": 3, "أربع": 4, "اربع": 4, "خمس": 5, "ست": 6, "سبع": 7, "ثمان": 8, "ثماني": 8, "تسع": 9}
AR_COMPOUND_HUNDREDS = {}
for _stem, _n in _AR_HUNDRED_STEMS.items():
    for _hund in ("مائة", "مئة"):
        AR_COMPOUND_HUNDREDS[_stem + _hund] = _n * 100
# "ثلاثة أرباع": the denominator word takes the number in front of it, the way "two thirds" does
AR_DENOMINATORS = {"أرباع": 4, "أثلاث": 3}
AR_ONES = {"اثنان": 2, "اثنين": 2, "اثنتان": 2, "اثنتين": 2,
           "ثلاثة": 3, "ثلاث": 3, "أربعة": 4, "أربع": 4,
           "خمسة": 5, "خمس": 5, "ستة": 6, "ست": 6,
           "سبعة": 7, "سبع": 7, "ثمانية": 8, "ثماني": 8,
           "تسعة": 9, "تسع": 9, "عشرة": 10, "عشر": 10}
# both spellings: عشرون after a subject, عشرين after a preposition, which is the form a sentence usually carries
AR_TENS = {"عشرون": 20, "ثلاثون": 30, "أربعون": 40, "خمسون": 50,
           "ستون": 60, "سبعون": 70, "ثمانون": 80, "تسعون": 90,
           "عشرين": 20, "ثلاثين": 30, "أربعين": 40, "اربعين": 40, "خمسين": 50,
           "ستين": 60, "سبعين": 70, "ثمانين": 80, "تسعين": 90}
AR_HUNDREDS = {"مئة": 100, "مائة": 100, "مئتان": 200, "مائتان": 200, "مئتين": 200}
AR_THOUSANDS = {"ألف": 1000, "ألفان": 2000, "ألفين": 2000, "آلاف": 1000, "مليون": 1000000,
                "مليونين": 2000000, "ملايين": 1000000}
AR_ELEVEN = ({"أحد", "إحدى", "اثنا", "اثنى"}, {"عشر", "عشرة"})
# "one" is not counted: "one of the studies" is not a claim about a number. The same goes for واحد / أحد.
ARABIC_DIACRITICS = re.compile("[\u064b-\u0652\u0640]")
WORD_RE = re.compile(r"[a-z]+|[\u0621-\u064a]+")


_AR_NUM_WORDS = {}
for _d in (AR_ONES, AR_TENS, AR_HUNDREDS, AR_THOUSANDS):
    _AR_NUM_WORDS.update(_d)
_AR_CLITIC = "وفبلك"
_TRAILING_NUMBER = re.compile(r"(\d+(?:[.,]\d+)?)\s*$")


def _word_hits(text):
    """Every number a text writes as words, with the position of its first word.

    One scanner for the whole text, not one per word: "twenty-five", "three hundred" and "خمسة وعشرون" are
    one number each, and reading them word by word turned them into 20 and 5, or 5. The forms a sentence really uses
    are read too: the oblique tens after a preposition (خمسين في المئة, بعشرين), a clitic glued to the front
    (وثلاثين), a scale word on its own or after a digit (a hundred students, 1.2 million), and the fractions
    (half, نصف, two thirds, a dozen).
    """
    s = ARABIC_DIACRITICS.sub("", normalize_digits(text)).lower()
    ms = [(m.group(0), m.start()) for m in WORD_RE.finditer(s)]
    toks = [t for t, _p in ms]
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        bare = t[1:] if len(t) > 3 and t[0] in _AR_CLITIC and t[1:] in _AR_NUM_WORDS else t
        # "two thirds", "three quarters": the denominator takes the number in front of it
        if t in AR_COMPOUND_HUNDREDS:
            out.append((ms[i][1], float(AR_COMPOUND_HUNDREDS[t])))
            i += 1
            continue
        if t in AR_DENOMINATORS and i and (toks[i - 1] in _AR_NUM_WORDS or toks[i - 1] in EN_ONES):
            n = _AR_NUM_WORDS.get(toks[i - 1]) or EN_ONES.get(toks[i - 1])
            out = [h for h in out if h[0] != ms[i - 1][1]]
            out.append((ms[i - 1][1], float(n) / AR_DENOMINATORS[t]))
            i += 1
            continue
        if t in ("thirds", "quarters") and i and toks[i - 1] in EN_ONES and EN_ONES[toks[i - 1]] != 1:
            n = EN_ONES[toks[i - 1]]
            out = [h for h in out if h[0] != ms[i - 1][1]]
            out.append((ms[i - 1][1], float(n) / (3.0 if t == "thirds" else 4.0)))
            i += 1
            continue
        if t in EN_FRACTION:
            out.append((ms[i][1], float(EN_FRACTION[t])))
            i += 1
            continue
        if bare in AR_FRACTION:
            out.append((ms[i][1], float(AR_FRACTION[bare])))
            i += 1
            continue
        if bare in AR_ELEVEN[0] and i + 1 < len(toks) and toks[i + 1] in AR_ELEVEN[1]:
            twelve = bare in ("اثنا", "اثنى")
            out.append((ms[i][1], 12.0 if twelve else 11.0))
            i += 2
            continue
        if t in EN_ONES or t in EN_TENS or t in EN_SCALE:
            total = EN_ONES.get(t) or EN_TENS.get(t) or EN_SCALE.get(t)
            scaled_digits = None
            if t in EN_SCALE:
                # "1.2 million": the count in front of the scale word is a digit, and the scale is what makes it big
                m = _TRAILING_NUMBER.search(s[:ms[i][1]])
                if m:
                    try:
                        scaled_digits = float(m.group(1).replace(",", ".")) * EN_SCALE[t]
                        out.append((m.start(1), scaled_digits))
                    except ValueError:
                        pass
            j = i + 1
            while j < len(toks):
                n = toks[j]
                if n in EN_SCALE:
                    total *= EN_SCALE[n]
                elif n in EN_TENS and total < 20:
                    total += EN_TENS[n]
                elif n in EN_ONES and total >= 20 and total % 10 == 0 and total < 100:
                    total += EN_ONES[n]
                else:
                    break
                j += 1
            if (total != 1 or t in EN_SCALE) and scaled_digits is None:
                out.append((ms[i][1], float(total)))
            i = j
            continue
        if bare in _AR_NUM_WORDS:
            total = _AR_NUM_WORDS[bare]
            scaled_digits = None
            if bare in AR_THOUSANDS:
                m = _TRAILING_NUMBER.search(s[:ms[i][1]])
                if m:
                    try:
                        scaled_digits = float(m.group(1).replace(",", ".")) * AR_THOUSANDS[bare]
                        out.append((m.start(1), scaled_digits))
                    except ValueError:
                        pass
            j = i + 1
            while j < len(toks):
                n = toks[j]
                joined = n[1:] if n.startswith("و") and len(n) > 2 else ""
                cand = joined if joined in _AR_NUM_WORDS else (n if n in _AR_NUM_WORDS else "")
                if not cand:
                    break
                add = _AR_NUM_WORDS[cand]
                if cand in AR_ONES or cand in AR_TENS:
                    if (add % 10 == 0 or total % 10 == 0) and total < 100:
                        total += add
                        j += 1
                        continue
                    break
                if cand in AR_THOUSANDS and total < 1000:
                    total *= add
                elif cand in AR_HUNDREDS and total < 100:
                    total *= add
                else:
                    break
                j += 1
            if total != 1 and scaled_digits is None:
                out.append((ms[i][1], float(total)))
            i = j
            continue
        i += 1
    out.sort(key=lambda h: h[0])
    return out


def word_numbers_in(text):
    """The numbers a text writes as words, as values, in order. "one" and واحد are left out on purpose."""
    return [v for _pos, v in _word_hits(text)]


def _numeric_hits(text):
    return [(m.start(), _canon(m.group(0))) for m in NUM_RE.finditer(normalize_digits(text))]


def strip_citations(sentence):
    """The sentence with citation material and links removed, so only the claim's own words and numbers stay."""
    s = str(sentence or "")
    s = URL_RE.sub(" ", s)
    s = CITE_PAREN_RE.sub(" ", s)
    s = PAGE_RE.sub(" ", s)
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def numbers_in(text):
    """Every numeric token in the text, canonicalised, in order of appearance."""
    return [_canon(m.group(0)) for m in NUM_RE.finditer(normalize_digits(text))]


def is_year(tok):
    return bool(YEAR_RE.match(str(tok or "")))


def claim_numbers(sentence):
    """The numbers a claim itself asserts, written in digits or in words, in the order they appear.

    Citation years, page numbers and link numbers are gone before anything is read.
    """
    s = strip_citations(sentence)
    hits = _numeric_hits(s) + [(pos, "%d" % int(v)) for pos, v in _word_hits(s)]
    hits.sort(key=lambda h: h[0])
    return [tok for _pos, tok in hits]


def source_values(source):
    """The numbers a source reports, as values, read from its own text, digits or words.

    A number the source names only inside a denial is not a number it reports: "the programme did not include 200
    pupils" does not license "the programme included 200 pupils". The word forms are read whole, and a form the reader
    cannot parse is skipped rather than allowed to take the sentence down.
    """
    return {v for v, denied in _values_positions(source) if not denied}


def _values_positions(text):
    """[(value, denied)] for every number a text reports, digits or words, with whether it sits inside a denial."""
    from . import stats
    s = strip_citations(str(text or ""))
    out = []
    for pos, tok in _numeric_hits(s):
        v = _value(tok)
        if v is not None:
            out.append((v, stats._denied_number(s, pos)))
    try:
        hits = _word_hits(s)
    except Exception:
        hits = []              # a word form the reader cannot parse is not a number this text reports
    for pos, v in hits:
        out.append((v, stats._denied_number(s, pos)))
    return out


def denied_source_values(source):
    """The numbers a source names only inside a denial: it does not report them."""
    return {v for v, denied in _values_positions(source) if denied}


def missing_numbers(claim, source):
    """Numbers the claim asserts that the source does not report.

    Returns (missing, years) where years are the bare years that were let through as context.
    Matching is by numeric value over whole tokens, so 45 matches 45 and 45.0 but never 1945 or 450. A number the
    source names only to deny it is not reported by it, so a claim that asserts it is missing; a claim that denies it
    too is honest and matches the source's own denial.
    """
    from . import stats
    s = strip_citations(str(claim or ""))
    src = source_values(source)
    denied_src = denied_source_values(source)
    hits = list(_numeric_hits(s))
    try:
        hits += [(pos, "%d" % int(v)) for pos, v in _word_hits(s)]
    except Exception:
        pass                   # unreadable word form: the digits above are still the claim's numbers
    hits.sort(key=lambda h: h[0])
    missing, years = [], []
    for pos, tok in hits:
        v = _value(tok)
        if v is not None and (v in src or (stats._denied_number(s, pos) and v in denied_src)):
            continue
        if is_year(tok):
            years.append(tok)
            continue
        missing.append(tok)
    return missing, years


def claim_gate(sentence, source):
    """(ok, missing, years). ok is False only when a number the claim asserts is absent from the source.

    With no source text at all, a sentence that asserts a number is not supported (brief, section 8.7: a
    number with no provenance blocks delivery), and a sentence that asserts none passes untouched. This is
    never a quiet pass: the caller can see `missing` is empty while ok is False only when nothing was fetched.
    """
    if not str(source or "").strip():
        asserted = claim_numbers(sentence)
        if not asserted:
            return True, [], []
        return False, asserted, []
    missing, years = missing_numbers(sentence, source)
    return (not missing), missing, years
