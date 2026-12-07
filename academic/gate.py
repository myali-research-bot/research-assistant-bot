# -*- coding: utf-8 -*-
"""One question, answered before any work goes into a document: is this retracted?

A retracted paper must never reach a student's reference list, and a source that did not
answer must never be the reason a real reference is dropped. So the answer is one of four
states, and only "retracted" removes the work.
"""
from . import http
from .sources import crossref, openalex

RETRACTED = "retracted"
CONCERN = "concern"
CLEAR = "clear"
UNKNOWN = "unknown"


def retraction(doi, net=None):
    """-> (state, why). state is RETRACTED | CONCERN | CLEAR | UNKNOWN."""
    doi = str(doi or "").strip().lower()
    if not doi:
        return UNKNOWN, "no DOI to ask about"
    net = net or http.shared()
    if hasattr(net, "for_request"):
        net = net.for_request()
    states = []
    for src in (crossref, openalex):
        try:
            rec = src.lookup(doi, net)
        except Exception:
            rec = None
        if rec is not None and getattr(rec, "retraction", ""):
            states.append(rec.retraction)
    if RETRACTED in states:
        return RETRACTED, "the work is marked retracted by a registry"
    if any(s in ("correction_or_concern", CONCERN) for s in states):
        return CONCERN, "there is a correction or an expression of concern on record"
    if not states or all(s == "unknown" for s in states):
        return UNKNOWN, "no source answered"
    return CLEAR, "no retraction on record"


RETRACT_TYPES = ("retraction", "withdrawal", "removal")


def crossref_notice(msg):
    """True when the Crossref record we already fetched carries a retraction, withdrawal or removal notice.
    No extra request: the caller has the message in hand."""
    for u in ((msg or {}).get("update-to") or []):
        if str((u or {}).get("type") or "").lower() in RETRACT_TYPES:
            return True
    return False


def openalex_retracted(doi, net=None):
    """One request, one answer: is OpenAlex's flag set? Anything else (no answer, no record) is False."""
    try:
        rec = openalex.lookup(str(doi or "").strip().lower(), net or http.shared())
    except Exception:
        return False
    return getattr(rec, "retraction", "") == RETRACTED
