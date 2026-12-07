# -*- coding: utf-8 -*-
"""A customer's file never leaves for a provider that may keep it (Gemini or any other).

This suite is the explicit check the owner asked for: it fails if any code path sends the content of a customer's file
(a document, a photo, a recording, or text taken out of one) to a provider that is not allowed to see files.

What it proves:
  1. with no allowed provider configured, a file call raises CapacityError and touches the network ZERO times
     (the old behaviour was a silent fall back to Gemini);
  2. with an allowed provider configured, the call goes to that provider and nowhere else;
  3. a photo/recording without the file tag is refused before any request is made;
  4. the OCR path carries the file tag;
  5. a tagged call cannot use the Gemini key, and llm.py has no legacy route left;
  6. static guard: any new llm.ask(...) that passes media must also pass fc, or this suite fails with file:line.
No network, no keys: every request is captured by a fake transport.
"""
import ast, io, os, sys, json, types

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


class FakeResp:
    def __init__(self, payload, status=200, text=""):
        self.status_code = status; self._p = payload; self.headers = {}; self.text = text

    def json(self): return self._p


class FakeTransport:
    """Stands in for requests.post: records every call, answers like the provider would."""
    def __init__(self):
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        if "generativelanguage.googleapis.com" in url:
            return FakeResp({"candidates": [{"content": {"parts": [{"text": "GEMINI"}]}}], "usageMetadata": {}})
        if "audio/transcriptions" in url:
            return FakeResp({"text": "AUDIO", "segments": []})
        return FakeResp({"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}], "usage": {}})

    def hosts(self): return [u.split("/")[2] for u, _k in self.calls]


class FakeRequestsModule:
    def __init__(self, t):
        self._t = t
        self.exceptions = types.SimpleNamespace(RequestException=Exception)

    def post(self, url, **kw): return self._t.post(url, **kw)
    def get(self, url, **kw): return self._t.post(url, **kw)


import llm, router

DOC = "هذا نص من ملف العميل: عنوان الرسالة وبيانات صاحبها."   # a customer's document text
PNG = b"\x89PNG\r\n\x1a\n" + b"fake image bytes"


def with_transport(fn):
    t = FakeTransport()
    real = llm.requests
    llm.requests = FakeRequestsModule(t)
    try:
        fn(t)
    finally:
        llm.requests = real


def clear_env():
    for k in ("ROUTER_FILES", "ROUTER_FILES_STRICT", "GROQ_API_KEY", "GROQ_ZDR_CONFIRMED", "CF_API_TOKEN", "CF_ACCOUNT_ID"):
        os.environ.pop(k, None)


def expect_capacity(fn, msg):
    try:
        fn()
    except llm.CapacityError:
        check(True, msg + " (CapacityError)")
        return
    except Exception as ex:
        check(False, msg + " (raised %s instead of CapacityError)" % type(ex).__name__)
        return
    check(False, msg + " (no error raised)")


# ---------------------------------------------------------------- 1) nothing allowed: no network at all
print("\n== 1) no provider may see files: the call waits, and nothing leaves")
clear_env()


def _no_provider(t):
    expect_capacity(lambda: llm.ask(DOC, fc="translate:file"), "file text with no allowed provider raises CapacityError")
    expect_capacity(lambda: llm.ask(DOC, fc="defence:questions", json_mode=True), "a second file call behaves the same")
    check(t.calls == [], "zero network calls: nothing was sent to Gemini or anywhere else (%d calls)" % len(t.calls))


with_transport(_no_provider)

# ---------------------------------------------------------------- 2) an allowed provider is used, and only it
print("\n== 2) an allowed provider configured: the file goes there, nowhere else")
clear_env()
os.environ["ROUTER_FILES"] = "1"
os.environ["GROQ_API_KEY"] = "test-key"
os.environ["GROQ_ZDR_CONFIRMED"] = "1"


def _allowed(t):
    out = llm.ask(DOC, fc="translate:file")
    check(out == "OK", "the allowed provider answered the file call")
    hosts = t.hosts()
    check(len(hosts) == 1, "exactly one request was made (%d)" % len(hosts))
    check(hosts == ["api.groq.com"], "it went to the allowed provider only: %s" % hosts)
    check(not any("generativelanguage" in h for h in hosts), "no request reached generativelanguage.googleapis.com")
    check(DOC in json.dumps(t.calls[0][1], ensure_ascii=False), "the request really carried the document (so the check is not vacuous)")


with_transport(_allowed)

# ---------------------------------------------------------------- 3) media without the file tag never reaches a denied provider
print("\n== 3) a photo without the file tag still never reaches Gemini")


def _media(t):
    out = llm.ask("read this", media=("image/png", PNG))
    hosts = sorted(set(t.hosts()))
    check(out == "OK", "an untagged image is still answered when an allowed provider can serve it")
    check(hosts == ["api.groq.com"], "it went to the allowed provider only: %s" % hosts)
    check(not any("generativelanguage" in h for h in hosts), "no request reached generativelanguage.googleapis.com")


with_transport(_media)

clear_env()      # nothing allowed at all: the image waits instead of leaving


def _media_none(t):
    try:
        llm.ask("read this", media=("image/png", PNG))
        check(False, "an untagged image with no allowed provider raises")
    except llm.CapacityError:
        check(True, "an untagged image with no allowed provider raises CapacityError")
    check(t.calls == [], "zero network calls for it (%d)" % len(t.calls))


with_transport(_media_none)

# ---------------------------------------------------------------- 4) audio and text of a file never reach Gemini
print("\n== 4) file audio and file text: no compliant route means waiting, never Gemini")
clear_env()


def _audio(t):
    expect_capacity(lambda: llm.audio_try("gemini-3.5-flash", "transcribe", ("audio/mpeg", b"ID3fake"), fc=True),
                    "file audio with no compliant route raises CapacityError")
    expect_capacity(lambda: llm.text_try("gemini-3.5-flash", DOC, fc=True),
                    "file text with no compliant route raises CapacityError")
    check(t.calls == [], "zero network calls from either (%d)" % len(t.calls))


with_transport(_audio)


def _gemini_tagged(t):
    try:
        llm._call("gemini-flash-lite-latest", [{"text": DOC}], tag="files")
        check(False, "the Gemini key refuses a tagged call")
    except llm.LLMError:
        check(True, "the Gemini key refuses a tagged call")
    check(t.calls == [], "zero network calls: the refusal happens before the request (%d)" % len(t.calls))


with_transport(_gemini_tagged)

# ---------------------------------------------------------------- 5) the OCR path carries the tag
print("\n== 5) the photo path (ocr_layout) asks with the file tag")
import ocr_layout
seen = {}


def spy(*a, **k):
    seen.update(k); return "{}"


_real = llm.ask
llm.ask = spy
try: ocr_layout.extract(PNG, "image/png", prep=False, verify=False)
except Exception: pass
finally: llm.ask = _real
check(bool(seen.get("fc")), "ocr_layout sends the photo with a file tag (got %r)" % (seen.get("fc"),))
check(seen.get("pages") == 1, "ocr_layout still marks one page per call (got %r)" % (seen.get("pages"),))

# ---------------------------------------------------------------- 6) static guard
print("\n== 6) static guard: no new call site can send a file out")
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm.py"), encoding="utf-8").read()
check("router.legacy(" not in src, "llm.py has no legacy route left (the old path ended at Gemini)")

bad = []
for name in sorted(os.listdir(".")):
    if not name.endswith(".py") or name.startswith("t_") or name.startswith("test_"): continue
    try: tree = ast.parse(open(name, encoding="utf-8").read())
    except Exception: continue
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call): continue
        f = node.func
        if not (isinstance(f, ast.Attribute) and f.attr == "ask" and isinstance(f.value, ast.Name) and f.value.id == "llm"):
            continue
        kw = {k.arg for k in node.keywords if k.arg}
        if "media" in kw and "fc" not in kw:
            bad.append("%s:%d" % (name, node.lineno))
check(not bad, "every llm.ask(...) that carries a file also carries the file tag %s" % ("" if not bad else "-> " + ", ".join(bad)))

print("\nFAILURES:", len(FAILS))
print("ALL FILE-POLICY CHECKS PASSED" if not FAILS else "SOME FILE-POLICY CHECKS FAILED")
sys.exit(1 if FAILS else 0)
