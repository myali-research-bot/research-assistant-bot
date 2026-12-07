# -*- coding: utf-8 -*-
"""The engine's own sentence about a source, built only from fields it extracted itself.

A writer's prose in one language cannot be checked against an abstract in another, so the engine refuses it rather than
translating a claim across the gap. What the engine can still say, in the document's own language, is what it read: the
design, the sample, and the numbers with the units the abstract gives them. The engine composes no claim about
direction and none about significance: those are the two things an abstract can deny in a sentence that still contains
the words, and a field the engine cannot establish is left out rather than filled with a default. Every word of the
sentence comes from a field, so the sentence can be re-checked against the abstract before it prints.
"""
import re

from . import claims, stats

DESIGN_LABEL = {
    "experiment": ("تصميم تجريبي", "experimental design"),
    "survey": ("تصميم مسحي", "survey design"),
    "qualitative": ("تصميم نوعي", "qualitative design"),
    "longitudinal": ("تصميم طولي", "longitudinal design"),
    "meta": ("مراجعة منهجية", "systematic review"),
    "case": ("دراسة حالة", "case study"),
    "quasi": ("تصميم شبه تجريبي", "quasi-experimental design"),
}
UNIT_LABEL = {
    "pct": ("%", "%"), "week": ("أسابيع", "weeks"), "month": ("أشهر", "months"), "day": ("أيام", "days"),
    "year": ("سنوات", "years"), "school": ("مدارس", "schools"), "pupil": ("تلاميذ", "pupils"),
    "teacher": ("معلمين", "teachers"), "class": ("فصول", "classes"), "district": ("مناطق", "districts"),
    "session": ("جلسات", "sessions"), "hour": ("ساعات", "hours"), "minute": ("دقائق", "minutes"),
    "score": ("درجات", "scores"), "point": ("نقاط", "points"), "sd": ("انحراف معياري", "SD"),
    "ci": ("فاصل ثقة", "CI"), "iqr": ("مدى ربيعي", "IQR"),
}
DIRECTION_LABEL = {"up": ("ارتفاع", "up"), "down": ("انخفاض", "down")}


def fields(src):
    """Everything the engine can read out of this source, as values, not as prose."""
    text = str((src or {}).get("text") or "")
    out = {"design": "", "sample": 0, "numbers": []}
    if not text.strip():
        return out
    from . import litreview
    design = litreview.design_of(text) or {}
    key = str(design.get("key") or "")
    out["design"] = key if key in DESIGN_LABEL else ""
    sample = litreview.sample_of(text) or {}
    try:
        out["sample"] = int(sample.get("n") or 0)
    except (TypeError, ValueError):
        out["sample"] = 0
    pairs = stats._number_pairs(text)
    # a year is not a reported value: "reported values: 2896 pupils, 2025, 2024" says the study reported two numbers
    # it never reported. A four-digit number with no unit in the calendar range is the year the study ran.
    out["numbers"] = sorted([[float(v), sorted(axes)[0] if axes else ""] for v, axes in pairs.items()
                             if not (not axes and 1900 <= float(v) <= 2100)],
                            key=lambda x: (-x[0], x[1]))
    return out


def _number(value, unit, lang):
    v = int(value) if float(value) == int(value) else value
    label = UNIT_LABEL.get(unit, ("", ""))[0 if lang == "ar" else 1]
    return ("%s%s" % (v, label) if unit == "pct" else "%s %s" % (v, label)).strip()


def build(src, lang="ar"):
    """One sentence, from the fields of this source, in the document's language."""
    lang = "en" if str(lang).lower().startswith("en") else "ar"
    f = fields(src)
    name = str((src or {}).get("surname") or "")
    year = str((src or {}).get("year") or "")
    cite = "%s (%s)" % (name, year) if name and year else (name or "")
    parts = []
    if f["design"]:
        parts.append(DESIGN_LABEL[f["design"]][0 if lang == "ar" else 1])
    if f["sample"]:
        parts.append(("عينة %d" % f["sample"]) if lang == "ar" else ("sample of %d" % f["sample"]))
    if f["numbers"]:
        vals = "، ".join(_number(v, u, lang) for v, u in f["numbers"][:4]) if lang == "ar" else \
            ", ".join(_number(v, u, lang) for v, u in f["numbers"][:4])
        parts.append(("أرقام معلنة: %s" % vals) if lang == "ar" else ("reported values: %s" % vals))
    if not parts:
        return {"text": "", "fields": f, "source": str((src or {}).get("id") or "")}
    if lang == "ar":
        text = "من دراسة %s: %s." % (cite, "، و".join(parts))
    else:
        text = "From %s: %s." % (cite, "; ".join(parts))
    return {"text": text, "fields": f, "source": str((src or {}).get("id") or ""),
            "doi": str((src or {}).get("doi") or "")}


def verify(rec, src):
    """The sentence still says exactly what the source's fields say, re-read from the abstract.

    Half of this is a check and half of it is a comparison of a value with itself. The numbers are a check: every
    number in the sentence has to be a number the abstract carries. The design is not: the record's design comes from
    litreview.designs_in, and this compares it with litreview.designs_in on the same abstract, so a wrong design that
    both readings agree on passes. An independent design check would need a second design reader that does not share
    the first one's rules; two readers built from the same word list would agree by construction, and two that
    disagree would need an arbiter the engine does not have. So the design half is stated here as what it is: the
    design is re-read, not checked.
    """
    if not isinstance(rec, dict) or not str(rec.get("text") or "").strip():
        return False
    text = str(rec.get("text") or "")
    abstract = str((src or {}).get("text") or "")
    if not abstract.strip():
        return False
    fields = rec.get("fields") or {}
    design = str(fields.get("design") or "")
    if design:
        from . import litreview
        if design not in [d.get("key") for d in litreview.designs_in(abstract)]:
            return False          # the design word has to be one the abstract asserts, not one it denies
    said = stats._number_pairs(claims.strip_citations(text))
    theirs = stats._number_pairs(abstract)
    if not said:
        # a sentence that reports the design and no number still says something the abstract has to carry, and the
        # design was checked above; only a sentence with nothing to check is refused
        return bool(design) and design in [d.get("key") for d in litreview.designs_in(abstract)]
    for value, axes in said.items():
        if value not in theirs:
            return False
        unknown = "?" in axes          # a unit the engine could not read
        known = set(axes) - {"?"}
        if unknown and "?" not in theirs.get(value, set()):
            return False
        if known and not (known & theirs.get(value, set())):
            return False          # the sentence gives this number a unit the abstract does not give it
    for word in ("اتجاه", "دلالة", "direction", "significan"):
        if word in text.lower():
            return False          # the engine composes no claim about direction or significance at all
    return True
