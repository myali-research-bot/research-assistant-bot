# -*- coding: utf-8 -*-
"""academic/pool.py: the pool the writer is allowed to cite, built from discovery plus the registry gate.

Discovery is not a decision. These checks hold the pool to the gate the engine already owns: a rejected or
retracted work never enters, a duplicate DOI enters once, and a source that verified without an abstract still
enters - carrying an empty evidence text, so the binder reports its claims as unchecked rather than supported.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import pool
from academic.models import QualityRecord

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

FOUND = [
    {"doi": "10.1/a", "title": "Vocabulary retention after a four-week intervention",
     "authors": [("Ali", "Hassan")], "year": 2020, "venue": "Journal of Language Teaching", "src": "crossref",
     "abstract": "The intervention raised vocabulary retention by 45% after four weeks in 3 schools."},
    {"doi": "10.1/b", "title": "Pupils in two districts", "authors": [("Chidi", "Okafor")], "year": 2019,
     "venue": "Education Reports", "src": "openalex", "abstract": "A total of 250 pupils in two districts took part."},
    {"doi": "10.1/a", "title": "Vocabulary retention after a four-week intervention",
     "authors": [("Ali", "Hassan")], "year": 2020, "venue": "Journal of Language Teaching", "src": "s2",
     "abstract": "Duplicate of the same work from another source."},
    {"doi": "10.1/c", "title": "A work with no abstract held", "authors": [("Rana", "Haddad")], "year": 2021,
     "venue": "Notes", "src": "crossref", "abstract": ""},
    {"doi": "10.1/r", "title": "A retracted work", "authors": [("Sami", "Zaki")], "year": 2018,
     "venue": "Old Journal", "src": "crossref", "abstract": "This work was retracted."},
    {"doi": "10.1/x", "title": "A work the registry could not confirm", "authors": [("Nour", "Salem")], "year": 2017,
     "venue": "Unknown", "src": "s2", "abstract": "Some text."},
]

STATUS = {"10.1/a": "verified", "10.1/b": "verified", "10.1/c": "single_source", "10.1/r": "retracted",
          "10.1/x": "rejected"}


def fake_verify(ref, net=None):
    """The gate's answer, without the network: the same QualityRecord shape verify_reference returns."""
    doi = str(ref.get("doi") or "")
    q = QualityRecord(reference=dict(ref), status=STATUS.get(doi, "unverified"), doi=doi)
    q.retraction = "retracted" if STATUS.get(doi) == "retracted" else "none_found"
    return q


# ---------------------------------------------------------------- the finder's shape becomes the gate's shape
ref = pool.to_ref(FOUND[0])
ok(ref["doi"] == "10.1/a" and ref["authors"] == ["Hassan, Ali"], "an author pair becomes a citable surname", ref)
ok(pool.surname_of(ref["authors"]) == "Hassan", "the citation surname is the family name", pool.surname_of(ref["authors"]))
ok(pool.to_ref({"doi": "10.1/q", "title": "T", "authors": ["Zaki, Sami"], "year": 2018})["authors"] == ["Zaki, Sami"],
   "an author already written as a string is left as it stands")

# ---------------------------------------------------------------- the gate decides who enters
sources, report = pool.build(FOUND, verify=fake_verify)
ok([s["doi"] for s in sources] == ["10.1/a", "10.1/b", "10.1/c"], "only the works the gate passed enter the pool",
   [s["doi"] for s in sources])
ok(all(s["doi"] != "10.1/r" for s in sources), "a retracted work never enters the pool")
ok(all(s["doi"] != "10.1/x" for s in sources), "a work the registry could not confirm never enters the pool")
ok(report["retracted"] == 1 and report["rejected"] == 1 and report["duplicate"] == 1,
   "the report counts what it dropped, by reason", report)
ok(report["status"]["verified"] == 2 and report["status"]["single_source"] == 1, "and by the status the gate gave",
   report["status"])
ok([s["id"] for s in sources] == ["S1", "S2", "S3"], "sources carry stable ids the writer cites", [s["id"] for s in sources])
ok(sources[0]["surname"] == "Hassan" and sources[0]["year"] == 2020, "each source carries its citation surname and year",
   (sources[0]["surname"], sources[0]["year"]))
ok(sources[0]["text"].startswith("The intervention raised"), "the abstract it was found with travels with it",
   sources[0]["text"][:60])
ok(sources[0]["evidence_source"] == "crossref", "and the manifest can say where the evidence came from",
   sources[0]["evidence_source"])
ok(sources[2]["text"] == "" and sources[2]["evidence_chars"] == 0,
   "a verified source with no abstract still enters, with no evidence text", sources[2])
ok(report["no_evidence"] == 1, "and the report counts it as having nothing to check against", report)

strict, _r = pool.build(FOUND, verify=fake_verify, allow_single_source=False)
ok(all(s["status"] == "verified" for s in strict), "a strict pool keeps only fully verified works",
   [s["status"] for s in strict])


# ---------------------------------------------------------------- evidence when the finder brought none
class Net:
    def __init__(self):
        self.urls = []
    def get_json(self, url, params=None, timeout=None):
        self.urls.append(url)
        if "openalex" in url and "10.1/b" in url:
            return {"id": "https://openalex.org/W2", "doi": "https://doi.org/10.1/b", "title": "Pupils in two districts",
                    "abstract_inverted_index": {"A": [0], "total": [1], "of": [2], "250": [3], "pupils": [4]}}
        return {"__status__": 404}
    def get(self, url, *a, **k):
        return None


noabs = [dict(FOUND[1], abstract="")]
sources, report = pool.build(noabs, net=Net(), verify=fake_verify)
ok(sources and sources[0]["text"].startswith("A total of 250"), "an abstract is fetched when discovery brought none",
   sources[0]["text"] if sources else "")
ok(sources and sources[0]["evidence_source"] == "openalex", "and the source it came from is recorded",
   sources[0]["evidence_source"] if sources else "")

# ---------------------------------------------------------------- a gate that raises costs one source, not the pool
def flaky(ref, net=None):
    if str(ref.get("doi")) == "10.1/a":
        raise RuntimeError("registry exploded")
    return fake_verify(ref)


sources, report = pool.build(FOUND, verify=flaky)
ok([s["doi"] for s in sources] == ["10.1/b", "10.1/c"], "a failure on one work does not empty the pool",
   [s["doi"] for s in sources])
ok(report["errors"] == 1, "and the failure is counted", report)


# ---------------------------------------------------------------- gather: discovery is the bot's own finder
def fake_discover(queries, want):
    fake_discover.calls.append((list(queries), want))
    return FOUND[:2]


fake_discover.calls = []
sources, report = pool.gather("vocabulary retention", ["vocabulary retention intervention"], want=4,
                              discover=fake_discover, verify=fake_verify)
ok(fake_discover.calls and fake_discover.calls[0][0] == ["vocabulary retention intervention"],
   "the topic's queries reach the finder", fake_discover.calls)
ok([s["doi"] for s in sources] == ["10.1/a", "10.1/b"], "and what it found is gated before anyone writes from it",
   [s["doi"] for s in sources])

fake_discover.calls = []
pool.gather("vocabulary retention", [], want=4, discover=fake_discover, verify=fake_verify)
ok(fake_discover.calls and fake_discover.calls[0][0] == ["vocabulary retention"],
   "with no queries the topic itself is searched", fake_discover.calls)

empty, report = pool.gather("nothing at all", ["q"], want=4, discover=lambda q, w: [], verify=fake_verify)
ok(empty == [] and report["kept"] == 0, "no discovery means no pool, and no complaint", report)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
