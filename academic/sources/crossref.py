"""Crossref: the registry record for a Crossref DOI, a bibliographic lookup when there is no DOI, and retraction state."""
import urllib.parse

from ..models import Record

BASE = "https://api.crossref.org/works/"
RETRACT = ("retraction", "withdrawal", "removal")
CONCERN = ("expression_of_concern", "correction", "erratum")


def _year(m):
    for k in ("published-print", "published-online", "issued", "created"):
        d = (m or {}).get(k) or {}
        parts = d.get("date-parts") or []
        if parts and parts[0] and parts[0][0]:
            try:
                return int(parts[0][0])
            except Exception:
                pass
    return 0


def to_record(msg, source="crossref"):
    msg = msg or {}
    authors = []
    for a in msg.get("author") or []:
        if not isinstance(a, dict):
            continue
        fam = (a.get("family") or "").strip()
        giv = (a.get("given") or "").strip()
        authors.append((fam + ", " + giv).strip(", ") if fam else (a.get("name") or "").strip())
    rec = Record(source=source, doi=(msg.get("DOI") or "").lower(), title=((msg.get("title") or [""])[0] or "").strip(),
                 authors=[x for x in authors if x], year=_year(msg),
                 venue=((msg.get("container-title") or [""])[0] or "").strip(),
                 volume=str(msg.get("volume") or ""), issue=str(msg.get("issue") or ""),
                 pages=str(msg.get("page") or ""), type=str(msg.get("type") or ""), raw=msg)
    for u in msg.get("update-to") or []:
        t = str((u or {}).get("type") or "").lower()
        if any(x in t for x in RETRACT):
            rec.retraction = "retracted"
        elif any(x in t for x in CONCERN) and rec.retraction != "retracted":
            rec.retraction = "correction_or_concern"
    if rec.retraction == "unknown":
        rec.retraction = "none_found"
    return rec


def lookup(doi, net):
    j = net.get_json(BASE + urllib.parse.quote(str(doi or ""), safe="/"))
    if not isinstance(j, dict) or j.get("__status__") in (404, 410):
        return None
    msg = j.get("message")
    return to_record(msg) if isinstance(msg, dict) else None


def search(title, net, rows=5):
    j = net.get_json(BASE, params={"query.bibliographic": (title or "")[:300], "rows": rows,
                                   "select": "DOI,title,author,issued,container-title,volume,issue,page,type,update-to"})
    if not isinstance(j, dict):
        return []
    items = ((j.get("message") or {}).get("items") or [])
    return [to_record(m) for m in items if isinstance(m, dict)]
