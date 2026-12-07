# -*- coding: utf-8 -*-
"""The public face of the academic engine: lines in, checked references out.

Nothing here decides that a reference is good because it looks good. Every
reference is checked against the registries, and the answer the user gets is
only what those sources actually said. A source that did not answer is reported
as a source that did not answer, never as evidence against the reference.
"""
import time

from . import refs as refparse
from .refs import normalise, parse_line, parse_lines   # re-exported: callers import academic.engine only
from .verify import verify_reference

STATUS_AR = {
    "verified": "متحقق",
    "single_source": "مصدر واحد",
    "unverified": "مش متحقق",
    "rejected": "مرفوض",
    "retracted": "مسحوب",
}
GOOD = ("verified",)
# every flag verify.py sets has a wording here, and nothing else: a missing key printed the raw English
# name inside an Arabic line, and a key nothing sets hid the gap (t_flags_arabic checks both directions)
FLAG_AR = {
    "year_differs": "السنة في المرجع مختلفة سنة واحدة عن السنة المسجلة",
    "year_differs_major": "السنة في المرجع مختلفة أكتر من سنة عن السنة المسجلة",
    "doi_from_registry": "الـDOI جاي من السجل مش من المرجع",
    "redirect_mismatch": "الـDOI بيودّي على بحث تاني",
    "script_differs": "العنوان مطابق للسجل بعد المقارنة بالعنوان الإنجليزي",
    "title_prefix": "العنوان في المرجع مختصر، والسجل فيه العنوان كامل",
    "title_extra": "المرجع فيه كلام بعد العنوان مش موجود في السجل",
    "correction_or_concern": "فيه تصحيح أو بيان قلق مسجل على البحث",
}
SOFT = ("single_source",)
# The registry explains a rejection in English, and that sentence used to be pasted into an Arabic line:
# it ran the wrong way inside the RTL paragraph, so the end of it was cut off. The code is kept, the
# sentence is said in Arabic. A code we do not know says so instead of dropping English into the line.
REASON_AR = {
    "R1": "الـDOI مش مسجل على doi.org",
    "R2": "مفيش سجل في المصادر بعنوان مطابق كفاية",
    "R3": "مفيش تطابق في المؤلف أو العنوان مع السجل",
    "R7": "البحث مسحوب أو متشال",
    "R9": "كل المصادر كانت مش متاحة وقت الفحص",
    "R13": "الـDOI بيوصل لبحث تاني",
}
_MARKS = ("\u2705", "\u26a0\ufe0f", "\u26a0", "\u274c", "\U0001f6ab", "\u2753", "\u23f3", "\u2022")


def reason_ar(text):
    """One reason, in Arabic, with its code kept so the owner can trace it."""
    s = str(text or "").strip()
    if not s:
        return "من غير سبب مسجل"
    code = s.split(":", 1)[0].strip() if ":" in s else ""
    if code in REASON_AR:
        return "%s (كود %s)" % (REASON_AR[code], code)
    return "سبب مش متسجل بالعربي (كود %s)" % (code or "بدون كود")


def plain_ar(text):
    """A line without the symbol in front: the Arabic font in the file draws several of them as a box."""
    s = str(text or "")
    changed = True
    while changed:
        changed = False
        for m in _MARKS:
            if s.startswith(m):
                s = s[len(m):].lstrip()
                changed = True
    return s
DEFAULT_LIMIT = 25
DEFAULT_DEADLINE = 90.0


def _label(ref):
    a = (ref.get("authors") or [""])[0]
    fam = str(a).split(",")[0].strip()
    y = ref.get("year") or ""
    t = (ref.get("title_full") or ref.get("title") or "")[:40]
    return ("%s %s" % (fam, y)).strip() or t or "(بدون عنوان)"


def check(items, net=None, progress=None, limit=DEFAULT_LIMIT, deadline=DEFAULT_DEADLINE):
    """Check every reference. -> dict(records, unparsed, counts, skipped, errors).

    items may be strings (as the bot receives them) or dicts. `limit` caps how many
    are checked in one call so the user is never left waiting on a long list; the
    rest are reported as not checked, not as verified.
    """
    from . import http
    # one shared client for the whole process (so the per-host limits apply across references), and a
    # per-request view of it (so one dead host cannot silence the next customer's checks)
    net = net or http.shared()
    if hasattr(net, "for_request"):
        net = net.for_request()
    parsed, unparsed = refparse.normalise(items)
    todo = parsed[:max(0, int(limit))]
    skipped = parsed[len(todo):]
    t0 = time.time()
    records, errors = [], []
    for i, ref in enumerate(todo, 1):
        if progress:
            try:
                progress("🔎 بفحص المراجع %d/%d" % (i, len(todo)))
            except Exception:
                pass
        if deadline and time.time() - t0 > deadline:
            errors.append((i, "deadline"))
            continue
        try:
            records.append(verify_reference(ref, net=net))
        except Exception as ex:                      # one bad reference never kills the list
            errors.append((i, "%s: %s" % (type(ex).__name__, str(ex)[:120])))
    counts = {"verified": 0, "single_source": 0, "unverified": 0, "rejected": 0, "retracted": 0,
              "flagged": 0, "not_checked": len(skipped) + len(errors), "unparsed": len(unparsed)}
    for q in records:
        counts[q.status] = counts.get(q.status, 0) + 1
        if getattr(q, "flags", None):
            counts["flagged"] += 1
    return {"records": records, "unparsed": unparsed, "counts": counts,
            "skipped": skipped, "errors": errors, "checked": len(records)}


def summary_ar(res):
    """One short line the user can read at a glance."""
    c = res["counts"]
    total = c["verified"] + c["single_source"] + c["unverified"] + c["rejected"] + c["retracted"]
    if not total:
        return "📚 مفيش مراجع اتفحصت."
    head = "📚 فحص المراجع: %d من %d متحقق" % (c["verified"], total)
    bits = []
    if c.get("flagged"):
        bits.append("فيه اختلاف %d" % c["flagged"])
    if c["single_source"]:
        bits.append("مصدر واحد %d" % c["single_source"])
    if c["unverified"]:
        bits.append("مش متحقق %d" % c["unverified"])
    if c["rejected"]:
        bits.append("مرفوض %d" % c["rejected"])
    if c["retracted"]:
        bits.append("مسحوب %d" % c["retracted"])
    if c["unparsed"]:
        bits.append("سطور مش مقروءة %d" % c["unparsed"])
    if c["not_checked"]:
        bits.append("متحققش %d" % c["not_checked"])
    return head + (" | " + " · ".join(bits) if bits else " ✅")


def details_ar(res, max_lines=12):
    """The per-reference lines: only what was actually found, with the reason."""
    out = []
    for q in res["records"]:
        ref = q.reference or {}
        if q.status in GOOD and not getattr(q, "flags", None):
            out.append("✅ %s — متحقق (%s)" % (_label(ref), q.doi or "من غير DOI"))
            continue
        if q.status in GOOD:
            # verified, but not identical: the difference is the whole point, so it is shown, never swallowed
            why = "; ".join(FLAG_AR.get(f, f) for f in q.flags)
            extra = (" | " + reason_ar((q.reasons or [""])[0])) if q.reasons else ""
            out.append("⚠️ %s — متحقق بس فيه اختلاف: %s%s" % (_label(ref), why, extra))
            continue
        why = reason_ar(q.reasons[0]) if q.reasons else "من غير سبب مسجل"
        if q.status in SOFT:
            out.append("⚠️ %s — مصدر واحد بس: %s" % (_label(ref), why))
        elif q.status == "retracted":
            out.append("🚫 %s — البحث مسحوب: %s" % (_label(ref), why))
        elif q.status == "rejected":
            out.append("❌ %s — مرفوض: %s" % (_label(ref), why))
        else:
            out.append("⚠️ %s — مش متحقق: %s" % (_label(ref), why))
        if len(out) >= max_lines:
            out.append("… وفيه %d مرجع كمان" % max(0, len(res["records"]) - max_lines))
            break
    for i, line in res["unparsed"][:6]:
        out.append("❓ سطر %d مش قادر أقراه كمرجع: %s" % (i, line[:90]))
    if res["skipped"]:
        out.append("⏳ %d مرجع زيادة ماتفحصوش في النداء ده (حد أقصى %d في المرة)." % (len(res["skipped"]), DEFAULT_LIMIT))
    if res["errors"]:
        out.append("⚠️ %d مرجع حصل فيهم خطأ أثناء الفحص، مش متحققين." % len(res["errors"]))
    return out
