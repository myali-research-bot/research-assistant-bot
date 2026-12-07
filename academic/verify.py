"""The verification pipeline and its decision table (brief, section 4.2, rules R1 to R14).

A reference is `verified` only when the DOI is registered, the registering agency returns a matching record, and at
least one independent source agrees. Everything else is named for what it is. No model ever supplies a DOI, a year or
a page number here: values come from the reference text or from a database record.
"""
import difflib, re, time

from . import http
from .models import FieldCheck, QualityRecord
from .sources import crossref, datacite, doi as doisrc, openalex

TITLE_MIN = 0.90
_DIAC = dict.fromkeys(map(ord, "\u064b\u064c\u064d\u064e\u064f\u0650\u0651\u0652\u0640"), None)


def norm_arabic(s):
    """Arabic normalization: no diacritics, no tatweel, unified alef/ya/ta-marbuta (brief, R14)."""
    s = str(s or "").translate(_DIAC)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        s = s.replace(a, b)
    return s


def _norm(s):
    s = str(s or "").lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\u0600-\u06ff]+", " ", s)).strip()


def title_sim(a, b):
    """Similarity in both directions, so a script difference alone is never a rejection (R14)."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    plain = difflib.SequenceMatcher(None, na, nb).ratio()
    ar = difflib.SequenceMatcher(None, _norm(norm_arabic(na)), _norm(norm_arabic(nb))).ratio()
    return round(max(plain, ar), 4)


def surnames(names):
    out = set()
    for n in names or []:
        n = str(n or "").strip()
        if not n:
            continue
        fam = n.split(",")[0] if "," in n else n.split()[-1]
        fam = _norm(norm_arabic(fam))
        if fam:
            out.add(fam)
    return out


def _overlap(a, b):
    return surnames(a) & surnames(b)


def _prefix_match(ref_title, rec_title):
    """True when the reference's title is a substantial prefix of the registry title.

    Guards the common shape "Title: subtitle" or "Title. Second sentence of the title" where a line split
    leaves the reference with only the first part. Requires enough text that a coincidence is implausible;
    the author check still runs afterwards.
    """
    a = _norm(norm_arabic(ref_title))
    b = _norm(norm_arabic(rec_title))
    if len(a) < 25 or len(a.split()) < 4:
        return False
    return b.startswith(a) and len(a) >= 0.4 * len(b)


def _title_candidates(ref):
    """Every title the reference itself carries: the parsed title, the full printed title, the English title."""
    out = []
    for key in ("title_full", "title", "title_en"):
        v = str(ref.get(key) or "").strip()
        if v and v not in out:
            out.append(v)
    return out


def _best_title(variants, rec_title):
    """-> (best similarity, the variant that scored it). Nothing is invented: only titles the line already holds."""
    best, best_v = 0.0, (variants[0] if variants else "")
    for v in variants:
        s = title_sim(v, rec_title)
        if s > best:
            best, best_v = s, v
    return best, best_v


def _pick(cands, query):
    """-> (best candidate, its similarity to the query title). Used for a registry search result."""
    best, best_sim = None, 0.0
    for c in cands or []:
        s = title_sim(query, c.title)
        if s > best_sim:
            best, best_sim = c, s
    return best, best_sim


def _extra_match(rec_title, printed):
    """True when the registry title is the whole first part of the printed title and the line prints more.

    The shape is "Title. Subtitle." where the registry record carries only the title. The work is the record, and the
    extra printed text is reported as a difference, never swallowed. The floor keeps a short record title from
    standing in for a long printed one.
    """
    a = _norm(norm_arabic(rec_title))
    b = _norm(norm_arabic(printed))
    if len(a) < 25 or len(a.split()) < 4:
        return False
    return b.startswith(a) and len(a) >= 0.25 * len(b)


def _cmp(field, ref_v, rec_v, sim=None):
    if not str(ref_v or "").strip():
        return FieldCheck(field, "unknown", "", str(rec_v or ""))
    if not str(rec_v or "").strip():
        return FieldCheck(field, "unknown", str(ref_v), "")
    if sim is not None:
        ok = sim >= TITLE_MIN
    else:
        ok = _norm(norm_arabic(ref_v)) == _norm(norm_arabic(rec_v)) or _norm(ref_v) in _norm(rec_v) or _norm(rec_v) in _norm(ref_v)
    return FieldCheck(field, "match" if ok else "mismatch", str(ref_v)[:200], str(rec_v)[:200])


def _responded(net, host):
    """Did this host answer at all? A host that failed is unavailable, never evidence against the reference."""
    if host not in getattr(net, "checked", []):
        return False
    return not any(h == host for h, _ in getattr(net, "errors", []))


def _reject(q, reason):
    q.status = "rejected"
    q.why(reason)
    return q


def verify_reference(ref, net=None, now=None):
    """Verify one reference. `ref` needs at least title, and preferably doi/authors/year/venue."""
    net = net or http.shared().for_request()
    ref = dict(ref or {})
    q = QualityRecord(reference=ref, verified_at=now or time.time())
    doi = str(ref.get("doi") or "").strip().lower()
    title = str(ref.get("title") or "").strip()
    full_title = str(ref.get("title_full") or "").strip()
    authors = list(ref.get("authors") or [])
    year = 0
    try:
        year = int(ref.get("year") or 0)
    except Exception:
        year = 0

    # ---- R1/R13: is the DOI registered, and does it point at itself
    if doi:
        st, landing = doisrc.registered(doi, net)
        if st == "not_found":
            return _reject(q, "R1: DOI is not registered at doi.org")
        if st == "ok":
            found = re.search(r"10\.\d{4,9}/[^\s\"'<>]+", landing or "")
            if found and found.group(0).lower().rstrip("/") != doi.rstrip("/"):
                q.flag("redirect_mismatch")
                q.status = "unverified"
                q.why("R13: the DOI resolves to a different DOI")
                return q
        agency = doisrc.agency(doi, net) if st != "unknown" else ""
        q.registration_agency = agency
        rec = None
        if agency == "crossref":
            rec = crossref.lookup(doi, net)
            q.sources_checked.append("crossref")
        elif agency == "datacite":
            rec = datacite.lookup(doi, net)
            q.sources_checked.append("datacite")
        else:
            rec = crossref.lookup(doi, net)
            if rec:
                q.sources_checked.append("crossref")
            else:
                rec = datacite.lookup(doi, net)
                if rec:
                    q.sources_checked.append("datacite")
        if rec is None:
            if st == "unknown" and not _responded(net, "api.crossref.org") and not _responded(net, "doi.org"):
                q.status = "unverified"
                q.why("R9: every source was unreachable")
            else:
                q.status = "unverified"
                q.why("the registering agency returned no record")
            return q
    else:
        # ---- R2: no DOI, so the registry has to find the work from its title.
        # The whole printed title decides. A record that only the shortened title finds is never accepted in its
        # place: the reference comes back unverified with the reason, so the two records are never mixed up.
        query = full_title if (full_title and full_title != title) else title
        cands = crossref.search(query, net) if query else []
        q.sources_checked.append("crossref:search")
        best, best_sim = _pick(cands, query)
        if (best is None or best_sim < TITLE_MIN) and query != title:
            # one fallback search, only for a reference with no DOI whose printed title is longer than the cut
            short_best, short_sim = _pick(crossref.search(title, net) if title else [], title)
            if short_best is not None and short_sim >= TITLE_MIN:
                q.status = "unverified"
                q.why("R2: the printed title matches no record, the shortened title alone matches %s"
                      % (short_best.doi or "a record"))
                return q
        if best is None or best_sim < TITLE_MIN:
            if not cands and not _responded(net, "api.crossref.org"):
                q.status = "unverified"
                q.why("R9: every source was unreachable")
            else:
                q.status = "unverified"
                q.why("R2: no registry record with a title match of %.2f or better" % TITLE_MIN)
            return q
        rec, doi = best, best.doi
        q.doi = doi
        q.flag("doi_from_registry")
        q.why("no DOI was given; the registry record supplies %s" % doi)

    # ---- R3: the record has to be this work, not a neighbour.
    # The whole printed title rules. When it does not match this record but the shortened cut does, the reference is
    # not accepted on the shortened form: it comes back unverified, unless the record's own title is a prefix of the
    # printed title (the line simply carries more text than the registry record does).
    q.doi = doi
    variants = _title_candidates(ref)
    title_en = str(ref.get("title_en") or "").strip()
    variants = [v for v in variants if v != title_en]     # the English title is compared on its own, below
    sim_cut = title_sim(title, rec.title)
    sim_full = title_sim(full_title, rec.title) if (full_title and full_title != title) else 0.0
    sim, sim_title = sim_cut, title
    if sim_full >= TITLE_MIN:
        sim, sim_title = sim_full, full_title
    elif full_title and full_title != title:
        cut_ok = sim_cut >= TITLE_MIN or _prefix_match(title, rec.title)
        if cut_ok and _extra_match(rec.title, full_title):
            q.flag("title_extra")             # same work, but the line prints more than the record's title
        elif cut_ok:
            q.status = "unverified"
            q.why("R3: the full printed title does not match this record, only the shortened form does")
            return q
    if title_en:                      # an Arabic thesis usually carries its English title: compare that too (R14)
        sim_en = title_sim(title_en, rec.title)
        if sim_en > sim:
            sim, sim_title = sim_en, title_en
            if title and sim_cut < TITLE_MIN:
                q.flag("script_differs")
    q.fields.append(_cmp("title", sim_title, rec.title, sim=sim))
    if title and sim < TITLE_MIN:
        prefix_hit = next((v for v in [title] + variants if _prefix_match(v, rec.title)), "")
        if prefix_hit:
            # the reference carries a shortened title (a subtitle or an abbreviation cut the line): same work,
            # but recorded as a flag, so the record never claims a full title match
            q.flag("title_prefix")
            q.fields[-1] = _cmp("title", prefix_hit, rec.title, sim=title_sim(prefix_hit, rec.title))
        else:
            return _reject(q, "R3: title similarity %.2f is below %.2f" % (sim, TITLE_MIN))
    if authors and rec.authors:
        shared = _overlap(authors, rec.authors)
        q.fields.append(FieldCheck("authors", "match" if shared else "mismatch",
                                   ", ".join(sorted(surnames(authors)))[:200], ", ".join(sorted(surnames(rec.authors)))[:200]))
        if not shared:
            return _reject(q, "R3: no author surname of the reference appears in the registry record")
    else:
        q.fields.append(FieldCheck("authors", "unknown", ", ".join(authors)[:200], ", ".join(rec.authors)[:200]))
    q.fields.append(_cmp("venue", ref.get("venue"), rec.venue))
    q.fields.append(_cmp("volume", ref.get("volume"), rec.volume))
    q.fields.append(_cmp("pages", ref.get("pages"), rec.pages))
    if year and rec.year:
        diff = abs(int(rec.year) - year)
        q.fields.append(FieldCheck("year", "match" if diff == 0 else "mismatch", str(year), str(rec.year)))
        if diff == 1:
            q.flag("year_differs")               # R10: print the registry year
        elif diff >= 2:
            q.flag("year_differs_major")         # R11: print the registry year and show the discrepancy
    else:
        q.fields.append(FieldCheck("year", "unknown", str(year or ""), str(rec.year or "")))

    # ---- R7/R8: retraction and corrections
    q.retraction = rec.retraction or "unknown"
    oa = openalex.lookup(doi, net)
    q.sources_checked.append("openalex")
    if oa is not None and oa.retraction == "retracted":
        q.retraction = "retracted"
    if q.retraction == "retracted":
        q.status = "retracted"
        q.why("R7: the work is retracted, withdrawn or removed")
        return q
    if q.retraction == "correction_or_concern":
        q.flag("correction_or_concern")          # R8: still verified, but the user is told

    # ---- R4/R6: independent corroboration
    if oa is not None and title_sim(rec.title, oa.title) >= TITLE_MIN:
        q.sources_agreeing.append("openalex")
    q.record = {"registry": rec.__dict__.get("raw") and {"source": rec.source, "title": rec.title,
                                                          "authors": rec.authors, "year": rec.year,
                                                          "venue": rec.venue, "doi": rec.doi} or {}}
    if q.sources_agreeing:
        q.status = "verified"                    # R4
    else:
        q.status = "single_source"               # R6
        q.why("only the registering agency confirms this record; no independent source agreed")
    return q


def verify_many(refs, net=None):
    net = net or http.shared()
    if hasattr(net, "for_request"):
        net = net.for_request()
    return [verify_reference(r, net=net) for r in (refs or [])]


def accepted(records):
    """The only references that may be printed (brief, section 4.2)."""
    return [r for r in (records or []) if r.accept_for_output()]
