# -*- coding: utf-8 -*-
"""academic/dist.py checked against published critical-value tables.

Every expected value below was copied from the printed table on these pages (read 7 Dec 2026):
  Student's t ............ https://www.itl.nist.gov/div898/handbook/eda/section3/eda3672.htm
  Chi-square (upper) ..... https://www.itl.nist.gov/div898/handbook/eda/section3/eda3674.htm
  F, 5% (upper) .......... https://www.itl.nist.gov/div898/handbook/eda/section3/eda3673.htm
  Normal (last row of the t page, "Normal Values")
NIST, Engineering Statistics Handbook, section 1.3.6.7. The printed tables carry three decimals, so a
computed value is accepted when it agrees to within 0.0015 of the printed one.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import dist as D

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

# --- t: df -> {probability less than the critical value: value}, copied from the NIST table
T_TABLE = {
    1:  {0.90: 3.078, 0.95: 6.314, 0.975: 12.706, 0.99: 31.821, 0.995: 63.657, 0.999: 318.309},
    2:  {0.90: 1.886, 0.95: 2.920, 0.975: 4.303, 0.99: 6.965, 0.995: 9.925, 0.999: 22.327},
    3:  {0.90: 1.638, 0.95: 2.353, 0.975: 3.182, 0.99: 4.541, 0.995: 5.841, 0.999: 10.215},
    5:  {0.90: 1.476, 0.95: 2.015, 0.975: 2.571, 0.99: 3.365, 0.995: 4.032, 0.999: 5.893},
    10: {0.90: 1.372, 0.95: 1.812, 0.975: 2.228, 0.99: 2.764, 0.995: 3.169, 0.999: 4.144},
    15: {0.90: 1.341, 0.95: 1.753, 0.975: 2.131, 0.99: 2.602, 0.995: 2.947, 0.999: 3.733},
    20: {0.90: 1.325, 0.95: 1.725, 0.975: 2.086, 0.99: 2.528, 0.995: 2.845, 0.999: 3.552},
    30: {0.90: 1.310, 0.95: 1.697, 0.975: 2.042, 0.99: 2.457, 0.995: 2.750, 0.999: 3.385},
    40: {0.90: 1.303, 0.95: 1.684, 0.975: 2.021, 0.99: 2.423, 0.995: 2.704, 0.999: 3.307},
    50: {0.90: 1.299, 0.95: 1.676, 0.975: 2.009, 0.99: 2.403, 0.995: 2.678, 0.999: 3.261},
    60: {0.90: 1.296, 0.95: 1.671, 0.975: 2.000, 0.99: 2.390, 0.995: 2.660, 0.999: 3.232},
    100: {0.90: 1.290, 0.95: 1.660, 0.975: 1.984, 0.99: 2.364, 0.995: 2.626, 0.999: 3.174},
}
worst = (0, "")
for df, row in T_TABLE.items():
    for prob, want in row.items():
        # the column is the probability below the value; a two-sided critical value splits the remainder
        got = D.t_crit(1.0 - prob, df, two_sided=False)
        ok(abs(got - want) <= 0.0015, "t table df=%d p=%.3f -> %.3f" % (df, prob, want), "got %.4f" % got)
        if abs(got - want) > worst[0]:
            worst = (abs(got - want), "df=%d p=%.3f" % (df, prob))
print("worst t deviation: %.5f at %s" % worst)

# --- chi-square upper tail: df -> {probability less than: value}
CHI_TABLE = {
    1:  {0.90: 2.706, 0.95: 3.841, 0.975: 5.024, 0.99: 6.635, 0.999: 10.828},
    2:  {0.90: 4.605, 0.95: 5.991, 0.975: 7.378, 0.99: 9.210, 0.999: 13.816},
    3:  {0.90: 6.251, 0.95: 7.815, 0.975: 9.348, 0.99: 11.345, 0.999: 16.266},
    4:  {0.90: 7.779, 0.95: 9.488, 0.975: 11.143, 0.99: 13.277, 0.999: 18.467},
    5:  {0.90: 9.236, 0.95: 11.070, 0.975: 12.833, 0.99: 15.086, 0.999: 20.515},
    10: {0.90: 15.987, 0.95: 18.307, 0.975: 20.483, 0.99: 23.209, 0.999: 29.588},
    15: {0.90: 22.307, 0.95: 24.996, 0.975: 27.488, 0.99: 30.578, 0.999: 37.697},
    20: {0.90: 28.412, 0.95: 31.410, 0.975: 34.170, 0.99: 37.566, 0.999: 45.315},
    30: {0.90: 40.256, 0.95: 43.773, 0.975: 46.979, 0.99: 50.892, 0.999: 59.703},
    50: {0.90: 63.167, 0.95: 67.505, 0.975: 71.420, 0.99: 76.154, 0.999: 86.661},
    100: {0.90: 118.498, 0.95: 124.342, 0.975: 129.561, 0.99: 135.807, 0.999: 149.449},
}
for df, row in CHI_TABLE.items():
    for prob, want in row.items():
        got = D.chi2_crit(1.0 - prob, df)
        ok(abs(got - want) <= 0.0015, "chi2 table df=%d p=%.3f -> %.3f" % (df, prob, want), "got %.4f" % got)

# --- F, 5% upper: (df1, df2) -> value
F_TABLE = {(1, 1): 161.448, (2, 3): 9.552, (3, 20): 3.098, (4, 10): 3.478, (5, 5): 5.050,
           (10, 1): 241.882, (10, 10): 2.978, (10, 30): 2.165, (1, 36): 4.113, (9, 9): 3.179,
           (7, 25): 2.405, (2, 2): 19.000}
for (df1, df2), want in F_TABLE.items():
    got = D.f_crit(0.05, df1, df2)
    ok(abs(got - want) <= 0.0015, "F table %d,%d -> %.3f" % (df1, df2, want), "got %.4f" % got)

# --- normal, last row of the t page
for prob, want in ((0.90, 1.282), (0.95, 1.645), (0.975, 1.960), (0.99, 2.326), (0.995, 2.576), (0.999, 3.090)):
    got = D.z_crit(1.0 - prob, two_sided=False)   # the column is the probability below the value
    ok(abs(got - want) <= 0.0015, "normal p=%.3f -> %.3f" % (prob, want), "got %.4f" % got)

# --- p-values the other way round: the table value must give back its alpha
ok(abs(D.t_p(2.228, 10) - 0.05) < 0.0005, "t_p(2.228, 10) is 0.05", D.t_p(2.228, 10))
ok(abs(D.chi2_sf(11.070, 5) - 0.05) < 0.0005, "chi2_sf(11.070, 5) is 0.05", D.chi2_sf(11.070, 5))
ok(abs(D.f_sf(3.098, 3, 20) - 0.05) < 0.0005, "f_sf(3.098, 3, 20) is 0.05", D.f_sf(3.098, 3, 20))
ok(abs(D.norm_sf(1.96) - 0.025) < 0.0002, "norm_sf(1.96) is 0.025", D.norm_sf(1.96))
ok(abs(D.t_p(-2.228, 10) - D.t_p(2.228, 10)) < 1e-12, "t_p is symmetric in the sign")
ok(D.t_p(0.0, 7) == 1.0, "t_p(0, df) is 1", D.t_p(0.0, 7))

# --- the tails behave at the edges, and bad input does not pretend to be a number
ok(D.chi2_sf(0.0, 4) == 1.0, "chi2_sf(0, df) is 1", D.chi2_sf(0.0, 4))
ok(D.f_sf(0.0, 3, 10) == 1.0, "f_sf(0, df1, df2) is 1", D.f_sf(0.0, 3, 10))
ok(D.t_sf(1e6, 10) < 1e-6, "a huge t has a vanishing tail", D.t_sf(1e6, 10))
ok(D.t_sf(1.0, 0) != D.t_sf(1.0, 0), "df=0 gives nan, not a number", D.t_sf(1.0, 0))
ok(D.chi2_sf(-1.0, 5) != D.chi2_sf(-1.0, 5), "a negative chi-square gives nan", D.chi2_sf(-1.0, 5))
ok(D.betainc(2, 2, 0.5) == 0.5, "betainc(2,2,0.5) is 0.5", D.betainc(2, 2, 0.5))
ok(D.gammainc_upper(1, 1.0) == D.gammainc_upper(1, 1.0), "gammainc_upper returns a number")

# --- the printed form the documents use
ok(D.p_text(0.0004) == "p < .001", "p below .001 prints as p < .001", D.p_text(0.0004))
ok(D.p_text(0.032) == "p = 0.032", "p above .001 prints its value", D.p_text(0.032))
ok(D.p_text(float("nan")).startswith("p = ?"), "a missing p never prints as a number", D.p_text(float("nan")))

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
