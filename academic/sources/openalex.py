"""OpenAlex: independent corroboration by DOI, and its own retraction flag."""
import urllib.parse

from ..models import Record

BASE = "https://api.openalex.org/works/https://doi.org/"


def to_record(w):
    w = w or {}
    authors = []
    for a in w.get("authorships") or []:
        nm = ((a or {}).get("author") or {}).get("display_name") or ""
        if nm:
            authors.append(nm)
    venue = ""
    try:
        venue = (((w.get("primary_location") or {}).get("source") or {}).get("display_name") or "")
    except Exception:
        pass
    return Record(source="openalex", doi=str(w.get("doi") or "").replace("https://doi.org/", "").lower(),
                  title=str(w.get("title") or w.get("display_name") or "").strip(), authors=authors,
                  year=int(w.get("publication_year") or 0), venue=venue, type=str(w.get("type") or ""),
                  retraction=("retracted" if w.get("is_retracted") else "none_found"), raw=w)


def lookup(doi, net):
    j = net.get_json(BASE + urllib.parse.quote(str(doi or ""), safe="/"))
    if not isinstance(j, dict) or j.get("__status__") in (404, 410):
        return None
    if not (j.get("id") or j.get("doi")):
        return None
    return to_record(j)
