# -*- coding: utf-8 -*-
"""The circuit breaker, the error list and _responded belong to one request, not to the whole process.

A shared client is right for pacing and caching; it is wrong for "this host is dead, stop asking", because
one customer's dead host would then silence every later customer's checks. These tests hold the client to
that split, using a fake session so nothing touches the network.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import http, verify

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

class Resp:
    def __init__(self, code, body=None):
        self.status_code = code
        self.headers = {}
        self._body = body
    def json(self):
        return self._body if self._body is not None else {}
    @property
    def text(self):
        return ""

class Sess:
    """A fake HTTP session that answers with whatever the test asks for and records every call."""
    def __init__(self, code):
        self.code = code
        self.calls = []
    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        code = self.code(url) if callable(self.code) else self.code
        return Resp(code)

DEAD = "https://api.crossref.org/works/10.1/x"
GOOD = "https://api.openalex.org/works/https://doi.org/10.1/x"

# ---------------------------------------------------------------- the breaker is per request
sess = Sess(500)
net = http.Net(session=sess, sleep=lambda s: None)
req_a = net.for_request()
for _i in range(3):
    req_a.get(DEAD)
calls_after_failures = len(sess.calls)
ok(calls_after_failures >= 3, "the failing host was actually tried", calls_after_failures)
req_a.get(DEAD)
ok(len(sess.calls) == calls_after_failures, "inside the same request the open breaker stops asking", len(sess.calls))

req_b = net.for_request()          # the next customer's request
req_b.get(DEAD)
ok(len(sess.calls) > calls_after_failures,
   "a new request still tries the host the previous request gave up on", len(sess.calls))
ok(any("circuit open" in r for _h, r in req_a.errors), "the first request recorded the open circuit", req_a.errors[:2])
ok(not any("circuit open" in r for _h, r in req_b.errors), "the second request did not inherit it", req_b.errors[:2])

# the pacing and the cache are still shared, which is the whole point of one client
ok(req_a.parent is net and req_b.parent is net, "both requests use the same underlying client")
shared_net = http.shared()
ok(shared_net.for_request() is not shared_net.for_request(), "each request gets its own view")

# ---------------------------------------------------------------- the error list is bounded
sess2 = Sess(503)
net2 = http.Net(session=sess2, sleep=lambda s: None)
r = net2.for_request()
for _i in range(200):
    r.get("https://api.crossref.org/works/10.2/%d" % _i)
ok(len(r.errors) <= http.ERRORS_MAX, "one request cannot grow the error list without limit", len(r.errors))
ok(r.summary()["dropped_errors"] > 0, "what did not fit is counted, not silently lost", r.summary()["dropped_errors"])

# ---------------------------------------------------------------- _responded describes this request only
sess3 = Sess(lambda url: 404 if "crossref" in url else 500)
net3 = http.Net(session=sess3, sleep=lambda s: None)
first = net3.for_request()
first.get("https://api.crossref.org/works/10.3/a")
ok(verify._responded(first, "api.crossref.org") is True, "a registry that answered 404 did answer", first.errors)
second = net3.for_request()
second.get("https://api.crossref.org/works/10.3/b")
second.get("https://api.crossref.org/works/10.3/b")
ok(verify._responded(first, "api.crossref.org") is True,
   "a later request's failures do not turn an earlier answer into silence", first.errors)

# ---------------------------------------------------------------- the status a customer sees
class RegistrySaysNoRecord:
    def get(self, url, params=None, want="json", timeout=None):
        self.checked.append("api.crossref.org")
        return {"__status__": 404}
    def get_json(self, url, params=None, timeout=None):
        return self.get(url, params=params)
    def __init__(self):
        self.checked, self.errors = [], []

q = verify.verify_reference({"doi": "10.3/none", "title": "A study of classroom attention", "authors": ["Okafor, C."], "year": 2019},
                            net=RegistrySaysNoRecord())
ok(q.status == "rejected", "a DOI the registry does not hold is rejected, and that is the right answer for a dead DOI", q.status)
ok(not any("unreachable" in r for r in q.reasons), "it is not reported as every source being unreachable", q.reasons)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
