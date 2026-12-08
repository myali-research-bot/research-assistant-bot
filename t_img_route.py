# -*- coding: utf-8 -*-
"""t_img_route: a kind of content with no allowed provider is a permanent answer, not a wait.

Before this, an image with no allowed provider raised a plain CapacityError, so bot.py deferred it like a spent quota:
the customer was told "your request is kept and will run automatically", and nothing ever ran. The work was never
possible, and the request was kept forever.

Now it raises llm.NoRouteError: still a CapacityError (nothing is wrong with the work), but marked permanent and
carrying the kind, so bot.py answers plainly ("الصور مش مدعومة دلوقتي") and closes the request.

Also here: openrouter and nvidia stay denied for a customer's content. That list is Mohamed's decision and this suite
fails if anyone opens it.
"""
import os, sys

for k in ("GEMINI_API_KEY", "GROQ_API_KEY", "MISTRAL_API_KEY", "OPENROUTER_API_KEY",
          "NVIDIA_API_KEY", "CF_API_TOKEN", "CF_ACCOUNT_ID"):
    os.environ.pop(k, None)
os.environ["ROUTER_FILES"] = "1"

import llm, router, requests

CALLS = []


class R:
    status_code = 503
    text = "down"
    headers = {}
    def json(s): return {}


def post(url, **kw):
    CALLS.append(url)
    return R()


requests.post = post
llm.requests.post = post

FAILS = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


check(router.available("image", llm.PROVIDERS) == [], "with no keys set there is no image provider at all")

raised = None
try:
    llm.ask("x", media=("image/png", b"1"))
    check(False, "an image with no route raises")
except llm.NoRouteError as ex:
    raised = ex
    check(True, "an image with no route raises NoRouteError")
    check(ex.permanent is True, "it is marked permanent, so nothing waits on it")
    check(ex.kind == "image", "it carries the kind: %r" % (ex.kind,))
    check(isinstance(ex, llm.CapacityError), "it is still a CapacityError: the work itself is fine")
check(CALLS == [], "nothing was sent to any host: " + str(CALLS))

# a customer's file text with only denied providers is the same permanent answer
os.environ["OPENROUTER_API_KEY"] = "or"
os.environ["NVIDIA_API_KEY"] = "nv"
CALLS.clear()
try:
    llm.ask("x", fc=True)
    check(False, "file text with only denied providers raises")
except llm.NoRouteError as ex:
    check(ex.kind == "text", "file text carries kind=text: %r" % (ex.kind,))
    check(ex.permanent is True, "file text with no route is permanent too")

# the denial list itself: unchanged, and nobody opens it by accident
check(not router.allowed("openrouter") and not router.allowed("nvidia"),
      "openrouter and nvidia stay denied for a customer's content")
for n in ("openrouter", "nvidia", "mistral", "gemini"):
    try:
        router.assert_allowed(n)
        check(False, "assert_allowed must refuse " + n)
    except PermissionError:
        check(True, "assert_allowed still refuses " + n)
check(not any("openrouter" in u or "nvidia" in u for u in CALLS),
      "no call to openrouter or nvidia: " + str(CALLS))

print("\nFAILURES:", len(FAILS))
print("ALL IMAGE ROUTE CHECKS PASSED" if not FAILS else "SOME IMAGE ROUTE CHECKS FAILED")
sys.exit(1 if FAILS else 0)
