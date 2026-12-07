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

NUM_RE = re.compile(r"\d+(?:[.,]\d+)?|\.\d+")
SIG_WORDS_AR = ("دال", "دالة", "دالاً", "معنوي", "معنوية", "دلالة إحصائية")
SIG_WORDS_EN = ("significant", "significance", "significantly")


class NotRun(Exception):
    """Raised when a test may not run. The reason is printed to the reader instead of a result."""


def _f(x, dp=2):
    return ("%." + str(dp) + "f") % float(x)


def _canon(tok):
    t = str(tok).replace("\u066b", ".").replace(",", ".")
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


def _result(test, inputs, values=None, reason="", note=""):
    return {"test": test, "status": COMPUTED if values is not None else NOT_RUN, "inputs": dict(inputs or {}),
            "values": dict(values or {}), "reason": reason, "note": note}


def _nums(values):
    return [x for x in (values or []) if isinstance(x, (int, float))]


# ---------------------------------------------------------------- the recipes: one function per test, recomputable
def _describe_run(values):
    v = _nums(values)
    if len(v) < 1:
        raise NotRun("no values were supplied")
    out = {"n": len(v), "mean": _mean(v), "median": _median(v), "min": min(v), "max": max(v)}
    if len(v) >= 2:
        out["sd"] = _sd(v)
        out["se"] = _sd(v) / math.sqrt(len(v))
    return out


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
    gs = [_nums(g) for g in (groups or [])]
    gs = [g for g in gs if g]
    if len(gs) < 2:
        raise NotRun("a one-way ANOVA needs at least two groups; %d were supplied" % len(gs))
    for i, g in enumerate(gs, 1):
        if len(g) < 2:
            raise NotRun("group %d has %d value(s); every group needs at least two" % (i, len(g)))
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
    rows = [[float(x) for x in r] for r in (table or []) if r]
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
        if not isinstance(v, (int, float)):
            raise NotRun("a reported effect needs a number in every position")
    if n1 < 2 or n2 < 2:
        raise NotRun("a reported effect needs at least two cases in each group")
    sp2 = ((n1 - 1) * sd1 ** 2 + (n2 - 1) * sd2 ** 2) / float(n1 + n2 - 2)
    if sp2 <= 0:
        raise NotRun("the reported standard deviations are both zero, so the effect size is undefined")
    sp = math.sqrt(sp2)
    d = (mean1 - mean2) / sp
    se = math.sqrt(1.0 / n1 + 1.0 / n2)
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
        return _result(test, inputs, None, "%s: %s" % (type(ex).__name__, str(ex)[:120]))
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


def from_source(source, mean1, sd1, n1, mean2, sd2, n2):
    """An effect size recomputed from values a study reports - only when that study's own abstract carries them.

    The values are not taken on trust: each one has to appear in the source text (the same gate the rest of the
    engine uses for numbers), and the result is labelled as recomputed from reported values, not from the study's
    data, which the engine has never seen.
    """
    text = str((source or {}).get("text") or "")
    if not text.strip():
        return _result("reported_effect", {}, None,
                       "the source has no abstract, so the values it reports cannot be checked")
    sentence = ("The study reports means of %s and %s, standard deviations of %s and %s, and samples of %s and %s."
                % (mean1, mean2, sd1, sd2, n1, n2))
    missing, _years = claims.missing_numbers(sentence, text)
    if missing:
        return _result("reported_effect", {}, None,
                       "the abstract does not report these values: %s" % ", ".join(missing[:6]))
    res = reported_effect(mean1, sd1, n1, mean2, sd2, n2)
    res["note"] = "recomputed from the values %s reports; the study's own data was never seen" % \
                  ((source or {}).get("id") or (source or {}).get("doi") or "the source")
    res["source"] = {"id": (source or {}).get("id"), "doi": (source or {}).get("doi")}
    return res


# ---------------------------------------------------------------- is the result still what it says it is
def verify(res):
    """Recompute a result from its own inputs -> True when the numbers and the status still hold.

    This is the check that stops a result from being edited on its way to the page: a computed p-value that no
    longer follows from its inputs fails, and so does a NOT_RUN that the data would now allow.
    """
    if not isinstance(res, dict) or res.get("test") not in RECIPES:
        return False
    fresh = run(res["test"], **(res.get("inputs") or {}))
    if fresh["status"] != res.get("status"):
        return False
    if fresh["status"] == NOT_RUN:
        return True
    a, b = res.get("values") or {}, fresh["values"]
    if set(a) != set(b):
        return False
    for k in b:
        if isinstance(b[k], bool) or isinstance(b[k], str):
            if a.get(k) != b[k]:
                return False
        else:
            try:
                if abs(float(a.get(k)) - float(b[k])) > 1e-9 * max(1.0, abs(float(b[k]))):
                    return False
            except Exception:
                return False
    return True


# ---------------------------------------------------------------- what the section may say
def paragraph(res, lang="ar"):
    """One sentence for one result, carrying every number it rests on. A test that did not run says why."""
    en = str(lang).lower().startswith("en")
    v = res.get("values") or {}
    if res.get("status") != COMPUTED:
        return ("The %s was not run: %s." % (res.get("test"), res.get("reason")) if en
                else "الاختبار (%s) ماتعملش: %s." % (res.get("test"), res.get("reason")))
    t = res["test"]
    if t == "describe":
        s = ("%d values, mean %s, standard deviation %s, median %s, range %s to %s."
             % (v["n"], _f(v["mean"]), _f(v.get("sd", 0)), _f(v["median"]), _f(v["min"]), _f(v["max"])) if en
             else "%d قيمة، المتوسط %s، الانحراف المعياري %s، الوسيط %s، المدى من %s إلى %s."
                  % (v["n"], _f(v["mean"]), _f(v.get("sd", 0)), _f(v["median"]), _f(v["min"]), _f(v["max"])))
        return s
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
        return ("Effect size recomputed from the reported values: d = %s, 95%% CI [%s, %s], from means %s and %s "
                "with %d and %d cases." % (_f(v["effect"]), _f(v["ci_low"]), _f(v["ci_high"]), _f(v["mean1"]),
                                           _f(v["mean2"]), v["n1"], v["n2"]) if en
                else "حجم الأثر معاد حسابه من القيم المعلنة: d = %s، وفترة ثقة 95%% [%s، %s]، من متوسطين %s و%s "
                     "وعدد حالات %d و%d." % (_f(v["effect"]), _f(v["ci_low"]), _f(v["ci_high"]), _f(v["mean1"]),
                                              _f(v["mean2"]), v["n1"], v["n2"]))
    return paragraph(_result(t, {}, None, "no sentence exists for this test"), lang)


def allowed_numbers(results):
    """Every number the engine is allowed to see in the section's prose: the ones its own sentences carry."""
    out = {round(ALPHA, 6)}          # the level the engine itself declares, so prose may name it
    for res in results or []:
        for tok in NUM_RE.findall(paragraph(res, "ar")):
            val = _canon(tok)
            if val is not None:
                out.add(round(val, 6))
    return out


NEGATIONS = ("مش", "غير", "لا ", "ليس", "لم ", "بلا", "not ", "no ", "n't", "without")


def _claims_significance(body, words):
    """True when the text says something is significant, in a form that is not negated.

    "النتيجة مش دالة" is the opposite of a significance claim, and a checker that only looks for the word would
    refuse the one sentence that is honest about a null result.
    """
    low = str(body or "").lower()
    for w in words:
        start = 0
        while True:
            i = low.find(w.lower(), start)
            if i < 0:
                break
            before = low[max(0, i - 15):i]
            if not any(n in before for n in NEGATIONS):
                return True
            start = i + len(w)
    return False


def check_text(text, results, lang="ar", sources=None):
    """Check prose against the results -> {ok, unexplained, significance_claim, reasons}.

    A number that no computed result carries is refused, and so is the word "significant" when nothing came out
    significant. Citations are stripped first, so a year in (Hassan, 2020) is never read as a statistic. Numbers a
    cited source reports are allowed through here because the binder has already checked them against that source's
    own abstract; this gate is about the statistics, not about repeating the citation check.
    """
    body = claims.strip_citations(str(text or ""))
    allowed = allowed_numbers(results)
    for src in sources or []:
        for tok in NUM_RE.findall(str((src or {}).get("text") or "")):
            val = _canon(tok)
            if val is not None:
                allowed.add(round(val, 6))
    unexplained = []
    for tok in NUM_RE.findall(body):
        val = _canon(tok)
        if val is None:
            continue
        if round(val, 6) not in allowed:
            unexplained.append(tok)
    words = SIG_WORDS_EN if str(lang).lower().startswith("en") else SIG_WORDS_AR
    said_sig = _claims_significance(body, words)
    any_sig = any((r.get("values") or {}).get("significant") for r in results or [])
    reasons = []
    if unexplained:
        reasons.append(("numbers no computed result carries: %s" if lang == "en" else
                        "أرقام مفيش نتيجة محسوبة جابتا: %s") % ", ".join(unexplained[:6]))
    if said_sig and not any_sig:
        reasons.append("the text claims significance but no computed result is significant"
                       if lang == "en" else "النص بيقول إن النتيجة دالة ومفيش نتيجة محسوبة دالة")
    if said_sig and any(r.get("status") != COMPUTED for r in results or []) and not any_sig:
        reasons.append("a test that was not run cannot be called significant"
                       if lang == "en" else "اختبار ماتعملش مينفعش يتقال عليه دال")
    return {"ok": not reasons, "unexplained": unexplained, "significance_claim": said_sig, "reasons": reasons}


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
