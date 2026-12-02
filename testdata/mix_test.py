import os, sys, base64, subprocess, re, time, tempfile
sys.path.insert(0, ".")
import llm, tq
raw = base64.b64decode(open("testdata/mix.ogg.b64").read())
wd = tempfile.mkdtemp()
def stats(t):
    ar = len(re.findall("[\u0600-\u06FF]+", t)); la = len(re.findall("[A-Za-z]{2,}", t)); pg = len([p for p in t.split(chr(10)) if p.strip()])
    return "chars=%d arabic_words=%d latin_words=%d paragraphs=%d" % (len(t), ar, la, pg)
print("=== A) single short note (original ogg, strongest model first)", flush=True)
r = tq.make_parts(raw, "audio/ogg", wd); parts, tot = r
print("parts:", len(parts), "total_s:", round(tot, 1), "sent_as:", parts[0]["mime"], len(parts[0]["bytes"] or b""), "bytes", flush=True)
txt, fl, sc, m = tq.transcribe_part(llm, parts[0], "")
print(f"model={m} score={sc} flags={fl} {stats(txt or '')}\n{txt}\n", flush=True)
print("=== B) long recording: the same sample repeated 24x (~20 min) to exercise silence cuts + context + per-part checks", flush=True)
open(wd + "/in.ogg", "wb").write(raw)
subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-stream_loop", "23", "-i", wd + "/in.ogg", "-c:a", "libopus", wd + "/long.ogg"])
lraw = open(wd + "/long.ogg", "rb").read()
r = tq.make_parts(lraw, "audio/ogg", tempfile.mkdtemp())
parts, tot = r
print("parts:", len(parts), "total_min:", round(tot / 60, 1), [(round(p["start"]), round(p["end"])) for p in parts], flush=True)
ctx = ""
for i, p in enumerate(parts, 1):
    t, fl, sc, m = tq.transcribe_part(llm, p, ctx)
    print(f"--- part {i}: model={m} score={sc} flags={fl} {stats(t or '')}\n{(t or '')[:900]}\n", flush=True)
    ctx = (t or "")[-400:]
