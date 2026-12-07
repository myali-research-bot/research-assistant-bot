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
NUM_RE = re.compile(r"(?<![\d.,\u066b])\d+(?:[.,\u066b]\d+)*(?![\d])")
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
EN_SCALE = {"hundred": 100, "thousand": 1000}
AR_ONES = {"اثنان": 2, "اثنين": 2, "اثنتان": 2, "اثنتين": 2,
           "ثلاثة": 3, "ثلاث": 3, "أربعة": 4, "أربع": 4,
           "خمسة": 5, "خمس": 5, "ستة": 6, "ست": 6,
           "سبعة": 7, "سبع": 7, "ثمانية": 8, "ثماني": 8,
           "تسعة": 9, "تسع": 9, "عشرة": 10, "عشر": 10}
AR_TENS = {"عشرون": 20, "ثلاثون": 30, "أربعون": 40, "خمسون": 50,
           "ستون": 60, "سبعون": 70, "ثمانون": 80, "تسعون": 90}
AR_HUNDREDS = {"مئة": 100, "مائة": 100, "مئتان": 200, "مائتان": 200, "مئتين": 200}
AR_THOUSANDS = {"ألف": 1000, "ألفان": 2000, "ألفين": 2000, "آلاف": 1000}
AR_ELEVEN = ({"أحد", "إحدى", "اثنا", "اثنى"}, {"عشر", "عشرة"})
# "one" is not counted: "one of the studies" is not a claim about a number. The same goes for واحد / أحد.
ARABIC_DIACRITICS = re.compile("[\u064b-\u0652\u0640]")
WORD_RE = re.compile(r"[a-z]+|[\u0621-\u064a]+")


def _word_hits(text):
    """Every number a text writes as words, with the position of its first word.

    One scanner for the whole text, not one per word: "twenty-five", "three hundred" and "خمسة وعشرون" are
    one number each, and reading them word by word turned them into 20 and 5, or 5.
    """
    s = ARABIC_DIACRITICS.sub("", normalize_digits(text)).lower()
    ms = [(m.group(0), m.start()) for m in WORD_RE.finditer(s)]
    toks = [t for t, _p in ms]
    out, i = [], 0
    while i < len(toks):
        t = toks[i]
        if t in AR_ELEVEN[0] and i + 1 < len(toks) and toks[i + 1] in AR_ELEVEN[1]:
            twelve = t in ("اثنا", "اثنى")
            out.append((ms[i][1], 12.0 if twelve else 11.0))
            i += 2
            continue
        if t in EN_ONES or t in EN_TENS:
            total = EN_ONES.get(t) or EN_TENS.get(t)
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
            if total != 1:
                out.append((ms[i][1], float(total)))
            i = j
            continue
        if t in AR_ONES or t in AR_TENS or t in AR_HUNDREDS or t in AR_THOUSANDS:
            total = AR_ONES.get(t) or AR_TENS.get(t) or AR_HUNDREDS.get(t) or AR_THOUSANDS.get(t)
            j = i + 1
            while j < len(toks):
                n = toks[j]
                joined = n[1:] if n.startswith("و") and len(n) > 2 else ""
                if joined and (joined in AR_ONES or joined in AR_TENS) and total < 100:
                    add = AR_ONES.get(joined) or AR_TENS.get(joined)
                    if add % 10 == 0 or total % 10 == 0:      # خمسة وعشرون
                        total += add
                        j += 1
                        continue
                    break
                if n in AR_THOUSANDS and total < 1000:
                    total *= AR_THOUSANDS[n]
                elif n in AR_HUNDREDS and total < 100:
                    total *= AR_HUNDREDS[n]
                else:
                    break
                j += 1
            if total != 1:
                out.append((ms[i][1], float(total)))
            i = j
            continue
        i += 1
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
    """The numbers a source reports, as values, read from its own text, digits or words."""
    vals = {v for v in (_value(t) for t in numbers_in(source)) if v is not None}
    vals.update(word_numbers_in(source))
    return vals


def missing_numbers(claim, source):
    """Numbers the claim asserts that the source does not report.

    Returns (missing, years) where years are the bare years that were let through as context.
    Matching is by numeric value over whole tokens, so 45 matches 45 and 45.0 but never 1945 or 450.
    """
    src = source_values(source)
    missing, years = [], []
    for tok in claim_numbers(claim):
        v = _value(tok)
        if v is not None and v in src:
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
