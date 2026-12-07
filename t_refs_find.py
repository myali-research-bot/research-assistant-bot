# -*- coding: utf-8 -*-
"""refs.find_references, called the way pipeline.py calls it: the thread pool, refs.verify, and the retraction gate.

No network. The search functions and the HTTP getter are replaced; the code under test is the real
find_references and the real refs.verify, not a copy of them.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import refs
import academic.gate as gate

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

TITLE = "Spaced retrieval and vocabulary practice"
def cand(doi, authors=("Mona Hassan",)):
    return {"doi": doi, "title": TITLE, "authors": list(authors), "year": 2020,
            "venue": "Journal of Learning", "src": "fake", "abstract": "Retention held at four weeks."}

def msg_for(doi):
    return {"message": {"DOI": doi, "title": [TITLE],
                        "author": [{"family": "Hassan", "given": "Mona"}],
                        "issued": {"date-parts": [[2020]]},
                        "container-title": ["Journal of Learning"],
                        "volume": "12", "page": "45-67"}}

class Resp:
    status_code = 200

CALLED = []
def fake_get(url, params=None, tries=3, timeout=20):
    CALLED.append(url)
    return msg_for(url.rsplit("/", 1)[-1])

_real = (refs._get, refs.requests.head, refs.search_openalex, refs.search_crossref, refs.search_s2,
         refs.EXTRA_SOURCES, gate.openalex_retracted)
refs._get = fake_get
refs.requests.head = lambda *a, **k: Resp()
refs.search_openalex = lambda q, n=15: [cand("10.1/keep")]
refs.search_crossref = lambda q, n=15: [cand("10.1/retracted")]
refs.search_s2 = lambda q, n=15: []
refs.EXTRA_SOURCES = []
RETRACTED = {"10.1/retracted"}
gate.openalex_retracted = lambda doi, net=None: doi in RETRACTED

try:
    got = refs.find_references(["spaced retrieval"], want=5)
    ok(isinstance(got, list), "find_references returns a list", type(got))
    ok(len(got) == 1, "only the non-retracted candidate survives", [g.get("doi") for g in got])
    ok(got and got[0]["doi"] == "10.1/keep", "the survivor is the real work", got[0]["doi"] if got else None)
    ok(got and got[0].get("verified") is True, "the survivor is marked verified by refs.verify", got[0].get("verified") if got else None)
    ok(got and isinstance(got[0].get("authors"), list) and isinstance(got[0]["authors"][0], tuple),
       "authors come back in the shape the document writer expects", got[0].get("authors") if got else None)
    ok(len(CALLED) >= 2, "Crossref was asked about both candidates, inside the pool", len(CALLED))
except Exception as ex:
    ok(False, "find_references runs end to end", "%s: %s" % (type(ex).__name__, ex))

def dead(q, n=15):
    raise RuntimeError("source down")
refs.search_openalex = refs.search_crossref = refs.search_s2 = dead
try:
    ok(refs.find_references(["x"], want=3) == [], "every source down returns nothing and does not crash")
except Exception as ex:
    ok(False, "every source down returns nothing and does not crash", "%s: %s" % (type(ex).__name__, ex))

refs.search_openalex = lambda q, n=15: [cand("10.1/keep")]
refs.search_crossref = refs.search_s2 = lambda q, n=15: []
try:
    ok(refs.find_references([], want=3) == [], "no queries means no references and no crash")
except Exception as ex:
    ok(False, "no queries means no references and no crash", "%s: %s" % (type(ex).__name__, ex))

(refs._get, refs.requests.head, refs.search_openalex, refs.search_crossref, refs.search_s2,
 refs.EXTRA_SOURCES, gate.openalex_retracted) = _real
print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
