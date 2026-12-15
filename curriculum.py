"""Official course curricula, read from the repository tree.

The data is official (a university's bylaw), so it changes only through a reviewed commit and
never through the runtime store: `academic/curriculum/index.json` lists the programs, and each
program is one file at `academic/curriculum/<university>/<faculty>/<program>.json`.

Nothing here guesses and nothing here writes. A row that cannot prove itself — no code, no hours,
no page, no source URL — is dropped from the answer and reported by `problems()`, so a bad row
shows up in the data test instead of reaching a student.
"""
import json
import os

from unitpl import slug

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "academic", "curriculum")
INDEX = os.path.join(DATA, "index.json")

INDEX_FIELDS = ("university", "faculty", "program", "file")
DOC_FIELDS = ("university", "faculty", "program", "source_url", "verified_at")
ROW_FIELDS = ("code", "name_ar", "level", "semester", "total_hours", "page", "source_url")
SEMESTERS = (1, 2, "صيفي")


def _text(v, limit=200):
    s = str(v).strip() if v is not None else ""
    return s[:limit]


def _int(v, lo, hi):
    try:
        n = int(float(v))
    except (TypeError, ValueError):
        return None
    return n if lo <= n <= hi else None


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _program_path(entry):
    return os.path.join(DATA, str(entry.get("file") or ""))


def index():
    """The programs on file. A missing or malformed index is an empty list, never an exception."""
    raw = _read(INDEX)
    out = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        entry = {k: _text(item.get(k)) for k in INDEX_FIELDS}
        if not all(entry.values()):
            continue
        for k in ("source_url", "verified_at", "bylaw", "note"):
            v = _text(item.get(k), 400)
            if v:
                entry[k] = v
        out.append(entry)
    return out


def programs(university=None, faculty=None):
    """Index entries, optionally narrowed by university and faculty name (any spelling the slug folds)."""
    out = index()
    if university:
        want = slug(university)
        out = [e for e in out if slug(e["university"]) == want]
    if faculty:
        want = slug(faculty)
        out = [e for e in out if slug(e["faculty"]) == want]
    return out


def find(university, faculty, program):
    """The index entry for one program, or None."""
    for e in programs(university, faculty):
        if slug(e["program"]) == slug(program):
            return e
    return None


def load(university, faculty, program):
    """The whole program document (header + every row), or None when it is not on file."""
    entry = find(university, faculty, program)
    if not entry:
        return None
    doc = _read(_program_path(entry))
    return doc if isinstance(doc, dict) else None


def clean_row(raw):
    """One course row that is safe to show, or None when it cannot prove itself."""
    if not isinstance(raw, dict):
        return None
    row = {
        "code": _text(raw.get("code"), 30),
        "name_ar": _text(raw.get("name_ar"), 200),
        "level": _int(raw.get("level"), 1, 8),
        "semester": raw.get("semester") if raw.get("semester") in SEMESTERS else _int(raw.get("semester"), 1, 2),
        "total_hours": _int(raw.get("total_hours"), 1, 60),
        "page": _int(raw.get("page"), 1, 2000),
        "source_url": _text(raw.get("source_url"), 400),
    }
    if not all(row[k] not in (None, "") for k in ROW_FIELDS):
        return None
    for k in ("type", "note"):
        v = _text(raw.get(k))
        if v:
            row[k] = v
    for k in ("theory_hours", "practical_hours"):
        n = _int(raw.get(k), 0, 60)
        if n is not None:
            row[k] = n
    # hours that contradict themselves are not shown at all: the row cannot prove its own number
    if "theory_hours" in row and "practical_hours" in row and row["theory_hours"] + row["practical_hours"] != row["total_hours"]:
        return None
    return row


def courses(university, faculty, program, level=None, semester=None):
    """Every row of one program, optionally one level and/or one semester. Empty when nothing is on file."""
    doc = load(university, faculty, program)
    if not doc or not isinstance(doc.get("courses"), list):
        return []
    out = []
    for raw in doc["courses"]:
        row = clean_row(raw)
        if row is None:
            continue
        if level is not None and row["level"] != _int(level, 1, 8):
            continue
        if semester is not None and str(row["semester"]) != str(semester):
            continue
        out.append(row)
    return out


def levels(university, faculty, program):
    """The levels this program actually has rows for, ascending."""
    return sorted({r["level"] for r in courses(university, faculty, program)})


def lookup(code, university=None, faculty=None, program=None):
    """Find a course by code across the programs on file (or inside one program)."""
    want = _text(code, 30).upper()
    if not want:
        return None
    for entry in programs(university, faculty):
        if program and slug(entry["program"]) != slug(program):
            continue
        for row in courses(entry["university"], entry["faculty"], entry["program"]):
            if row["code"].upper() == want:
                return dict(row, university=entry["university"], faculty=entry["faculty"],
                            program=entry["program"])
    return None


def validate_program(doc, entry=None):
    """Every reason this program document cannot be trusted, as short strings. Empty means it is clean."""
    out = []
    if not isinstance(doc, dict):
        return ["الملف مش JSON صالح"]
    for k in DOC_FIELDS:
        if not _text(doc.get(k)):
            out.append("ناقص في رأس الملف: %s" % k)
    rows = doc.get("courses")
    if not isinstance(rows, list) or not rows:
        out.append("مفيش أي مادة في الملف")
        return out
    if entry:
        for k in ("university", "faculty", "program"):
            if _text(doc.get(k)) and slug(doc.get(k)) != slug(entry.get(k)):
                out.append("%s في الملف مش مطابق للفهرس: %s != %s" % (k, doc.get(k), entry.get(k)))
    seen = {}
    for i, raw in enumerate(rows):
        where = "صف %d" % (i + 1)
        if not isinstance(raw, dict):
            out.append(where + ": مش كائن JSON")
            continue
        code = _text(raw.get("code"), 30).upper()
        if code:
            where = "صف %d (%s)" % (i + 1, code)
        for k in ROW_FIELDS:
            if k == "level":
                if _int(raw.get("level"), 1, 8) is None:
                    out.append(where + ": ناقص level أو مش رقم صالح")
                continue
            v = raw.get(k)
            if isinstance(v, str):
                v = v.strip()
            if v in (None, ""):
                out.append(where + ": ناقص %s" % k)
        if raw.get("semester") is not None and raw.get("semester") not in SEMESTERS:
            out.append(where + ": semester لازم 1 أو 2 أو صيفي")
        total = _int(raw.get("total_hours"), 1, 60)
        if total is None and raw.get("total_hours") not in (None, ""):
            out.append(where + ": total_hours مش رقم صالح")
        th, ph = _int(raw.get("theory_hours"), 0, 60), _int(raw.get("practical_hours"), 0, 60)
        if total and th is not None and ph is not None and th + ph != total:
            out.append(where + ": الساعات %d+%d != %d" % (th, ph, total))
        if raw.get("page") is not None and _int(raw.get("page"), 1, 2000) is None:
            out.append(where + ": page مش رقم صفحة صالح")
        if code:
            if code in seen:
                out.append(where + ": كود مكرر (شوف صف %d)" % seen[code])
            else:
                seen[code] = i + 1
    return out


def problems():
    """Every problem in the whole tree, as (program, problem) pairs. Empty means the data is clean."""
    out = []
    for entry in index():
        path = _program_path(entry)
        if not os.path.isfile(path):
            out.append((entry["program"], "الملف المذكور في الفهرس مش موجود: %s" % entry["file"]))
            continue
        for p in validate_program(_read(path), entry):
            out.append((entry["program"], p))
    return out


def summary(university, faculty, program):
    """One owner-facing line: what is on file for this program, and what it is based on."""
    entry = find(university, faculty, program)
    if not entry:
        return "مفيش مقررات محفوظة للبرنامج ده (%s - %s - %s)." % (university, faculty, program)
    rows = courses(entry["university"], entry["faculty"], entry["program"])
    if not rows:
        return "البرنامج متسجل بس مفيش صفوف صالحة فيه."
    per_level = {}
    for r in rows:
        per_level.setdefault(r["level"], set()).add(r["semester"])
    parts = ["الفرقة %d: %d مادة" % (lv, sum(1 for r in rows if r["level"] == lv)) for lv in sorted(per_level)]
    out = "%s - %s: %d مادة (%s)" % (entry["program"], entry["faculty"], len(rows), "، ".join(parts))
    if entry.get("source_url"):
        out += "\nالمصدر: " + entry["source_url"]
    if entry.get("verified_at"):
        out += "\nاتحفظت في: " + entry["verified_at"]
    return out
