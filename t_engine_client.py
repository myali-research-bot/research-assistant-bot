# -*- coding: utf-8 -*-
"""engine.check uses ONE network client for the whole list, which is what makes the per-host limits real."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import engine
from academic import http as H

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

class Fake:
    """Answers nothing, records everything. No network."""
    def __init__(self):
        self.checked, self.errors = [], []
    def get_json(self, url, params=None, timeout=None):
        self.checked.append(url)
        return None
    def get(self, *a, **k):
        self.checked.append(a[0] if a else "")
        return None

fake = Fake()
_real_shared, _real_net = H._SHARED, H.Net
H._SHARED = fake

def boom(*a, **k):
    raise AssertionError("engine.check built its own client instead of using the shared one")

try:
    H.Net = boom
    res = engine.check(["Okafor, C. (2019). A study of classroom attention. Journal of X, 7(2), 101-118. https://doi.org/10.9999/none.1",
                        "Haddad, R. (2021). A membrane for brackish water. Desalination Reports, 44, 12-20. https://doi.org/10.9999/none.2"])
    ok(isinstance(res, dict), "engine.check ran without building a client of its own", type(res))
    ok(res.get("checked") == 2, "both references were checked", res.get("checked"))
    ok(len(fake.checked) >= 2, "the shared client carried the requests", len(fake.checked))
    ok(all(u.startswith("https://") for u in fake.checked), "the requests went to real endpoints through the shared client", fake.checked[:2])
except Exception as ex:
    ok(False, "engine.check uses the shared client", "%s: %s" % (type(ex).__name__, ex))
finally:
    H.Net, H._SHARED = _real_net, _real_shared

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
