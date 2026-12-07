"""Live smoke check against the real APIs. Not part of the offline suite: run by hand, prints a table."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import http as ahttp
from academic.verify import verify_reference

net = ahttp.Net()
cases = [
    ("real DOI (Crossref)", {"doi": "10.1038/nature12373", "title": "Nanometre-scale thermometry in a living cell",
                             "authors": ["Kucsko, G."], "year": 2013}),
    ("fabricated DOI", {"doi": "10.1016/j.fake.2099.01.001", "title": "Quantum effects in paper clips",
                        "authors": ["Doe, John"], "year": 2099}),
    ("real DOI, wrong year", {"doi": "10.1038/nature12373", "title": "Nanometre-scale thermometry in a living cell",
                              "authors": ["Kucsko, G."], "year": 2009}),
    ("retracted paper", {"doi": "10.1016/S0140-6736(97)11096-0",
                         "title": "Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive developmental disorder in children",
                         "authors": ["Wakefield, A."], "year": 1998}),
    ("title only, real work", {"title": "Nanometre-scale thermometry in a living cell", "authors": ["Kucsko, G."]}),
]
for label, ref in cases:
    q = verify_reference(ref, net=net)
    print("%-24s %-14s doi=%-34s flags=%-38s %s" % (label, q.status, q.doi or "-", ",".join(q.flags) or "-",
                                                    ("; ".join(q.reasons))[:70]))
print()
print("hosts contacted:", net.checked)
print("source errors:", net.errors[:6], "total", len(net.errors))
