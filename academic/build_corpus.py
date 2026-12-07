# -*- coding: utf-8 -*-
"""Build the labelled corpus from the registries themselves.

Every "real" entry here came out of a registry, so no real reference in the corpus is a guess from
memory. The bad entries are derived from real ones by a named mutation, or invented outright, and
the retracted ones are the registry's own retraction flag.

Run: python3 -m academic.build_corpus   (writes academic/corpus.json)
"""
import json
import os

from . import http
from .sources import crossref, doi as doisrc, openalex

TOPICS = ["machine learning in education", "water desalination membranes", "Arabic natural language processing"]
PER_TOPIC = 5
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "corpus.json")


def _authors(rec, n=3):
    a = [x for x in (rec.authors or []) if x][:n]
    return "; ".join(a)


def _line(rec):
    bits = []
    if rec.authors:
        bits.append(_authors(rec))
    bits.append("(%s)." % (rec.year or "n.d."))
    bits.append("%s." % (rec.title or "").strip().rstrip("."))
    if rec.venue:
        tail = rec.venue.strip()
        if rec.volume:
            tail += ", %s" % rec.volume
            if rec.issue:
                tail += "(%s)" % rec.issue
        if rec.pages:
            tail += ", %s" % rec.pages
        bits.append(tail + ".")
    if rec.doi:
        bits.append("https://doi.org/%s" % rec.doi)
    return " ".join(b for b in bits if b)


def _surname_change(authors):
    out = []
    for a in authors[:3]:
        if "," in a:
            fam, rest = a.split(",", 1)
            out.append("Zz%s, %s" % (fam[:1].lower(), rest.strip()))
        else:
            out.append("Zz" + a)
    return out


def build(net=None):
    net = net or http.Net()
    items, seen = [], set()

    def add(kind, line, doi="", note=""):
        dedupe = kind in ("real", "retracted")      # a mutated entry deliberately reuses a real DOI
        if doi and dedupe and doi.lower() in seen:
            return
        if doi and dedupe:
            seen.add(doi.lower())
        items.append({"id": "%s-%02d" % (kind[:3], sum(1 for i in items if i["kind"] == kind) + 1),
                      "kind": kind, "line": line, "doi": doi, "note": note})

    def good(rec):
        """A corpus entry has to be a record the registry itself will stand behind on a direct lookup."""
        if not (rec.doi and rec.title and rec.authors and rec.year):
            return False
        if any("editor" in str(a).lower() for a in rec.authors):
            return False                      # a journal-issue record, not a reference a student would cite
        if rec.venue and rec.venue.strip().lower() == rec.title.strip().lower():
            return False
        if len(rec.title) < 20:
            return False
        if len(rec.title) < 15 or not (1500 < rec.year < 2030):
            return False
        back = crossref.lookup(rec.doi, net)
        if back is None or not back.title:
            return False
        # a Crossref record is not the same thing as a DOI that resolves: some records are not registered at doi.org
        return doisrc.registered(rec.doi, net)[0] == "ok"

    for topic in TOPICS:
        kept = 0
        for rec in crossref.search(topic, net, rows=20):
            if kept >= PER_TOPIC:
                break
            if good(rec):
                add("real", _line(rec), rec.doi, "registry record for query: " + topic)
                kept += 1

    # the registry's own retraction flag, so the corpus does not rely on remembered cases
    j = net.get_json("https://api.openalex.org/works", params={"filter": "is_retracted:true", "per_page": 4})
    for w in ((j or {}).get("results") or []):
        rec = openalex.to_record(w)
        if rec.doi and rec.title and rec.authors and rec.year:
            add("retracted", _line(rec), rec.doi, "OpenAlex is_retracted")

    # not only journal articles: a student's list also holds books, chapters, reports and conference papers
    for typ, want in (("book", 3), ("book-chapter", 3), ("report", 2), ("proceedings-article", 2)):
        j = net.get_json(crossref.BASE, params={"filter": "type:" + typ, "rows": 60,
                                                "select": "DOI,title,author,issued,container-title,type"})
        kept = 0
        for msg in ((j or {}).get("message") or {}).get("items") or []:
            if kept >= want:
                break
            rec = crossref.to_record(msg)
            if good(rec):
                add("real", _line(rec), rec.doi, "registry record of type " + typ)
                kept += 1

    reals = [i for i in items if i["kind"] == "real"][:6]
    for i, item in enumerate(reals):
        doi = item["doi"]
        rec = crossref.lookup(doi, net)
        if rec is None:
            continue
        if i % 3 == 0:
            rec.year = (rec.year or 2000) - 3
            add("mutated", _line(rec), doi, "year moved three years back")
        elif i % 3 == 1:
            rec.authors = _surname_change(rec.authors or [])
            add("mutated", _line(rec), doi, "first author surname changed")
        else:
            rec.title = "Seasonal variation in " + (rec.title or "the topic").lower()[:60]
            add("mutated", _line(rec), doi, "title replaced")

    fakes = [
        ("Okafor, C.; Lindqvist, A. (2019). Neural correlates of classroom attention in secondary school pupils. Journal of Educational Neuroscience, 7(2), 101-118.", "10.9999/jen.2019.10118"),
        ("Haddad, R.; Mansour, K. (2021). A lightweight desalination membrane for brackish water. Desalination Reports, 44, 12-20.", "10.9999/dr.2021.44.12"),
        ("Petrov, I. (2018). Arabic morphological disambiguation without a lexicon. Computational Linguistics Letters, 3(1), 5-19.", "10.9999/cll.2018.31"),
        ("Nakamura, S.; Ali, M. (2022). Predicting student dropout with three features. Educational Data Science, 9(4), 233-249.", "10.9999/eds.2022.94"),
        ("Fernandes, L. (2017). Graphene oxide membranes in arid climates. Water Research Advances, 2(3), 77-90.", "10.9999/wra.2017.23"),
        ("Ibrahim, T.; Saleh, N. (2020). A survey of sentiment analysis for Egyptian Arabic. Language Resources Review, 15(2), 41-66.", "10.9999/lrr.2020.152"),
    ]
    for line, doi in fakes:
        # a fabricated reference arrives the way real ones do: with its DOI on the end
        add("fabricated", "%s https://doi.org/%s" % (line, doi), doi, "invented: the DOI is not registered anywhere")

    return items


def main():
    items = build()
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    by = {}
    for i in items:
        by[i["kind"]] = by.get(i["kind"], 0) + 1
    print("corpus written to", OUT, by, "total", len(items))
    for i in items[:3] + [x for x in items if x["kind"] == "retracted"][:1]:
        print(" ", i["kind"], "|", i["line"][:110])


if __name__ == "__main__":
    main()
