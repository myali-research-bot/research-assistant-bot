# -*- coding: utf-8 -*-
"""The deterministic half of the claim-support check: a number the source does not contain.

The model may say a claim "could be supported" by an abstract, and it may be wrong. A number that
does not appear anywhere in the cited source cannot be supported by that source, whatever a model
says. This module answers only that question, with no model involved.

Deliberate limit: a bare four-digit year (1900-2099) is treated as temporal context and is counted,
not dropped. Everything else, including percentages, decimals, counts and numbers with units, must
be found in the source or the claim loses its citation.
"""
import re

AR_DIGITS = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u06f0\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9",
                          "01234567890123456789")
NUM_RE = re.compile(r"\d+(?:[.,\u066b\u066c]\d+)*")
YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")


def normalize_digits(s):
    """Arabic-Indic and Persian digits become ASCII, so ٤٥ and 45 are the same number."""
    return str(s or "").translate(AR_DIGITS)


def _canon(tok):
    """12,5 / 12.5 / 12٫5 -> 12.5 ; 1,250 -> 1250 ; keep digits only, so formatting never hides a match."""
    t = tok.replace("\u066b", ".").replace("\u066c", ",")
    if "," in t and "." in t:
        t = t.replace(",", "")
    elif t.count(",") == 1 and len(t.split(",")[-1]) == 3 and len(t.split(",")[0]) <= 3:
        t = t.replace(",", "")            # thousands separator: 1,250
    else:
        t = t.replace(",", ".")           # decimal comma: 12,5
    return t.strip(".")


def numbers_in(text):
    """Every numeric token in the text, canonicalised, in order of appearance."""
    return [_canon(m.group(0)) for m in NUM_RE.finditer(normalize_digits(text))]


def is_year(tok):
    return bool(YEAR_RE.match(str(tok or "")))


def missing_numbers(claim, source):
    """Numbers in the claim that the source does not contain.

    Returns (missing, years_only) where years_only are the bare years that were let through.
    """
    src = set(numbers_in(source))
    src_txt = normalize_digits(source)
    missing, years = [], []
    for tok in numbers_in(claim):
        if tok in src or tok in src_txt:
            continue
        if is_year(tok):
            years.append(tok)
            continue
        missing.append(tok)
    return missing, years


def claim_gate(sentence, source):
    """(ok, missing, years). ok is False only when a quantitative number is absent from the source."""
    missing, years = missing_numbers(sentence, source)
    return (not missing), missing, years
