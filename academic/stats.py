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
# the marks a reader does not read as letters: the harakat and the tatweel that stretches a word. They are stripped
# before a word is compared, so "دَالَّة" and "دالــة" are the one word "دالة"
AR_MARKS = re.compile("[\u064b-\u065f\u0640]")
# the clitics Arabic glues to the front of a word: والدالة, بدلالة, فالمعنوي. Stripping them lets one stem cover the
# forms a student actually writes, without matching letters that merely sit inside a longer word
AR_CLITICS = ("وال", "بال", "كال", "فال", "ولل", "ال", "و", "ف", "ب", "ل", "ك")
SIG_STEMS_AR = ("دال", "دلال", "معنو")
SIG_STEMS_EN = ("signific",)
NEG_AR = ("مش", "غير", "لا", "ليس", "ليست", "لم", "لن", "بلا", "بدون", "فلم", "ولم", "ولا", "فلا", "ومش", "ولن")
# words that wear the letters of a negation without being one: كلا is "both", and stripping its ك turns it into لا
NOT_NEG_AR = ("كلا", "كلتا", "كلاهما", "كل", "كما", "كذلك", "لكن", "لكنه", "لكنها", "لكي", "لأن", "لان", "لك", "لكم",
              "لكي", "كلي", "بلى", "فكل")
NEG_EN = ("not", "no", "never", "without", "none", "neither", "nor", "n't")
DIFF_UP_EN = ("higher", "greater", "larger", "better", "best", "outperforms", "outperformed", "outperform",
              "increase", "increases", "increased", "rising", "rise", "rises", "rose", "risen", "improved",
              "improves", "improve", "improvement", "gained", "gains", "gain", "superior", "exceeds", "exceed",
              "exceeded", "highest", "greater", "stronger", "boosted", "boost", "elevated", "heightened", "raised",
              "raise", "raises")
DIFF_DOWN_EN = ("lower", "lowered", "smaller", "worse", "worst", "decrease", "decreases", "decreased", "decline",
                "declined", "declines", "fell", "falls", "fall", "fallen", "dropped", "drop", "drops", "reduced",
                "reduce", "reduction", "weaker", "lowest", "fewer", "diminished", "undercut")
DIFF_UP_AR = ("أعلى", "اعلى", "أكبر", "اكبر", "أفضل", "افضل", "أقوى", "يتفوق", "تفوق", "تفوقت", "اتفوق", "اتفوقت",
              "يتفوقون", "زيادة", "زاد", "زادت", "تحسن", "تحسنت", "تحسنوا", "تحسنو", "ارتفع", "ارتفعت", "ارتفعوا",
              "يزيد", "تزيد", "ارتفاع", "ارتفع", "ارتفعت", "يرتفع", "تحسن", "تحسنت", "يتحسن", "أعظم", "اعظم")
# the two-word forms, which no single word carries
PHRASES_UP = ("more than", "أكثر من", "اكثر من")
PHRASES_DOWN = ("less than", "fewer than", "أقل من", "اقل من")
# a cited sentence describes the cited study and nothing else. These are the ways a writer hands the student's own
# result to a study: they say the study agrees with what this research found, which is not a claim the abstract can
# support and not a sentence the engine can check
AGREE_EN = ("agrees", "agree", "agreed", "in agreement", "agreement with", "consistent with", "consistency with",
            "in line with", "similar result", "similar results", "similar finding", "similar findings",
            "similar pattern", "similar effect", "similar to our", "similar to ours", "same direction",
            "same conclusion", "same pattern", "same result", "confirms our", "confirm our", "confirms this",
            "corroborates", "corroborate", "supports our", "support our", "supports this", "aligns with",
            "align with", "in accordance with", "alongside this study", "as we found", "matches our",
            "consistent with our", "reached the same")
AGREE_AR = ("اتفاق", "اتفق", "تتفق", "يتفق", "يتسق", "تتسق", "نفس اتجاه", "نفس الاتجاه", "زي ما", "مشابه",
            "مماثل", "يؤكد", "تؤكد", "يدعم", "تدعم", "يتوافق", "تتوافق", "على نفس المنوال", "اتفقت", "توافقت")
# the noun, for "in the same direction as the study": a direction word that names no side still claims one
DIR_EN = ("direction", "directions")
DIR_AR = ("اتجاه", "اتجاهات", "اتجاهين")
DIFF_DOWN_AR = ("أقل", "اقل", "أدنى", "ادنى", "أضعف", "ضعف", "تأخر", "تأخرت", "تاخر", "تاخرت",
                "انخفض", "انخفضت", "ينخفض", "تنخفض", "انخفاض", "نقص",
                "نقصت", "قل", "قلت")
# a negation only counts inside the clause the claim sits in: "there was no baseline difference, and the post-test gap
# was significant" is a claim, and a fixed character window reads the earlier "no" as its negation
CLAUSE_CUTS = (",", ";", "،", "؛", " and ", " but ", " while ", " though ", " so ", "لكن", "بينما", "حيث", "ثم")


def _plain(text):
    """The text without the marks nobody reads as letters: the harakat and the tatweel.

    Stripping them before the words are found matters: a combining mark is not a letter to the word scanner, so
    "دَالَّة" was being cut in two at the fatha and neither half matched the stem.
    """
    return AR_MARKS.sub("", str(text or ""))


def _words(text):
    """Every word in a text with its position, Arabic or Latin, without the marks nobody reads as letters."""
    return [(m.group(0), m.start(), m.end()) for m in WORD_RE.finditer(_plain(text))]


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
    if low in NOT_NEG_AR:
        return False           # كلا الاختبارين is "both tests", not "the tests did not"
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
    before = _plain(text)[:pos]
    cut = 0
    for c in CLAUSE_CUTS:
        i = before.rfind(c)
        if i >= 0:
            cut = max(cut, i + len(c))
    ws = _words(before[cut:])
    for i, (w, _s, _e) in enumerate(ws):
        if not _is_neg(w, lang):
            continue
        if str(w).lower() == "not" and i + 1 < len(ws) and str(ws[i + 1][0]).lower() == "only":
            continue           # "not only significantly higher but also larger" claims twice, and negates nothing
        return True
    return False


# a word that sets a design apart from this study: the design named after it belongs to something else
CONTRAST_MARKERS = ("unlike", "rather than", "instead of", "as opposed to", "in contrast to")
# a word that puts a design on other studies, not on this one
OTHER_STUDY_MARKERS = ("previous", "prior", "earlier", "other studies", "other research", "the literature",
                       "past studies", "\u062f\u0631\u0627\u0633\u0627\u062a \u0633\u0627\u0628\u0642\u0629",
                       "\u0627\u0644\u062f\u0631\u0627\u0633\u0627\u062a \u0627\u0644\u0633\u0627\u0628\u0642\u0629",
                       "\u062f\u0631\u0627\u0633\u0627\u062a \u0623\u062e\u0631\u0649", "\u0627\u0644\u0623\u062f\u0628\u064a\u0627\u062a")
SENTENCE_ENDS = ".!?;\u061f\u061b"


def _sentence_start(text, pos):
    """Where the sentence holding this position starts. A decimal point is not the end of a sentence."""
    t = _plain(text)
    for i in range(min(pos, len(t)) - 1, -1, -1):
        if t[i] not in SENTENCE_ENDS:
            continue
        if t[i] == "." and 0 < i < len(t) - 1 and t[i - 1].isdigit() and t[i + 1].isdigit():
            continue
        return i + 1
    return 0


def _sentence_end(text, pos):
    """Where the sentence holding this position ends. A decimal point is not the end of a sentence."""
    t = _plain(text)
    for i in range(min(pos, len(t)), len(t)):
        if t[i] not in SENTENCE_ENDS:
            continue
        if t[i] == "." and 0 < i < len(t) - 1 and t[i - 1].isdigit() and t[i + 1].isdigit():
            continue
        return i + 1
    return len(t)


# a denial reaches the end of its sentence, not past a contrast: "did not examine teachers but studied pupils" denies
# the teachers and asserts the pupils, and "was not longitudinal, but it was a survey" denies the design and keeps the
# survey. The same words end the reach of a denial over a number.
DENIAL_ENDS = (" but ", " although ", " though ", " while ", " whereas ", " however ", " yet ",
               " \u0628\u064a\u0646\u0645\u0627 ", " \u0625\u0644\u0627 ", " \u063a\u064a\u0631 \u0623\u0646 ",
               " \u0628\u0644 ")
# "\u0644\u0643\u0646" carries its subject as a suffix ("\u0644\u0643\u0646\u0647\u0627"), so it is matched at a
# word start rather than between spaces
DENIAL_END_RE = re.compile("(?<![\u0621-\u064A])\u0644\u0643\u0646")


def _last_contrast(tail):
    """Where the last contrast word in this text starts, or -1 when it holds none."""
    cuts = [tail.rfind(m) for m in DENIAL_ENDS] + [m.start() for m in DENIAL_END_RE.finditer(tail)]
    return max(cuts) if cuts else -1

# the sentence forms that ask or suppose rather than assert: a question mark, an inverted verb at the head of the
# sentence ("Was the study longitudinal."), or a word that opens the question or the condition
ASK_FIRST = ("if", "whether", "was", "were", "is", "are", "did", "does", "do", "has", "have", "had", "can", "could",
             "should", "would", "will", "\u0647\u0644", "\u0644\u0648", "\u0625\u0630\u0627", "\u0627\u0630\u0627")
# the clauses a sentence can open with and close at a comma: the subordinate clause is its own scope, so a denial or a
# question inside it does not govern the main clause ("While the study did not examine teachers, it surveyed 200
# pupils"; "If the study was longitudinal, it surveyed 200 teachers")
SUBORDINATORS = ("if", "whether", "when", "while", "although", "though", "whereas", "because", "since", "after",
                 "before", "unless", "until", "once",
                 "\u0644\u0648", "\u0625\u0630\u0627", "\u0627\u0630\u0627", "\u0628\u064a\u0646\u0645\u0627",
                 "\u0639\u0646\u062f\u0645\u0627", "\u0631\u063a\u0645", "\u0628\u0639\u062f", "\u0642\u0628\u0644")

# a verb or a word that denies what it names, so a clause that carries one offers nothing: "but avoided longitudinal
# work" does not offer the longitudinal work, and "but ignored pupils" does not offer the pupils
# a denial is caught by its stem, matched at the start of a word: "excluding", "excluded", "excludes" all deny, and a
# rule that needed the past tense missed every -ing negation in a methods abstract. "includ" is deliberately absent:
# "pupils including 50" is an honest clause, and a stem for it turned that clause into a refusal.
NEGATIVE_STEMS = ("exclud", "omitt", "ignor", "avoid", "fail", "lack", "reject", "refus", "neglect", "disput",
                  "deni", "forgot", "forgotten", "spared", "barred", "barring", "dropped", "skipped", "sidestepped",
                  "overlooked", "dodged", "bypassed", "declined", "shunned", "missed")
# whole words and phrases that deny without a stem to match: "left out the parents" has no -ing and no "not"
NEGATIVE_POLARITY = ("neither", "nor", "without", "absent", "unable", "hardly", "barely", "scarcely",
                     "left out", "kept out", "cut out", "ruled out", "shut out", "put aside", "set aside",
                     "\u062a\u062c\u0646\u0628", "\u0623\u0647\u0645\u0644", "\u0627\u0647\u0645\u0644",
                     "\u0628\u0644\u0627", "\u062f\u0648\u0646", "\u063a\u064a\u0627\u0628", "\u0627\u0646\u0639\u062f\u0627\u0645")


# the verbs the engine can vouch for as assertions: a clause after a contrast is offered only when its verb is one of
# these and nothing in the clause denies. A verb the engine does not know ("but sidestepped pupils") is withheld,
# because the engine cannot tell an assertion from a denial, and withholding is the safe direction.
ASSERTING_VERBS = ("studied", "study", "studies", "examines", "examined", "examine", "surveys", "surveyed", "survey",
                   "measured", "measure", "measures", "reported", "report", "reports", "found", "find", "finds",
                   "included", "include", "includes", "covered", "cover", "covers", "recruited", "recruit",
                   "sampled", "sample", "analysed", "analyzed", "analyses", "compared", "compare", "compares",
                   "used", "use", "uses", "employed", "employ", "adopted", "adopt", "conducted", "conduct",
                   "took", "take", "taken", "participated", "participate", "completed", "complete", "received",
                   "receive", "attended", "attend", "scored", "score", "scores", "showed", "show", "shows",
                   "observed", "observe", "described", "describe", "assessed", "assess", "evaluated", "evaluate",
                   "\u062f\u0631\u0633\u062a", "\u062f\u0631\u0633", "\u0641\u062d\u0635\u062a", "\u0641\u062d\u0635",
                   "\u0634\u0645\u0644\u062a", "\u0634\u0645\u0644", "\u0642\u0627\u0633\u062a", "\u0642\u0627\u0633",
                   "\u0623\u062c\u0631\u064a\u062a", "\u0627\u062c\u0631\u064a\u062a", "\u0633\u062c\u0644\u062a",
                   "\u0623\u0628\u0644\u063a\u062a", "\u0627\u0628\u0644\u063a\u062a",
                   # the phrasal verbs that assert with a particle: "carried out interviews", "pointed out that"
                   "carried", "carry", "carries", "set", "sets", "pointed", "point", "points", "worked", "rolled",
                   "laid", "mapped", "sorted", "spread", "found", "checked")
# only a past tense marks a verb the engine cannot vouch for. "-es" and "-ing" are also how plurals and gerund nouns
# end ("classes", "counties", "during", "training"), and reading those as verbs refused honest clauses.
VERB_SHAPE = re.compile(r"^[a-z\u0621-\u064a]{3,}(ed|\u062a|\u0648\u0627)$")
# a verb followed by one of these is a denial however the verb is spelled: "left out", "kept away", "cut out"
PARTICLES = ("out", "away", "aside", "apart", "off")
# the phrasal verbs that carry a particle and assert rather than deny
# a -ed word right after one of these modifies a noun instead of asserting: "a deprived area", "in selected schools"
ADJECTIVE_BEFORE = ("a", "an", "the", "in", "of", "from", "within", "into", "during")
NEUTRAL_PARTICLES = ("carried out", "carry out", "carries out", "carrying out", "set out", "sets out", "setting out",
                     "pointed out", "point out", "points out", "pointing out", "worked out", "rolled out", "laid out",
                     "mapped out", "sorted out", "spread out", "found out", "find out", "finds out", "checked out")


def _asserts_positively(clause):
    """True only when this clause carries an assertion the engine can vouch for.

    This is the rule that replaces a list of denying verbs. A clause after a contrast offers its words only when it
    asserts positively: no negation word, no word of negative polarity, and a verb the engine knows as an assertion.
    A verb it does not know is read as a possible denial and the clause offers nothing, so "but sidestepped pupils",
    "but overlooked pupils" and "but studied pupils" are decided by the same rule rather than by a dictionary of the
    ones somebody thought of.
    """
    low = " %s " % str(clause or "").lower()
    words = [str(w).lower() for w, _s, _e in _words(low)]
    for w, _s0, _e0 in _words(low):
        if not (_is_neg(w, "en") or _is_neg(w, "ar")):
            continue
        if low[_e0:_e0 + 1] == "-" and low[_e0 + 1:_e0 + 2].isalpha():
            continue                  # "a no-nut policy", "a non-smoker": a compound noun, not a denial
        return False
    for v in NEGATIVE_STEMS:
        if re.search(r"(?<![a-z])" + re.escape(v), low):
            return False
    for v in NEGATIVE_POLARITY:
        if re.search(r"(?<![a-z])" + re.escape(v) + r"(?![a-z])", low):
            return False
    for i, w in enumerate(words):
        if w not in PARTICLES:
            continue
        # a particle denies only when it is the tail of the clause's own verb: "left the parents out", "kept the
        # parents away". The phrasal verbs that mean "did" carry the same particle and assert: "carried out
        # interviews", "set out to survey", "pointed out that".
        if i and "%s %s" % (words[i - 1], w) in NEUTRAL_PARTICLES:
            continue
        if i >= 2 and "%s %s" % (words[i - 2], w) in NEUTRAL_PARTICLES:
            continue
        return False
    asserted = False
    for i, w in enumerate(words):
        if w in STOP_WORDS or w in ("it", "they", "we", "this", "the", "a", "an", "and", "but", "also", "rather",
                                    "its", "their", "our", "both", "all", "each"):
            continue
        if w in ASSERTING_VERBS:
            asserted = True
            continue
        if VERB_SHAPE.match(w):
            # a participle used as an adjective is not the clause's verb: "in a deprived area", "in selected schools"
            prev = words[i - 1] if i else ""
            if prev in ADJECTIVE_BEFORE:
                continue
            # the whole clause is read, not only up to its first known verb: "but surveyed 200 pupils and skipped the
            # parents" asserts one thing and denies another, and a rule that stops at "surveyed" never sees "skipped"
            return False
    return asserted


ASK_MARKERS = (" whether ", " if ")
CLAUSE_SEP = re.compile(r"[;.]|\bbut\b|\band\b|\bwhile\b|\bwhereas\b|\bhowever\b|\u060c|\u061b")


def _asserts_nothing(text, pos):
    """True when the clause holding this position asks or supposes instead of asserting.

    "was the study longitudinal?" and "if the study had been longitudinal" are not designs the study had, "was Group 1
    higher than Group 2?" is not a comparison the study made, and "the study asked whether it was longitudinal" reports
    a question rather than a design. The scope is the clause, so a sentence that asks and then reports a finding keeps
    the finding.
    """
    t = _plain(text)
    start = _sentence_start(t, pos)
    sentence = t[start:_sentence_end(t, pos)]
    if sentence.rstrip().endswith(("?", "\u061f")):
        return True
    first = (_words(sentence) or [("", 0, 0)])[0][0].lower()
    rel = max(0, pos - start)
    if first in ASK_FIRST:
        cut = sentence.rfind(",", 0, rel)
        if cut < 0 or first not in SUBORDINATORS:
            return True                   # "Was the study longitudinal." asks, with or without the mark
        clause_start = cut + 1            # "If the study was longitudinal, it surveyed 200 teachers": the main clause
    else:
        clause_start = 0
    for m in CLAUSE_SEP.finditer(sentence):
        if m.end() <= rel:
            clause_start = m.end()
        else:
            break
    clause = " %s " % sentence[clause_start:rel].lower()
    return any(m in clause for m in ASK_MARKERS)


def _denied_in(text, pos):
    """True when the word at this position is not asserted in its own sentence.

    The scope is the sentence, not the clause: "We did not, at any point during the two years of data collection, run a
    randomized trial" denies the trial, and a comma does not end that. A denial in the sentence before says nothing
    about this one. A denial inside a parenthetical does not reach past its comma: "Group 1, which was not small,
    scored higher" still compares the groups. A question and a condition assert nothing: "was the study longitudinal?"
    and "if the study had been longitudinal" are not designs the study had. A denial is never cancelled by a second
    one: "not longitudinal and not a survey" denies both, and "no evidence that it was not longitudinal" is left
    unproven rather than read as a longitudinal study.
    """
    t = _plain(text)
    if _asserts_nothing(text, pos):
        return True                       # a question and a condition assert nothing
    start = _sentence_start(t, pos)
    sentence = t[start:_sentence_end(t, pos)]
    first = (_words(sentence) or [("", 0, 0)])[0][0].lower()
    if first in SUBORDINATORS:
        cut = sentence.rfind(",", 0, max(0, pos - start))
        if cut >= 0:
            # "While the study did not examine teachers, it surveyed 200 pupils": the subordinate clause is its own
            # scope, so its denial does not reach the main clause that follows the comma
            start = start + cut + 1
    window = t[start:pos].lower()
    words = _words(window)
    for idx, (w, s0, _e) in enumerate(words):
        if not (_is_neg(w, "en") or _is_neg(w, "ar")):
            continue
        if t[start + _e:start + _e + 1] == "-" and t[start + _e + 1:start + _e + 2].isalpha():
            # "a no-nut policy", "a non-smoker", "a not-for-profit body": the "no" is the first half of a compound
            # noun, not a denial of the sentence. "no control group" has a space after it and still denies.
            continue
        if str(w).lower() == "not" and idx + 1 < len(words) and str(words[idx + 1][0]).lower() == "only":
            continue                      # "not only X but also Y" denies nothing
        if "," in window[:s0] and "," in window[s0:]:
            continue                      # inside a parenthetical: "which was not small"
        tail = window[s0:]
        cut = _last_contrast(tail)
        if cut >= 0:
            # the clause after the contrast is read to the end of its sentence, not only up to the word being checked:
            # "was not longitudinal, but it was a survey" has to see the verb that makes the second clause assert
            rest = t[start + s0 + cut:_sentence_end(t, pos)]
            if not _asserts_positively(rest):
                # both sides of the contrast deny: the engine cannot place the denial, so it offers neither side
                return True
            continue                      # "not X but Y": the contrast ends the reach of this denial
        return True
    for m in CONTRAST_MARKERS + OTHER_STUDY_MARKERS:
        i = window.rfind(m)
        # these deny the design named right after them, not everything in the sentence: "unlike a longitudinal study,
        # this was a survey" is a survey, and "in contrast to previous work, this survey" is a survey too
        if i >= 0 and "," not in window[i + len(m):] and len(window) - (i + len(m)) <= 25:
            return True
    return False


def _denied_number(text, pos):
    """True when the number at this position is inside a denial of the thing it counts.

    "The programme did not include 200 pupils" does not report 200 pupils. A bracket or a comma between the denial and
    the number puts the number outside it: a p value after "no significant difference" is still reported.
    """
    t = _plain(text)
    window = t[_sentence_start(t, pos):pos]
    cut = max([window.rfind(","), window.rfind("("), window.rfind(")"), _last_contrast(window)])
    if cut >= 0:
        window = window[cut + 1:]
    return any(_is_neg(w, "en") or _is_neg(w, "ar") for w, _s, _e in _words(window))


def _asserted(text, lang, kind):
    """Every place the text asserts something of this kind, and is not negated in its own clause."""
    out = [(w, s) for w, s, _e in _words(text) if _matches(w, kind, lang) and not _negated(text, s, lang)]
    out.extend((ph, s) for ph, s in _phrases(text, kind) if not _negated(text, s, lang))
    return out


def _phrases(text, kind):
    """The two-word forms of a direction: "more than", "less than", "أكثر من", "أقل من".

    "more than 40 students took part" counts people and claims no direction, so a form followed by a count is not one.
    """
    pool = PHRASES_UP if kind == "up" else PHRASES_DOWN if kind == "down" else ()
    if not pool:
        return []
    words = _words(text)
    ws = [(w.lower(), s) for w, s, _e in words]
    out = []
    for i in range(len(ws) - 1):
        if ws[i][0] + " " + ws[i + 1][0] not in pool:
            continue
        after = ws[i + 2][0] if i + 2 < len(ws) else ""
        # "more than 40 students" counts people: a count in digits is not a word, so the text after the phrase is read
        tail = _plain(text)[words[i + 1][2]:words[i + 1][2] + 12]
        if after in WORD_NUMBER_WORDS or re.match(r"\s*[\d\u0660-\u0669]", tail):
            continue
        out.append((ws[i][0] + " " + ws[i + 1][0], ws[i][1]))
    return out


def _agreement(text):
    """The places a sentence says the cited study agrees with this research."""
    return _find(text, AGREE_EN) + _find(text, AGREE_AR)


def _find(text, phrases):
    """Every phrase from the list that the text contains, longest first, with its position.

    A word is matched with and without the clitics Arabic glues to its front, so "وتتفق" is "تتفق".
    """
    ws = [(w.lower(), s) for w, s, _e in _words(text)]
    out = []
    for ph in sorted(phrases, key=lambda x: -len(x.split())):
        parts = ph.split()
        n = len(parts)
        for i in range(len(ws) - n + 1):
            window = ws[i:i + n]
            if all(w == p or _ar_strip(w) == p for (w, _s), p in zip(window, parts)):
                out.append((ph, ws[i][1]))
    return out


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


def _evidenced(texts, kind):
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


def _arabic(text):
    """True when the text is written in Arabic letters."""
    return bool(re.search("[\u0600-\u06ff]", str(text or "")))


def _label_agrees(body, texts):
    """True when every two-group comparison the sentence makes is one the abstract makes, in the same order.

    A single labelled group with no comparator is not covered here: there is no ranking to agree on, and that case is
    left to the proximity check, which needs the direction word to sit near something the sentence is about.
    """
    mine = [c for c in _label_claims(body) if c[2] is not None]
    if not mine:
        return False
    theirs = set()
    for t in texts:
        theirs.update(_label_claims(t))
    return all(c in theirs for c in mine)


def _dir_check(texts, body, lang):
    """A direction claim against the abstract: -> (evidenced, "contradiction" or None).

    The word appearing somewhere in the abstract is not evidence that the abstract says it about the thing the
    sentence names: "Attendance was higher" is not licensed by an abstract that only ever says retention was higher.
    The direction word has to sit within eight words of something the sentence is about, and an abstract that puts the
    opposite direction there refuses the claim instead of licensing it.
    """
    want = _claims_direction(body, lang)
    if not want:
        return True, None
    verdict, why = _side_check(texts, body, lang)
    if verdict is not None:
        return verdict, why
    # a sentence that ranks two labelled groups the way the abstract itself ranks them says what the abstract says,
    # whichever verb it uses for it: "Group 2 improved more than Group 1" over an abstract that reports "Group 2
    # scored higher than Group 1" is the abstract's own comparison in other words. The ranking is what is checked;
    # the word only has to be one of the ways of saying it, and a sentence that ranks them the other way round is
    # refused below as a contradiction.
    if _label_agrees(body, texts):
        return True, None
    subject = [w.lower() for w, _s, _e in _words(body)
               if len(w) >= 4 and w.lower() not in STOP_WORDS
               and not (_matches(w, "up", lang) or _matches(w, "down", lang) or _matches(w, "dir", lang))]
    opposite = False
    for t in texts:
        if _arabic(t) != _arabic(body):
            # the sentence and the abstract are not in the same script, so no word of the one can sit near a word of
            # the other: proximity cannot be judged across languages, and the abstract's own words are all there is
            return (_evidenced([t], "dir"), None)
        ws = [w.lower() for w, _s, _e in _words(t)]
        for k in ("up", "down"):
            for w, _pos in _asserted(t, "en", k) + _asserted(t, "ar", k):
                for i, ww in enumerate(ws):
                    if ww != w.lower():
                        continue
                    if any(s in set(ws[max(0, i - 8):i + 9]) for s in subject):
                        if k == want:
                            return True, None
                        opposite = True
    return False, ("contradiction" if opposite else None)


def _pool_numbers(texts):
    """Every number the cited abstracts report, in digits or in words."""
    out = set()
    for t in texts:
        for tok in NUM_RE.findall(claims.normalize_digits(str(t or ""))):
            v = _canon(tok)
            if v is not None:
                out.add(round(float(v), 6))
        for v in claims.word_numbers_in(str(t or "")):
            out.add(round(float(v), 6))
    return out


WORDNUM_RE = re.compile(r"[^\W\d_]+(?:[\s\u0640]+[^\W\d_]+){0,2}")
# words that trail a number phrase without being part of it: the label names the figure, not the sentence
TRAILING_PARTICLES = ("of", "the", "a", "an", "in", "من", "في", "على")
WORD_NUMBER_WORDS = frozenset(list(claims.EN_ONES) + list(claims.EN_TENS) + list(claims.AR_ONES) + list(claims.AR_TENS)
                              + list(claims.AR_HUNDREDS) + list(claims.AR_THOUSANDS))
# the words that say nothing about what a sentence is about, so a direction word sitting near them proves nothing
STOP_WORDS = frozenset((
    "this", "that", "these", "those", "with", "from", "than", "then", "were", "was", "been", "have", "has", "had",
    "which", "while", "their", "there", "they", "them", "also", "more", "most", "much", "many", "some", "such",
    "study", "studies", "result", "results", "finding", "findings", "group", "groups", "between", "among", "after",
    "before", "during", "over", "into", "about", "both", "each", "other", "different", "however", "therefore",
    "أيضا", "أيضاً", "بين", "على", "التي", "الذي", "كانت", "كان", "هذه", "هذا", "الدراسة", "النتائج", "النتيجة",
    "المجموعتين", "المجموعة", "بعد", "قبل", "حيث", "كما", "لكن", "فإن", "أنه", "أنها", "عند", "مع", "من", "في"))


# a cited sentence may only use the words the cited abstract uses. These verbs carry the citation, not a claim
TRANSFER_VERBS = frozenset((
    "found", "find", "finds", "reported", "report", "reports", "studied", "study", "studies", "examined", "examine",
    "examines", "showed", "show", "shows", "shown", "according",
    # the verbs that carry a citation, not a claim: a sentence built from these says "this study did something", and the
    # thing it says about the result is carried by the other words
    "investigated", "investigate", "investigates", "evaluated", "evaluate", "evaluates", "tested", "test", "tests",
    "compared", "compare", "compares", "observed", "observe", "observes", "noted", "note", "notes", "concluded",
    "conclude", "concludes", "suggested", "suggest", "suggests", "demonstrated", "demonstrate", "demonstrates",
    "assessed", "assess", "assesses", "explored", "explore", "explores", "measured", "measure", "measures",
    "tracked", "track", "tracks", "surveyed", "survey", "surveys", "interviewed", "interview", "interviews",
    "درس", "درست", "فحص", "فحصت", "قارن", "قارنت", "لاحظ", "لاحظت", "استنتج", "استنتجت", "اقترح", "اقترحت",
    "قاس", "قاست", "استطلع", "استطلعت", "قابل", "قابلت", "تابع", "تابعت", "أجرى", "أجرت",
    "ذكر", "ذكرت", "أشار", "اشار", "أشارت", "اوضح", "أوضح", "أوضحت", "بين", "بينت", "وصف", "وصفت",
))
# the words that name which group a claim is about: a sentence saying the control group did better has to be checked
# against what the abstract says about that same group, not just against the direction word
GROUP_SIDES = {
    "control": "control", "comparison": "control", "ضابطه": "control", "ضابطة": "control",
    "experimental": "treatment", "treatment": "treatment",
    "تجريبيه": "treatment", "تجريبية": "treatment",
    "boys": "boys", "male": "boys", "ذكور": "boys", "بنين": "boys",
    "girls": "girls", "female": "girls", "اناث": "girls", "إناث": "girls", "بنات": "girls",
}
# a group is a word next to the noun for one: "the control group", "المجموعة الضابطة". The adjective on its own is not
# a group - "after the intervention" names what was done, not who was compared - and reading it as one refused honest
# sentences for the wrong reason
GROUP_NOUNS = ("group", "groups", "class", "classes", "arm", "arms", "المجموعه", "مجموعه", "المجموعة", "مجموعة",
               "الصف", "الفصل", "المجموعتين", "المجموعتان")
OPPOSITE_SIDE = {"control": "treatment", "treatment": "control", "boys": "girls", "girls": "boys"}
# the words that say the same thing about the same axis. A synonym is only allowed inside one of these groups, and the
# direction itself is still checked against the abstract's own direction, so a synonym can never carry a claim on its
# own: "reported a 45% gain" is the abstract's "raised", while "reported a 45% loss" is not
SYNONYM_GROUPS = (
    ("increase", "increases", "increased", "rising", "rise", "rises", "rose", "risen", "gain", "gains", "gained",
     "growth", "grew", "grow", "improve", "improved", "improves", "improvement", "boost", "boosted", "raise",
     "raised", "raises", "higher", "أعلى", "ارتفاع", "ارتفع", "زاد", "زيادة", "تحسن"),
    ("decrease", "decreases", "decreased", "decline", "declined", "fall", "fell", "fallen", "drop", "dropped",
     "loss", "losses", "reduce", "reduced", "reduction", "lower", "lowered", "smaller", "أقل", "انخفاض", "انخفض",
     "نقص"),
    ("pupil", "pupils", "student", "students", "learner", "learners", "child", "children", "participant",
     "participants", "respondent", "respondents", "طالب", "طلاب", "تلميذ", "تلاميذ", "مشارك", "مشاركين"),
    ("school", "schools", "site", "sites", "class", "classes", "district", "districts", "centre", "centres",
     "center", "centers", "مدرسة", "مدارس", "فصل", "فصول", "منطقة", "مناطق"),
)
# the verbs that say a group got a result without saying which way it went: "Group 2 scored higher" and "Group 2
# improved more" report the same finding, and the direction is carried by the other word, not by this one
NEUTRAL_VERBS = frozenset(("score", "scores", "scored", "scoring", "achieved", "achieve", "achieves", "obtained",
                           "obtain", "obtains"))
SYNONYMS = {}
for _group in SYNONYM_GROUPS:
    for _w in _group:
        SYNONYMS.setdefault(_w, set()).update(_group)
# a proportion the abstract does not state, in either language
MOST_WORDS = frozenset(("most", "majority", "أغلبية", "الأغلبية", "غالبية", "الغالبية", "معظم", "معظمهم", "أغلب"))


def _side_of(word):
    w = str(word or "").lower()
    return GROUP_SIDES.get(w) or GROUP_SIDES.get(_ar_strip(w))


def _group_mentions(text):
    """(position, side) for every group the text actually names."""
    words = [w.lower() for w, _s, _e in _words(text)]
    out = []
    for i, w in enumerate(words):
        side = _side_of(w)
        if not side:
            continue
        near = [words[j] for j in (i - 1, i + 1) if 0 <= j < len(words)]
        if any(n in GROUP_NOUNS for n in near):
            out.append((i, side))
    return out


def _group_claims(text):
    """(side, "up"/"down") for every group the text says is higher or lower, from the comparative it writes.

    "the experimental group scored higher than the control group" says two things at once: the experimental group is
    up and the control group is down. Reading only the direction word leaves the two sentences that swap the groups
    looking identical.
    """
    words = [w.lower() for w, _s, _e in _words(text)]
    mentions = _group_mentions(text)
    positions = {i: sd for i, sd in mentions}
    # a group named after "than" is the one being compared against, not the one the direction is about
    objects = set()
    for k, w in enumerate(words):
        if w in ("than", "من"):
            for m in range(k + 1, min(len(words), k + 5)):
                if m in positions:
                    objects.add(m)
                    break
    out = []
    for i, side in mentions:
        if i in objects:
            continue
        for j in range(max(0, i - 6), min(len(words), i + 7)):
            kind = "up" if (_matches(words[j], "up", "en") or _matches(words[j], "up", "ar")) else \
                "down" if (_matches(words[j], "down", "en") or _matches(words[j], "down", "ar")) else None
            if not kind:
                continue
            if (side, kind) not in out:
                out.append((side, kind))
            for k in range(j + 1, min(len(words), j + 8)):
                if words[k] in ("than", "من"):
                    for m in range(k + 1, min(len(words), k + 5)):
                        other = positions.get(m)
                        if other and other != side:
                            pair = (other, "down" if kind == "up" else "up")
                            if pair not in out:
                                out.append(pair)
                            break
                    break
            break
    return out


def _side_check(texts, body, lang):
    """The group the sentence names, against the group the abstract names -> (verdict, "contradiction") or (None, None).

    None means the sentence names no group, and the direction is left to the proximity check.
    """
    want = _claims_direction(body, lang)
    if not want:
        return True, None
    sides = [sd for sd, k in _group_claims(body) if k == want]
    if not sides:
        return None, None
    side = sides[0]
    other = OPPOSITE_SIDE.get(side)
    against = "down" if want == "up" else "up"
    for t in texts:
        said = _group_claims(t)
        if (side, want) in said:
            return True, None
        if (side, against) in said:
            return False, "contradiction"
        if other and (other, against) in said:
            return True, None
        if other and (other, want) in said:
            return False, "contradiction"
    return None, None


def _author_words(sources):
    """The names of the cited authors: a narrative citation leaves the name in the sentence, and it is not a claim."""
    out = set()
    for src in sources or []:
        names = [str((src or {}).get("surname") or "")] + [str(x) for x in ((src or {}).get("authors") or [])]
        for nm in names:
            for part in re.split(r"[\s,&]+", nm):
                if len(part) >= 2:
                    out.add(part.lower())
    return out


def _ar_stem(word):
    """An Arabic word with its clitics and its ending taken off, so a case ending does not make it a stranger."""
    w = _ar_strip(str(word or "").lower())
    ends = (chr(0x627), chr(0x629), chr(0x647), chr(0x64A), chr(0x649), chr(0x621))
    while len(w) > 3 and w[-1] in ends:
        w = w[:-1]
    return w


_AR_LETTER = {1570: 'ا', 1571: 'ا', 1573: 'ا', 1609: 'ي', 1610: 'ي', 1577: 'ه'}



_ALEF = chr(0x627)
_TEH_MARBUTA = chr(0x629)
_HEH = chr(0x647)
_YEH = chr(0x64A)
_ALEF_MAQSURA = chr(0x649)
_HAMZA = chr(0x621)
_W = chr(0x648)
_F = chr(0x641)
_B = chr(0x628)
_K = chr(0x643)
_L = chr(0x644)
_AL = _ALEF + _L
_WA = _W + _AL
_BA = _B + _AL
_KA = _K + _AL
_FA = _F + _AL
def _ar_key(word):
    """The word with its clitics, its ending and its hamza written the same way, for a spelling-tolerant comparison."""
    w = _plain(str(word or "").lower())
    for pre in (_WA, _BA, _KA, _FA, _AL):
        if w.startswith(pre) and len(w) - len(pre) >= 3:
            w = w[len(pre):]
            break
    if w[:1] in (_W, _F) and len(w) >= 5:
        w = w[1:]
    ends = (_ALEF, _TEH_MARBUTA, _HEH, _YEH, _ALEF_MAQSURA, _HAMZA)
    while len(w) > 3 and w[-1] in ends:
        w = w[:-1]
    return "".join(_AR_LETTER.get(ord(c), c) for c in w)


def _coverage(body, texts, lang, names=()):
    """The content words of a cited sentence that no cited abstract uses.

    A paraphrase the abstract cannot be asked about is where a writer smuggles a claim, so every content word has to be
    the abstract's own, or its own with the clitics taken off, or its own with an ending on it. A word that carries a
    claim is left to the evidence rules, which check the meaning rather than the spelling, and a handful of verbs carry
    the citation rather than a claim.
    """
    if all(_arabic(t) != _arabic(body) for t in texts):
        return []          # not the same script: form cannot be compared, and the claim rules do that work instead
    # two pools: the words the abstract asserts, and the words it names only to deny. A sentence that denies the same
    # thing is honest and is checked against the second, and a sentence that asserts what the abstract denies finds
    # nothing to stand on in the first
    pool, denied_pool = set(), set()
    for t in texts:
        for w, s0, _e in _words(t):
            wl = w.lower()
            target = denied_pool if _denied_in(t, s0) else pool
            target.add(wl)
            target.add(_ar_strip(wl))
    missing = []
    for w, s0, _e in _words(body):
        wl = w.lower()
        # the pool this word is read against, never the pool the next word will be read against: rebinding `pool` here
        # made one denied word send every word after it to the denied pool
        here = denied_pool if _denied_in(body, s0) else pool
        if len(wl) < 4 or wl in STOP_WORDS or wl in TRANSFER_VERBS or _ar_strip(wl) in TRANSFER_VERBS or wl in names:
            continue
        # a claim word is a claim word in either language, whatever the document says it is written in
        if any(_matches(wl, k, lg) for k in ("sig", "up", "down", "dir") for lg in ("ar", "en")):
            continue
        try:
            numbers = claims.word_numbers_in(wl)
        except Exception:
            numbers = []                  # unreadable as a number, so it is checked as the word it is
        if numbers:
            continue                      # a number written in words is checked as a number, not as a word
        if wl in here or _ar_strip(wl) in here:
            continue
        if any(_ar_key(p) == _ar_key(wl) for p in here):
            continue                      # the same word with a different ending: "farqan" against "al-farq"
        if len(wl) >= 5 and any(len(p) >= 5 and (p.startswith(wl) or wl.startswith(p)) for p in here):
            continue
        if any(syn in here or _ar_strip(syn) in here for syn in SYNONYMS.get(wl, ())):
            continue
        missing.append(w)
    return missing


# ---------------------------------------------------------------------------------------------------------------
# the number and its unit, and the group and its label: a sentence is checked as pairs, not as a bag of values
UNIT_AXIS = {
    "percent": "pct", "percentage": "pct", "pct": "pct",
    "week": "week", "weeks": "week", "أسبوع": "week", "اسبوع": "week",
    "أسابيع": "week", "اسابيع": "week",
    "month": "month", "months": "month", "شهر": "month", "أشهر": "month",
    "اشهر": "month", "شهور": "month",
    "day": "day", "days": "day", "يوم": "day", "أيام": "day", "ايام": "day",
    "year": "year", "years": "year", "سنة": "year", "سنوات": "year",
    "عام": "year", "أعوام": "year",
    "school": "school", "schools": "school", "مدرسة": "school", "مدرسه": "school",
    "مدارس": "school",
    "pupil": "pupil", "pupils": "pupil", "student": "pupil", "students": "pupil", "learner": "pupil",
    "learners": "pupil", "child": "pupil", "children": "pupil", "طالب": "pupil",
    "طلاب": "pupil", "تلميذ": "pupil", "تلاميذ": "pupil",
    "teacher": "teacher", "teachers": "teacher", "معلم": "teacher", "معلمين": "teacher",
    "class": "class", "classes": "class", "فصل": "class", "فصول": "class",
    "شعبة": "class", "شعبه": "class",
    "district": "district", "districts": "district", "منطقة": "district",
    "مناطق": "district",
    "session": "session", "sessions": "session", "جلسة": "session", "جلسات": "session",
    "hour": "hour", "hours": "hour", "ساعة": "hour", "ساعات": "hour",
    "minute": "minute", "minutes": "minute", "دقيقة": "minute", "دقائق": "minute",
    "score": "score", "scores": "score", "mark": "score", "marks": "score",
    "point": "point", "points": "point", "sd": "sd", "iqr": "iqr", "ci": "ci",
    "percent": "pct", "percentage": "pct", "per": "pct", "cent": "pct", "درجة": "score",
    "درجات": "score",
}
_TOK_RE = re.compile(r"[\w\u0600-\u06ff]+%?")


def _group_label(tok):
    """True for the word that turns the number after it into a name: "Group 2" is not two of anything."""
    w = str(tok or "").lower().strip(".,:;()[]\u060c")
    return w in LABEL_NOUNS or _ar_strip(w) in LABEL_NOUNS


def _plural_noun(tok):
    """True for a plural noun, the shape a unit takes: "groups", "studies", "results", "pupils"."""
    w = str(tok or "").lower().strip(".,:;()[]\u060c")
    return len(w) >= 4 and w.endswith("s") and not w.endswith("ss") and not w.endswith("us")


def _unit_axis(tok):
    w = str(tok or "").lower().strip(".,:;()[]\u060c")
    return UNIT_AXIS.get(w) or UNIT_AXIS.get(_ar_strip(w))


def _number_pairs(text):
    """{value: {unit axes}} - every number in the text, with the thing it counts.

    A number is one token: the separators inside it are formatting, not arithmetic. 1,200 is one thousand two hundred
    and 0.3 is three tenths, and neither is a 200 or a 3 beside another number.
    """
    norm = claims.normalize_digits(_plain(text))
    words = [(m.group(0), m.start(), m.end()) for m in _TOK_RE.finditer(norm)]
    out = {}
    found = []
    for m in claims.NUM_RE.finditer(norm):
        try:
            found.append((float(claims._canon(m.group(0))), m.start(), m.end(), m.group(0)))
        except ValueError:
            continue
    for w, s0, e0 in words:
        try:
            vals = claims.word_numbers_in(w) or []
        except Exception:
            vals = []
        for v in vals:
            found.append((float(v), s0, e0, w))
    for value, start, end, tok in found:
        before = [w for w, _s, e0 in words if e0 <= start]
        if before and _group_label(before[-1]):
            continue                  # "Group 2" is a name, not a count of two of anything
        unit = "pct" if norm[end:end + 1] == "%" or tok.endswith("%") else None
        if not unit:
            # the unit a number carries is the word the source put after it, never a word it put before: in
            # "3 schools (p < .001)" the .001 is not counting schools, and the nearest word to it is the wrong answer
            after = [w for w, s0, _e in words if s0 >= end]
            nxt = str(after[0]).lower() if after else ""
            unit = _unit_axis(nxt) if nxt else None
            if not unit and nxt and _plural_noun(nxt):
                unit = "?"       # a unit the engine does not know is not the same as no unit
        out.setdefault(round(value, 6), set())
        if unit:
            out[round(value, 6)].add(unit)
    return out


def _unit_problems(body, texts):
    """Numbers the sentence gives a different unit from the one the abstract gives them."""
    mine = _number_pairs(body)
    theirs = {}
    for t in texts:
        for v, axes in _number_pairs(t).items():
            theirs.setdefault(v, set()).update(axes)
    out = []
    for v, axes in sorted(mine.items()):
        if not axes or v not in theirs or not theirs[v]:
            continue
        if not (axes & theirs[v]):
            out.append("%g %s" % (v, "/".join(sorted(axes))))
    return out


# the groups a study labels instead of names: "group 2", "class A", "المجموعة الأولى"
LABEL_NOUNS = frozenset((
    "group", "groups", "class", "classes", "arm", "arms", "condition", "conditions", "cluster", "clusters",
    "المجموعه", "مجموعه", "المجموعة", "مجموعة",
    "الشعبه", "شعبه", "الشعبة", "شعبة",
    "الصف", "صف", "الفصل", "فصل",
    "المجموعتين", "مجموعتين", "المجموعتان",
    "مجموعتان",
))
LABEL_VALUES = {
    "1": 1, "2": 2, "3": 3, "4": 4, "one": 1, "two": 2, "three": 3, "four": 4,
    "first": 1, "second": 2, "third": 3, "fourth": 4,
    "الأولى": 1, "الاولى": 1, "الأول": 1, "الاول": 1,
    "الثانية": 2, "الثاني": 2,
    "الثالثة": 3, "الثالث": 3,
    "الرابعة": 4, "الرابع": 4,
    "a": "a", "b": "b", "c": "c", "d": "d",
    "أ": "a", "ب": "b", "ج": "c", "د": "d",
}


def _label_value(tok):
    w = str(tok or "").lower().strip(".,:;()[]\u060c")
    if w in LABEL_VALUES:
        return LABEL_VALUES[w]
    return LABEL_VALUES.get(_ar_strip(w))


def _label_tokens(text):
    """Words and bare labels: the digits a group is called by are tokens too, and _words drops them."""
    return [m.group(0).lower() for m in _TOK_RE.finditer(_plain(text))]


def _label_mentions(text):
    """(position, label) for every labelled group the text names."""
    toks = _label_tokens(text)
    out = []
    for i, w in enumerate(toks):
        if w not in LABEL_NOUNS and _ar_strip(w) not in LABEL_NOUNS:
            continue
        for j in (i + 1, i - 1):
            if 0 <= j < len(toks):
                v = _label_value(toks[j])
                if v is not None:
                    out.append((i, v))
                    break
    return out


# the marks and words that end a comparison: two groups named on either side of one are not being compared
CLAUSE_BREAKS = (";", ".", "!", "?", "\u061f", "\u060c", "\u061b", " but ", " however ", " whereas ", " while ",
                 " although ")


def _label_pairs(text):
    """(asserted, denied) comparisons between two labelled groups.

    A comparison is two groups named next to each other, in one clause, with a direction word between them. Reading
    every pair of mentions instead let a direction word that belonged to one comparison rank a third group that was
    only listed: "Group 1, Group 2 and Group 3 took part; Group 2 scored higher than Group 1" is a comparison between
    Group 2 and Group 1, and says nothing about where Group 3 stands.

    A denied direction word is not a comparison the text makes: "Group 1 did not score higher than Group 2" ranks
    nobody, and the denial is kept so that a sentence asserting it can be refused.
    """
    plain = _plain(text)
    spans = [(m.group(0).lower(), m.start(), m.end()) for m in _TOK_RE.finditer(plain)]
    toks = [w for w, _s, _e in spans]
    labels = _label_mentions(text)
    said, denied = [], []
    for a in range(len(labels) - 1):
        i, A = labels[a]
        j, B = labels[a + 1]
        if A == B or i >= len(spans) or j >= len(spans):
            continue
        # the marks between the two groups are read off the text itself: the token list drops the punctuation, and a
        # semicolon or a full stop is exactly what says the two groups are not being compared
        between = plain[spans[i][2]:spans[j][1]].lower()
        if any(b in between for b in CLAUSE_BREAKS):
            continue
        kind = None
        for k in range(i, min(len(toks), j + 1)):
            if _matches(toks[k], "up", "en") or _matches(toks[k], "up", "ar"):
                kind = "up"
            elif _matches(toks[k], "down", "en") or _matches(toks[k], "down", "ar"):
                kind = "down"
            if not kind:
                continue
            if _asserts_nothing(text, spans[k][1]):
                break                     # a comparison that is only asked about is neither made nor denied
            if _denied_in(text, spans[k][1]):
                denied.append((A, kind, B) if kind == "up" else (B, "up", A))
                kind = None
                continue
            said.append((A, "up", B) if kind == "up" else (B, "up", A))
            break
    return list(dict.fromkeys(said)), list(dict.fromkeys(denied))


def _label_claims(text):
    """The comparisons the text makes between two labelled groups."""
    return _label_pairs(text)[0]


def _label_denials(text):
    """The comparisons the text denies between two labelled groups."""
    return _label_pairs(text)[1]


def _label_singles(text):
    """[(group, "up"|"down")] for a labelled group the text names with a direction and no comparator.

    A group a text mentions once has no ranking of its own: the ranking is a relation between two groups, and one
    mention cannot supply it. What such a sentence can still say is that this group went one way, and that is only
    honest when the abstract itself ranks that group above or below another one.
    """
    plain = _plain(text)
    spans = [(m.group(0).lower(), m.start(), m.end()) for m in _TOK_RE.finditer(plain)]
    toks = [w for w, _s, _e in spans]
    paired = set()
    # a group named inside a comparison is not a lone group, whether the text makes that comparison or denies it
    for a, _k, b in _label_claims(text) + _label_denials(text):
        paired.add(a)
        paired.add(b)
    out = []
    for i, A in _label_mentions(text):
        if A in paired or i >= len(spans):
            continue
        if _asserts_nothing(text, spans[i][1]):
            continue                      # a group only asked about is not a group the study ranked
        for k in range(max(0, i - 4), min(len(toks), i + 5)):
            if _matches(toks[k], "up", "en") or _matches(toks[k], "up", "ar"):
                kind = "up"
            elif _matches(toks[k], "down", "en") or _matches(toks[k], "down", "ar"):
                kind = "down"
            else:
                continue
            lo, hi = (i, k) if i <= k else (k, i)
            between = plain[spans[lo][2]:spans[hi][1]]
            # the direction has to be the group's own: a comma opens a parenthetical about something else ("Group 3,
            # which scored lower, was smaller"), and a clause break ends the sentence the group was named in
            # ("Group 1 scored higher than Group 2; Group 3 scored lower" says nothing about Group 1 ranking it)
            if "," in between or any(b in between for b in CLAUSE_BREAKS):
                continue
            out.append((A, kind))
            break
    return list(dict.fromkeys(out))


def _label_problems(body, texts):
    """Labelled groups the sentence ranks differently from the abstract, or ranks with nothing behind them.

    Only the abstract's own comparisons count. A group the abstract names once is a group it does not rank, and a
    sentence that ranks it is refused: the ranking would be the engine's, not the study's.
    """
    mine = _label_claims(body)
    singles = _label_singles(body)
    denied = _label_denials(body)
    if not mine and not singles and not denied:
        return []
    theirs = set()
    for t in texts:
        theirs.update(_label_claims(t))
    out = []
    for a, k, b in mine:
        if k == "up" and (a, "up", b) not in theirs:
            out.append("%s>%s" % (a, b))
        elif k == "down" and (b, "up", a) not in theirs:
            out.append("%s>%s" % (b, a))
    for a, k in singles:
        ranked = any(x == a for x, _k2, _y in theirs) if k == "up" else any(y == a for _x, _k2, y in theirs)
        if not ranked:
            # the abstract's own single, in the same direction, is the same statement: "Group 3 scored lower" over an
            # abstract that says "Group 3 scored lower" is the abstract's, not the writer's
            ranked = any(x == a and kk == k for t in texts for x, kk in _label_singles(t))
        if not ranked:
            out.append(str(a))
    for a, k, b in denied:
        # a sentence that denies a comparison is never licensed, whatever the abstract does with it: the engine can
        # report the study's comparison, and it cannot report a negative finding as the writer's own
        out.append("%s>%s denied" % (a, b))
    return out


def _no_content(body, names):
    """True when the sentence asserts nothing that can be checked: no content word of its own and no number."""
    if _label_claims(body) or _label_singles(body):
        return False          # a comparison between the study's own groups is the content, not the words around it
    for w, _s, _e in _words(body):
        wl = w.lower()
        if len(wl) < 4 or wl in STOP_WORDS or wl in TRANSFER_VERBS or _ar_strip(wl) in TRANSFER_VERBS or wl in names:
            continue
        if any(_matches(wl, k, lg) for k in ("sig", "up", "down", "dir") for lg in ("ar", "en")):
            continue
        return False
    return not _number_pairs(body)


def _polarity_problems(body, texts, lang):
    """A claim the sentence denies and the abstract makes: "found no significant difference" against an abstract that
    reports one.

    Word coverage cannot see this, because the denial is built out of the abstract's own words, which is exactly why
    matching words is not proof of meaning.
    """
    out = []
    for kind in ("sig", "up", "down"):
        words = [w for w, _s, _e in _words(body) if _matches(w, kind, lang)]
        if not words or _asserted(body, lang, kind):
            continue                      # nothing of that kind, or the sentence asserts it rather than denying it
        if any(_asserted(t, "en", kind) or _asserted(t, "ar", kind) for t in texts):
            out.append(words[0])
    return out


def _vague_proportions(body):
    """The words that claim a proportion without saying which one: "most", "the majority", معظم."""
    out = []
    for w, _s, _e in _words(body):
        wl = w.lower()
        if wl in MOST_WORDS or _ar_strip(wl) in MOST_WORDS:
            out.append(w)
    return out


def _word_numbers(text):
    """The numbers a text writes as words, with the words that carry them: ("thirty percent", 30.0)."""
    s = claims.ARABIC_DIACRITICS.sub("", claims.normalize_digits(str(text or "")))
    out = []
    for pos, v in claims._word_hits(s):
        m = WORDNUM_RE.match(s, pos)
        label = m.group(0) if m else str(int(v))
        parts = label.split()
        while len(parts) > 1 and parts[-1] in TRAILING_PARTICLES:
            parts.pop()
        out.append((" ".join(parts), float(v)))
    return out


def _numbers_with_words(text):
    """(the token as it is written, its value or None) for every number a text asserts, digits or words."""
    out = []
    for tok in NUM_RE.findall(claims.normalize_digits(str(text or ""))):
        v = _canon(tok)
        out.append((tok, float(v) if v is not None else None))
    out.extend(_word_numbers(text))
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


def abstract_for(src, body):
    """The abstract of this source in the language the sentence is written in, when the record carries one.

    A record may carry the abstract it was published with and a translation beside it. The sentence is checked against
    the one it can be compared with; when the record has only the other language, there is nothing to compare and the
    caller refuses the claim instead of checking it against a word list.
    """
    ar = _arabic(body)
    for key in ("text_ar", "text"):
        t = str((src or {}).get(key) or "")
        if t and _arabic(t) == ar:
            return t
    return str((src or {}).get("text") or "")


def cited_claim_problems(sentence, sources, lang="ar", results=None):
    """Everything a cited sentence says that its source does not -> findings and reasons.

    The section binder and the results narrative both call this, so a sentence cannot pass one gate and fail the other.
    Word coverage is the first layer and only says the sentence is built from the abstract's words; the claim words are
    then checked for evidence, for the group they name, and for their polarity, because matching words is necessary and
    not sufficient. A sentence in a different language from its abstract has no layer that can check its meaning at all,
    so it is refused rather than passed on the strength of a word list.
    """
    en = str(lang).lower().startswith("en")
    body = claims.strip_citations(sentence)
    matched, unmatched = _cited_sources(sentence, sources)
    out = {"matched": matched, "unmatched": unmatched, "compared": [], "unsupported_words": [], "vague": [],
           "unevidenced": [], "contradicted": [], "polarity": [], "units": [], "labels": [],
           "cross_script": [], "no_content": [], "reasons": [], "reasons_by_key": {}}
    if unmatched or not matched:
        return out
    texts = [abstract_for(src, body) for src in matched]
    if not any(texts):
        return out                        # no abstract to judge against: the binding gate decides that case
    names = _author_words(matched)

    # a sentence in one script against an abstract in the other: form cannot be compared and no word list can stand in
    # for meaning, so the claim is refused instead of being waved through
    same = [t for t in texts if _arabic(t) == _arabic(body)]
    if not same:
        out["cross_script"] = [str((src or {}).get("id") or "") for src in matched]
    else:
        texts = same
        out["compared"] = [m for m, _pos in _agreement(body)]
        out["vague"] = _vague_proportions(body)
        out["unsupported_words"] = _coverage(body, texts, lang, names)
        if _label_agrees(body, texts):
            # the sentence ranks the abstract's own groups the abstract's own way, so the verb carrying the ranking is
            # one of the ways of saying what the abstract says, not a claim of its own: "scored higher than" over an
            # abstract that says "improved more than" is the same finding, and so is the reverse
            out["unsupported_words"] = [w for w in out["unsupported_words"]
                                        if w.lower() not in NEUTRAL_VERBS
                                        and not any(_matches(w, k, lg) for k in ("up", "down", "dir")
                                                    for lg in ("ar", "en"))]
        sig_words = [w for w, _pos in _asserted(body, lang, "sig")]
        if sig_words and not _evidenced(texts, "sig"):
            out["unevidenced"].extend(sig_words)
        # a direction claim is checked by _dir_check below, which reads the abstract's own up/down words near the thing
        # the sentence is about; asking whether the abstract contains the word "direction" refused honest sentences
        ok_dir, why = _dir_check(texts, body, lang)
        if not ok_dir:
            if why == "contradiction":
                said = [w for w, _p in _asserted(body, lang, "up") + _asserted(body, lang, "down")]
                out["contradicted"].append(", ".join(said[:2]) or "direction")
            else:
                out["unevidenced"].extend([w for w, _pos in _asserted(body, lang, "up")
                                           + _asserted(body, lang, "down")])
        out["polarity"] = _polarity_problems(body, texts, lang)
        out["units"] = _unit_problems(body, texts)
        out["labels"] = _label_problems(body, texts)
        if _no_content(body, names):
            out["no_content"] = [body.strip()[:40]]

    for key in ("unevidenced", "unsupported_words", "vague", "compared", "contradicted", "polarity", "units",
                "labels", "no_content"):
        out[key] = list(dict.fromkeys(out[key]))

    by_key = {}
    if out["cross_script"]:
        by_key["cross_script"] = (("a sentence in one language is attributed to an abstract in the other, so its wording "
                                   "cannot be checked against that abstract: %s" if en else
                                   "جملة بلغة والملخص المستشهد بيه بلغة تانية، فمفيش طريقة تتأكد إن كلامها من الملخص: %s")
                                  % ", ".join(out["cross_script"][:3]))
    if out["compared"]:
        by_key["compared"] = (("a cited sentence compares the study with the student's own result: %s" if en else
                               "جملة فيها استشهاد بتقارن الدراسة بنتيجة البحث نفسه: %s") % ", ".join(out["compared"][:3]))
    if out["vague"]:
        by_key["vague"] = (("a cited sentence claims a proportion the abstract does not state: %s" if en else
                            "جملة فيها استشهاد بتدعي نسبة والملخص مش بيقولها: %s") % ", ".join(out["vague"][:3]))
    if out["unsupported_words"]:
        by_key["unsupported_words"] = (("a cited sentence uses words the cited abstract does not: %s" if en else
                                        "جملة فيها استشهاد بتستخدم كلام مش موجود في الملخص المستشهد بيه: %s")
                                       % ", ".join(out["unsupported_words"][:6]))
    if out["unevidenced"]:
        by_key["unevidenced"] = (("claims the cited source does not make: %s" if en else
                                  "كلام المصدر المستشهد بيه مبيقولوش: %s") % ", ".join(out["unevidenced"][:6]))
    if out["contradicted"]:
        by_key["contradicted"] = (("the cited abstract reports the opposite direction: %s" if en else
                                   "ملخص المصدر المستشهد بيه بيقول الاتجاه العكسي: %s")
                                  % ", ".join(out["contradicted"][:2]))
    if out["polarity"]:
        by_key["polarity"] = (("the sentence denies a claim the cited abstract makes: %s" if en else
                               "الجملة بتنفي كلام الملخص المستشهد بيه بيقوله: %s") % ", ".join(out["polarity"][:3]))
    if out["units"]:
        by_key["units"] = (("a number in the sentence counts something other than what it counts in the abstract: %s"
                            if en else
                            "رقم في الجملة بيعد حاجة غير اللي بيعدها في الملخص: %s") % ", ".join(out["units"][:4]))
    if out["labels"]:
        by_key["labels"] = (("the sentence ranks labelled groups differently from the abstract: %s" if en else
                             "الجملة بترتب المجموعات المرقمة بشكل مختلف عن الملخص: %s") % ", ".join(out["labels"][:4]))
    if out["no_content"]:
        by_key["no_content"] = (("the sentence carries no content word of its own, so there is nothing to check it "
                                 "against the source: %s" if en else
                                 "الجملة مفيهاش ولا كلمة محتوى خاصة بيها، فمفيش حاجة تتفحص على المصدر: %s")
                                % ", ".join(out["no_content"][:2]))
    order = ("cross_script", "compared", "vague", "unsupported_words", "unevidenced", "contradicted", "polarity",
             "units", "labels", "no_content")
    out["reasons"] = [by_key[k] for k in order if k in by_key]
    out["reasons_by_key"] = by_key
    return out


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
     - a cited sentence describes the cited study only: one that says the study agrees with, is in line with or
       confirms this research is refused, because the student's own result belongs in the engine's sentences;
     - the direction word has to sit near the thing the sentence is about in that abstract, and an abstract that puts
       the opposite direction there refuses the claim rather than licensing it;
     - a citation with nothing around it is not a sentence, and an unparsable number is refused rather than skipped,
       and a number written in words is read the same way as one written in digits;
     - "significant" has to agree with what was computed: a test that did not run cannot be called significant, and a
       direction is checked against the mean the sentence names, in a t test where a sign means something.
    """
    en = str(lang).lower().startswith("en")
    allowed = allowed_numbers(results)
    own = set(_norm_sent(paragraph(r, lang)) for r in (results or []))
    unexplained, unattributed, unevidenced, fragments, unknown = [], [], [], [], []
    compared, contradicted, unsupported, vague, polarity = [], [], [], [], []
    extra_reasons = []
    own_bodies = []

    for sent in _sentences(text):
        if _norm_sent(sent) in own:
            continue
        body = claims.strip_citations(sent)
        cites = _citations_in(sent)
        if cites:
            problems = cited_claim_problems(sent, sources, lang)
            if problems["unmatched"] or not problems["matched"]:
                unknown.extend(problems["unmatched"])
                continue
            texts = [str((s or {}).get("text") or "") for s in problems["matched"]]
            pool = _pool_numbers(texts)
            for tok, v in _numbers_with_words(body):
                if v is None or round(v, 6) not in pool:
                    unattributed.append(tok)
            compared.extend(problems["compared"])
            unsupported.extend(problems["unsupported_words"])
            vague.extend(problems["vague"])
            unevidenced.extend(problems["unevidenced"])
            contradicted.extend(problems["contradicted"])
            polarity.extend(problems["polarity"])
            for extra in ("cross_script", "units", "labels", "no_content"):
                if problems[extra] and problems["reasons_by_key"].get(extra):
                    extra_reasons.append(problems["reasons_by_key"][extra])
            if not _has_content(body):
                fragments.append(sent.strip())
            continue
        own_bodies.append(body)
        for tok, v in _numbers_with_words(body):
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

    unevidenced = list(dict.fromkeys(unevidenced))
    unsupported = list(dict.fromkeys(unsupported))
    polarity = list(dict.fromkeys(polarity))
    vague = list(dict.fromkeys(vague))
    compared = list(dict.fromkeys(compared))
    reasons = list(dict.fromkeys(extra_reasons))
    if compared:
        reasons.append(("a cited sentence compares the study with the student's own result: %s" if en else
                        "جملة فيها استشهاد بتقارن الدراسة بنتيجة البحث نفسه: %s") % ", ".join(compared[:3]))
    if unsupported:
        reasons.append(("a cited sentence uses words the cited abstract does not: %s" if en else
                        "جملة فيها استشهاد بتستخدم كلام مش موجود في الملخص المستشهد بيه: %s") % ", ".join(unsupported[:6]))
    if vague:
        reasons.append(("a cited sentence claims a proportion the abstract does not state: %s" if en else
                        "جملة فيها استشهاد بتدعي نسبة والملخص مش بيقولها: %s") % ", ".join(vague[:3]))
    if contradicted:
        reasons.append(("the cited abstract reports the opposite direction: %s" if en else
                        "ملخص المصدر المستشهد بيه بيقول الاتجاه العكسي: %s") % ", ".join(contradicted[:2]))
    if polarity:
        reasons.append(("the sentence denies a claim the cited abstract makes: %s" if en else
                        "الجملة بتنفي كلام الملخص المستشهد بيه بيقوله: %s") % ", ".join(polarity[:3]))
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
            "compared": compared, "contradicted": contradicted, "unsupported_words": unsupported,
            "vague_proportion": vague, "polarity": polarity,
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
