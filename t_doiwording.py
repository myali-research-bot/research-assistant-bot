"""The delivery summary must claim only what the code actually verified about references.
Run: python3 t_doiwording.py"""
import os, sys, tempfile, types
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

# 1. no user-facing text claims a DOI was opened when the code tolerates an unreachable doi.org
for f in ("bot.py", "multijob.py"):
    s = open(os.path.join(HERE, f), encoding="utf-8").read()
    chk(f + ": does not claim every DOI was opened", "كل DOI اتفتح" not in s)
    chk(f + ": says what was actually checked", "اتطابق رقم DOI وعنوانه ومؤلفينه مع سجل Crossref" in s)

# 2. behaviourally: the batch summary a user receives carries the honest sentence
import bot, store, llm, pipeline, commerce_ui as CU, multijob as MJ
sent = []
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.send = lambda cid, t, **k: sent.append(t) or True
bot.hist_begin = lambda cid: None; bot.hist_commit = lambda *a, **k: None
bot._record_job = lambda *a, **k: None; bot._elog = lambda: None
bot.logo_for = lambda u: ""; bot.cover_meta = lambda j: {}; bot.integrity_note = lambda x: ""
bot.rate_ask = lambda *a, **k: None; bot._pump_queue = lambda cid: None
bot._HOUT = {}; bot.active = {8: {}}
bot.sendfile = lambda cid, path, kind: True
CU.finish = lambda *a, **k: None
pipeline.build = lambda topic, field, typ, pages, lang, meta, out, prog, cache, custom=None: {
    "title": "عنوان", "pages": pages, "refs": 6, "refs_ar": 2, "refs_en": 4,
    "docx": "/tmp/a.docx", "pdf": "/tmp/a.pdf", "integrity": {}}
llm.set_pref = lambda i: None
store.delete = lambda p: None
store.Cache = lambda jid, rec, d: types.SimpleNamespace(flush_now=lambda: None)
jobs = [{"topic": "A", "field": "f", "type": "research", "pages": 5, "language": "ar"},
        {"topic": "B", "field": "f", "type": "research", "pages": 5, "language": "ar"}]
MJ.run_batch(8, {"jobs": jobs, "_paid": ["s", "acct", 50, "hid", [25, 25]]})
body = "\n".join(sent)
chk("the batch summary tells the user what was checked", "سجل Crossref" in body, body[:200])
chk("the batch summary does not overstate", "كل DOI اتفتح" not in body)
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
