# -*- coding: utf-8 -*-
"""The network layer's own rules: a cache that expires, a cache that cannot grow forever, one shared client."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import http as H

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)


class Resp:
    status_code = 200
    headers = {}
    def json(self):
        return {"ok": 1, "n": CALLS[0]}
    text = "ok"


CALLS = [0]
class Sess:
    def get(self, url, headers=None, timeout=None):
        CALLS[0] += 1
        return Resp()


NOW = [1000.0]
_real_now = H._now
H._now = lambda: NOW[0]

net = H.Net(session=Sess())
a = net.get_json("https://api.crossref.org/works/10.1/x")
b = net.get_json("https://api.crossref.org/works/10.1/x")
ok(CALLS[0] == 1 and a == b, "the same URL is served from the cache inside its lifetime", (CALLS[0], a, b))

NOW[0] += H.TTL_SECONDS + 1
c = net.get_json("https://api.crossref.org/works/10.1/x")
ok(CALLS[0] == 2, "an expired entry is fetched again instead of being served stale", CALLS[0])

for i in range(H.CACHE_MAX + 25):
    net._store(("u%d" % i, "json"), {"v": i})
ok(len(net._cache) <= H.CACHE_MAX, "the cache never grows past its cap", len(net._cache))
ok(("u%d" % (H.CACHE_MAX + 24), "json") in net._cache, "the newest entry survives the eviction", len(net._cache))

s1, s2 = H.shared(), H.shared()
ok(s1 is s2, "shared() hands out one client", (id(s1), id(s2)))
ok(s1 is not H.Net(), "and it is a real client, not a fresh one per call")

import threading
got = []
ts = [threading.Thread(target=lambda: got.append(H.shared())) for _ in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
ok(len({id(g) for g in got}) == 1, "eight threads get the same client", [id(g) for g in got])

H._now = _real_now
print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
