# -*- coding: utf-8 -*-
"""The pool the production engine is allowed to cite: discovered for a topic, verified by the registry gate, and
given the only text a claim can be checked against.

Discovery finds candidates; it never decides. The decision is the one the engine already owns (verify.py): a DOI
that is registered, a record that matches the work, and a retraction gate. A candidate that fails it does not enter
the pool, so the writer never sees it and cannot cite it by accident. A source that passes without an abstract still
enters, carrying an empty evidence text, so a claim about it is reported as unchecked instead of silently supported.
"""
from . import evidence
from .verify import verify_reference

CITABLE = ("verified", "single_source")


def to_ref(found):
    """A discovery record (the bot's finder shape) -> the reference dict the verification gate reads."""
    f = found or {}
    authors = []
    for a in f.get("authors") or []:
        if isinstance(a, (tuple, list)) and len(a) >= 2:
            fam = str(a[1] or "").strip()
            giv = str(a[0] or "").strip()
            authors.append((fam + ", " + giv).strip(", ") if fam else "")
        else:
            authors.append(str(a or "").strip())
    return {"doi": str(f.get("doi") or "").strip().lower(), "title": str(f.get("title") or "").strip(),
            "title_full": str(f.get("title") or "").strip(), "authors": [x for x in authors if x],
            "year": f.get("year") or 0, "venue": str(f.get("venue") or "").strip()}


def surname_of(authors):
    for a in authors or []:
        a = str(a or "").strip()
        if not a:
            continue
        return a.split(",")[0].strip() if "," in a else a.split()[-1].strip()
    return ""


def build(found, net=None, allow_single_source=True, verify=None, with_evidence=True, limit=None):
    """Discovery records -> (sources, report). Every source carries the status the gate gave it and its evidence.

    A registry abstract is fetched only when the caller supplies a client: a pool built without one never reaches
    the network on its own, and the source it could not check is recorded as having no evidence, not as supported.
    """
    verify = verify or verify_reference
    ok_status = CITABLE if allow_single_source else ("verified",)
    sources, seen = [], set()
    report = {"found": 0, "kept": 0, "rejected": 0, "retracted": 0, "no_evidence": 0, "duplicate": 0,
              "errors": 0, "status": {}}
    for f in found or []:
        if not isinstance(f, dict):
            continue
        report["found"] += 1
        ref = to_ref(f)
        key = ref["doi"] or ref["title"].lower()
        if not key:
            report["rejected"] += 1
            continue
        if key in seen:
            report["duplicate"] += 1
            continue
        seen.add(key)
        try:
            q = verify(ref, net=net) if net is not None else verify(ref)
        except Exception:
            report["errors"] += 1
            continue
        status = str(getattr(q, "status", "") or "")
        report["status"][status] = report["status"].get(status, 0) + 1
        if status == "retracted":
            report["retracted"] += 1
            continue
        if status not in ok_status:
            report["rejected"] += 1
            continue
        text = ""
        ev_source = ""
        if with_evidence:
            ev = evidence.from_found(f, verified_doi=ref["doi"])
            if not ev["text"] and net is not None and ref["doi"]:
                ev = evidence.evidence_for(ref["doi"], net)
            text = ev["text"]
            ev_source = ev["source"]
        if not text:
            report["no_evidence"] += 1
        rec = dict(q.reference or {})
        sources.append({
            "id": "S%d" % (len(sources) + 1),
            "doi": ref["doi"],
            "title": str(rec.get("title_full") or rec.get("title") or ref["title"]),
            "authors": list(rec.get("authors") or ref["authors"]),
            "surname": surname_of(rec.get("authors") or ref["authors"]),
            "year": rec.get("year") or ref["year"] or 0,
            "venue": str(rec.get("venue") or ref["venue"] or ""),
            "status": status,
            "retraction": str(getattr(q, "retraction", "") or ""),
            "text": text,
            "evidence_source": ev_source,
            "evidence_chars": len(text),
        })
        report["kept"] += 1
        if limit and len(sources) >= int(limit):
            break
    return sources, report


def gather(topic, queries=None, want=8, net=None, discover=None, allow_single_source=True, limit=None,
           verify=None):
    """Find sources for a topic and keep only what the gate verified -> (sources, report).

    The finder is the bot's own (refs.find_references), so the pool is built from the same discovery the reference
    list uses; this function adds the gate and the evidence, it does not replace them.
    """
    queries = [q for q in (queries or []) if str(q or "").strip()] or [str(topic or "").strip()]
    if discover is None:
        from refs import find_references as discover           # the bot's finder, imported only when really used
    found = discover(queries, want) if queries else []
    return build(found, net=net, allow_single_source=allow_single_source, limit=limit, verify=verify)
