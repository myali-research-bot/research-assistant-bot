# -*- coding: utf-8 -*-
"""The statistics of a research section: computed here, checked here, and refused here when they cannot be run.

The distributions already live in dist.py and are tested against printed tables. This module is the layer above
them: it decides whether a test may run at all, runs it on data that exists, prints the numbers only when it has
recomputed them, and refuses a sentence that carries a statistic nothing computed.

Two rules are enforced mechanically, not by good intentions:
 - a test that was not run has no p-value. It carries the reason instead, and the sentence the engine prints for it
   says so;
 - every number in the section's prose has to appear in a computed result's own sentence. A p-value the engine did
   not produce cannot be printed, and "significant" cannot be said when nothing came out significant.
"""
import math
import re

from . import claims, dist

ALPHA = 0.05
COMPUTED = "computed"
NOT_RUN = "not_run"

NUM_RE = re.compile(r"\d+(?:[.,]\d+)*|\.\d+")
THOUSANDS = re.compile(r"^\d{1,3}(?:,\d{3})+$")
MAX_VALUES = 200000
MAX_GROUPS = 50
MAX_TABLE_CELLS = 5000
SIG_WORDS_AR = ("دال", "دالة", "دالاً", "معنوي", "معنوية", "دلالة إحصائية")
SIG_WORDS_EN = ("significant", "significance", "significantly")


class NotRun(Exception):
    """Raised when a test may not run. The reason is printed to the reader instead of a result."""


def _f(x, dp=2):
    return ("%." + str(dp) + "f") % float(x)


def _canon(tok):
    """A number as the text writes it -> a float. "1,000" is a thousand; "12,5" is twelve and a half.

    A comma between two digits is only a decimal point when it is not a thousands grouping; reading "1,000" as 1.0
    would let a sample of a thousand pupils be printed as a sample of one.
    """
    t = str(tok).strip().replace("\u066b", ".").replace("\u066c", "")
    t = claims.normalize_digits(t)
    if THOUSANDS.match(t):
        t = t.replace(",", "")
    else:
        t = t.replace(",", ".")
    try:
        return float(t)
    except Exception:
        return None


def _mean(v):
    return sum(v) / float(len(v))


def _sd(v):
    m = _mean(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / float(len(v) - 1))


def _median(v):
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


_CTRL = re.compile(r"[\x00-\x1f\x7f\u2028\u2029]+")
REASON_MAX = 240


def _clean_reason(reason):
    """A reason as it may be printed: one plain line, no control characters, no markup, bounded in length.

    A reason reaches the reader unfiltered, so it cannot be whatever an exception happened to say: a newline would
    break the sentence it lands in, and angle brackets or a code fence would let text from a failing input pose as
    something other than a reason.
    """
    s = _CTRL.sub(" ", str(reason or ""))
    s = re.sub(r"\s+", " ", s).strip()
    for a, b in (("<", "("), (">", ")"), ("{", "("), ("}", ")"), ("`", "'"), ("|", "/")):
        s = s.replace(a, b)
    if len(s) > REASON_MAX:
        s = s[:REASON_MAX - 1].rstrip() + "\u2026"
    return s or "no reason was recorded"


def _result(test, inputs, values=None, reason="", note=""):
    return {"test": test, "status": COMPUTED if values is not None else NOT_RUN, "inputs": dict(inputs or {}),
            "values": dict(values or {}), "reason": _clean_reason(reason), "note": note}


def _nums(values):
    """The numbers in a column, with anything that is not a finite number refused rather than carried along.

    NaN compares False against everything, including itself, so a NaN that reaches a result would pass a tolerance
    check and print as a number. It never gets that far.
    """
    vals = list(values or [])
    if len(vals) > MAX_VALUES:
        raise NotRun("the column holds %d values; this engine will not process more than %d in one test"
                     % (len(vals), MAX_VALUES))
    out = []
    for x in vals:
        if isinstance(x, bool) or not isinstance(x, (int, float)):
            continue
        if not math.isfinite(float(x)):
            raise NotRun("the column holds a value that is not a finite number, so nothing can be computed from it")
        out.append(float(x))
    return out


# ---------------------------------------------------------------- the recipes: one function per test, recomputable
def _describe_run(values):
    v = _nums(values)
    if len(v) < 2:
        raise NotRun("a standard deviation needs at least two values; %d was supplied" % len(v))
    return {"n": len(v), "mean": _mean(v), "median": _median(v), "min": min(v), "max": max(v),
            "sd": _sd(v), "se": _sd(v) / math.sqrt(len(v))}


def _t_run(a, b=None, mu=0.0, paired=False):
    a = _nums(a)
    if b is None:
        if len(a) < 2:
            raise NotRun("a one-sample t test needs at least two values; %d were supplied" % len(a))
        if _sd(a) == 0:
            raise NotRun("the values do not vary, so the standard error is zero and t is undefined")
        m, s, n = _mean(a), _sd(a), len(a)
        t = (m - mu) / (s / math.sqrt(n))
        return {"n": n, "mean": m, "sd": s, "mu": float(mu), "stat": t, "df": n - 1,
                "p": dist.t_p(t, n - 1), "effect": (m - mu) / s, "effect_name": "d"}
    b = _nums(b)
    if paired:
        if len(a) != len(b):
            raise NotRun("a paired test needs the same number of pairs on both sides (%d and %d)" % (len(a), len(b)))
        if len(a) < 2:
            raise NotRun("a paired test needs at least two pairs; %d were supplied" % len(a))
        d = [x - y for x, y in zip(a, b)]
        if _sd(d) == 0:
            raise NotRun("every pair differs by the same amount, so the standard error is zero and t is undefined")
        n = len(d)
        t = _mean(d) / (_sd(d) / math.sqrt(n))
        return {"n": n, "mean_diff": _mean(d), "sd_diff": _sd(d), "stat": t, "df": n - 1,
                "p": dist.t_p(t, n - 1), "effect": _mean(d) / _sd(d), "effect_name": "d"}
    if len(a) < 2 or len(b) < 2:
        raise NotRun("an independent t test needs at least two values in each group (%d and %d)" % (len(a), len(b)))
    n1, n2 = len(a), len(b)
    m1, m2, s1, s2 = _mean(a), _mean(b), _sd(a), _sd(b)
    sp2 = ((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / float(n1 + n2 - 2)
    if sp2 <= 0:
        raise NotRun("neither group varies, so the pooled standard deviation is zero and t is undefined")
    se = math.sqrt(sp2 * (1.0 / n1 + 1.0 / n2))
    t = (m1 - m2 - mu) / se
    df = n1 + n2 - 2
    sp = math.sqrt(sp2)
    return {"n1": n1, "n2": n2, "mean1": m1, "mean2": m2, "sd1": s1, "sd2": s2, "sp": sp, "mu": float(mu),
            "stat": t, "df": df, "p": dist.t_p(t, df), "effect": (m1 - m2) / sp, "effect_name": "d"}


def _anova_run(groups):
    supplied = list(groups or [])
    if len(supplied) > MAX_GROUPS:
        raise NotRun("%d groups were supplied; this engine will not compare more than %d in one test"
                     % (len(supplied), MAX_GROUPS))
    gs = [_nums(g) for g in supplied]
    if len(gs) < 2:
        raise NotRun("a one-way ANOVA needs at least two groups; %d were supplied" % len(gs))
    # an empty group is not dropped: dropping it silently prints a k smaller than the design the student described,
    # and the degrees of freedom that follow from that k are wrong for their data
    for i, g in enumerate(gs, 1):
        if not g:
            raise NotRun("group %d is empty, so it cannot be compared; fill it in or leave it out of the design" % i)
    for i, g in enumerate(gs, 1):
        if len(g) < 2:
            raise NotRun("group %d has %d value(s); every group needs at least two" % (i, len(g)))
    if sum(len(g) for g in gs) > MAX_VALUES:
        raise NotRun("the groups hold more than %d values in total" % MAX_VALUES)
    k = len(gs)
    n = sum(len(g) for g in gs)
    grand = _mean([x for g in gs for x in g])
    ssb = sum(len(g) * (_mean(g) - grand) ** 2 for g in gs)
    ssw = sum(sum((x - _mean(g)) ** 2 for x in g) for g in gs)
    df1, df2 = k - 1, n - k
    if ssw <= 0:
        raise NotRun("there is no variation inside the groups, so F is undefined")
    f = (ssb / df1) / (ssw / df2)
    return {"k": k, "n": n, "ssb": ssb, "ssw": ssw, "stat": f, "df": df1, "df2": df2,
            "p": dist.f_sf(f, df1, df2), "effect": ssb / (ssb + ssw), "effect_name": "eta2"}


def _chi2_run(table):
    supplied = list(table or [])
    if any(not r for r in supplied):
        raise NotRun("one of the table's rows is empty, so the table cannot be read as it stands")
    cells = sum(len(r) for r in supplied)
    if cells > MAX_TABLE_CELLS:
        raise NotRun("the table holds %d cells; this engine will not test more than %d at once" % (cells, MAX_TABLE_CELLS))
    rows = []
    for i, r in enumerate(supplied, 1):
        row = []
        for j, x in enumerate(r, 1):
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
                raise NotRun("cell %d, %d is not a finite count" % (i, j))
            if float(x) < 0:
                raise NotRun("cell %d, %d holds a negative count (%s), so the table is not a contingency table"
                             % (i, j, x))
            if int(x) != x:
                raise NotRun("cell %d, %d holds %s, and a count has to be a whole number" % (i, j, x))
            row.append(float(x))
        rows.append(row)
    if len(rows) < 2 or any(len(r) < 2 for r in rows):
        raise NotRun("a chi-square test needs a table of at least two rows and two columns")
    if len({len(r) for r in rows}) != 1:
        raise NotRun("the rows of the table are not the same length")
    r, c = len(rows), len(rows[0])
    tot = sum(sum(x) for x in rows)
    if tot <= 0:
        raise NotRun("the table holds no counts")
    row_t = [sum(x) for x in rows]
    col_t = [sum(rows[i][j] for i in range(r)) for j in range(c)]
    small = []
    chi = 0.0
    for i in range(r):
        for j in range(c):
            e = row_t[i] * col_t[j] / tot
            if e < 5:
                small.append("row %d, column %d (expected %.1f)" % (i + 1, j + 1, e))
            if e > 0:
                chi += (rows[i][j] - e) ** 2 / e
    if small:
        raise NotRun("the expected count is below 5 in %s, so the chi-square approximation does not hold"
                     % "; ".join(small[:3]))
    df = (r - 1) * (c - 1)
    return {"n": tot, "rows": r, "cols": c, "stat": chi, "df": df, "p": dist.chi2_sf(chi, df),
            "effect": math.sqrt(chi / (tot * min(r - 1, c - 1))), "effect_name": "V"}


def _corr_run(x, y):
    x, y = _nums(x), _nums(y)
    if len(x) != len(y):
        raise NotRun("the two columns hold %d and %d values" % (len(x), len(y)))
    n = len(x)
    if n < 3:
        raise NotRun("a correlation needs at least three pairs; %d were supplied" % n)
    mx, my = _mean(x), _mean(y)
    sxx = sum((v - mx) ** 2 for v in x)
    syy = sum((v - my) ** 2 for v in y)
    if sxx <= 0 or syy <= 0:
        raise NotRun("one of the columns does not vary, so r is undefined")
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    r = sxy / math.sqrt(sxx * syy)
    if abs(r) >= 1.0:
        raise NotRun("the two columns are perfectly linear, so the t for r is undefined")
    t = r * math.sqrt((n - 2) / (1 - r ** 2))
    return {"n": n, "r": r, "stat": t, "df": n - 2, "p": dist.t_p(t, n - 2), "effect": r, "effect_name": "r"}


def _reported_run(mean1, sd1, n1, mean2, sd2, n2):
    vals = [mean1, sd1, n1, mean2, sd2, n2]
    for v in vals:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise NotRun("a reported effect needs a finite number in every position")
    if sd1 < 0 or sd2 < 0:
        raise NotRun("a standard deviation cannot be negative (%s and %s were reported)" % (sd1, sd2))
    for name, n in (("first", n1), ("second", n2)):
        if int(n) != n:
            raise NotRun("the %s group's sample size has to be a whole number of cases; %s was reported" % (name, n))
    if n1 < 2 or n2 < 2:
        raise NotRun("a reported effect needs at least two cases in each group")
    sp2 = ((n1 - 1) * sd1 ** 2 + (n2 - 1) * sd2 ** 2) / float(n1 + n2 - 2)
    if sp2 <= 0:
        raise NotRun("the reported standard deviations are both zero, so the effect size is undefined")
    sp = math.sqrt(sp2)
    d = (mean1 - mean2) / sp
    # the standard error of d, not of a mean difference: the effect size's own sampling variance carries the term
    # d^2 / (2 (n1 + n2)), and leaving it out prints an interval that is too narrow
    se = math.sqrt(1.0 / n1 + 1.0 / n2 + (d ** 2) / (2.0 * (n1 + n2)))
    lo, hi = d - 1.96 * se, d + 1.96 * se
    return {"mean1": mean1, "sd1": sd1, "n1": n1, "mean2": mean2, "sd2": sd2, "n2": n2, "sp": sp,
            "effect": d, "effect_name": "d", "ci_low": lo, "ci_high": hi}


RECIPES = {"describe": _describe_run, "t_test": _t_run, "anova": _anova_run, "chi2": _chi2_run,
           "correlation": _corr_run, "reported_effect": _reported_run}


# ---------------------------------------------------------------- running one test
def run(test, **inputs):
    """Run one test -> a result record. A test that may not run comes back as NOT_RUN with its reason."""
    recipe = RECIPES.get(str(test or ""))
    if recipe is None:
        return _result(test, inputs, None, "there is no such test in the engine: %s" % test)
    try:
        values = recipe(**inputs)
    except NotRun as ex:
        return _result(test, inputs, None, str(ex))
    except Exception as ex:                       # a malformed input is a reason, never a result
        # the exception's own words never reach the reader: they are about this program, not about the student's data,
        # and they can carry a path, a repr or a fragment of an input into a sentence that is printed in the document
        res = _result(test, inputs, None, "the inputs could not be read as numbers for this test, so it was not run")
        res["error"] = {"type": type(ex).__name__, "message": _clean_reason(str(ex))[:120]}
        return res
    if values.get("p") is not None:
        values["alpha"] = ALPHA
        values["significant"] = bool(values["p"] < ALPHA)
    return _result(test, inputs, values)


def describe(values):
    return run("describe", values=values)


def t_test(a, b=None, mu=0.0, paired=False):
    return run("t_test", a=a, b=b, mu=mu, paired=paired)


def anova(groups):
    return run("anova", groups=groups)


def chi2(table):
    return run("chi2", table=table)


def correlation(x, y):
    return run("correlation", x=x, y=y)


def reported_effect(mean1, sd1, n1, mean2, sd2, n2):
    return run("reported_effect", mean1=mean1, sd1=sd1, n1=n1, mean2=mean2, sd2=sd2, n2=n2)


_NUM = r"\d+(?:[.,]\d+)?"
LABELS = {
    "mean": (r"(?:means?|averages?|\bm\b)", r"(?:المتوسط(?:ان|ين)?|متوسط)"),
    "sd": (r"(?:sd|s\.d\.|standard deviations?)", r"(?:الانحراف المعياري|انحراف معياري|ع\.م)"),
    "n": (r"(?:\bn\b|samples?|sample sizes?|participants?|pupils?|students?|cases?|children?|teachers?)",
          r"(?:حالة|حالات|طالب|طلاب|تلميذ|تلاميذ|مشارك|مشاركين|عينة|حجم العينة|أفراد|معلمين)"),
}


def _labelled(text, kind):
    """The values an abstract attaches to one kind of label: a mean, a standard deviation, or a sample size.

    "40 participants" puts 40 among the sample sizes and nowhere else, so a caller who says 40 is the mean is
    refused even though 40 does appear in the abstract. A number is only evidence for the quantity it is reported as.
    """
    en, ar = LABELS[kind]
    out = set()
    body = str(text or "")
    for lab in (en, ar):
        after = re.compile(lab + r"[^.\d\n]{0,24}?((" + _NUM + r")(?:\s*(?:and|,|\u060c|\u0648)\s*(" + _NUM + r")){0,5})",
                           re.I)
        for m in after.finditer(body):
            for tok in re.findall(_NUM, m.group(1)):
                v = _canon(tok)
                if v is not None:
                    out.add(round(v, 6))
        before = re.compile(r"(" + _NUM + r")\s*[^.\d\n]{0,14}?" + lab, re.I)
        for m in before.finditer(body):
            v = _canon(m.group(1))
            if v is not None:
                out.add(round(v, 6))
    return out


def _from_source(res, text, source, inputs):
    """Stamp a from_source record with what it was checked against, so the record can be checked again later.

    A refusal needs this as much as a result does: without the abstract it was refused against, verify() would compare
    the refusal with a fresh plain computation and the refusal could never be printed.
    """
    res["origin"] = "from_source"
    res["inputs"] = dict(inputs or {})
    res["source"] = {"id": (source or {}).get("id"), "doi": (source or {}).get("doi")}
    res["source_text"] = str(text or "")
    return res


def from_source(source, mean1, sd1, n1, mean2, sd2, n2):
    """An effect size recomputed from values a study reports - only when that study reports them as those values.

    Each value has to be attached, in the source's own abstract, to the label the caller gives it: a mean has to be
    reported as a mean, a standard deviation as a standard deviation, a sample size as a count of cases. Merely
    appearing somewhere is not enough. The result is labelled as recomputed from reported values, never as computed
    from the study's data, which the engine has never seen.
    """
    text = str((source or {}).get("text") or "")
    ins = {"mean1": mean1, "sd1": sd1, "n1": n1, "mean2": mean2, "sd2": sd2, "n2": n2}
    if not text.strip():
        return _from_source(_result("reported_effect", ins, None,
                                    "the source has no abstract, so the values it reports cannot be checked"),
                            text, source, ins)
    pools = {"mean": _labelled(text, "mean"), "sd": _labelled(text, "sd"), "n": _labelled(text, "n")}
    wrong = []
    for label, kind, v in (("a mean", "mean", mean1), ("a standard deviation", "sd", sd1), ("a sample size", "n", n1),
                           ("a mean", "mean", mean2), ("a standard deviation", "sd", sd2), ("a sample size", "n", n2)):
        try:
            val = round(float(v), 6)
        except Exception:
            val = None
        if val is None or val not in pools[kind]:
            wrong.append("%s of %s" % (label, v))
    if wrong:
        return _from_source(_result("reported_effect", ins, None,
                                    "the abstract does not report these values as such: %s" % ", ".join(wrong[:6])),
                            text, source, ins)
    res = reported_effect(mean1, sd1, n1, mean2, sd2, n2)
    if res.get("status") != COMPUTED:
        return _from_source(res, text, source, ins)
    name = (source or {}).get("id") or (source or {}).get("doi") or "the source"
    res["provenance"] = "source_checked"
    res["note"] = "recomputed from the values %s reports; the study's own data was never seen" % name
    return _from_source(res, text, source, ins)


# ---------------------------------------------------------------- is the result still what it says it is
def verify(res):
    """Recompute a result from its own inputs -> True when the numbers and the status still hold.

    This is the check that stops a result from being edited on its way to the page: a computed p-value that no
    longer follows from its inputs fails, and so does a NOT_RUN that the data would now allow.
    """
    if not isinstance(res, dict) or res.get("test") not in RECIPES:
        return False
    if res.get("origin") == "from_source":
        ins = res.get("inputs") or {}
        fresh = from_source({"id": (res.get("source") or {}).get("id"), "doi": (res.get("source") or {}).get("doi"),
                             "text": res.get("source_text") or ""},
                            ins.get("mean1"), ins.get("sd1"), ins.get("n1"),
                            ins.get("mean2"), ins.get("sd2"), ins.get("n2"))
        if fresh.get("status") != res.get("status"):
            return False
        if res.get("status") == NOT_RUN:
            # a refusal is only a refusal for the reason it was refused
            return _clean_reason(res.get("reason")) == _clean_reason(fresh.get("reason"))
        if fresh.get("provenance") != res.get("provenance"):
            return False
    else:
        fresh = run(res["test"], **(res.get("inputs") or {}))
        if fresh["status"] != res.get("status"):
            return False
        if fresh["status"] == NOT_RUN:
            # a refusal is only a refusal for the reason it was refused: an edited reason would print a lie
            return _clean_reason(res.get("reason")) == _clean_reason(fresh.get("reason"))
        if res.get("provenance") == "source_checked":
            return False          # the provenance label with no origin behind it: nothing was checked to earn it
    a, b = res.get("values") or {}, fresh["values"]
    if set(a) != set(b):
        return False
    for k in b:
        if isinstance(b[k], bool) or isinstance(b[k], str):
            if a.get(k) != b[k]:
                return False
            continue
        try:
            av, bv = float(a.get(k)), float(b[k])
        except Exception:
            return False
        if not (math.isfinite(av) and math.isfinite(bv)):
            return False
        if abs(av - bv) > 1e-9 * max(1.0, abs(bv)):
            return False
    return True


# ---------------------------------------------------------------- what the section may say
def paragraph(res, lang="ar"):
    """One sentence for one result, carrying every number it rests on. A test that did not run says why."""
    en = str(lang).lower().startswith("en")
    v = res.get("values") or {}
    if res.get("status") != COMPUTED:
        why = _clean_reason(res.get("reason"))
        return ("The %s was not run: %s." % (res.get("test"), why) if en
                else "الاختبار (%s) ماتعملش: %s." % (res.get("test"), why))
    t = res["test"]
    if t == "describe":
        if "sd" not in v:
            return paragraph(_result(t, {}, None, "no standard deviation was computed for these values"), lang)
        return ("%d values, mean %s, standard deviation %s, median %s, range %s to %s."
                % (v["n"], _f(v["mean"]), _f(v["sd"]), _f(v["median"]), _f(v["min"]), _f(v["max"])) if en
                else "%d قيمة، المتوسط %s، الانحراف المعياري %s، الوسيط %s، المدى من %s إلى %s."
                     % (v["n"], _f(v["mean"]), _f(v["sd"]), _f(v["median"]), _f(v["min"]), _f(v["max"])))
    if t == "t_test":
        if "n1" in v:
            base = ("Independent-samples t test: t(%d) = %s, %s, d = %s, on %d and %d cases (means %s and %s)."
                    % (v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n1"], v["n2"],
                       _f(v["mean1"]), _f(v["mean2"])) if en
                    else "اختبار t لعينتين مستقلتين: t(%d) = %s، %s، وحجم الأثر d = %s، على %d و%d حالة "
                         "(المتوسطان %s و%s)."
                         % (v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n1"], v["n2"],
                            _f(v["mean1"]), _f(v["mean2"])))
        elif "mean_diff" in v:
            base = ("Paired-samples t test: t(%d) = %s, %s, d = %s, on %d pairs (mean difference %s)."
                    % (v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n"], _f(v["mean_diff"])) if en
                    else "اختبار t لعينتين مرتبطتين: t(%d) = %s، %s، وحجم الأثر d = %s، على %d زوجاً "
                         "(متوسط الفرق %s)."
                         % (v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n"], _f(v["mean_diff"])))
        else:
            base = ("One-sample t test against %s: t(%d) = %s, %s, d = %s, on %d cases (mean %s)."
                    % (_f(v["mu"]), v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n"],
                       _f(v["mean"])) if en
                    else "اختبار t لعينة واحدة مقابل %s: t(%d) = %s، %s، وحجم الأثر d = %s، على %d حالة "
                         "(المتوسط %s)."
                         % (_f(v["mu"]), v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n"],
                            _f(v["mean"])))
        return base
    if t == "anova":
        return ("One-way ANOVA: F(%d, %d) = %s, %s, eta squared = %s, over %d groups and %d cases."
                % (v["df"], v["df2"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"], 3), v["k"], v["n"]) if en
                else "تحليل تباين أحادي: F(%d, %d) = %s، %s، ومربع إيتا = %s، على %d مجموعات و%d حالة."
                     % (v["df"], v["df2"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"], 3), v["k"], v["n"]))
    if t == "chi2":
        return ("Chi-square test of independence: chi2(%d) = %s, %s, Cramer's V = %s, on %d cases in a %dx%d table."
                % (v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n"], v["rows"], v["cols"]) if en
                else "اختبار كاي مربع للاستقلال: chi2(%d) = %s، %s، ومعامل كرامر V = %s، على %d حالة في جدول %d×%d."
                     % (v["df"], _f(v["stat"]), dist.p_text(v["p"]), _f(v["effect"]), v["n"], v["rows"], v["cols"]))
    if t == "correlation":
        return ("Pearson correlation: r = %s, t(%d) = %s, %s, on %d pairs."
                % (_f(v["r"], 3), v["df"], _f(v["stat"]), dist.p_text(v["p"]), v["n"]) if en
                else "ارتباط بيرسون: r = %s، t(%d) = %s، %s، على %d زوجاً."
                     % (_f(v["r"], 3), v["df"], _f(v["stat"]), dist.p_text(v["p"]), v["n"]))
    if t == "reported_effect":
        # the phrase "from the values the source reports" is a claim about a check that was run. It is printed only
        # for a record that came through from_source(), which read that source's abstract; a record built by calling
        # reported_effect() directly carries numbers nobody checked, and says so
        if res.get("provenance") == "source_checked":
            return ("Effect size recomputed from the reported values: d = %s, 95%% CI [%s, %s], from means %s and %s "
                    "with %d and %d cases." % (_f(v["effect"]), _f(v["ci_low"]), _f(v["ci_high"]), _f(v["mean1"]),
                                               _f(v["mean2"]), v["n1"], v["n2"]) if en
                    else "حجم الأثر معاد حسابه من القيم المعلنة: d = %s، وفترة ثقة 95%% [%s، %s]، من متوسطين %s و%s "
                         "وعدد حالات %d و%d." % (_f(v["effect"]), _f(v["ci_low"]), _f(v["ci_high"]), _f(v["mean1"]),
                                                  _f(v["mean2"]), v["n1"], v["n2"]))
        return ("Effect size computed from values supplied to the engine, not checked against any source: d = %s, "
                "95%% CI [%s, %s], from means %s and %s with %d and %d cases."
                % (_f(v["effect"]), _f(v["ci_low"]), _f(v["ci_high"]), _f(v["mean1"]), _f(v["mean2"]),
                   v["n1"], v["n2"]) if en
                else "حجم الأثر محسوب من قيم اتقدمت للمحرك، من غير أي مصدر اتأكدنا منه: d = %s، وفترة ثقة 95%% "
                     "[%s، %s]، من متوسطين %s و%s وعدد حالات %d و%d."
                     % (_f(v["effect"]), _f(v["ci_low"]), _f(v["ci_high"]), _f(v["mean1"]), _f(v["mean2"]),
                        v["n1"], v["n2"]))
    return paragraph(_result(t, {}, None, "no sentence exists for this test"), lang)


NOT_IN_ALLOWED = {"df", "df2", "rows", "cols", "alpha", "mu"}


def allowed_numbers(results):
    """The whole values the engine computed: an estimate, a statistic, a p-value, a count it produced.

    Degrees of freedom, the declared level, the null value of a one-sample test and a table's dimensions are
    deliberately absent. They are printed inside the engine's own sentences, which pass this gate as a whole, and they
    must not become a licence for that digit anywhere else in the prose: the 95 of a confidence level, the 2 of a 2x2
    table, the 0.05 of the declared level and the 0.00 a one-sample test is compared against are not findings.
    """
    out = set()
    for res in results or []:
        for k, v in (res.get("values") or {}).items():
            if k in NOT_IN_ALLOWED or isinstance(v, bool):
                continue
            if isinstance(v, (int, float)) and math.isfinite(float(v)):
                out.add(round(float(v), 6))
    return out


# ---------------------------------------------------------------- claims, read as words in their own language
AR_LETTER = r"\w\u0600-\u06ff"
WORD_RE = re.compile(r"[^\W\d_]+(?:['\u2019][^\W\d_]+)?")
# the clitics Arabic glues to the front of a word: والدالة, بدلالة, فالمعنوي. Stripping them lets one stem cover the
# forms a student actually writes, without matching letters that merely sit inside a longer word
AR_CLITICS = ("وال", "بال", "كال", "فال", "ولل", "ال", "و", "ف", "ب", "ل", "ك")
SIG_STEMS_AR = ("دال", "دلال", "معنو")
SIG_STEMS_EN = ("signific",)
NEG_AR = ("مش", "غير", "لا", "ليس", "ليست", "لم", "لن", "بلا", "بدون")
NEG_EN = ("not", "no", "never", "without", "none", "neither", "nor", "n't")
DIFF_UP_EN = ("higher", "greater", "larger", "better", "best", "outperforms", "outperformed")
DIFF_DOWN_EN = ("lower", "smaller", "worse", "worst")
DIFF_UP_AR = ("أعلى", "اعلى", "أكبر", "اكبر", "أفضل", "افضل", "أقوى", "يتفوق")
# the noun, for "in the same direction as the study": a direction word that names no side still claims one
DIR_EN = ("direction", "directions")
DIR_AR = ("اتجاه", "اتجاهات", "اتجاهين")
DIFF_DOWN_AR = ("أقل", "اقل", "أدنى", "ادنى", "أضعف")
# a negation only counts inside the clause the claim sits in: "there was no baseline difference, and the post-test gap
# was significant" is a claim, and a fixed character window reads the earlier "no" as its negation
CLAUSE_CUTS = (",", ";", "،", "؛", " and ", " but ", " while ", " though ", " so ", "لكن", "بينما", "حيث", "ثم")


def _words(text):
    """Every word in a text with its position, Arabic or Latin."""
    return [(m.group(0), m.start(), m.end()) for m in WORD_RE.finditer(str(text or ""))]


def _ar_strip(tok):
    """The word without the clitics Arabic glues to its front."""
    t = str(tok or "")
    changed = True
    while changed:
        changed = False
        for c in AR_CLITICS:
            if t.startswith(c) and len(t) > len(c) + 1:
                t = t[len(c):]
                changed = True
                break
    return t


def _is_neg(word, lang):
    low = str(word or "").lower()
    if str(lang).lower().startswith("en"):
        return low in NEG_EN or low.endswith("n't")
    return low in NEG_AR or _ar_strip(low) in NEG_AR


def _matches(word, kind, lang):
    low = str(word or "").lower()
    en = str(lang).lower().startswith("en")
    if kind == "sig":
        return any(low.startswith(s) for s in SIG_STEMS_EN) if en else \
            any(_ar_strip(low).startswith(s) for s in SIG_STEMS_AR)
    if kind == "dir":
        pool = DIR_EN if en else DIR_AR
    else:
        pool = (DIFF_UP_EN if kind == "up" else DIFF_DOWN_EN) if en else \
            (DIFF_UP_AR if kind == "up" else DIFF_DOWN_AR)
    if en:
        return low in pool
    return low in pool or _ar_strip(low) in pool


def _negated(text, pos, lang):
    before = str(text or "")[:pos]
    cut = 0
    for c in CLAUSE_CUTS:
        i = before.rfind(c)
        if i >= 0:
            cut = max(cut, i + len(c))
    return any(_is_neg(w, lang) for w, _s, _e in _words(before[cut:]))


def _asserted(text, lang, kind):
    """Every place the text asserts something of this kind, and is not negated in its own clause."""
    return [(w, s) for w, s, _e in _words(text) if _matches(w, kind, lang) and not _negated(text, s, lang)]


def _claims(body, lang, kind):
    return bool(_asserted(body, lang, kind))


def _claims_significance(body, words=None, lang="ar"):
    """True when the text says something is significant.

    "النتيجة مش دالة" is the opposite of a significance claim, and the check reads words rather than letters: the "مش"
    inside المشاركين and the "لا" inside إلا are not negations, while ولم, ولا, فلا and ومش are.
    """
    return _claims(body, lang, "sig")


def _claims_direction(body, lang="ar"):
    """"up" or "down" when the text asserts a direction, else None."""
    up, down = _claims(body, lang, "up"), _claims(body, lang, "down")
    if up and not down:
        return "up"
    if down and not up:
        return "down"
    return None


def _sentences(text):
    from . import refs as refparse
    return [x.strip() for x in refparse._sentences(str(text or "")) if x.strip()]


def _citations_in(sentence):
    from . import bind
    return bind.citations_in(sentence)


def _norm_sent(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _has_content(body):
    """True when something is left of a sentence once its citation is taken out."""
    return any(len(w) >= 2 for w, _s, _e in _words(body))


def _cited_sources(sentence, sources):
    """-> (the sources this sentence cites, the citations that matched none of them)."""
    from . import bind
    matched, unmatched = [], []
    for c in bind.citations_in(sentence):
        hits, _note = bind.resolve(c.get("name"), c.get("year"), sources or [])
        if not hits:
            unmatched.append(c.get("raw") or c.get("name") or "")
            continue
        for h in hits:
            if h not in matched:
                matched.append(h)
    return matched, unmatched


def _evidenced(texts, kind, lang):
    """True when one of the cited abstracts itself makes a claim of this kind.

    The abstract is read in its own language, not the document's: an Arabic sentence citing an English abstract is
    evidenced by the English words in it.
    """
    kinds = ("dir", "up", "down") if kind == "dir" else (kind,)
    for t in texts:
        for k in kinds:
            if _asserted(t, "ar", k) or _asserted(t, "en", k):
                return True
    return False


def _pool_numbers(texts):
    out = set()
    for t in texts:
        for tok in NUM_RE.findall(str(t or "")):
            v = _canon(tok)
            if v is not None:
                out.add(round(v, 6))
    return out


def _direction_reason(body, results, lang):
    """A direction claim, checked only where it can be: a t test whose mean the sentence names.

    F and chi-square are always positive, so their sign says nothing about which group is higher, and a sentence that
    names neither mean is not about a comparison the engine can identify. Both cases are left alone rather than checked
    against the wrong number.
    """
    want = _claims_direction(body, lang)
    if not want:
        return None
    nums = set()
    for tok in NUM_RE.findall(body):
        v = _canon(tok)
        if v is not None:
            nums.add(round(v, 6))
    for r in results or []:
        v = (r or {}).get("values") or {}
        if (r or {}).get("test") != "t_test" or not v:
            continue
        means = [v.get("mean1", v.get("mean")), v.get("mean2")]
        means = [round(float(m), 6) for m in means if isinstance(m, (int, float))]
        if len(means) < 2:
            continue
        named = [m for m in means if m in nums]
        if len(named) != 1:
            continue
        if (want == "up") != (named[0] == max(means)):
            return ("the text says a group is %s but the mean it names is the %s of the two"
                    % ("higher" if want == "up" else "lower", "lower" if want == "up" else "higher")
                    if str(lang).lower().startswith("en")
                    else "النص بيقول إن مجموعة %s والمتوسط اللي ذكره هو %s في الاتنين"
                         % ("أعلى" if want == "up" else "أقل", "الأقل" if want == "up" else "الأعلى"))
    return None


def check_text(text, results, lang="ar", sources=None):
    """Check prose against the results, and against the sources it cites
    -> {ok, unexplained, unattributed, unevidenced, fragments, unknown_citations, significance_claim,
        direction_claim, reasons}.

    The rules, each one a way the prose could claim more than the engine knows:
     - a number in a sentence the engine did not write has to be a value the engine computed, whole. The engine's own
       result sentences pass as they stand, and they are the only place a degree of freedom, a confidence level, a
       table shape, the declared level or a null value may appear;
     - a sentence that cites a source is checked against that source's own abstract: its numbers have to be there, and
       so does any claim word. "Hassan (2020) also found a significant difference" is refused unless Hassan's abstract
       says so, because the student's own significance is not Hassan's finding;
     - a citation with nothing around it is not a sentence, and an unparsable number is refused rather than skipped;
     - "significant" has to agree with what was computed: a test that did not run cannot be called significant, and a
       direction is checked against the mean the sentence names, in a t test where a sign means something.
    """
    en = str(lang).lower().startswith("en")
    allowed = allowed_numbers(results)
    own = set(_norm_sent(paragraph(r, lang)) for r in (results or []))
    unexplained, unattributed, unevidenced, fragments, unknown = [], [], [], [], []
    own_bodies = []

    for sent in _sentences(text):
        if _norm_sent(sent) in own:
            continue
        body = claims.strip_citations(sent)
        cites = _citations_in(sent)
        if cites:
            matched, unmatched = _cited_sources(sent, sources)
            if unmatched:
                unknown.extend(unmatched)
                continue
            texts = [str((s or {}).get("text") or "") for s in matched]
            pool = _pool_numbers(texts)
            for tok in NUM_RE.findall(body):
                v = _canon(tok)
                if v is None or round(v, 6) not in pool:
                    unattributed.append(tok)
            for kind in ("sig", "up", "down", "dir"):
                for w, _pos in _asserted(body, lang, kind):
                    if not _evidenced(texts, kind, lang):
                        unevidenced.append(w)
            if not _has_content(body):
                fragments.append(sent.strip())
            continue
        own_bodies.append(body)
        for tok in NUM_RE.findall(body):
            v = _canon(tok)
            if v is None or round(v, 6) not in allowed:
                unexplained.append(tok)

    said_sig = _claims(str(text or ""), lang, "sig")
    own_sig = any(_claims(b, lang, "sig") for b in own_bodies)
    any_sig = any((r.get("values") or {}).get("significant") for r in results or [])
    direction_claim = None
    direction_bad = None
    for b in own_bodies:
        direction_claim = direction_claim or _claims_direction(b, lang)
        direction_bad = direction_bad or _direction_reason(b, results, lang)

    reasons = []
    if unexplained:
        reasons.append(("numbers no computed result carries: %s" if en else
                        "أرقام مفيش نتيجة محسوبة جابتا: %s") % ", ".join(unexplained[:6]))
    if unattributed:
        reasons.append(("numbers the cited source does not report: %s" if en else
                        "أرقام المصدر المستشهد بيه مبيعلنهاش: %s") % ", ".join(unattributed[:6]))
    if unevidenced:
        reasons.append(("claims the cited source does not make: %s" if en else
                        "كلام المصدر المستشهد بيه مبيقولوش: %s") % ", ".join(unevidenced[:6]))
    if fragments:
        reasons.append(("a citation on its own is not a sentence: %s" if en else
                        "استشهاد لوحده مش جملة: %s") % "; ".join(fragments[:2]))
    if unknown:
        reasons.append(("a citation that matches no verified source: %s" if en else
                        "استشهاد مش بيرجع لمصدر متحقق: %s") % ", ".join(unknown[:3]))
    if own_sig and not any_sig:
        reasons.append("the text claims significance but no computed result is significant"
                       if en else "النص بيقول إن النتيجة دالة ومفيش نتيجة محسوبة دالة")
    if own_sig and any(r.get("status") != COMPUTED for r in results or []) and not any_sig:
        reasons.append("a test that was not run cannot be called significant"
                       if en else "اختبار ماتعملش مينفعش يتقال عليه دال")
    if direction_bad:
        reasons.append(direction_bad)
    return {"ok": not reasons, "unexplained": unexplained, "unattributed": unattributed,
            "unevidenced": unevidenced, "fragments": fragments, "unknown_citations": unknown,
            "significance_claim": said_sig, "direction_claim": direction_claim, "reasons": reasons}


def summary(results, lang="ar"):
    """What was run and what was not -> one line for the reply, with the reason for every test that did not run."""
    en = str(lang).lower().startswith("en")
    done = [r for r in results or [] if r.get("status") == COMPUTED]
    skipped = [r for r in results or [] if r.get("status") != COMPUTED]
    if en:
        bits = ["%d test(s) run" % len(done)]
        if done:
            bits.append("%d significant at %s" % (sum(1 for r in done if (r.get("values") or {}).get("significant")), ALPHA))
        if skipped:
            bits.append("%d not run (%s)" % (len(skipped), "; ".join("%s: %s" % (r.get("test"), r.get("reason"))
                                                                    for r in skipped[:3])))
        return ", ".join(bits)
    bits = ["%d اختبار اتعمل" % len(done)]
    if done:
        bits.append("%d منها دال عند %s" % (sum(1 for r in done if (r.get("values") or {}).get("significant")), ALPHA))
    if skipped:
        bits.append("%d ماتعملوش (%s)" % (len(skipped), "؛ ".join("%s: %s" % (r.get("test"), r.get("reason"))
                                                                  for r in skipped[:3])))
    return " · ".join(bits)
