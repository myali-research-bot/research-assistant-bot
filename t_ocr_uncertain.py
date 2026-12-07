# -*- coding: utf-8 -*-
"""What a customer is told when the OCR engine could not read the page (no network, no keys, no tesseract).

The bug this covers: the engine path built its document with a fixed kind="printed", whatever the page looked like, so
the handwriting warning in bot.py could never fire for an image read by the engine, and a page full of unreadable words
was presented as a clean printed read. A constant is not a measurement.

The fix is not to guess "probably handwriting" from a confidence score: a poor photo looks the same as handwriting to
this engine. The document now carries the kind the engine actually measured ("unclear" once a share of the words came
back unsure), and the note says what is known and names both causes.
"""
import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import ocr_engine, ocr_layout

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []
CHECKS = [0]
def check(ok, msg, info=""):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg + (("  <- " + str(info)[:300]) if info and not ok else ""))
    if not ok: FAILS.append(msg)


def engine_result(confs):
    """The shape ocr_engine.read returns, with one word per confidence given."""
    words = [{"level": 5, "block": 0, "par": 0, "line": i // 5, "word": i % 5,
              "left": 12 * (i % 5), "top": 22 * (i // 5), "width": 10, "height": 12,
              "conf": c, "text": "كلمة%d" % i} for i, c in enumerate(confs)]
    lines = ocr_engine._lines_of(words)
    return {"text": ocr_engine._text_of(lines), "lines": lines, "words": words, "langs": "ara+eng", "psm": 3}


CLEAN = [92.0] * 20
LOW = [5.0] * 8 + [92.0] * 12            # 40% of the words came back unsure
EDGE_OK = [5.0] * 2 + [92.0] * 18        # 10%, under the threshold
EDGE_BAD = [5.0] * 3 + [92.0] * 17       # 15%, at the threshold

# 1) a clean read is still reported as printed, with nothing to warn about
clean = ocr_engine.to_doc(engine_result(CLEAN))
check(clean["kind"] == "printed", "a page the engine read cleanly is printed", clean["kind"])
check(clean.get("unclear_ratio") == 0.0, "and its unsure share is zero", clean.get("unclear_ratio"))
check(ocr_layout.reading_notes(clean) == [], "and nothing is added to the message", ocr_layout.reading_notes(clean))

# 2) the defect itself: the kind is measured, not fixed
low = ocr_engine.to_doc(engine_result(LOW))
check(low["kind"] == "unclear", "a page the engine could not read is not called printed", low["kind"])
check(abs(float(low.get("unclear_ratio") or 0) - 0.4) < 0.01, "the unsure share is carried on the document",
      low.get("unclear_ratio"))
check(low["uncertain"] == 2, "the unreadable words are still marked on the page (two of the four lines carry [؟])",
      low["uncertain"])

# 3) the note says what is known, and never claims to know it was handwriting
notes = ocr_layout.reading_notes(low)
check(len(notes) == 1, "one note for an unreadable page", notes)
note = notes[0] if notes else ""
check("المحرك مش واثق في قراءتها" in note, "the note states the measurement, in Arabic", note)
check("نسبة الكلمات اللي مش مقروءة عالية" in note, "and names the measurement itself", note)
check("لو فيها خط يد أو التصوير وحش" in note, "and names both causes as possibilities", note)
check("ارفعها أوضح" in note, "and says what to do about it", note)
check("✍️" not in note and "غالبًا" not in note, "it does not claim the page is handwritten", note)

# 4) the threshold is a real boundary, not a vibe
ok_edge = ocr_engine.to_doc(engine_result(EDGE_OK))
bad_edge = ocr_engine.to_doc(engine_result(EDGE_BAD))
check(ok_edge["kind"] == "printed" and ocr_layout.reading_notes(ok_edge) == [],
      "just under the threshold: printed, no note", (ok_edge["kind"], ocr_layout.reading_notes(ok_edge)))
check(bad_edge["kind"] == "unclear" and len(ocr_layout.reading_notes(bad_edge)) == 1,
      "at the threshold: unclear, one note", (bad_edge["kind"], ocr_layout.reading_notes(bad_edge)))
check(ocr_engine.UNCLEAR_KIND == ocr_layout.READ_UNCLEAR_MIN,
      "the engine and the note use the same threshold", (ocr_engine.UNCLEAR_KIND, ocr_layout.READ_UNCLEAR_MIN))

# 5) the normaliser keeps the measured kind instead of coercing it back to printed
check(ocr_layout.parse_doc(low)["kind"] == "unclear", "parse_doc keeps an unclear page unclear",
      ocr_layout.parse_doc(low)["kind"])
check(ocr_layout.parse_doc(clean)["kind"] == "printed", "and keeps a printed page printed",
      ocr_layout.parse_doc(clean)["kind"])

# 6) the handwriting path is untouched: a page a model saw and marked as handwriting still gets its own note
hand = ocr_layout.parse_doc({"kind": "handwritten", "language": "ar", "border": False,
                             "blocks": [{"type": "paragraph", "text": "سطر مكتوب بالإيد", "handwritten": True}]})
check(hand and hand["kind"] == "handwritten", "a handwritten page from the vision path is still handwritten",
      hand and hand["kind"])
hand_notes = ocr_layout.reading_notes(hand)
check(len(hand_notes) == 1 and "✍️" in hand_notes[0], "and it still gets the handwriting note", hand_notes)

# 7) a multi-page document: unclear pages are never reported as "mixed", which reads as handwriting
def page(kind, ratio=0.0):
    d = ocr_layout.parse_doc(ocr_engine.to_doc(engine_result(LOW if kind == "unclear" else CLEAN)))
    d["kind"] = kind
    d["unclear_ratio"] = ratio
    return d

m_unclear = ocr_layout.merge_pages([page("unclear"), page("unclear")])
m_mixed = ocr_layout.merge_pages([page("printed"), page("unclear")])
m_hand = ocr_layout.merge_pages([page("printed"), page("handwritten")])
m_all_hand = ocr_layout.merge_pages([page("handwritten"), page("handwritten")])
m_printed = ocr_layout.merge_pages([page("printed"), page("printed")])
check(m_unclear["kind"] == "unclear", "a document of unclear pages is unclear, not mixed", m_unclear["kind"])
check(m_mixed["kind"] == "unclear", "printed plus unclear is unclear, not mixed", m_mixed["kind"])
check(m_hand["kind"] == "mixed", "printed plus handwritten is mixed", m_hand["kind"])
check(m_all_hand["kind"] == "handwritten", "all handwritten stays handwritten", m_all_hand["kind"])
check(m_printed["kind"] == "printed", "all printed stays printed", m_printed["kind"])
check(ocr_layout.reading_notes(m_mixed) and "✍️" not in ocr_layout.reading_notes(m_mixed)[0],
      "and the merged document does not get a handwriting note", ocr_layout.reading_notes(m_mixed))

# 8) no crash on a page with nothing usable
check(ocr_engine.to_doc({"words": [], "lines": [], "text": ""}) is None, "an empty page returns None, not a fake document")

# 9) the bot uses the notes and the constant is gone from the source
esrc = io.open(os.path.join(HERE, "ocr_engine.py"), encoding="utf-8").read()
bsrc = io.open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
check('"kind": "printed", "language": "mixed"' not in esrc, "to_doc no longer returns a fixed kind")
check("ocr_layout.reading_notes(doc)" in bsrc, "the OCR reply takes its notes from reading_notes")
check("فيه خط يد في المستند ده" not in bsrc, "and no longer carries its own copy of the handwriting note")

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
