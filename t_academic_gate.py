# -*- coding: utf-8 -*-
"""The retraction gate: a retracted work never reaches a document, and a quiet source never drops a real one."""
import sys, os, io, contextlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
with contextlib.redirect_stdout(io.StringIO()):
    import t_academic_verify as TV
import refs
from academic import gate

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

DOI, TITLE = TV.DOI, TV.TITLE
CR = "api.crossref.org/works/" + DOI
OA = "api.openalex.org/works/"


def net(routes):
    return TV.FakeNet(routes)


st, why = gate.retraction(DOI, net([(CR, TV.crossref_msg(**{"update-to": [{"type": "retraction"}]})), (OA, TV.oa_work())]))
ok(st == gate.RETRACTED, "a Crossref retraction notice marks the work retracted", (st, why))

st, _ = gate.retraction(DOI, net([(CR, TV.crossref_msg()), (OA, TV.oa_work(is_retracted=True))]))
ok(st == gate.RETRACTED, "an OpenAlex retraction flag alone is enough", st)

st, why = gate.retraction(DOI, net([(CR, TV.crossref_msg(**{"update-to": [{"type": "correction"}]})), (OA, TV.oa_work())]))
ok(st == gate.CONCERN, "a correction is a concern, not a retraction", (st, why))

st, why = gate.retraction(DOI, TV.net_full())
ok(st == gate.CLEAR, "a clean record is clear", (st, why))

st, why = gate.retraction(DOI, net([]))
ok(st == gate.UNKNOWN, "sources that answer nothing give unknown, never retracted", (st, why))

ok(gate.retraction("")[0] == gate.UNKNOWN, "no DOI gives unknown")

# ---------------------------------------------------------------- the wiring inside refs.verify
MSG = {"message": {"title": [TITLE], "author": [{"family": "Hassan", "given": "Mona"}, {"family": "El-Sayed", "given": "Ahmed"}],
                   "issued": {"date-parts": [[2020]]}, "container-title": ["Journal of Arabic Computing"], "volume": "12", "page": "45-67"}}
CAND = {"doi": DOI, "title": TITLE, "authors": ["Mona Hassan", "Ahmed El-Sayed"], "year": 2020, "venue": "Journal of Arabic Computing", "src": "crossref"}

class Resp:
    status_code = 200

refs._get = lambda *a, **k: MSG
refs.requests.head = lambda *a, **k: Resp()

ORIG = refs._retracted
refs._retracted = lambda doi, msg=None: False
v = refs.verify(dict(CAND))
ok(isinstance(v, dict) and v.get("verified") is True, "a matching record still verifies (nothing else broke)", v)

refs._retracted = lambda doi, msg=None: True
ok(refs.verify(dict(CAND)) is None, "a retracted work is dropped before it reaches a document", "verify returned a record")

refs._retracted = ORIG                       # the real helper: it owns the "never drop on error" rule
import academic.gate as G
_oa_real = G.openalex.lookup
_real = G.retraction
G.retraction = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("source down"))
ok(isinstance(refs.verify(dict(CAND)), dict), "a gate that errors never drops a real reference", "verify returned None")
G.retraction = _real

# the cheap path: a retraction notice already sitting in the Crossref record costs no extra request
ok(gate.crossref_notice({"update-to": [{"type": "retraction"}]}) is True, "a notice in the record we already have is read locally")
ok(gate.crossref_notice({"update-to": [{"type": "correction"}]}) is False, "a correction is not a retraction")
ok(gate.crossref_notice({}) is False, "no notice means no notice")
calls = []
G.openalex.lookup = lambda doi, net: calls.append(doi) or type("R", (), {"retraction": "retracted"})()
ok(refs._retracted(DOI, {"update-to": [{"type": "retraction"}]}) is True and not calls,
   "a Crossref notice drops the work with no extra network call", calls)
ok(refs._retracted(DOI, {}) is True and calls, "an OpenAlex flag alone still drops it", calls)
G.openalex.lookup = _oa_real
ok(refs._retracted(DOI, {}) is False, "a quiet OpenAlex drops nothing", None)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
