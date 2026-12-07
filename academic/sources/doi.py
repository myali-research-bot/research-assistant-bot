"""doi.org: is this DOI registered at all, which agency registered it, and where does it point."""
import urllib.parse

HANDLE = "https://doi.org/api/handles/"
RA = "https://doi.org/ra/"


def _q(doi):
    return urllib.parse.quote(str(doi or "").strip(), safe="/")


def registered(doi, net):
    """('ok' | 'not_found' | 'unknown', landing_url). A 404 or 410 here is a hard rejection (brief, R1)."""
    j = net.get_json(HANDLE + _q(doi))
    if not isinstance(j, dict):
        return "unknown", ""
    if j.get("__status__") in (404, 410):
        return "not_found", ""
    code = j.get("responseCode")
    if code == 100:
        return "not_found", ""
    if code == 1:
        url = ""
        for v in j.get("values") or []:
            if isinstance(v, dict) and v.get("type") == "URL":
                url = str(v.get("data", {}).get("value") or "")
        return "ok", url
    return "unknown", ""


def agency(doi, net):
    """'crossref' | 'datacite' | '' when unknown. The brief requires asking only the registering agency."""
    j = net.get_json(RA + _q(doi))
    if isinstance(j, list) and j:
        ra = str((j[0] or {}).get("RA") or "").strip().lower()
        if "crossref" in ra:
            return "crossref"
        if "datacite" in ra:
            return "datacite"
        return ra
    return ""
