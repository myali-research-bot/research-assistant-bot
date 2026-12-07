"""t_firstpage: routing a request from a long PDF reads page one; anything else keeps the whole file.
If page one does not settle the type, the call is re-asked once with the whole file."""
import os, sys
os.environ.setdefault("TELEGRAM_TOKEN", "x"); os.environ.setdefault("NO_SELF_UPDATE", "1")
os.environ.setdefault("GEMINI_API_KEY", "x")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fitz, pipeline, llm
fails = []

def pdf(pages):
    d = fitz.open()
    for i in range(pages):
        p = d.new_page(); p.insert_text((72, 100), ("Page %d " % (i + 1)) + "lorem ipsum dolor sit amet " * 40)
    return d.tobytes()

calls = []
ANSWER = {"type": "research", "topic": "t"}
def spy(prompt, system=None, json_mode=False, media=None, temperature=0.6, timeout=60, budget=None, fc=False, pages=None, tag=None):
    calls.append(media); return ANSWER
llm.ask = spy

six, five = pdf(6), pdf(5)

try:
    pipeline.classify("", media=("application/pdf", six), light=True)
except TypeError as ex:
    print("t_firstpage: FAIL\n  - routing cannot ask for page one only:", ex); sys.exit(1)
if not calls or calls[-1][0] != "image/png": fails.append(f"1: a 6-page PDF was not read from page one: {calls[-1][0] if calls else None!r}")
elif len(calls) != 1: fails.append(f"1: one routing call expected, saw {len(calls)}")

calls.clear(); ANSWER = {}
r = pipeline.classify("", media=("application/pdf", six), light=True)
if len(calls) != 2: fails.append(f"2: an unsure answer must be re-asked once with the whole file, saw {len(calls)} call(s)")
else:
    if calls[0][0] != "image/png": fails.append(f"2: first try was not page one: {calls[0][0]!r}")
    if calls[1][0] != "application/pdf" or len(calls[1][1]) != len(six): fails.append("2: the retry did not send the whole file")
if r != {}: fails.append(f"2: the retry answer was not the one returned: {r!r}")

calls.clear(); ANSWER = {"type": "research", "topic": "t"}
pipeline.classify("", media=("application/pdf", five), light=True)
if len(calls) != 1 or calls[0][0] != "application/pdf": fails.append("3: a five-page file must not be reduced")

calls.clear(); pipeline.classify("", media=("application/pdf", six))
if len(calls) != 1 or calls[0][0] != "application/pdf" or len(calls[0][1]) != len(six): fails.append("4: the extraction path no longer receives the whole file")

calls.clear(); pipeline.classify("", media=("audio/ogg", b"OggS" + b"0" * 500), light=True)
if len(calls) != 1 or calls[0][0] != "audio/ogg": fails.append("5: audio was touched; only PDFs over five pages may be reduced")

print("t_firstpage:", "PASS" if not fails else "FAIL")
for f in fails: print("  -", f)
sys.exit(0 if not fails else 1)
