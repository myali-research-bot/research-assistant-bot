import os, sys
os.environ["TELEGRAM_TOKEN"] = "1:x"; os.environ["OWNER_ID"] = "1"
import bot
out = []
bot.send = lambda c, t: out.append(("send", t)); bot.ask = lambda c, t, r: out.append(("ask", t, r))
bot.tg = lambda *a, **k: {"ok": True}
bad = 0
out2 = []
def chk(n, c):
    global bad; print(("PASS " if c else "FAIL ") + n); bad += (not c)
bot.help_menu(1); chk("help menu has 4 topics + home", out[-1][0] == "ask" and sum(len(r) for r in out[-1][2]) == 5)
out.clear(); bot.on_callback({"id": "1", "from": {"id": 1}, "message": {"chat": {"id": 1}, "message_id": 5}, "data": "m:help"})
chk("m:help opens help menu", out and out[-1][0] == "ask" and "المساعدة" in out[-1][1])
data = {d for r in bot.HELP_ROWS for _, d in r}
for k in bot.HELP_TEXT:
    chk(f"button m:{k} exists", "m:" + k in data)
    chk(f"text {k} under Telegram limit", len(bot.HELP_TEXT[k]) < 3900)
    out.clear(); bot.on_callback({"id": "1", "from": {"id": 1}, "message": {"chat": {"id": 1}, "message_id": 5}, "data": "m:" + k})
    chk(f"callback m:{k} sends text then help buttons", [o[0] for o in out] == ["send", "ask"] and out[0][1] == bot.HELP_TEXT[k])
for d in data:
    chk(f"callback_data {d} <=64 bytes", len(d.encode()) <= 64)
print("FAILURES:", bad); sys.exit(1 if bad else 0)
