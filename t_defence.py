"""t_defence: items 13 and 14 - a questions sheet and a defence deck from the customer's own text,
never inventing content, never charging for a failure."""
import os, sys, tempfile
os.environ.setdefault("TELEGRAM_TOKEN", "x"); os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.setdefault("GEMINI_API_KEY", "x")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    import defence
except Exception as ex:
    print("t_defence: FAIL\n  - no defence module:", ex); sys.exit(1)
import llm
fails = []
wd = tempfile.mkdtemp()

DOC = {"title": "أثر الذكاء الاصطناعي على جودة التعليم الجامعي",
       "intro": "", "sections": [("المقدمة", "نص المقدمة. " * 40), ("المنهجية", "نص المنهجية. " * 40)], "conclusion": "", "refs": [], "meta": {}}

QS = [{"q": "لماذا اخترت هذا المنهج دون غيره؟", "why": "يختبر تبرير المنهج", "a": "لأن العينة محدودة ومتاحة."},
      {"q": "كيف تحققت من صدق الأداة؟", "why": "يختبر الصدق والثبات", "a": "بعرضها على محكمين وحساب الثبات."}]
def stub(prompt="", *a, **k):
    """Answers the questions call with JSON questions, and every other call (slide bullets) with plain points."""
    return {"qs": QS} if "أسئلة مناقشة" in str(prompt) else "نقطة أولى\nنقطة ثانية\nنقطة ثالثة\nنقطة رابعة"
llm.ask = stub

res = defence.questions(DOC, wd)
files = res.get("files") or []
if not files: fails.append("1: no questions file produced")
else:
    path = files[0]["path"]
    if not os.path.exists(path) or os.path.getsize(path) < 5000: fails.append(f"1: file missing or empty: {path}")
    from docx import Document
    txt = "\n".join(p.text for p in Document(path).paragraphs)
    if "لماذا اخترت هذا المنهج" not in txt: fails.append("1: the question text is not in the file")
    items = defence._read_items(path)
    if len(items) < 2: fails.append(f"1: could not read the questions back out: {len(items)}")
    elif items[0]["a"] != "لأن العينة محدودة ومتاحة.": fails.append(f"1: answer points lost: {items[0]['a']!r}")

def boom(*a, **k): raise llm.LLMError("quota")
llm.ask = boom
r2 = defence.questions(DOC, wd)
if r2.get("files"): fails.append("2: a failed model call still produced a file (the customer would be charged)")
if not (r2.get("text") or "").strip(): fails.append("2: no honest message on failure")

r3 = defence.questions({"title": "x", "sections": [("a", "")], "intro": "", "conclusion": "", "refs": [], "meta": {}}, wd)
if r3.get("files"): fails.append("3: an empty document produced a file")

llm.ask = stub
r4 = defence.deck(DOC, wd)
f4 = r4.get("files") or []
if not f4: fails.append("4: the defence deck produced no file")
elif not any(str(f.get("path", "")).lower().endswith(".pptx") for f in f4): fails.append(f"4: no pptx in the deck output: {[f.get('path') for f in f4]}")

print("t_defence:", "PASS" if not fails else "FAIL")
for f in fails: print("  -", f)
sys.exit(0 if not fails else 1)
