import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "100000001"; os.environ["OB_PACE"] = "0"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, llm, commerce as C, commerce_ui as CU
FAIL = []
def ok(c, n, x=""):
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:400]) if x and not c else ""))
    if not c: FAIL.append(n)
class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d): s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return []
if not hasattr(bot, "_OMSEL") or not hasattr(bot, "owner_msg_toggle"):
    print("FAIL  the button picker does not exist on this build"); sys.exit(1)
F = Fake(); C.S = F; CU.store = F; bot.store = F
USERS = {"100000001": {"name": "Owner"}}
for i, (nm, un) in enumerate([("Sara Ali", "sara"), ("Omar", ""), ("Mona", "mona"), ("Ali", ""), ("Nada", "nada"), ("Hassan", ""), ("Dina", "dina"), ("Tarek", "")]):
    USERS[str(101 + i)] = {"name": nm, "username": un}
F.put("users.json", USERS)
F.put("config/banned.json", {"ids": {}}); bot._BAN[0] = None
llm.ask = lambda *a, **k: ""
BLOCKED = {108}
OUT = []
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"):
        OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
        if k.get("chat_id") in BLOCKED: return {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg; bot.register_user = lambda m: None
OWNER = bot.OWNER
def say(uid, text): bot.handle({"chat": {"id": uid}, "from": {"id": uid}, "message_id": int(time.time() * 1000) % 10**8, "text": text})
def tap(uid, data): bot._on_callback_run(uid, data, {"id": "x", "message": {"chat": {"id": uid}, "message_id": 5}, "from": {"id": uid}})
def to(c): return [o for o in OUT if o[0] == c]
def last(c): return to(c)[-1][1] if to(c) else ""
def rows(c):
    for o in reversed(OUT):
        if o[0] == c and o[2]:
            kb = json.loads(o[2])
            if "inline_keyboard" not in kb: continue
            return [(b["text"], b.get("callback_data")) for row in kb["inline_keyboard"] for b in row]
    return []
def dat(c, label_startswith):
    for b, d in rows(c):
        if b.startswith(label_startswith): return d
    return None
def confirm(c):
    for b, d in rows(c):
        if b.startswith("✅ ابعت"): return d
    return None
def wait():
    for _ in range(200):
        if not bot._OB_BUSY[0]: return
        time.sleep(0.02)

# 1. the picker itself: names, pages, no typing anywhere
OUT.clear(); tap(OWNER, "omsg:p:0")
lbl = rows(OWNER)
users_p1 = [b for b, d in lbl if d and d.startswith("omsg:t:")]
ok(len(users_p1) == 6, "page 1 lists six users", users_p1)
ok(all(b.startswith("▫️ ") for b in users_p1), "none ticked at the start", users_p1)
ok(any("Sara Ali · @sara" in b for b in users_p1), "a row shows the name with the username", users_p1)
ok(any("Omar · " in b and "@" not in b.split("· ")[1] for b in users_p1), "a row without a username shows a short id", users_p1)
OUT.clear(); tap(OWNER, "omsg:p:1")
users_p2 = [b for b, d in rows(OWNER) if d and d.startswith("omsg:t:")]
ok(len(users_p2) == 2, "page 2 lists the rest", users_p2)
ok(not [o for o in OUT if o[0] not in (OWNER,)], "nothing sent while browsing")
ok("Owner" not in " ".join(b for b, _ in rows(OWNER)), "the owner himself is not in the list")

# 2. tick one, then two
OUT.clear(); tap(OWNER, "omsg:p:0"); OUT.clear(); tap(OWNER, "omsg:t:101")
l1 = dict((d, b) for b, d in rows(OWNER) if d)
ok(l1["omsg:t:101"].startswith("✅ "), "one tap ticks that user", l1["omsg:t:101"])
ok(sum(1 for d, b in l1.items() if b.startswith("✅ ")) == 1, "only one is ticked", l1)
ok(not [o for o in OUT if o[0] not in (OWNER,)], "ticking sends nothing")
OUT.clear(); tap(OWNER, "omsg:p:1"); OUT.clear(); tap(OWNER, "omsg:t:108")
ok(dat(OWNER, "التالي").endswith("next") and "2" in [b for b, d in rows(OWNER) if d == "omsg:next"][0], "the next button counts two", rows(OWNER))
OUT.clear(); tap(OWNER, "omsg:next")
ok("اكتب نص الرسالة" in last(OWNER) and "2" in last(OWNER), "next asks for the text", last(OWNER))
OUT.clear(); say(OWNER, "الطلب بتاعك جاهز")
pv = last(OWNER); CD = confirm(OWNER)
ok(CD and "هتتبعت لـ 2" in pv and "Sara Ali" in pv and "الطلب بتاعك جاهز" in pv, "preview shows the count, the names and the exact text", pv)
ok(not [o for o in OUT if o[0] not in (OWNER,)], "nothing sent before the confirm")
OUT.clear(); tap(OWNER, CD); wait()
got = sorted(o[0] for o in OUT if o[0] != OWNER)
ok(got == [101, 108], "only the two chosen chats got it", got)
ok("وصلت: 1" in last(OWNER) and "حاظر البوت: 1" in last(OWNER), "the blocked chat is counted, not hidden", last(OWNER))
def _lastjob():
    ks = sorted(k for k in F.f if k.startswith("bcast/b-")); return json.loads(F.f[ks[-1]])
lg = _lastjob()
ok(len(lg["rec"]) == 2 and lg["rec"]["101"]["s"] == "sent" and lg["rec"]["108"]["s"] == "blocked" and lg["owner"] == OWNER, "logged per recipient with the owner and the blocked chat", lg)
OUT.clear(); tap(OWNER, CD); wait()
ok(not [o for o in OUT if o[0] not in (OWNER,)], "a second tap on the same confirm sends nothing")

# 3. every user at once (the chat that blocked the bot in step 2 is now left out on purpose, so lift that for this step)
F.f.pop("config/blocked_users.json", None)
OUT.clear(); tap(OWNER, "omsg:all")
nx = [b for b, d in rows(OWNER) if d == "omsg:next"]
ok(nx and "8" in nx[0], "the all button ticks every user (the next button counts eight)", nx)
OUT.clear(); tap(OWNER, "omsg:next"); OUT.clear(); say(OWNER, "تحديث جديد")
pv = last(OWNER); ok("هتتبعت لـ 8" in pv and "و3 غيرهم" in pv, "the preview names the first five and counts the rest", pv)
CD8 = confirm(OWNER); OUT.clear(); tap(OWNER, CD8); wait()
got = sorted(o[0] for o in OUT if o[0] != OWNER)
ok(got == [101, 102, 103, 104, 105, 106, 107, 108], "all eight were tried", got)
ok("وصلت: 7" in last(OWNER), "seven delivered, one skipped", last(OWNER))
ok(len(_lastjob()["rec"]) == 8, "the log has eight recipients")
ok(not bot._OMSEL.get(OWNER), "the ticks are cleared after a send")

# 4. clear, and an empty selection never sends
OUT.clear(); tap(OWNER, "omsg:all"); OUT.clear(); tap(OWNER, "omsg:clear")
nx = [b for b, d in rows(OWNER) if d == "omsg:next"]
ok(nx and "0" in nx[0] and not [b for b, d in rows(OWNER) if b.startswith("✅ ")], "clear unticks everything", nx)
OUT.clear(); tap(OWNER, "omsg:next")
ok("اختار مستخدم" in last(OWNER) and (bot.state.get(OWNER) or {}).get("await") != "omtext", "next with nothing picked asks him to pick")
OUT.clear(); say(OWNER, "من غير اختيار")
ok(not [o for o in OUT if o[0] not in (OWNER,)], "no text goes anywhere without a selection")

# 5. long text and the commands
F.f.pop("config/blocked_users.json", None)
OUT.clear(); tap(OWNER, "omsg:t:101"); OUT.clear(); tap(OWNER, "omsg:next"); OUT.clear(); say(OWNER, "x" * 3001)
ok(not confirm(OWNER) and "طويلة" in last(OWNER), "a very long text is refused before any preview", last(OWNER))
bot.state.pop(OWNER, None); bot._OMSEL.pop(OWNER, None)
OUT.clear(); say(OWNER, "/msg")
ok("اضغط على الاسم" in last(OWNER) and not [o for o in OUT if o[0] != OWNER], "/msg opens the same picker, nothing sent")
OUT.clear(); say(OWNER, "/msgall")
nx = [b for b, d in rows(OWNER) if d == "omsg:next"]
ok(nx and "8" in nx[0], "/msgall ticks everyone in the picker", nx)
bot._OMSEL.pop(OWNER, None)

# 6. a customer can never reach any of it
for cb in ("omsg:all", "omsg:t:101", "omsg:next", "omsg:p:1", "omsg:clear"):
    OUT.clear(); tap(101, cb)
    ok("اضغط على الاسم" not in last(101), "customer callback refused: " + cb)
ok(not bot._OMSEL.get(101), "a customer's taps never create a selection")
OUT.clear(); say(101, "/msg")
ok("اضغط على الاسم" not in last(101), "a customer's /msg opens no picker")
OUT.clear(); say(101, "/msgall")
ok("اضغط على الاسم" not in last(101), "a customer's /msgall opens no picker")

print("\n%d failed" % len(FAIL))
sys.exit(1 if FAIL else 0)
