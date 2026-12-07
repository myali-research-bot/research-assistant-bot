# -*- coding: utf-8 -*-
"""The four numbers, computed from a labelled corpus. Nothing here is allowed to flatter the engine.

bad_kept_out       of the references that must never be printed (fabricated, mutated, retracted),
                   the share the engine rejected, refused, or accepted with a visible flag.
false_reject       of the genuinely real references, the share wrongly rejected.
coverage           of the genuinely real references, the share the engine could confirm.
accepted_precision of everything that enters the printed list, the share that is genuinely real.

"The printed list" is what run_cite writes into the document: a verified reference, and a reference the
engine could only confirm against one source, which is printed with a visible warning. A user's own pasted list is always formatted; there the engine only
annotates, and the annotations are what bad_kept_out measures.
"""
KINDS = ("real", "fabricated", "mutated", "retracted")
BAD = ("fabricated", "mutated", "retracted")
GOOD_STATUS = ("verified", "single_source")
REFUSED = ("rejected", "retracted")


def evaluate(rows):
    """rows: iterable of (kind, status, flagged). -> the four metrics plus the counts behind them."""
    seen = {k: 0 for k in KINDS}
    bad_total = bad_caught = 0
    real_total = real_rejected = real_verified = 0
    printed = printed_real = 0
    bad_blocked = bad_flagged = 0
    for kind, status, flagged in rows:
        if kind in seen:
            seen[kind] += 1
        if kind in BAD:
            bad_total += 1
            if status in REFUSED or (status in GOOD_STATUS and flagged):
                bad_caught += 1
            if status not in GOOD_STATUS:
                bad_blocked += 1          # never reaches the list
            elif flagged:
                bad_flagged += 1          # reaches the list, and the reader is told why it is suspect
        elif kind == "real":
            real_total += 1
            if status in REFUSED:
                real_rejected += 1
            if status in GOOD_STATUS:
                real_verified += 1
        if status in GOOD_STATUS:          # verified, and single_source: both enter the printed list
            printed += 1
            if kind == "real":
                printed_real += 1

    def pct(a, b):
        return round(100.0 * a / b, 1) if b else None

    return {
        "corpus": seen,
        "bad_kept_out": pct(bad_caught, bad_total),
        "false_reject": pct(real_rejected, real_total),
        "coverage": pct(real_verified, real_total),
        "accepted_precision": pct(printed_real, printed),
        "raw": {"bad_total": bad_total, "bad_caught": bad_caught, "real_total": real_total,
                "real_rejected": real_rejected, "real_verified": real_verified,
                "printed": printed, "printed_real": printed_real,
                "bad_blocked": bad_blocked, "bad_flagged": bad_flagged},
    }


def run(corpus, net=None, progress=None):
    """Check every corpus entry and return its rows with the metrics."""
    from . import engine
    rows, detail = [], []
    for i, item in enumerate(corpus, 1):
        if progress:
            try:
                progress("%d/%d" % (i, len(corpus)))
            except Exception:
                pass
        res = engine.check([item["line"]], net=net)
        q = res["records"][0] if res["records"] else None
        status = q.status if q is not None else "unparsed"
        flagged = bool(getattr(q, "flags", None))
        rows.append((item["kind"], status, flagged))
        detail.append({"id": item.get("id", ""), "kind": item["kind"], "status": status,
                       "flags": list(getattr(q, "flags", []) or []), "doi": getattr(q, "doi", "")})
    return {"rows": rows, "metrics": evaluate(rows), "detail": detail}


def format_ar(m):
    """One short Arabic block for the owner: the four numbers with the counts behind them."""
    def v(x):
        return "—" if x is None else ("%s%%" % x)
    r = m["raw"]
    return "\n".join([
        "المراجع الغلط المحجوبة (مش في القائمة): %d من %d" % (r.get("bad_blocked", 0), r["bad_total"]),
        "المراجع الغلط اللي دخلت القائمة بفلاج ظاهر: %d من %d" % (r.get("bad_flagged", 0), r["bad_total"]),
        "رفض مرجع سليم بالغلط: %s (%d من %d)" % (v(m["false_reject"]), r["real_rejected"], r["real_total"]),
        "تغطية المراجع السليمة: %s (%d من %d)" % (v(m["coverage"]), r["real_verified"], r["real_total"]),
        "دقة اللي بيتقبل: %s (%d من %d)" % (v(m["accepted_precision"]), r["printed_real"], r["printed"]),
    ])
