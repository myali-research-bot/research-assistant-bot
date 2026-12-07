# -*- coding: utf-8 -*-
"""The engine's own sentence about a source, built only from fields it extracted itself.

A writer's prose in one language cannot be checked against an abstract in another, so the engine refuses it rather than
translating a claim across the gap. What the engine can still say, in the document's own language, is what it read: the
design, the sample, the numbers with the units the abstract gives them, and the direction the abstract reports. Every
word of that sentence comes from a field, so the sentence can be re-checked from the same fields before it prints.
"""
import re

from . import stats

DESIGN_LABEL = {
    "experiment": ("تصميم تجريبي", "experimental design"),
    "survey": ("تصميم مسحي", "survey design"),
    "qualitative": ("تصميم نوعي", "qualitative design"),
    "longitudinal": ("تصميم طولي", "longitudinal design"),
    "meta": ("مراجعة منهجية", "systematic review"),
    "case": ("دراسة حالة", "case study"),
}
UNIT_LABEL = {
    "pct": ("%", "%"), "week": ("أسابيع", "weeks"), "month": ("أشهر", "months"), "day": ("أيام", "days"),
    "year": ("سنوات", "years"), "school": ("مدارس", "schools"), "pupil": ("تلاميذ", "pupils"),
    "teacher": ("معلمين", "teachers"), "class": ("فصول", "classes"), "district": ("مناطق", "districts"),
    "session": ("جلسات", "sessions"), "hour": ("ساعات", "hours"), "minute": ("دقائق", "minutes"),
    "score": ("درجات", "scores"),
}
DIRECTION_LABEL = {"up": ("ارتفاع", "up"), "down": ("انخفاض", "down")}


def fields(src):
    """Everything the engine can read out of this source, as values, not as prose."""
    text = str((src or {}).get("text") or "")
    out = {"design": "", "sample": 0, "numbers": [], "direction": "", "significant": False}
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
    out["numbers"] = sorted([[float(v), sorted(axes)[0] if axes else ""] for v, axes in pairs.items()],
                            key=lambda x: (-x[0], x[1]))
    out["direction"] = (stats._claims_direction(text, "en") or stats._claims_direction(text, "ar") or "")
    out["significant"] = bool(stats._evidenced([text], "sig"))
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
    if f["direction"]:
        parts.append(("اتجاه النتيجة: %s" % DIRECTION_LABEL[f["direction"]][0]) if lang == "ar" else
                     ("direction: %s" % DIRECTION_LABEL[f["direction"]][1]))
    if f["significant"]:
        parts.append("دلالة إحصائية معلنة" if lang == "ar" else "reported significance")
    if not parts:
        return {"text": "", "fields": f, "source": str((src or {}).get("id") or "")}
    if lang == "ar":
        text = "من دراسة %s: %s." % (cite, "، و".join(parts))
    else:
        text = "From %s: %s." % (cite, "; ".join(parts))
    return {"text": text, "fields": f, "source": str((src or {}).get("id") or ""),
            "doi": str((src or {}).get("doi") or "")}


def verify(rec, src):
    """The sentence still says exactly what the source's fields say, re-read from the abstract."""
    if not isinstance(rec, dict) or not str(rec.get("text") or "").strip():
        return False
    now = fields(src)
    if rec.get("fields") != now:
        return False
    text = str(rec.get("text") or "")
    for value, unit in now["numbers"]:
        token = _number(value, unit, "ar")
        token_en = _number(value, unit, "en")
        if token not in text and token_en not in text:
            return False
    return True
