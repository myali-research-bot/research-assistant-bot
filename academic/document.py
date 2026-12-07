# -*- coding: utf-8 -*-
"""The document: one research assembled from its sections, in Arabic and in English, from the same material.

A section that passed its own gate is not yet a research. This module puts the sections in order under their
headings, collects the sources the whole document rests on, checks the assembled text against the abstracts it was
written from (the originality guard the bot already owns), and refuses to call the result deliverable when one of
its parts is not.

The two languages are built from the same pool and compared: the same sections, in the same order, citing the same
works. A document that is complete in Arabic and thin in English is a defect, not a translation.
"""
import hashlib
import re
from dataclasses import dataclass, field

from . import claims

MAX_FRAC = 0.05           # the bot's own thresholds, kept identical on purpose (integrity.py)
MAX_RUN = 8
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*|\.\d+")


def text_sha(text):
    """The fingerprint of a text as it was assembled, so a verdict cannot outlive the words it was given for."""
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:32]


def _numbers_in(text):
    """The numbers a piece of text asserts, as values. 45, ٤٥ and 45.0 are the same claim.

    A token that looks like a number and cannot be read as one ("1,2,3") is kept as it stands rather than dropped: a
    parity check that silently forgot it would pass two documents that say different things. A number written in words
    is read as the number it is, so "forty-five percent" and "45%" cannot pass as the same claim written twice.
    """
    out = set()
    for tok in NUM_RE.findall(claims.normalize_digits(str(text or ""))):
        v = claims._value(tok)
        out.add(round(float(v), 6) if v is not None else tok)
    for v in claims.word_numbers_in(str(text or "")):
        out.add(round(float(v), 6))
    return out


def section_facts(section):
    """What a section asserts: the numbers in its printed text, and the results it prints.

    Parity compares this, not only the works cited. Two documents can name the same studies and still say different
    things about them - "45% in 3 schools" against "3 schools" - and that is the defect parity exists to catch.
    """
    facts = {"numbers": set(), "results": []}

    def walk(sec):
        facts["numbers"] |= _numbers_in(getattr(sec, "text", ""))
        for rec in getattr(sec, "sentences", None) or []:
            facts["numbers"] |= _numbers_in(rec.get("text"))
        for r in getattr(sec, "printed", None) or []:
            v = (r or {}).get("values") or {}
            if not v:
                continue
            stat = v.get("stat", v.get("effect"))
            try:
                stat = round(float(stat), 4) if stat is not None else None
            except Exception:
                stat = None
            try:
                p = round(float(v["p"]), 6) if v.get("p") is not None else None
            except Exception:
                p = None
            facts["results"].append((str((r or {}).get("test") or ""), stat, p))
        for l in list(getattr(sec, "comparison", None) or []) + list(getattr(sec, "gaps", None) or []):
            facts["numbers"] |= _numbers_in(l.get("text"))
        n = getattr(sec, "narrative", None)
        if n is not None:
            walk(n)

    walk(section)
    facts["results"] = sorted(facts["results"], key=lambda x: (x[0], str(x[1]), str(x[2])))
    return facts


def _doi(src):
    return str((src or {}).get("doi") or (src or {}).get("id") or "").strip().lower()


def _collect_sources(section):
    """Every source a section rests on, whichever kind of section it is."""
    out = []
    for src in getattr(section, "sources", None) or []:
        if isinstance(src, dict):
            out.append(src)
    for r in getattr(section, "rows", None) or []:
        if isinstance(r, dict) and (r.get("doi") or r.get("id")):
            out.append({"id": r.get("id"), "doi": r.get("doi")})
    narr = getattr(section, "narrative", None)
    if narr is not None:
        out.extend(_collect_sources(narr))
    return [s for s in out if _doi(s)]


def section_citations(section):
    """What a section cites and what it had available -> {"cited": set, "available": set}.

    "Cited" comes from the bound sentences, so it is the works the text actually names; "available" is the pool the
    section was written from. The two are compared across languages separately, because a pool that matches while the
    prose cites different studies is exactly the defect parity is meant to catch.
    """
    cited, available = set(), set()

    def walk(sec):
        for rec in getattr(sec, "sentences", None) or []:
            for x in rec.get("sources") or []:
                if str(x).strip():
                    cited.add(str(x).strip().lower())
        for src in getattr(sec, "sources", None) or []:
            if isinstance(src, dict) and _doi(src):
                available.add(_doi(src))
        for r in getattr(sec, "rows", None) or []:
            if isinstance(r, dict) and _doi(r):
                available.add(_doi(r))
        for l in list(getattr(sec, "comparison", None) or []) + list(getattr(sec, "gaps", None) or []):
            for x in l.get("ids") or []:
                if str(x).strip():
                    cited.add(str(x).strip().lower())
        n = getattr(sec, "narrative", None)
        if n is not None:
            walk(n)

    walk(section)
    return {"cited": cited, "available": available}


def sources_of(sections):
    """The sources the whole document rests on, once each, in the order they first appear."""
    out, seen = [], set()
    for s in sections or []:
        for src in _collect_sources(s):
            k = _doi(src)
            if k in seen:
                continue
            seen.add(k)
            out.append(src)
    return out


def originality(text, sources, overlap_fn=None):
    """The assembled text against the abstracts it was written from -> {checked, max_fraction, longest_run, shared}.

    The measurement is the bot's own (integrity.overlap): word n-gram overlap with the retrieved abstracts. It is
    a guard against copied phrasing, not a plagiarism database, and the record says which it is. When the guard
    cannot be imported the answer is "not checked", never "clean".
    """
    abstracts = [str((s or {}).get("text") or "") for s in sources or [] if str((s or {}).get("text") or "").strip()]
    if not abstracts:
        return {"checked": False, "reason": "no abstract was held for the sources, so nothing could be compared",
                "max_fraction": None, "longest_run": 0, "shared": ""}
    fn = overlap_fn
    if fn is None:
        try:
            import integrity
            fn = integrity.overlap
        except Exception as ex:
            return {"checked": False, "reason": "the originality guard is unavailable: %s" % type(ex).__name__,
                    "max_fraction": None, "longest_run": 0, "shared": ""}
    try:
        # the whole document at once, not one paragraph at a time: a copied passage that crosses a paragraph break is
        # invisible to a paragraph-by-paragraph scan, and the reader gets one document, not a set of paragraphs
        frac, run, shared = fn(str(text or ""), abstracts)
    except Exception as ex:
        return {"checked": False, "reason": "the originality guard failed: %s" % type(ex).__name__,
                "max_fraction": None, "longest_run": 0, "shared": ""}
    return {"checked": True, "max_fraction": round(float(frac), 4), "longest_run": int(run), "shared": str(shared),
            "whole_document": True,
            "sources_compared": len(abstracts),
            "sources_total": len([s for s in sources or [] if _doi(s)]),
            "clean": float(frac) <= MAX_FRAC and int(run) <= MAX_RUN}


@dataclass
class Document:
    topic: str = ""
    title: str = ""
    lang: str = "ar"
    sections: list = field(default_factory=list)
    text: str = ""
    sources: list = field(default_factory=list)
    originality: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    text_sha: str = ""
    material_gap: list = field(default_factory=list)

    def counts(self):
        c = {"sections": len(self.sections), "sources": len(self.sources)}
        for s in self.sections:
            fn = getattr(s, "counts", None)
            if fn is not None:
                try:
                    for k, v in ((fn() if callable(fn) else fn) or {}).items():
                        c[k] = c.get(k, 0) + int(v) if isinstance(v, int) else v
                except Exception as ex:
                    # a section whose counts cannot be read is counted as unread, never passed over in silence: the
                    # document totals would otherwise look complete while one section was never added
                    c["sections_count_unread"] = int(c.get("sections_count_unread", 0)) + 1
                    c.setdefault("count_errors", []).append("%s: %s: %s"
                                                            % (getattr(s, "key", ""), type(ex).__name__, str(ex)[:80]))
        c["sections_not_deliverable"] = sum(1 for s in self.sections if not s.deliverable())
        return c

    def deliverable(self):
        if not self.sections or not str(self.text or "").strip():
            return False
        if self.text_sha and text_sha(self.text) != self.text_sha:
            return False              # the text was changed after it was assembled and checked, so the verdict is void
        if self.material_gap:
            return False              # the document cites a work the verified material does not contain
        if any(not s.deliverable() for s in self.sections):
            return False
        orig = self.originality or {}
        if not orig.get("checked"):
            return False                      # a document cannot leave without passing the guard
        return orig.get("clean") is True

    def manifest(self):
        return {"kind": "document", "topic": self.topic, "title": self.title, "lang": self.lang,
                "deliverable": self.deliverable(), "counts": self.counts(), "missing": list(self.missing),
                "text_sha": self.text_sha, "text_sha_ok": (not self.text_sha or text_sha(self.text) == self.text_sha),
                "material_gap": list(self.material_gap),
                "originality": dict(self.originality or {}),
                "sources": [{"id": s.get("id"), "doi": s.get("doi"), "title": s.get("title")} for s in self.sources],
                "sections": [{"heading": s.heading, "kind": getattr(s, "kind", type(s).__name__),
                              "deliverable": s.deliverable(), "manifest": s.manifest()} for s in self.sections]}


def assemble(topic, sections, lang="ar", title="", check_originality=True, overlap_fn=None, material=None):
    """Put the sections in order -> Document. A document is only deliverable when every part of it is.

    `material` is the verified pool the sections were written from, with the abstracts. It is what the originality
    guard compares the assembled text against: the sections themselves carry only the ids and DOIs of their sources,
    because the text of an abstract has no business travelling inside a finished document.
    """
    secs = [s for s in (sections or []) if s is not None]
    doc = Document(topic=topic, title=title or topic, lang=lang, sections=secs)
    parts = []
    for s in secs:
        body = str(getattr(s, "text", "") or "").strip()
        if not body:
            doc.missing.append("%s: the section is empty" % getattr(s, "heading", "?"))
            continue
        head = str(getattr(s, "heading", "") or "").strip()
        parts.append((head + "\n\n" + body).strip() if head else body)
        if not s.deliverable():
            doc.missing.append("%s: the section is not deliverable" % getattr(s, "heading", "?"))
    doc.text = "\n\n".join(parts).strip()
    doc.text_sha = text_sha(doc.text)
    doc.sources = sources_of(secs)
    basis = list(material) if material else doc.sources
    if material:
        allowed = {_doi(s) for s in material if _doi(s)}
        doc.material_gap = sorted({_doi(s) for s in doc.sources} - allowed)
        if doc.material_gap:
            doc.missing.append("the document cites works outside the verified material: %s"
                               % ", ".join(doc.material_gap[:3]))
    doc.originality = originality(doc.text, basis, overlap_fn=overlap_fn) if check_originality else \
        {"checked": False, "reason": "the originality guard was not requested for this document"}
    if not doc.originality.get("checked"):
        doc.missing.append("the originality guard did not run: %s" % doc.originality.get("reason"))
    elif doc.originality.get("clean") is False:
        doc.missing.append("the text shares %d words in a row with an abstract (%s)"
                           % (doc.originality.get("longest_run"), doc.originality.get("shared")[:60]))
    return doc


def parity_report(ar_doc, en_doc, material=None):
    """The two languages side by side -> {ok, same_sections, same_sources, same_citations, reasons}.

    Same sections in the same order, the same works cited section by section, and - when the material is given - no
    source cited that is not in it. A difference is named, not averaged away.
    """
    reasons = []
    ar_heads = [str(getattr(s, "heading", "") or "") for s in ar_doc.sections]
    en_heads = [str(getattr(s, "heading", "") or "") for s in en_doc.sections]
    same_sections = len(ar_heads) == len(en_heads)
    if not same_sections:
        reasons.append("Arabic has %d sections and English has %d" % (len(ar_heads), len(en_heads)))
    ar_src = sorted(_doi(s) for s in ar_doc.sources)
    en_src = sorted(_doi(s) for s in en_doc.sources)
    same_sources = ar_src == en_src
    if not same_sources:
        only_ar = [d for d in ar_src if d not in set(en_src)]
        only_en = [d for d in en_src if d not in set(ar_src)]
        reasons.append("the two languages do not cite the same works (Arabic only: %s; English only: %s)"
                       % (", ".join(only_ar[:3]) or "-", ", ".join(only_en[:3]) or "-"))
    same_citations = True
    same_claims = True
    if same_sections:
        for i, (a, e) in enumerate(zip(ar_doc.sections, en_doc.sections)):
            fa, fe = section_facts(a), section_facts(e)
            if fa["numbers"] != fe["numbers"]:
                same_claims = False
                reasons.append("section %d asserts different numbers: Arabic only %s; English only %s"
                               % (i + 1, sorted(fa["numbers"] - fe["numbers"])[:4] or "-",
                                  sorted(fe["numbers"] - fa["numbers"])[:4] or "-"))
            if fa["results"] != fe["results"]:
                same_claims = False
                reasons.append("section %d reports different results: Arabic %s; English %s"
                               % (i + 1, fa["results"][:3] or "-", fe["results"][:3] or "-"))
            ca, ce = section_citations(a), section_citations(e)
            if ca["cited"] != ce["cited"]:
                same_citations = False
                reasons.append("section %d cites different works: Arabic only %s; English only %s"
                               % (i + 1, sorted(ca["cited"] - ce["cited"])[:3] or "-",
                                  sorted(ce["cited"] - ca["cited"])[:3] or "-"))
            if ca["available"] != ce["available"]:
                reasons.append("section %d was written from different pools: Arabic only %s; English only %s"
                               % (i + 1, sorted(ca["available"] - ce["available"])[:3] or "-",
                                  sorted(ce["available"] - ca["available"])[:3] or "-"))
    material_ok = True
    if material is not None:
        allowed = {_doi(s) for s in material if _doi(s)}
        for name, doc in (("Arabic", ar_doc), ("English", en_doc)):
            extra = sorted({_doi(s) for s in doc.sources} - allowed)
            if extra:
                material_ok = False
                reasons.append("the %s document cites works outside the verified material: %s"
                               % (name, ", ".join(extra[:3])))
    if not ar_doc.deliverable():
        reasons.append("the Arabic document is not deliverable")
    if not en_doc.deliverable():
        reasons.append("the English document is not deliverable")
    return {"ok": not reasons, "same_sections": same_sections, "same_sources": same_sources,
            "same_citations": same_citations, "same_claims": same_claims, "material_ok": material_ok,
            "ar_deliverable": ar_doc.deliverable(), "en_deliverable": en_doc.deliverable(), "reasons": reasons}


def bilingual(topic, ar_sections, en_sections, title="", material=None, check_originality=True, overlap_fn=None):
    """Build both documents from one verified material set -> (ar_doc, en_doc, parity).

    `material` is the pool both languages were written from. Passing it turns the parity report into a check that
    neither document cites anything outside it, which is the difference between two translations of one research and
    two researches that happen to share a topic.
    """
    ar = assemble(topic, ar_sections, lang="ar", title=title, check_originality=check_originality,
                  overlap_fn=overlap_fn, material=material)
    en = assemble(topic, en_sections, lang="en", title=title, check_originality=check_originality,
                  overlap_fn=overlap_fn, material=material)
    return ar, en, parity_report(ar, en, material=material)
