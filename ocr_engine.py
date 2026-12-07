# -*- coding: utf-8 -*-
"""ocr_engine: read a photographed or scanned page with a real OCR engine (Tesseract), not a generative model.

Why: a generative vision model asked to "transcribe" fills an unreadable spot with a plausible word, which is where
the wrong words and the invented lines came from. Tesseract reads characters and reports a confidence per word, so a
word it cannot read is replaced by [؟] instead of being guessed.

Pure functions over the tesseract binary. Nothing here talks to the network.
  available()                      -> True when the engine is installed
  languages()                      -> the traineddata languages present, best first
  read(data)                       -> {"text","lines","words","langs","psm"} or None
  to_doc(result)                   -> doc dict in ocr_layout's schema (blocks / rows / tables), reading order kept
  containment(source, candidate)   -> 0..1, share of the candidate's words that really exist in the source text
"""
import os, re, shutil, subprocess, tempfile

UNC = "[؟]"
LOW_CONF = 30          # a word the engine is this unsure about is marked, never trusted
UNCLEAR_KIND = 0.15    # this share of unsure words is not a clean printed read, and the doc must not say it is
PSM = 3                # fully automatic page segmentation, no orientation/script detection (prep already deskewed)
_TIMEOUT = 180
_TOKEN = re.compile(r"[\w\u0600-\u06FF]+", re.UNICODE)


def available():
    return bool(shutil.which("tesseract"))


def languages():
    """Traineddata languages installed, Arabic and English first when both exist."""
    try:
        r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, timeout=30)
        got = [x.strip() for x in (r.stdout or b"").decode("utf-8", "ignore").splitlines()[1:] if x.strip()]
    except Exception:
        return []
    out = [x for x in ("ara", "eng") if x in got]
    return out or got


def _langs_arg(langs=None):
    have = languages()
    if not have: return "eng"
    want = [x for x in (langs or ("ara", "eng")) if x in have]
    return "+".join(want) if want else have[0]


def read(data, langs=None, psm=PSM, timeout=_TIMEOUT):
    """Run the engine on image bytes. Returns {"text","lines","words","langs","psm"} or None (never raises)."""
    if not data or not available(): return None
    d = None
    try:
        d = tempfile.mkdtemp(prefix="ocr_")
        src = os.path.join(d, "page.png")
        with open(src, "wb") as f: f.write(data)
        lg = _langs_arg(langs)
        r = subprocess.run(["tesseract", src, "stdout", "--psm", str(psm), "-l", lg, "tsv"],
                           capture_output=True, timeout=timeout)
        if r.returncode != 0: return None
        rows = _parse_tsv((r.stdout or b"").decode("utf-8", "ignore"))
        if not rows: return None
        lines = _lines_of(rows)
        text = _text_of(lines)
        if not text.strip(): return None
        return {"text": text, "lines": lines, "words": rows, "langs": lg, "psm": psm}
    except Exception:
        return None
    finally:
        try:
            if d: shutil.rmtree(d, ignore_errors=True)
        except Exception: pass


def _parse_tsv(tsv):
    """Tesseract TSV -> word rows, in the engine's own reading order (block, paragraph, line, word)."""
    out = []
    head = None
    for ln in (tsv or "").splitlines():
        c = ln.split("\t")
        if head is None:
            head = c; continue
        if len(c) < 12: continue
        try:
            w = {"level": int(c[0]), "block": int(c[2]), "par": int(c[3]), "line": int(c[4]), "word": int(c[5]),
                 "left": int(c[6]), "top": int(c[7]), "width": int(c[8]), "height": int(c[9]),
                 "conf": float(c[10]) if c[10] not in ("", "-1") else -1.0, "text": c[11]}
        except Exception:
            continue
        if w["level"] != 5 or not w["text"].strip(): continue
        out.append(w)
    out.sort(key=lambda w: (w["block"], w["par"], w["line"], w["word"]))
    return out


def _lines_of(words):
    """Group word rows into visual lines. A word the engine is unsure about is replaced by the unclear marker."""
    lines, cur, key = [], [], None
    for w in words:
        k = (w["block"], w["par"], w["line"])
        if key is not None and k != key:
            lines.append(cur); cur = []
        key = k
        t = w["text"].strip()
        if w["conf"] >= 0 and w["conf"] < LOW_CONF: t = UNC
        cur.append({"text": t, "conf": w["conf"], "left": w["left"], "top": w["top"],
                    "width": w["width"], "height": w["height"], "block": w["block"], "par": w["par"], "line": w["line"]})
    if cur: lines.append(cur)
    return [l for l in lines if any(x["text"] for x in l)]


def _text_of(lines):
    """Lines joined in reading order; a new block starts a new paragraph."""
    out, prev = [], None
    for l in lines:
        s = " ".join(x["text"] for x in l).strip()
        if not s: continue
        if prev is not None and l[0]["block"] != prev: out.append("")
        out.append(s); prev = l[0]["block"]
    return "\n".join(out).strip()


def _segments_of(line):
    """Split a visual line where the horizontal gap between two words is much wider than the usual gap (fields, columns).
    Works for a right-to-left line too: the gap is the empty space between the two boxes whichever side each one is on."""
    if len(line) < 2: return [line]
    gaps = [max(0, max(a["left"], b["left"]) - min(a["left"] + a["width"], b["left"] + b["width"]))
            for a, b in zip(line, line[1:])]
    pos = [g for g in gaps if g > 0]
    if not pos: return [line]
    big = max(18, 2.0 * min(pos))
    segs, cur = [], [line[0]]
    for g, w in zip(gaps, line[1:]):
        if g > big:
            segs.append(cur); cur = [w]
        else:
            cur.append(w)
    segs.append(cur)
    return segs


def to_doc(result):
    """Engine output -> a document the existing renderer understands (ocr_layout.parse_doc accepts this dict).
    Reading order is the engine's; a line with far-apart fields becomes one row of segments (right-most first for
    Arabic), and consecutive lines with the same number of fields become a table."""
    if not result: return None
    lines = result.get("lines") or []
    if not lines: return None
    width = max([x["left"] + x["width"] for l in lines for x in l] or [1])
    blocks = []
    rows_buf = []
    def flush_rows():
        nonlocal rows_buf
        if len(rows_buf) >= 2:
            blocks.append({"type": "table", "rows": [[s["text"] for s in r] for r in rows_buf]})
        elif rows_buf:
            for r in rows_buf:
                blocks.append({"type": "row", "segments": [{"text": s["text"], "kind": "text",
                                                            "align": s.get("align", "right")} for s in r]})
        rows_buf = []
    for l in lines:
        segs = _segments_of(l)
        if len(segs) > 1:
            row = []
            for s in segs:
                left = min(x["left"] for x in s); right = max(x["left"] + x["width"] for x in s)
                mid = (left + right) / 2.0
                align = "right" if mid > width * 0.62 else ("left" if mid < width * 0.38 else "center")
                row.append((left, {"text": " ".join(x["text"] for x in s).strip(), "align": align}))
            row.sort(key=lambda p: -p[0])          # reading order for Arabic: right-most field first
            rows_buf.append([s for _l, s in row])
            continue
        flush_rows()
        left = min(x["left"] for x in l); right = max(x["left"] + x["width"] for x in l)
        mid = (left + right) / 2.0
        align = "right" if mid > width * 0.62 else ("left" if mid < width * 0.38 else "center")
        txt = " ".join(x["text"] for x in l).strip()
        if not txt: continue
        uncertain = any(x["text"] == UNC for x in l)
        blocks.append({"type": "paragraph", "align": align, "text": txt, "uncertain": uncertain})
    flush_rows()
    uncertain = sum(1 for b in blocks for s in ([b.get("text") or ""] + [x for r in (b.get("rows") or []) for x in r] + [g.get("text", "") for g in (b.get("segments") or [])]) if UNC in s)
    # The kind is what the engine measured, never a constant: a page it could not read is not reported as a clean
    # printed page. It cannot tell handwriting from a bad photo, so it says "unclear" and lets the caller say why.
    words = result.get("words") or []
    bad = sum(1 for w in words if isinstance(w.get("conf"), (int, float)) and 0 <= w["conf"] < LOW_CONF)
    ratio = (bad / float(len(words))) if words else 0.0
    return {"kind": "unclear" if ratio >= UNCLEAR_KIND else "printed", "language": "mixed", "border": False,
            "uncertain": uncertain, "unclear_ratio": round(ratio, 3), "blocks": blocks}


def containment(source, candidate):
    """0..1: share of the candidate's words that also exist in the source text. A rewrite that introduces a word the
    engine never read scores below 1, which is how an invented word is caught."""
    a = set(w.lower() for w in _TOKEN.findall(source or ""))
    b = _TOKEN.findall(candidate or "")
    if not b: return 0.0
    if not a: return 0.0
    hit = sum(1 for w in b if w.lower() in a)
    return hit / float(len(b))
