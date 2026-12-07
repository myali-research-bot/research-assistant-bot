# -*- coding: utf-8 -*-
"""The text a verified record actually carries, so a sentence can be checked against its own source.

A verified reference proves the work exists. It does not prove that the sentence citing it is about that work.
The only text the engine is allowed to hold a claim to is the text the source itself published: the abstract a
registry returned, in the shape that registry uses. This module reads that text out of those shapes, and when
there is none it returns an empty string. It never fills the gap with a guess, a summary or a model's memory:
an empty evidence text is a fact the engine acts on (the claim cannot be checked), not a gap to paper over.
"""
import html
import re

TAG_RE = re.compile(r"<[^>]+>")
# Crossref ships structured abstracts as JATS: the section labels ("Background", "Methods") are the journal's
# headings, not the source's claim, so they leave the text before anything is compared with it.
JATS_LABEL_RE = re.compile(r"<(?:jats:)?(?:title|label)\b[^>]*>.*?</(?:jats:)?(?:title|label)>", re.S | re.I)
WS_RE = re.compile(r"\s+")


def _clean(s):
    return WS_RE.sub(" ", str(s or "")).strip()


def jats_to_text(raw):
    """A Crossref abstract (JATS XML or plain text) -> the abstract's own words, tags and labels gone."""
    s = str(raw or "")
    if not s.strip():
        return ""
    if "<" in s:
        s = JATS_LABEL_RE.sub(" ", s)
        s = TAG_RE.sub(" ", s)
    return _clean(html.unescape(s))


def inverted_to_text(index):
    """OpenAlex's abstract_inverted_index ({word: [positions]}) -> the abstract, in the order the source wrote it.

    Positions are the source's own ordering, so the reconstruction is the published sequence of words. A broken
    entry is skipped rather than guessed at; the result is still made of the source's words only.
    """
    if not isinstance(index, dict) or not index:
        return ""
    slots = {}
    for word, places in index.items():
        w = str(word or "")
        if not w:
            continue
        for p in places or []:
            try:
                i = int(p)
            except Exception:
                continue
            if i >= 0:
                slots.setdefault(i, w)
    if not slots:
        return ""
    return _clean(" ".join(slots[i] for i in sorted(slots)))


def from_crossref(msg):
    """The abstract out of a Crossref `message` object, or '' when Crossref holds none."""
    return jats_to_text((msg or {}).get("abstract"))


def from_openalex(work):
    """The abstract out of an OpenAlex work object, or '' when OpenAlex holds none."""
    return inverted_to_text((work or {}).get("abstract_inverted_index"))


def from_found(record, verified_doi=""):
    """The abstract a discovery step already fetched, but only when it belongs to the DOI that was verified.

    A finder hands back a bundle: a DOI, a title and the abstract it happened to read. Taking that abstract on trust
    would let the evidence of one work be checked against the claims of another, so the record's DOI has to be the
    DOI the gate verified. Without that, the answer is no text and a reason - never an abstract of unknown origin.
    """
    r = record or {}
    text = _clean(r.get("abstract"))
    want = str(verified_doi or "").strip().lower()
    have = str(r.get("doi") or "").strip().lower()
    if not text:
        return {"text": "", "source": "", "chars": 0, "reason": "the record carries no abstract"}
    if not want:
        return {"text": "", "source": "", "chars": 0,
                "reason": "no verified DOI was supplied, so the abstract cannot be tied to a verified work"}
    if have != want:
        return {"text": "", "source": "", "chars": 0,
                "reason": "the abstract belongs to %s, not to the verified %s" % (have or "no DOI", want)}
    return {"text": text, "source": str(r.get("src") or "discovery"), "chars": len(text), "reason": ""}


def evidence_for(doi, net=None, sources=("crossref", "openalex")):
    """The abstract for one DOI from the registries, in the order given. -> dict(text, source, chars, checked, errors).

    Never raises and never invents: a registry that does not answer, or holds no abstract, contributes nothing. A
    registry that answered is named in `checked`; one whose call raised is named in `errors` and is NOT counted as
    checked, because "we asked and it failed" is a different fact from "we asked and it had nothing".
    """
    from . import http
    from .sources import crossref, openalex

    doi = str(doi or "").strip().lower()
    out = {"doi": doi, "text": "", "source": "", "chars": 0, "checked": [], "errors": []}
    if not doi:
        return out
    net = net or http.shared()
    if hasattr(net, "for_request"):
        net = net.for_request()
    for name in sources:
        if name == "crossref":
            try:
                rec = crossref.lookup(doi, net)
            except Exception as ex:
                out["errors"].append(["crossref", type(ex).__name__])
                continue
            out["checked"].append("crossref")
            text = from_crossref(getattr(rec, "raw", None)) if rec is not None else ""
        elif name == "openalex":
            try:
                rec = openalex.lookup(doi, net)
            except Exception as ex:
                out["errors"].append(["openalex", type(ex).__name__])
                continue
            out["checked"].append("openalex")
            text = from_openalex(getattr(rec, "raw", None)) if rec is not None else ""
        else:
            continue
        if text:
            out.update(text=text, source=name, chars=len(text))
            return out
    return out


def has_text(ev):
    return bool(_clean((ev or {}).get("text") if isinstance(ev, dict) else ev))
