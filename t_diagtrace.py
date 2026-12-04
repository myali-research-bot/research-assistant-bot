"""Diagnostic logging: tg() returns exactly what the raw call returns, and trace lines carry no chat id and no text."""
import os, sys, io, contextlib
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot
F = []; N = [0]
def ok(c, n):
    N[0] += 1; print(("PASS  " if c else "FAIL  ") + n)
    if not c: F.append(n)
class R:
    def __init__(s, j): s.j = j
    def json(s): return s.j
resp = [{"ok": True, "result": {"message_id": 7}}]
bot.requests.post = lambda *a, **k: R(resp[0])
SECRET_TEXT = "سر النص 12345"; CID = 987654321
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    r1 = bot.tg("sendMessage", chat_id=CID, text=SECRET_TEXT, reply_markup="x")
    resp[0] = {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 3"}
    r2 = bot.tg("sendMessage", chat_id=CID, text=SECRET_TEXT)
    r3 = bot.tg("getUpdates", offset=1)
    resp[0] = {"ok": True, "result": []}
    bot.requests.post = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("net"))
    r4 = bot.tg("sendMessage", chat_id=CID, text=SECRET_TEXT)
out = buf.getvalue()
ok(r1 == {"ok": True, "result": {"message_id": 7}}, "success result unchanged")
ok(r2 == {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 3"}, "failure result unchanged, no retry added")
ok(r3 == {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 3"}, "non-send call unchanged")
ok(r4 == {}, "network error still returns {} like before")
ok("[trace] tg" in out and "ok=0" in out and "code=429" in out, "failed send is traced with its code")
ok(str(CID) not in out and SECRET_TEXT not in out and "سر" not in out, "no chat id and no text in the log")
ok(out.count("[trace] tg") == 3, "only send/edit/delete are traced")
print("TOTAL %d checks, %d failed" % (N[0], len(F))); sys.exit(1 if F else 0)
