"""Per-university document templates.

Nothing here guesses a university's rules. A template is a small record entered once
by the owner (page margins, body font size, line spacing, and extra lines printed on
the cover); a university with no record gets the built-in defaults, which are exactly
the values the builder already shipped with, so a missing template changes nothing.
"""
import re
import store
try:
    from unitpl_builtin import BUILTIN
except Exception:   # a checkout without the data file still works: every university gets the defaults
    BUILTIN = {}

DEFAULT = {"margin_cm": 2.54, "size": 14, "spacing": 1.5, "cover_lines": []}
LIMITS = {"margin_cm": (1.5, 4.0), "size": (10, 20), "spacing": (1.0, 2.5)}
INDEX = "uni/index.json"


def slug(name):
    """Stable storage key: diacritics and tatweel dropped, alef/ta-marbuta/ya unified, spaces to dashes."""
    s = re.sub(r"[\u0640\u064B-\u0652]", "", str(name or ""))
    s = re.sub(r"[أإآ]", "ا", s).replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"[^\w\u0621-\u064a]+", "-", s).strip("-").lower()
    return s[:60]


def _path(name):
    return "uni/%s.json" % slug(name)


def _num(v, key):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    lo, hi = LIMITS[key]
    return round(v, 2) if lo <= v <= hi else None


def clean(raw):
    """Accept anything (missing, malformed, out-of-range) and return a template that is safe to build with."""
    out = dict(DEFAULT)
    if not isinstance(raw, dict):
        return out
    for k in ("margin_cm", "size", "spacing"):
        v = _num(raw.get(k), k)
        if v is not None:
            out[k] = int(v) if k == "size" else v
    cl = raw.get("cover_lines")
    if isinstance(cl, list):
        out["cover_lines"] = [str(x).strip()[:120] for x in cl if str(x).strip()][:4]
    # provenance: what this template knows, what it does not, and where the known values came from
    src = raw.get("source")
    if isinstance(src, str) and src.strip(): out["source"] = [src.strip()[:300]]
    elif isinstance(src, list): out["source"] = [str(x).strip()[:300] for x in src if str(x).strip()][:6]
    for k in ("verified", "unverified"):
        v = raw.get(k)
        if isinstance(v, list): out[k] = [str(x).strip()[:40] for x in v if str(x).strip()][:12]
    for k in ("notes", "name"):
        v = raw.get(k)
        if isinstance(v, str) and v.strip(): out[k] = v.strip()[:800]
    so = raw.get("section_order")
    if isinstance(so, list): out["section_order"] = [str(x).strip()[:60] for x in so if str(x).strip()][:20]
    hs = raw.get("heading_sizes")
    if isinstance(hs, dict):
        out["heading_sizes"] = {str(k)[:20]: int(v) for k, v in hs.items() if isinstance(v, (int, float)) and 6 <= int(v) <= 40}
    cs = raw.get("cover_size_cm")
    if isinstance(cs, list) and len(cs) == 2:
        try: out["cover_size_cm"] = [round(float(cs[0]), 1), round(float(cs[1]), 1)]
        except (TypeError, ValueError): pass
    rr = raw.get("registration_requirements")
    if isinstance(rr, list): out["registration_requirements"] = [str(x).strip()[:200] for x in rr if str(x).strip()][:10]
    return out


def get(university):
    """The template for a university name; the defaults when there is none (or storage is off)."""
    if not slug(university):
        return dict(DEFAULT)
    raw = None
    if getattr(store, "ON", False):
        try:
            raw = store.get(_path(university))
        except Exception:
            raw = None
    if not isinstance(raw, dict) or not raw:
        raw = BUILTIN.get(str(university).strip()) or next(
            (v for k, v in BUILTIN.items() if slug(k) == slug(university)), None)
    return clean(raw)


def save(university, data):
    """Store a template. Values outside the allowed range fall back to the default instead of failing the save."""
    if not slug(university):
        raise ValueError("university name required")
    if not getattr(store, "ON", False):
        raise RuntimeError("storage is off")
    t = clean(data)
    store.put(_path(university), t)
    name = str(university).strip()
    idx = list_saved()
    if name not in idx:
        store.put(INDEX, (idx + [name])[-200:])
    return t


def list_saved():
    if not getattr(store, "ON", False):
        return []
    try:
        idx = store.get(INDEX) or []
    except Exception:
        return []
    return [str(x) for x in idx] if isinstance(idx, list) else []


def describe(university):
    t = get(university)
    extra = " / ".join(t["cover_lines"]) or "لا شيء"
    out = "هوامش %.2f سم، حجم الخط %d، تباعد الأسطر %.2f، أسطر الغلاف الإضافية: %s" % (
        t["margin_cm"], t["size"], t["spacing"], extra)
    if t.get("verified"): out += "\nمتحقق: " + "، ".join(t["verified"])
    if t.get("unverified"): out += "\nغير متحقق (على القيم الافتراضية): " + "، ".join(t["unverified"])
    if t.get("notes"): out += "\n" + t["notes"]
    if t.get("source"): out += "\nالمصدر: " + " ، ".join(t["source"])
    return out
