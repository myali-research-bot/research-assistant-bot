# -*- coding: utf-8 -*-
"""Offline tests for the academic reference engine: every decision rule, plus the network layer's behaviour.

No network: a fake net stands in for the four sources, so each rule is exercised on the exact response shape the real
API returns. A live smoke test is separate and never part of this file.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import urllib.parse
from urllib.parse import urlsplit
import academic
from academic import caps, http as ahttp
from academic.verify import verify_reference, accepted

FAIL = []
N = [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)


class FakeNet:
    """Routes are matched in order by URL substring; a down host answers nothing and records an error."""
    def __init__(self, routes, down=()):
        self.routes = list(routes)
        self.down = set(down)
        self.checked = []
        self.errors = []
        self.calls = []

    def get_json(self, url, params=None, timeout=None):
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        host = urlsplit(url).hostname or ""
        if host not in self.checked:
            self.checked.append(host)
        self.calls.append(url)
        if host in self.down:
            self.errors.append((host, "timeout"))
            return None
        for key, val in self.routes:
            if key in url:
                return val
        return None

    def summary(self):
        return {"hosts": self.checked, "errors": self.errors}


DOI = "10.1234/abc.2020.17"
TITLE = "Deep learning for Arabic handwritten text recognition"
TITLE_AR = "التعلم العميق للتعرف على الكتابة العربية"
AUTHORS = ["Hassan, Mona", "El-Sayed, Ahmed"]

def handle_ok(landing="https://doi.org/10.1234/abc.2020.17"):
    return {"responseCode": 1, "values": [{"type": "URL", "data": {"value": landing}}]}

def crossref_msg(**over):
    m = {"DOI": DOI, "title": [TITLE], "author": [{"family": "Hassan", "given": "Mona"}, {"family": "El-Sayed", "given": "Ahmed"}],
         "issued": {"date-parts": [[2020]]}, "container-title": ["Journal of Arabic Computing"], "volume": "12",
         "issue": "3", "page": "45-67", "type": "journal-article"}
    m.update(over)
    return {"message": m}

def oa_work(**over):
    w = {"id": "https://openalex.org/W123", "doi": "https://doi.org/" + DOI, "title": TITLE,
         "publication_year": 2020, "is_retracted": False, "authorships": [{"author": {"display_name": "Mona Hassan"}}]}
    w.update(over)
    return w

REF = {"doi": DOI, "title": TITLE, "authors": AUTHORS, "year": 2020, "venue": "Journal of Arabic Computing",
       "volume": "12", "pages": "45-67"}

def net_full(**over):
    routes = [("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
              ("api.crossref.org/works/" + DOI, crossref_msg(**over)), ("api.openalex.org/works/", oa_work())]
    return FakeNet(routes)


# ---------------------------------------------------------------- R4: the normal verified path
r = verify_reference(REF, net=net_full())
ok(r.status == "verified", "R4: registry record plus one independent source is verified", (r.status, r.reasons))
ok(r.accept_for_output() is True, "a verified reference may be printed")
ok(r.registration_agency == "crossref", "the registering agency is recorded", r.registration_agency)
ok("openalex" in r.sources_agreeing, "the agreeing independent source is named", r.sources_agreeing)
ok(all(f.status == "match" for f in r.fields if f.field in ("title", "year", "venue", "volume", "pages")),
   "every compared field matches", [f.to_dict() for f in r.fields])

# ---------------------------------------------------------------- R1: a DOI that is not registered
n = FakeNet([("api/handles/", {"responseCode": 100}), ("doi.org/ra/", [{"RA": "Crossref"}])])
r = verify_reference(REF, net=n)
ok(r.status == "rejected" and "R1" in " ".join(r.reasons), "R1: an unregistered DOI is rejected at once", r.reasons)
ok(all("crossref" not in c for c in n.calls), "R1 stops before asking the registries", n.calls)

# ---------------------------------------------------------------- R3: the DOI belongs to another work
r = verify_reference(REF, net=net_full(title=["A study of soil salinity in the Nile delta"]))
ok(r.status == "rejected" and "R3" in " ".join(r.reasons), "R3: a record with a different title is rejected", r.reasons)
r = verify_reference(REF, net=net_full(author=[{"family": "Ibrahim", "given": "Sara"}]))
ok(r.status == "rejected" and "R3" in " ".join(r.reasons), "R3: a record with unrelated authors is rejected", r.reasons)

# ---------------------------------------------------------------- R6: only the registry confirms
n = FakeNet([("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
             ("api.crossref.org/works/" + DOI, crossref_msg())])
r = verify_reference(REF, net=n)
ok(r.status == "single_source", "R6: the registry alone is single_source, not verified", (r.status, r.reasons))
ok(r.accept_for_output() is False, "single_source may not be printed as verified")

# ---------------------------------------------------------------- R7/R8: retraction and concern
r = verify_reference(REF, net=net_full(**{"update-to": [{"type": "retraction"}]}))
ok(r.status == "retracted", "R7: a retracted work is retracted even with a matching record", (r.status, r.reasons))
ok(r.accept_for_output() is False, "a retracted work is never printed")
r = verify_reference(REF, net=net_full(**{"update-to": [{"type": "correction"}]}))
ok(r.status == "verified" and "correction_or_concern" in r.flags, "R8: a correction keeps it verified with a flag", (r.status, r.flags))
r = verify_reference(REF, net=FakeNet([("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                                       ("api.crossref.org/works/" + DOI, crossref_msg()), ("api.openalex.org/works/", oa_work(is_retracted=True))]))
ok(r.status == "retracted", "R7: an independent retraction flag is enough", r.status)

# ---------------------------------------------------------------- R9: nothing answered
n = FakeNet([], down=("doi.org", "api.crossref.org", "api.openalex.org"))
r = verify_reference(REF, net=n)
ok(r.status == "unverified" and "unreachable" in " ".join(r.reasons), "R9: every source down is unverified, never verified", (r.status, r.reasons))
ok(r.accept_for_output() is False, "an unreachable check never becomes a pass")

# ---------------------------------------------------------------- R10/R11: the year disagrees
r = verify_reference(dict(REF, year=2021), net=net_full())
ok(r.status == "verified" and "year_differs" in r.flags, "R10: one year off keeps it verified with a flag", (r.status, r.flags))
ok(any(f.field == "year" and f.found == "2020" for f in r.fields), "R10: the registry year is the one kept", [f.to_dict() for f in r.fields])
r = verify_reference(dict(REF, year=2015), net=net_full())
ok(r.status == "verified" and "year_differs_major" in r.flags, "R11: two or more years off is flagged as major", (r.status, r.flags))

# ---------------------------------------------------------------- R13: the DOI points elsewhere
r = verify_reference(REF, net=FakeNet([("api/handles/", handle_ok("https://doi.org/10.9999/other")),
                                       ("doi.org/ra/", [{"RA": "Crossref"}])]))
ok(r.status == "unverified" and "redirect_mismatch" in r.flags, "R13: a DOI that resolves to another DOI is not accepted", (r.status, r.flags))

# ---------------------------------------------------------------- R14: Arabic title, English record
r = verify_reference({"doi": DOI, "title": TITLE_AR, "title_en": TITLE, "authors": AUTHORS, "year": 2020}, net=net_full())
ok(r.status == "verified" and "script_differs" in r.flags, "R14: an Arabic title with its English form verifies and says why", (r.status, r.flags))
r = verify_reference({"doi": DOI, "title": TITLE_AR, "authors": AUTHORS}, net=net_full())
ok(r.status == "rejected", "R14: an Arabic title alone against an English record is not silently accepted", r.status)

# ---------------------------------------------------------------- R2: no DOI, and the registry cannot find it
n = FakeNet([("api.crossref.org/works", {"message": {"items": []}})])
r = verify_reference({"title": TITLE, "authors": AUTHORS, "year": 2020}, net=n)
ok(r.status == "unverified" and "R2" in " ".join(r.reasons), "R2: no DOI and no registry hit is unverified", r.reasons)
ok(r.doi == "", "R2: no DOI is invented for a work the registry does not know", r.doi)

# ---------------------------------------------------------------- a DOI found by the registry is allowed, and labelled
n = FakeNet([("api.crossref.org/works/?", {"message": {"items": [crossref_msg()["message"]]}}),
             ("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
             ("api.crossref.org/works/" + DOI, crossref_msg()), ("api.openalex.org/works/", oa_work())])
r = verify_reference({"title": TITLE, "authors": AUTHORS, "year": 2020}, net=n)
ok(r.doi == DOI and "doi_from_registry" in r.flags, "a DOI supplied by the registry is used and labelled", (r.doi, r.flags))
ok(r.status == "verified", "the registry-found DOI still has to pass every other rule", (r.status, r.reasons))

# ---------------------------------------------------------------- fabrication: a plausible DOI that exists nowhere
r = verify_reference({"doi": "10.1016/j.fake.2099.01.001", "title": "Quantum effects in paper clips",
                      "authors": ["Doe, John"], "year": 2099},
                     net=FakeNet([("api/handles/", {"responseCode": 100})]))
ok(r.status == "rejected", "a fabricated reference is rejected, not printed", r.status)

# ---------------------------------------------------------------- only verified survives into a printed list
recs = [verify_reference(REF, net=net_full()),
        verify_reference(REF, net=FakeNet([("api/handles/", handle_ok()), ("doi.org/ra/", [{"RA": "Crossref"}]),
                                           ("api.crossref.org/works/" + DOI, crossref_msg())])),
        verify_reference(REF, net=FakeNet([("api/handles/", {"responseCode": 100})]))]
keep = accepted(recs)
ok(len(keep) == 1 and keep[0].status == "verified", "only the verified record survives the output gate", [x.status for x in recs])

# ---------------------------------------------------------------- the network layer, offline
class Resp:
    def __init__(s, code, body=None, headers=None):
        s.status_code = code
        s._b = body or {}
        s.headers = headers or {}
    def json(s): return s._b

class Sess:
    def __init__(s, script):
        s.script = list(script)
        s.calls = 0
    def get(s, url, headers=None, timeout=None):
        s.calls += 1
        return s.script.pop(0)

sess = Sess([Resp(429, headers={"Retry-After": "0"}), Resp(200, {"ok": 1})])
net = ahttp.Net(contact="", sleep=lambda s: None, session=sess)
got = net.get_json("https://api.crossref.org/works/10.1/x")
ok(got == {"ok": 1} and sess.calls == 2, "a 429 is retried and then succeeds", (got, sess.calls))
ok(any("429" in e[1] for e in net.errors), "the retry is recorded in the run's source errors", net.errors)

sess = Sess([Resp(404, {})])
net = ahttp.Net(sleep=lambda s: None, session=sess)
got = net.get_json("https://doi.org/api/handles/10.1/x")
ok(isinstance(got, dict) and got.get("__status__") == 404, "a 404 is returned as a marker, not raised", got)

sess = Sess([Resp(500, {}) for _ in range(12)])
net = ahttp.Net(sleep=lambda s: None, session=sess)
for _ in range(6):
    net.get_json("https://api.openalex.org/works/x")
ok(sess.calls <= 9, "a host that keeps failing trips the breaker instead of being hammered", sess.calls)

ok(all(caps.LIMITS[h].get("url") for h in caps.LIMITS), "every source limit names the page it was read from")
ok(caps.for_host("unknown.example")["rps"] >= 1, "an unknown host still gets a conservative limit")

# ---------------------------------------------------------------- R3 refinement: a shortened title is the same work
LONG = "Nanometre-scale thermometry in a living cell reveals thermal gradients at the nanoscale"
r = verify_reference(dict(REF, title="Nanometre-scale thermometry in a living"), net=net_full(title=[LONG]))
ok(r.status in ("verified", "single_source") and "title_prefix" in r.flags,
   "a shortened title of the same work is accepted (not rejected) and says it was shortened", (r.status, r.flags, r.reasons))
r = verify_reference(dict(REF, title="A study of soil salinity in the Nile delta"), net=net_full(title=[LONG]))
ok(r.status == "rejected" and "R3" in " ".join(r.reasons), "a different title is still rejected", r.reasons)
r = verify_reference(dict(REF, title="Nanometre scale"), net=net_full(title=[LONG]))
ok(r.status == "rejected", "a two-word fragment is not treated as a prefix match", r.reasons)
r = verify_reference(dict(REF, title="Nanometre-scale thermometry in a living"), net=net_full(title=[LONG], author=[{"family": "Ibrahim", "given": "Sara"}]))
ok(r.status == "rejected" and "author" in " ".join(r.reasons), "a shortened title with the wrong authors is still rejected", r.reasons)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
