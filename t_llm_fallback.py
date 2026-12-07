# -*- coding: utf-8 -*-
"""Mocked test of the free-provider fallback layer in llm.py (no network, no keys)."""
import os, sys, time, json
os.environ["GEMINI_API_KEY"] = "g"
for k in ("GROQ_API_KEY", "MISTRAL_API_KEY", "OPENROUTER_API_KEY"): os.environ.pop(k, None)
import llm, requests
llm.time.sleep = lambda s: None
FAILS = []
def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)

class R:
    def __init__(s, code, js=None, text=""): s.status_code = code; s._js = js; s.text = text
    def json(s): return s._js
CALLS = []
MODE = {"gemini": 503, "groq": 200, "mistral": 200}
def post(url, headers=None, json=None, timeout=None, **kw):
    CALLS.append(url)
    if "googleapis" in url: return R(MODE["gemini"], text="down")
    name = "groq" if "groq" in url else "mistral" if "mistral" in url else "or"
    code = MODE.get(name, 200)
    if code != 200: return R(code, text="x")
    txt = '```json\n{"a": 1}\n```' if "JSON" in json["messages"][-1]["content"] else "نص بديل"
    return R(200, {"choices": [{"message": {"content": txt}}]})
requests.post = post
llm.requests.post = post

# 1) no provider keys: still raises, never calls other hosts
try: llm.ask("x"); check(False, "raises without fallback keys")
except llm.LLMError: check(True, "raises LLMError when Gemini down and no fallback keys")
check(all("googleapis" in u for u in CALLS), "no calls to other hosts without keys")

# 2) groq key: falls over, returns text, records provider
os.environ["GROQ_API_KEY"] = "k"; CALLS.clear(); llm.FAIL.clear()
r = llm.ask("مرحبا", system="sys")
check(r == "نص بديل", "falls back to groq text")
check(llm.last_provider[0].startswith("groq:"), "last_provider recorded")
check(any("groq" in u for u in CALLS), "groq host called")

# 3) json_mode parses fenced JSON from fallback
r = llm.ask("give json", json_mode=True)
check(r == {"a": 1}, "json_mode parsed from fenced fallback output")

# 4) a customer's image may only reach a provider the router allows: never a DENY member
os.environ.pop("GROQ_API_KEY", None); os.environ["OPENROUTER_API_KEY"] = "or"; os.environ["NVIDIA_API_KEY"] = "nv"
llm.PFAIL.clear(); CALLS.clear(); llm.FAIL.clear()
try:
    llm.ask("x", media=("image/png", b"123")); check(False, "image with only denied providers raises")
except llm.LLMError: check(True, "image with only denied providers raises")
hosts = sorted({u.split("/")[2] for u in CALLS})
check(hosts == ["generativelanguage.googleapis.com"], "image never sent to a provider on the router deny list " + str(hosts))
check(not any("openrouter" in u or "nvidia" in u for u in CALLS), "no call to openrouter or nvidia for an image " + str(CALLS))
# the decision itself, with no network at all
import router as _r
for _n in ("openrouter", "nvidia", "mistral", "gemini"):
    try: _r.assert_allowed(_n); check(False, "assert_allowed refuses " + _n)
    except PermissionError: check(True, "assert_allowed refuses " + _n)
_r.assert_allowed("groq"); check(True, "assert_allowed allows groq")
# 4b) an allowed vision provider still serves the image: nothing changed where it is allowed
os.environ["GROQ_API_KEY"] = "k"; llm.PFAIL.clear(); CALLS.clear(); llm.FAIL.clear()
check(llm.ask("x", media=("image/png", b"123")) == "نص بديل", "image still falls back to an allowed vision provider")
check(any("groq" in u for u in CALLS), "groq vision called for the image")
os.environ.pop("OPENROUTER_API_KEY", None); os.environ.pop("NVIDIA_API_KEY", None)

# 5) oversize prompt skipped for groq (TPM cap) but openrouter takes it (mistral is dropped: no paid plan)
os.environ["OPENROUTER_API_KEY"] = "or"; CALLS.clear(); llm.FAIL.clear(); llm.PFAIL.clear()
r = llm.ask("ب" * 20000)
check(r == "نص بديل" and llm.last_provider[0].startswith("openrouter:"), "oversize prompt skips groq, uses openrouter")

# 6) groq 429 -> cooldown, next provider answers; second call skips groq entirely
MODE["groq"] = 429; CALLS.clear(); llm.FAIL.clear(); llm.PFAIL.clear()
r = llm.ask("hi")
check(llm.last_provider[0].startswith("openrouter:"), "groq 429 -> openrouter answers")
n = sum("groq" in u for u in CALLS); CALLS.clear(); llm.FAIL.clear()
llm.ask("hi again")
check(not any("groq" in u for u in CALLS) and n >= 1, "groq in cooldown is not hammered")

# 7) bad key (401) cools down 15 min
MODE["groq"] = 401; llm.PFAIL.clear(); llm.FAIL.clear(); llm.ask("x")
check(all(v - time.time() > 600 for (p, m), v in llm.PFAIL.items() if p == "groq"), "401/404 cooldown is long")

# 8) all providers down -> LLMError
MODE["groq"] = 503; MODE["or"] = 503; llm.PFAIL.clear(); llm.FAIL.clear()
try: llm.ask("x"); check(False, "raises when all down")
except llm.LLMError: check(True, "raises LLMError when every provider is down")

# 9) Gemini healthy -> fallback untouched
MODE["gemini"] = 200
def post2(url, **kw):
    CALLS.append(url)
    if "googleapis" in url: return R(200, {"candidates": [{"content": {"parts": [{"text": "gemini"}]}}]})
    return R(500)
llm.requests.post = post2; CALLS.clear()
check(llm.ask("x") == "gemini" and not any("groq" in u for u in CALLS), "Gemini stays first when healthy")
check(llm.active_providers() == ["groq", "openrouter"], "active_providers lists only keyed providers")
print("FAILURES:", len(FAILS)); print("ALL FALLBACK CHECKS PASSED" if not FAILS else "SOME FAILED")
sys.exit(1 if FAILS else 0)
