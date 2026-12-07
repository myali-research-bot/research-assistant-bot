# -*- coding: utf-8 -*-
"""academic/evidence.py: the source's own text, and an honest empty string when there is none.

A claim can only be checked against text the source published. These tests hold the reader to the two registry
shapes (Crossref JATS, OpenAlex inverted index), to Arabic passing through untouched, and to the rule that a record
with no abstract yields no text at all - never a summary, never a guess.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import evidence

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

# ---------------------------------------------------------------- Crossref JATS
JATS = ('<jats:title>Abstract</jats:title><jats:p>The intervention raised retention by <jats:bold>45%</jats:bold> '
        'after four weeks.</jats:p><jats:sec><jats:title>Methods</jats:title><jats:p>3 schools took part.</jats:p></jats:sec>')
t = evidence.jats_to_text(JATS)
ok("45%" in t and "four weeks" in t, "the abstract's own words survive the markup", t)
ok("jats" not in t and "<" not in t, "no tags reach the text", t)
ok("Abstract" not in t and "Methods" not in t, "the journal's section labels are not the source's claim", t)
ok("3 schools took part" in t, "a structured abstract keeps the body of its sections", t)
ok(evidence.jats_to_text("Gains of 45% &amp; more") == "Gains of 45% & more", "entities are decoded",
   evidence.jats_to_text("Gains of 45% &amp; more"))
ok(evidence.jats_to_text("") == "" and evidence.jats_to_text(None) == "", "no abstract is an empty string")
ar = "<jats:p>زاد التحصيل بنسبة 45% بعد أربعة أسابيع في 3 مدارس.</jats:p>"
ok("45%" in evidence.jats_to_text(ar) and "مدارس" in evidence.jats_to_text(ar), "Arabic passes through untouched",
   evidence.jats_to_text(ar))

# ---------------------------------------------------------------- OpenAlex inverted index
idx = {"The": [0], "sample": [1], "was": [2], "250": [3], "pupils": [4], "in": [5], "two": [6], "districts": [7]}
ok(evidence.inverted_to_text(idx) == "The sample was 250 pupils in two districts",
   "the inverted index is rebuilt in the source's own order", evidence.inverted_to_text(idx))
shuffled = {"districts": [7], "The": [0], "two": [6], "was": [2], "250": [3], "in": [5], "pupils": [4], "sample": [1]}
ok(evidence.inverted_to_text(shuffled) == evidence.inverted_to_text(idx), "dictionary order does not decide word order")
ok(evidence.inverted_to_text({}) == "" and evidence.inverted_to_text(None) == "", "an empty index is an empty string")
ok(evidence.inverted_to_text({"a": [0], "b": [1], "c": ["x"]}) == "a b",
   "a broken position is skipped, not guessed", evidence.inverted_to_text({"a": [0], "b": [1], "c": ["x"]}))

# ---------------------------------------------------------------- the records the engine already holds
ok(evidence.from_crossref({"abstract": JATS}).startswith("The intervention raised"),
   "a Crossref message carries its abstract", evidence.from_crossref({"abstract": JATS}))
ok(evidence.from_crossref({}) == "", "a Crossref message with no abstract yields nothing")
ok(evidence.from_openalex({"abstract_inverted_index": idx}).startswith("The sample"),
   "an OpenAlex work carries its abstract")
ok(evidence.from_openalex({}) == "", "an OpenAlex work with no abstract yields nothing")
ABS = "A total of 250 pupils took part."
ok(evidence.from_found({"doi": "10.1/a", "abstract": ABS}, verified_doi="10.1/a")["text"] == ABS,
   "the abstract a finder already fetched is used when its DOI is the verified one",
   evidence.from_found({"doi": "10.1/a", "abstract": ABS}, verified_doi="10.1/a"))
ok(evidence.from_found({"doi": "10.1/a", "abstract": ABS}, verified_doi="10.1/a")["chars"] == len(ABS),
   "and the record says how much text it carries")
ok(evidence.from_found({"doi": "10.1/other", "abstract": ABS}, verified_doi="10.1/a")["text"] == "",
   "an abstract whose DOI is a different work is refused",
   evidence.from_found({"doi": "10.1/other", "abstract": ABS}, verified_doi="10.1/a"))
ok("not to the verified" in evidence.from_found({"doi": "10.1/other", "abstract": ABS}, verified_doi="10.1/a")["reason"],
   "and the reason names the mismatch",
   evidence.from_found({"doi": "10.1/other", "abstract": ABS}, verified_doi="10.1/a")["reason"])
ok(evidence.from_found({"abstract": ABS})["text"] == "",
   "an abstract with no verified DOI beside it is not evidence either",
   evidence.from_found({"abstract": ABS}))
ok(evidence.from_found({"doi": "10.1/a", "abstract": ABS}, verified_doi="10.1/A")["text"] == ABS,
   "the DOI comparison ignores case", evidence.from_found({"doi": "10.1/a", "abstract": ABS}, verified_doi="10.1/A"))
ok(evidence.from_found({"doi": "10.1/a", "title": "no abstract here"}, verified_doi="10.1/a")["text"] == "",
   "a discovery record with no abstract is not given one")
ok(evidence.from_found({"doi": "10.1/a", "abstract": "  "}, verified_doi="10.1/a")["chars"] == 0,
   "whitespace is not an abstract")


# ---------------------------------------------------------------- evidence_for: order, fallback, no invention
class FakeNet:
    """Answers by URL with whatever the test put there, and records what was asked."""
    def __init__(self, crossref=None, openalex=None):
        self.crossref, self.openalex, self.urls = crossref, openalex, []
    def get_json(self, url, params=None, timeout=None):
        self.urls.append(url)
        if "crossref" in url:
            return self.crossref if self.crossref is not None else {"__status__": 404}
        if "openalex" in url:
            return self.openalex if self.openalex is not None else {"__status__": 404}
        return {"__status__": 404}
    def get(self, url, *a, **k):
        return None


ev = evidence.evidence_for("10.1/a", net=FakeNet(crossref={"message": {"abstract": JATS}}))
ok(ev["text"].startswith("The intervention") and ev["source"] == "crossref", "Crossref is asked first", ev)
ok(ev["checked"] == ["crossref"], "and nothing else is asked once it answers", ev["checked"])
ok(ev["chars"] == len(ev["text"]) and ev["chars"] > 0, "the record says how much text there is", ev)

net = FakeNet(crossref={"message": {"title": ["no abstract"]}},
              openalex={"id": "https://openalex.org/W1", "doi": "https://doi.org/10.1/a",
                        "title": "A study", "abstract_inverted_index": idx})
ev = evidence.evidence_for("10.1/a", net=net)
ok(ev["text"].startswith("The sample was 250") and ev["source"] == "openalex",
   "Crossref has none, so OpenAlex supplies the abstract", ev)
ok(ev["checked"] == ["crossref", "openalex"], "both registries are named as asked", ev["checked"])

ev = evidence.evidence_for("10.1/none", net=FakeNet())
ok(ev["text"] == "" and ev["chars"] == 0, "a DOI with no abstract anywhere yields no text", ev)
ok(ev["checked"] == ["crossref", "openalex"], "and the record says both were asked", ev["checked"])
ok(evidence.evidence_for("", net=FakeNet())["text"] == "", "no DOI, no request")


class Boom:
    def get_json(self, *a, **k):
        raise RuntimeError("network down")
    def get(self, *a, **k):
        raise RuntimeError("network down")


ev = evidence.evidence_for("10.1/a", net=Boom())
ok(ev["text"] == "", "a registry that raises is not a source of text", ev)
ok(ev["checked"] == [], "a call that raised is not counted as a registry that answered", ev["checked"])
ok([e[0] for e in ev["errors"]] == ["crossref", "openalex"], "and each failure is recorded as a failure",
   ev["errors"])
ok(all(e[1] == "RuntimeError" for e in ev["errors"]), "with the kind of failure, not a stack of text", ev["errors"])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
