"""The reference target is per kind and configurable, and a paper that falls short says so instead of padding.
Run: python3 t_refsmin.py"""
import os, sys, tempfile, types, json
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
HERE = os.path.dirname(os.path.abspath(__file__))
import store, pipeline, bot
db = {}
store.ON = True
store.get = lambda p, default=None: db.get(p, default)
store.put = lambda p, d: db.__setitem__(p, d) or True
store.delete = lambda p: db.pop(p, None)
FAILS = []
def chk(n, c, extra=""):
    print(("PASS " if c else "FAIL ") + n + ((" " + str(extra)) if extra and not c else ""))
    if not c: FAILS.append(n)

# 1. defaults per kind, with no config at all
chk("research default", pipeline.refs_minimum("research") == 5, pipeline.refs_minimum("research"))
chk("master default", pipeline.refs_minimum("master") == 8)
chk("phd default", pipeline.refs_minimum("phd") == 10)
chk("unknown kind falls back to the research target", pipeline.refs_minimum("other") == 5)

# 2. the owner can raise, lower or cap it in config
db["config/refs.json"] = {"min": {"phd": 14, "research": 3}, "cap": 30}
chk("config raises phd", pipeline.refs_minimum("phd") == 14)
chk("config lowers research", pipeline.refs_minimum("research") == 3)
db["config/refs.json"] = {"min": {"research": 5}, "per_5_pages": 2, "cap": 12}
chk("more pages ask for more references", pipeline.refs_minimum("research", 15) == 9, pipeline.refs_minimum("research", 15))
chk("the cap holds", pipeline.refs_minimum("research", 100) == 12)
db["config/refs.json"] = {"min": {"research": "bad"}, "per_5_pages": "bad", "cap": "bad"}
chk("a broken config falls back to the default, never to zero", pipeline.refs_minimum("research") == 5)

# 3. the sources floor uses the target instead of a hardcoded 5
src = open(os.path.join(HERE, "pipeline.py"), encoding="utf-8").read()
chk("the floor is the kind's target", "if len(fmt) < refs_min:" in src)
chk("no hardcoded floor of 5 left", "if len(fmt) < 5:" not in src)

# 4. the honest line: present when short, absent when not
chk("a short paper gets an honest line", "أقل من المطلوب" in bot._refs_note({"refs_short": 3}))
chk("no line when the target was met", bot._refs_note({"refs_short": 0}) == "")
chk("no line when the key is missing", bot._refs_note({}) == "")
chk("the line never promises invented references", "مش هزوّد مراجع مش متحقق منها" in bot._refs_note({"refs_short": 2}))

# 5. the delivery summary a user receives carries it
sent = []
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.send = lambda cid, t, **k: sent.append(t) or True
bot.hist_begin = lambda cid: None; bot.hist_commit = lambda *a, **k: None
bot._record_job = lambda *a, **k: None; bot._elog = lambda: None
bot.logo_for = lambda u: ""; bot.cover_meta = lambda j: {}; bot.rate_ask = lambda *a, **k: None
bot._pump_queue = lambda cid: None; bot._HOUT = {}; bot.active = {9: {}}
bot.sendfile = lambda cid, path, kind: True
import commerce_ui as CU, llm, multijob as MJ
CU.finish = lambda *a, **k: None
pipeline.build = lambda topic, field, typ, pages, lang, meta, out, prog, cache, custom=None: {
    "title": "عنوان", "pages": pages, "refs": 4, "refs_min": 8, "refs_short": 4, "refs_ar": 2, "refs_en": 2,
    "docx": "/tmp/a.docx", "pdf": "/tmp/a.pdf", "integrity": {}}
llm.set_pref = lambda i: None
store.delete = lambda p: None
store.Cache = lambda jid, rec, d: types.SimpleNamespace(flush_now=lambda: None)
jobs = [{"topic": "A", "field": "f", "type": "research", "pages": 5, "language": "ar"},
        {"topic": "B", "field": "f", "type": "research", "pages": 5, "language": "ar"}]
MJ.run_batch(9, {"jobs": jobs, "_paid": ["s", "acct", 50, "hid", [25, 25]]})
body = "\n".join(sent)
chk("the batch summary tells him the count fell short", "أقل من المطلوب" in body, body[:300])
print("FAILURES:", len(FAILS)); sys.exit(1 if FAILS else 0)
