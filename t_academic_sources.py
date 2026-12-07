# -*- coding: utf-8 -*-
"""A source record with a strange field must not raise: a raised record takes the reference out of the list."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic.sources import openalex

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

W = {"doi": "https://doi.org/10.1/x", "title": "A study", "publication_year": "2019",
     "authorships": [{"author": {"display_name": "Mona Hassan"}}], "primary_location": {"source": {"display_name": "J"}}}

r = openalex.to_record(W)
ok(r.year == 2019, "a year sent as text is read as a number", r.year)
ok(openalex.to_record(dict(W, publication_year="2019-04-01")).year == 2019, "a full date gives its year")
ok(openalex.to_record(dict(W, publication_year="unknown")).year == 0, "an unreadable year becomes 0, not an exception")
ok(openalex.to_record(dict(W, publication_year=None)).year == 0, "a missing year becomes 0")
ok(openalex.to_record({"title": "t"}).year == 0, "a record with almost nothing in it still builds")
ok(openalex.to_record({"doi": "10.1/y", "is_retracted": True}).retraction == "retracted", "the retraction flag is carried")
ok(openalex.to_record(dict(W, primary_location=None)).venue == "", "a missing venue does not raise")

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
