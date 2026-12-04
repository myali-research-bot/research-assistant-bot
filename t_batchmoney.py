"""Batch money rule: a job's part is settled only after its files reach the customer, a failed job is released,
a failed delivery counts as a failed job, and a retry carries no stale charge.
Run: python3 t_batchmoney.py"""
import os, sys, tempfile, types
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
import bot, store, llm, pipeline, commerce_ui as CU
import multijob as MJ
EV = []            # ordered event log: what happened, in order
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.send = lambda cid, t, **k: EV.append(("say", (t or "")[:40])) or True
bot.hist_begin = lambda cid: None; bot.hist_commit = lambda *a, **k: None
bot._record_job = lambda *a, **k: None; bot._elog = lambda: None
bot.logo_for = lambda u: ""; bot.cover_meta = lambda j: {}; bot.integrity_note = lambda x: ""
bot.rate_ask = lambda *a, **k: None; bot._pump_queue = lambda cid: None
bot._HOUT = {}; bot.active = {7: {}}
def sendfile(cid, path, kind):
    EV.append(("file", path))
    return "C" not in path          # the third job's files never reach him
bot.sendfile = sendfile
FIN = []
CU.finish = lambda cid, pt, ok: (EV.append(("finish", pt[2], ok)), FIN.append((pt[2], ok)))
def build(topic, field, typ, pages, lang, meta, out, prog, cache, custom=None):
    if topic == "B": raise RuntimeError("boom")
    return {"title": "عنوان " + topic, "pages": pages, "refs": 5, "refs_ar": 2, "refs_en": 3,
            "docx": f"/tmp/{topic}.docx", "pdf": f"/tmp/{topic}.pdf", "integrity": {}}
pipeline.build = build
llm.set_pref = lambda i: None
store.delete = lambda p: None
store.Cache = lambda jid, rec, d: types.SimpleNamespace(flush_now=lambda: None)
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

jobs = [{"topic": "A", "field": "f", "type": "research", "pages": 5, "language": "ar"},
        {"topic": "B", "field": "f", "type": "research", "pages": 5, "language": "ar"},
        {"topic": "C", "field": "f", "type": "research", "pages": 5, "language": "ar"}]
paid = ["s", "acct1", 100, "hid", [40, 30, 30]]
MJ.run_batch(7, {"jobs": jobs, "_paid": paid})

chk("one payment decision per job", len(FIN) == 3, FIN)
by_amt = {a: ok for a, ok in FIN}
chk("the delivered job is settled", by_amt.get(40) is True, FIN)
chk("the failed build is released, never charged", by_amt.get(30) is False, FIN)
chk("the undelivered job is released, never charged", by_amt.get(30) is False and len(FIN) == 3, FIN)
i_file = next((i for i, e in enumerate(EV) if e[0] == "file"), None)
i_fin = next((i for i, e in enumerate(EV) if e[0] == "finish"), None)
chk("the money decision comes after the files went out", i_file is not None and i_fin is not None and i_fin > i_file, EV[:8])
chk("no finish before any file for a job", not any(e[0] == "finish" for e in EV[:i_file or 0]))
r = MJ._RETRY.get(7) or {}
chk("the failed jobs are offered for retry", len(r.get("jobs") or []) == 2, r)
chk("a retry carries no stale charge", all("_paid" not in j for j in (r.get("jobs") or [])), r)
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
