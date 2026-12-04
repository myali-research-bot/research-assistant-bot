"""What the supervisor corrects, remembered and applied to later jobs.

No model is used to learn, so it costs nothing: his own words are stored as he wrote them, duplicates are
counted instead of repeated, and the most repeated ones are added to the writing instruction of later
documents. He can read the list, delete one, or wipe it at any time.
"""
import time
import store

PATH = "learn/rules.json"
MAX_RULES = 40      # stored
IN_PROMPT = 8       # used in one document
BLOCK_MAX = 1200    # characters added to the instruction, never more


def _norm(t):
    return " ".join(str(t or "").split()).strip()


def _on():
    return bool(getattr(store, "ON", False))


def _load():
    if not _on():
        return []
    try:
        d = store.get(PATH)
    except Exception:
        return []
    r = d.get("rules") if isinstance(d, dict) else None
    return [x for x in r if isinstance(x, dict) and _norm(x.get("t"))] if isinstance(r, list) else []


def _save(rules):
    store.put(PATH, {"rules": rules[-MAX_RULES:]})


def add(text, kind=""):
    """Remember one correction. The same correction twice is stored once with a higher count."""
    t = _norm(text)[:400]
    if len(t) < 4 or not _on():
        return False
    rules = _load()
    key = t.lower()
    for x in rules:
        if _norm(x.get("t")).lower() == key:
            x["n"] = int(x.get("n") or 1) + 1
            x["ts"] = time.time()
            _save(rules)
            return True
    rules.append({"t": t, "kind": str(kind or ""), "n": 1, "ts": time.time()})
    _save(rules)
    return True


def rules():
    return _load()


def remove(index):
    """Delete the rule at this position in the list he sees (1-based)."""
    rules = _load()
    try:
        i = int(index) - 1
    except (TypeError, ValueError):
        return False
    if i < 0 or i >= len(rules):
        return False
    rules.pop(i)
    _save(rules)
    return True


def clear():
    if not _on():
        return False
    store.put(PATH, {"rules": []})
    return True


def prompt_block(lang="ar"):
    """The block added to the writing instruction, or '' when there is nothing to add."""
    rs = sorted(_load(), key=lambda x: (-int(x.get("n") or 1), -(x.get("ts") or 0)))
    if not rs:
        return ""
    head = ("The supervisor corrected these before; follow them exactly:" if lang == "en"
            else "ملاحظات الأستاذ المشرف من طلبات سابقة (التزم بها حرفيًا):")
    out = [head]
    total = len(head)
    for x in rs[:IN_PROMPT]:
        line = "- " + _norm(x.get("t"))
        if total + len(line) > BLOCK_MAX:
            break
        out.append(line)
        total += len(line) + 1
    return "\n".join(out) if len(out) > 1 else ""


def list_text():
    """What he reads back: numbered, most repeated first."""
    rs = sorted(_load(), key=lambda x: (-int(x.get("n") or 1), -(x.get("ts") or 0)))
    if not rs:
        return "مفيش ملاحظات محفوظة لسه. أي تصحيح تكتبه بيتحفظ ويتطبق على الطلبات الجاية."
    lines = ["📝 ملاحظات محفوظة من تصحيحاتك (بتتطبق على الطلبات الجاية):", ""]
    for i, x in enumerate(rs[:20], 1):
        lines.append(f"{i}. {_norm(x.get('t'))}" + (f"  (×{int(x.get('n') or 1)})" if int(x.get("n") or 1) > 1 else ""))
    lines += ["", "تحذف واحدة بـ: /learn del رقم"]
    return "\n".join(lines)
