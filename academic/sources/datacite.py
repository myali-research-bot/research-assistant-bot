"""DataCite: the registry record for DataCite DOIs (Zenodo, theses, many university repositories)."""
import urllib.parse

from ..models import Record

BASE = "https://api.datacite.org/dois/"


def to_record(d):
    d = d or {}
    attrs = d.get("attributes") or {}
    authors = []
    for c in attrs.get("creators") or []:
        if not isinstance(c, dict):
            continue
        fam = (c.get("familyName") or "").strip()
        giv = (c.get("givenName") or "").strip()
        nm = (c.get("name") or "").strip()
        authors.append((fam + ", " + giv).strip(", ") if fam else nm)
    titles = attrs.get("titles") or []
    title = ((titles[0] or {}).get("title") if titles else "") or ""
    year = 0
    for k in ("publicationYear", "created"):
        try:
            year = int(str(attrs.get(k) or "")[:4])
            if year:
                break
        except Exception:
            pass
    return Record(source="datacite", doi=(attrs.get("doi") or "").lower(), title=title.strip(),
                  authors=[x for x in authors if x], year=year,
                  venue=((attrs.get("publisher") if isinstance(attrs.get("publisher"), str) else "") or "").strip(),
                  type=str(attrs.get("types", {}).get("resourceTypeGeneral") or ""), raw=attrs,
                  retraction="none_found")


def lookup(doi, net):
    j = net.get_json(BASE + urllib.parse.quote(str(doi or ""), safe="/"))
    if not isinstance(j, dict) or j.get("__status__") in (404, 410):
        return None
    d = j.get("data")
    return to_record(d) if isinstance(d, dict) else None
