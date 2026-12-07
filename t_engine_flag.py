# -*- coding: utf-8 -*-
"""The store's switch, the allowlist, and the two writers behind the same door.

The switch is a file in the private store, read once per request and never held across requests; the copy of that file
in this repository is the closed default and is never read. Every way of failing to read the store leaves the engine
off. The caller then calls one function or the other with the same arguments, and both return the same shape, so the
job never learns which writer answered it.
"""
import ast, io, json, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from academic import flag

FAIL, N = [], [0]


def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c:
        FAIL.append(n)


ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_FLAG = io.open(os.path.join(ROOT, "academic", "flag.py"), encoding="utf-8").read()


def R(text):
    """A reader that answers with this stored document, the way store.get answers with the parsed file."""
    return lambda path: (json.loads(text) if text is not None else None)


def RAISE(exc):
    def reader(path):
        raise exc
    return reader


GOOD_ON = json.dumps({"production_engine": {"enabled": True, "version": 1}})
GOOD_OFF = json.dumps({"production_engine": {"enabled": False, "version": 1}})

# ---------------------------------------------------------------- the switch itself
ok(flag.engine_enabled({}, reader=R(GOOD_ON)) is True, "a stored true turns the engine on")
ok(flag.engine_enabled({}, reader=R(GOOD_OFF)) is False, "a stored false leaves it off")

ok(flag.engine_enabled({}, reader=R(None)) is False, "a store with no engine block leaves it off, with no exception")
ok(flag.engine_enabled({}, reader=R("[1, 2, 3]")) is False, "a stored block that is not an object leaves it off")
ok(flag.engine_enabled({}, reader=R(json.dumps({"other": {"enabled": True}}))) is False,
   "an object without the engine's key leaves it off")
ok(flag.engine_enabled({}, reader=R(json.dumps({"production_engine": True}))) is False,
   "a key that is not an object leaves it off")
for bad in ("1", "0", '"yes"', "null", "[]"):
    ok(flag.engine_enabled({}, reader=R(json.dumps({"production_engine": {"enabled": json.loads(bad)}}))) is False,
       "a value that is not a boolean (%s) leaves it off" % bad)
ok(flag.engine_enabled({}, reader=RAISE(RuntimeError("store down"))) is False,
   "a store read that raises leaves it off, with no exception")

# ---------------------------------------------------------------- the repository file is not the switch
ok("io.open" not in SRC_FLAG and "open(" not in SRC_FLAG, "the switch module never opens a file in this repository")
ok("STORE_PATH" in SRC_FLAG and "store.get" in SRC_FLAG, "it reads the private store, through store.get")
ok(flag.engine_enabled() is False, "with the store not configured the engine stays off")
ok(flag.enabled_for(1) is False, "for every chat, and for a caller with no chat at all")

# ---------------------------------------------------------------- once per request, never across requests
calls = []


def reader_seq(*answers):
    """A reader that answers with these documents in order, and with nothing once they run out."""
    box = list(answers)

    def r(path):
        calls.append(path)
        return box.pop(0) if box else None
    return r


rs = reader_seq(json.loads(GOOD_ON), None)
scope = {}
ok(flag.engine_enabled(scope, reader=rs) is True, "the first call in a request reads the store")
ok(flag.engine_enabled(scope, reader=rs) is True, "the same request reuses the value it already read")
ok(len(calls) == 1, "the store was asked exactly once for that request", calls)
ok(flag.engine_enabled({}, reader=rs) is False, "the next request reads again, and sees nothing stored", calls)

# ---------------------------------------------------------------- which function the job calls
class Build:
    def __init__(self, name):
        self.name, self.calls = name, 0

    def __call__(self, *a, **k):
        self.calls += 1
        return {"ran": self.name}


OLD, ENGINE = Build("old"), Build("engine")
pick_off = flag.pick(OLD, ENGINE, 1, {}, reader=R(GOOD_OFF))
pick_on = flag.pick(OLD, ENGINE, 1, {}, reader=R(GOOD_ON))
ok(pick_off is OLD, "with the switch off the job calls the old writer")
ok(pick_on is ENGINE, "with the switch on the job calls the engine's writer")
pick_off("t")
ok(OLD.calls == 1 and ENGINE.calls == 0, "and the engine is never called on the off path", (OLD.calls, ENGINE.calls))
pick_on("t")
ok(ENGINE.calls == 1 and OLD.calls == 1, "and the old writer is never called on the on path", (OLD.calls, ENGINE.calls))

# ---------------------------------------------------------------- the allowlist
ON_111 = json.dumps({"production_engine": {"enabled": True, "chats": [111]}})
ON_NONE = json.dumps({"production_engine": {"enabled": True, "chats": []}})
ON_MISSING = json.dumps({"production_engine": {"enabled": True}})
OFF_LIST = json.dumps({"production_engine": {"enabled": False, "chats": [111]}})
BAD_CHATS = [json.dumps({"production_engine": {"enabled": True, "chats": "111"}}),
             json.dumps({"production_engine": {"enabled": True, "chats": [111, "222"]}}),
             json.dumps({"production_engine": {"enabled": True, "chats": [True]}}),
             json.dumps({"production_engine": {"enabled": True, "chats": {"a": 1}}})]

ok(flag.enabled_for(111, {}, reader=R(OFF_LIST)) is False,
   "a stored false closes it for a chat the list names")
ok(flag.enabled_for(111, {}, reader=R(ON_111)) is True, "a listed chat is answered by the engine")
ok(flag.enabled_for(222, {}, reader=R(ON_111)) is False, "and an unlisted chat stays on the old writer")
ok(flag.enabled_for(111, {}, reader=R(ON_NONE)) is True, "an empty list opens it to every chat")
ok(flag.enabled_for(222, {}, reader=R(ON_NONE)) is True, "the second chat as well")
ok(flag.enabled_for(222, {}, reader=R(ON_MISSING)) is True, "a list that is not in the file opens it to every chat")
for bad in BAD_CHATS:
    ok(flag.enabled_for(111, {}, reader=R(bad)) is False,
       "a chat list that is not a list of ids closes it: %s" % bad)

P_OFF, P_ON = Build("old2"), Build("engine2")
ok(flag.pick(P_OFF, P_ON, 111, {}, reader=R(OFF_LIST)) is P_OFF,
   "the picker honours a stored false even for a listed chat")
ok(flag.pick(P_OFF, P_ON, 111, {}, reader=R(ON_111)) is P_ON, "the picker sends a listed chat to the engine")
ok(flag.pick(P_OFF, P_ON, 222, {}, reader=R(ON_111)) is P_OFF, "and an unlisted chat to the old writer")
ok(flag.pick(P_OFF, P_ON, 222, {}, reader=R(ON_NONE)) is P_ON, "with an empty list every chat goes to the engine")

# ---------------------------------------------------------------- the default file in the repository carries no id
CFG = os.path.join(ROOT, "config", "engine.json")
ok(os.path.isfile(CFG), "the closed default is in the repository")
data = json.loads(io.open(CFG, encoding="utf-8").read())
ok(set(data) == {"production_engine"}, "and it holds nothing but the engine's own block", list(data))
node = data["production_engine"]
ok(set(node) <= {"enabled", "version", "chats"}, "the block holds the switch, its version and the chat list, nothing else",
   list(node))
ok(node.get("enabled") is False, "the default is off", node.get("enabled"))
ok(node.get("chats") == [], "and names no chat at all", node.get("chats"))
text = io.open(CFG, encoding="utf-8").read()
ok(not re.search(r"(?i)(ghp_|github_pat_|sk-|api[_-]?key|token|secret|password|\b\d{5,}\b)", text),
   "no key, token or chat id is written in it", text)
try:      # the copy in the repository is not the switch: turning it on here opens nothing
    io.open(CFG, "w", encoding="utf-8").write(json.dumps({"production_engine": {"enabled": True, "chats": []}}))
    ok(flag.engine_enabled() is False, "a repository copy that says on cannot turn the engine on")
    ok(flag.enabled_for(1) is False, "not for a chat either")
finally:
    io.open(CFG, "w", encoding="utf-8").write(text)

# ---------------------------------------------------------------- the two writers return the same shape
SRC = io.open(os.path.join(ROOT, "pipeline.py"), encoding="utf-8").read()


def return_keys(fn):
    t = ast.parse(SRC)
    for n in t.body:
        if isinstance(n, ast.FunctionDef) and n.name == fn:
            for s in reversed(n.body):
                if isinstance(s, ast.Return) and isinstance(s.value, ast.Call) \
                        and getattr(s.value.func, "id", "") == "dict":
                    return [k.arg for k in s.value.keywords]
    return []


KB, KE = return_keys("build"), return_keys("build_with_engine")
ok(bool(KB) and KB == KE, "both writers return the same keys", (KB, KE))

# ---------------------------------------------------------------- the same door in the bot
BOT = io.open(os.path.join(ROOT, "bot.py"), encoding="utf-8").read()
ok("engine_flag.pick(pipeline.build, pipeline.build_with_engine, cid)" in BOT,
   "the bot asks the store which writer may answer this chat")
ok('_build(job["topic"], job["field"], job["type"], int(job["pages"])' in BOT,
   "and passes the same arguments it always passed")
ok("res = pipeline.build(" not in BOT, "with no direct call left beside it")

# ---------------------------------------------------------------- one real run through the engine's door
import docgen, pipeline, refs

REF = {"doi": "10.1/a", "title": "Vocabulary retention after a four-week intervention",
       "authors": [("Ali", "Hassan")], "surname": "Hassan", "year": 2020, "verified": True, "ar": False,
       "venue": "Journal of Learning", "url": "https://doi.org/10.1/a", "volume": "12", "issue": "3",
       "pages": "1\u20139",
       "abstract": "The intervention raised vocabulary retention by 45% after four weeks in 3 schools."}
SENT = "The intervention raised vocabulary retention by 45% in 3 schools after four weeks (Hassan, 2020)."

saved = {"plan": pipeline.plan, "keep": pipeline.keep_relevant, "find": refs.find_references, "ask": pipeline.llm.ask,
         "build_docx": docgen.build_docx, "to_pdf": docgen.to_pdf, "pdf_pages": docgen.pdf_pages}


def fake_build_docx(path, *a, **k):
    io.open(path, "w", encoding="utf-8").write("docx")


def fake_to_pdf(path):
    out = path.replace(".docx", ".pdf")
    io.open(out, "w", encoding="utf-8").write("pdf")
    return out


try:
    pipeline.plan = lambda *a, **k: {"title": "Retention: a study", "sections": ["First", "Second"], "queries": ["q"]}
    pipeline.keep_relevant = lambda topic, cands: list(cands)
    refs.find_references = lambda q, want=10: [dict(REF)]
    pipeline.llm.ask = lambda prompt, system=None, **k: SENT
    docgen.build_docx = fake_build_docx
    docgen.to_pdf = fake_to_pdf
    docgen.pdf_pages = lambda pdf: 7
    workdir = tempfile.mkdtemp()
    res = pipeline.build_with_engine("Vocabulary retention", "education", "master", 10, "en", {}, workdir)
finally:
    pipeline.plan, pipeline.keep_relevant = saved["plan"], saved["keep"]
    refs.find_references, pipeline.llm.ask = saved["find"], saved["ask"]
    docgen.build_docx, docgen.to_pdf, docgen.pdf_pages = saved["build_docx"], saved["to_pdf"], saved["pdf_pages"]

ok(isinstance(res, dict) and sorted(res) == sorted(KB), "a real run returns exactly build()'s keys", sorted(res))
ok(isinstance(res.get("docx"), str) and os.path.isfile(res["docx"]), "the document is on disk", res.get("docx"))
ok(isinstance(res.get("pdf"), str) and os.path.isfile(res["pdf"]), "the pdf is on disk", res.get("pdf"))
ok(isinstance(res.get("pages"), int) and res["pages"] == 7, "the page count is the renderer's", res.get("pages"))
ok(isinstance(res.get("heads"), list) and res["heads"] == ["First", "Second"], "the headings are the plan's",
   res.get("heads"))
ok(res.get("title") == "Retention", "the title is the main title with no subtitle", res.get("title"))
ok(isinstance(res.get("refs"), int) and res["refs"] >= 1, "the reference count is a number", res.get("refs"))
ok(res.get("refs_ar") == 0 and res.get("refs_en") == res.get("refs"),
   "each reference is counted by its language", (res.get("refs_ar"), res.get("refs_en")))
ok(isinstance(res.get("integrity"), dict), "the integrity report is a dict", type(res.get("integrity")))
ok(res.get("custom_violations") == [], "with no custom method there are no violations", res.get("custom_violations"))

print("\nchecks: %d, failed: %d" % (N[0], len(FAIL)))
if FAIL:
    print("FAILED: " + "; ".join(FAIL))
sys.exit(1 if FAIL else 0)
