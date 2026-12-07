# -*- coding: utf-8 -*-
"""Distributions for the statistics section, standard library only.

No scipy, no numpy, no compiled extension: the regularized incomplete beta and gamma functions are
implemented here (continued fractions, the standard algorithms), and the Student t, F, chi-square and
normal distributions are built on them. Every function returns a survival probability (the upper tail),
because that is what a p-value is.

Checked against published critical-value tables in t_academic_dist.py; the source of each table is named
there. A number typed from memory is not evidence, so the test compares against the printed tables.
"""
import math

EPS = 1e-15
FPMIN = 1e-300


def _betacf(a, b, x):
    """Continued fraction for the incomplete beta function (modified Lentz)."""
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def betainc(a, b, x):
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lb = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
          + a * math.log(x) + b * math.log1p(-x))
    front = math.exp(lb)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def _gammainc_lower_series(a, x):
    ap, s, de = a, 1.0 / a, 1.0 / a
    for _n in range(1, 1000):
        ap += 1.0
        de *= x / ap
        s += de
        if abs(de) < abs(s) * EPS:
            break
    return s * math.exp(-x + a * math.log(x) - math.lgamma(a))


def _gammainc_upper_cf(a, x):
    b = x + 1.0 - a
    c = 1.0 / FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def gammainc_upper(a, x):
    """Regularized upper incomplete gamma Q(a, x)."""
    if x <= 0.0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - _gammainc_lower_series(a, x)
    return _gammainc_upper_cf(a, x)


def norm_cdf(z):
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def norm_sf(z):
    """Upper tail of the standard normal."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def t_sf(t, df):
    """Upper tail of Student's t."""
    if df <= 0:
        return float("nan")
    t = float(t)
    x = df / (df + t * t)
    tail = 0.5 * betainc(df / 2.0, 0.5, x)
    return tail if t >= 0 else 1.0 - tail


def t_p(t, df):
    """Two-sided p-value for Student's t."""
    return min(1.0, 2.0 * t_sf(abs(float(t)), df))


def chi2_sf(x, df):
    """Upper tail of chi-square."""
    if df <= 0 or x < 0:
        return float("nan")
    return gammainc_upper(df / 2.0, x / 2.0)


def f_sf(f, df1, df2):
    """Upper tail of the F distribution."""
    f = float(f)
    if df1 <= 0 or df2 <= 0 or f <= 0:
        return 1.0 if f == 0 else float("nan")
    return betainc(df2 / 2.0, df1 / 2.0, df2 / (df2 + df1 * f))


def _bisect(fn, target, lo, hi, iters=200):
    """Smallest x in [lo, hi] with fn(x) >= target, fn decreasing. Used for the inverses."""
    for _i in range(iters):
        mid = (lo + hi) / 2.0
        if fn(mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def t_crit(alpha, df, two_sided=True):
    """Critical value: the t with a right-tail area of alpha/2 (two-sided) or alpha (one-sided)."""
    tail = alpha / 2.0 if two_sided else alpha
    lo, hi = 0.0, 1.0
    while t_sf(hi, df) > tail and hi < 1e7:
        hi *= 2.0
    return _bisect(lambda v: t_sf(v, df), tail, lo, hi)


def chi2_crit(alpha, df):
    lo, hi = 0.0, 1.0
    while chi2_sf(hi, df) > alpha and hi < 1e7:
        hi *= 2.0
    return _bisect(lambda v: chi2_sf(v, df), alpha, lo, hi)


def f_crit(alpha, df1, df2):
    lo, hi = 0.0, 1.0
    while f_sf(hi, df1, df2) > alpha and hi < 1e7:
        hi *= 2.0
    return _bisect(lambda v: f_sf(v, df1, df2), alpha, lo, hi)


def z_crit(alpha, two_sided=True):
    tail = alpha / 2.0 if two_sided else alpha
    return _bisect(norm_sf, tail, -10.0, 10.0)


def p_text(p, digits=3):
    """A p-value the way a thesis prints it: 'p < .001' below the threshold, otherwise the number."""
    if p is None or p != p:
        return "p = ?"
    if p < 0.001:
        return "p < .001"
    return ("p = %." + str(digits) + "f") % p
