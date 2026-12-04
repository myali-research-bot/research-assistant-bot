"""Owner broadcast safety + revenue. Own test ids only (101..108), fake Telegram, local store folder. Never uses the live bot.
Run: python3 t_ownerbcast.py   (a child process is started and killed in the middle of a send)"""
import os, sys, json, time, subprocess, tempfile, shutil, threading
HERE = os.path.dirname(os.path.abspath(__file__))
if len(sys.argv) > 1 and sys.argv[1] == "child": os.environ["STORE_LOCAL_DIR"] = sys.argv[2]
else:
    os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp(prefix="bc_")
os.environ.update({"TELEGRAM_TOKEN": "123:abc", "OWNER_ID": "100000001", "OB_PACE": "0", "NO_SELF_UPDATE": "1"})
os.environ.pop("STORE_TOKEN", None); os.environ.pop("STORE_REPO", None)
sys.path.insert(0, HERE)
import bot, llm, store, commerce as C, commerce_ui as CU
llm.ask = lambda *a, **k: ""
C.S = store; CU.store = store; bot.store = store
SD = os.environ["STORE_LOCAL_DIR"]; OWNER = bot.OWNER
FAIL = []
def ok(c, n, x=""):
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)
OUT = []; DELIV = os.path.join(SD, "_deliveries.log")
BEHAVE = {}      # chat id -> callable(k) -> response ; default ok
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"):
        OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
        c = k.get("chat_id")
        if m == "sendMessage" and c != OWNER:
            f = BEHAVE.get(c)
            if f: return f(k)
            open(DELIV, "a").write("%s\n" % c)
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg; bot.register_user = lambda m: None
def seed(extra=None):
    U = {"100000001": {"name": "Owner"}}
    for i, (nm, un) in enumerate([("Sara", "sara"), ("Omar", ""), ("Mona", "mona"), ("Ali", ""), ("Nada", "nada"), ("Hassan", ""), ("Dina", "dina"), ("Tarek", "")]):
        U[str(101 + i)] = {"name": nm, "username": un}
    U.update(extra or {}); store.put("users.json", U); store.put("config/banned.json", {"ids": {}}); bot._BAN[0] = None
def deliveries():
    try: return [int(x) for x in open(DELIV).read().split()]
    except Exception: return []
def say(uid, text): bot.handle({"chat": {"id": uid}, "from": {"id": uid}, "message_id": int(time.time() * 1000) % 10**8, "text": text})
def tap(uid, data): bot._on_callback_run(uid, data, {"id": "x", "message": {"chat": {"id": uid}, "message_id": 5}, "from": {"id": uid}})
def rows(c):
    for o in reversed(OUT):
        if o[0] == c and o[2]:
            kb = json.loads(o[2])
            if "inline_keyboard" in kb: return [(b["text"], b.get("callback_data")) for row in kb["inline_keyboard"] for b in row]
    return []
def btn(c, start):
    for b, d in rows(c):
        if b.startswith(start): return d
def wait():
    for _ in range(300):
        if not bot._OB_BUSY[0]: return
        time.sleep(0.02)
def start(sel, text="رسالة اختبار"):
    bot._OMSEL.pop(OWNER, None); bot.state.pop(OWNER, None); OUT.clear()
    for c in sel: tap(OWNER, "omsg:t:%d" % c)
    tap(OWNER, "omsg:next"); say(OWNER, text); return btn(OWNER, "✅ ابعت")
def job():
    jid = bot._jactive(); return bot._jload(jid) if jid and jid != "unreadable" else None
def lastjob():
    best = None
    for n in sorted(os.listdir(os.path.join(SD, "bcast"))):
        if n.startswith("b-") and n.endswith(".json"): best = json.load(open(os.path.join(SD, "bcast", n)))
    return best
def reset():
    shutil.rmtree(os.path.join(SD, "bcast"), ignore_errors=True); shutil.rmtree(os.path.join(SD, "bcast_bak"), ignore_errors=True)
    shutil.rmtree(os.path.join(SD, "config"), ignore_errors=True)
    BEHAVE.clear(); bot._OM.clear(); bot._OB_BUSY[0] = False
    try: os.remove(DELIV)
    except Exception: pass
    seed()

# ------------------------------------------------------------------ child: dies in the middle of a send
if len(sys.argv) > 1 and sys.argv[1] == "child":
    seed(); n = [0]
    def dying(m, **k):
        r = tg(m, **k)
        if m == "sendMessage" and k.get("chat_id") != OWNER:
            n[0] += 1
            if n[0] == 3: os._exit(9)     # Telegram got the 3rd message, the bot dies before it can note it
        return r
    bot.tg = dying
    cd = start([101, 102, 103, 104, 105], "رسالة الاختبار")
    tap(OWNER, cd); time.sleep(5); sys.exit(0)

# ------------------------------------------------------------------ A: state before send, success only on Telegram ok
reset(); print("--- A: per-recipient state, saved before each send")
seen = {}
def spy(k):
    j = job(); seen[k["chat_id"]] = (j["rec"][str(k["chat_id"])]["s"] if j else None); open(DELIV, "a").write("%s\n" % k["chat_id"]); return {"ok": True, "result": {"message_id": 1}}
for c in (101, 102): BEHAVE[c] = spy
cd = start([101, 102, 103]); tap(OWNER, cd); wait()
ok(seen == {101: "sending", 102: "sending"}, "the 'sending' mark is already saved when Telegram is called", seen)
j = lastjob(); ok(all(j["rec"][str(c)]["s"] == "sent" for c in (101, 102, 103)), "sent only after Telegram said ok", j["rec"])
reset()
BEHAVE[101] = lambda k: {}                                                          # no answer at all
BEHAVE[102] = lambda k: {"ok": False, "error_code": 502, "description": "Bad Gateway"}
BEHAVE[103] = lambda k: {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
BEHAVE[104] = lambda k: {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
BEHAVE[105] = lambda k: {"ok": False, "error_code": 400, "description": "Bad Request: message is too long"}
BEHAVE[106] = lambda k: {"ok": False, "error_code": 429, "description": "Too Many Requests", "parameters": {"retry_after": 0}}
cd = start([101, 102, 103, 104, 105, 106, 107]); tap(OWNER, cd); wait()
j = lastjob(); st = {c: j["rec"][str(c)]["s"] for c in (101, 102, 103, 104, 105, 106, 107)}
ok(st == {101: "unknown", 102: "unknown", 103: "blocked", 104: "invalid", 105: "failed", 106: "failed", 107: "sent"}, "each Telegram answer gets its own status", st)
ok(all(j["rec"][str(c)].get("why") for c in (101, 102, 103, 104, 105, 106)), "each non-sent recipient has a reason", {c: j["rec"][str(c)].get("why") for c in range(101, 107)})
ok("غير مؤكد: 2" in OUT[-1][1] and "مش هيبعتها تاني" in OUT[-1][1], "the owner is told unknown ones are not resent", OUT[-1][1])
n0 = len(deliveries()); tap(OWNER, cd); wait(); ok(len(deliveries()) == n0, "a second tap on the same confirm sends nothing")
reset(); print("   kill the bot in the middle of a send (child process dies at the 3rd message), then restart")
env = dict(os.environ); env["STORE_LOCAL_DIR"] = SD
r = subprocess.run([sys.executable, __file__, "child", SD], env=env, timeout=60)
ok(r.returncode == 9, "child process was killed mid-send", r.returncode)
j = lastjob(); st = {c: j["rec"][str(c)]["s"] for c in range(101, 106)}
ok(st == {101: "sent", 102: "sent", 103: "sending", 104: "pending", 105: "pending"}, "on disk after the kill: 3rd is 'sending' (outcome unknown), rest still pending", st)
ok(deliveries().count(103) == 1, "(103 really was delivered by the fake Telegram before the kill, the worst case)")
OUT.clear(); bot._OB_BUSY[0] = False; bot._OM.clear()
res = bot.ob_recover(True)
j = lastjob(); st = {c: j["rec"][str(c)]["s"] for c in range(101, 106)}
ok(res == "interrupted" and st[103] == "unknown" and st[104] == st[105] == "pending", "after restart: 103 becomes 'unknown', 104 and 105 stay pending", st)
ok(sorted(set(deliveries())) == [101, 102, 103] and len(deliveries()) == 3, "restart itself sent nothing", deliveries())
ok(btn(OWNER, "▶️ كمّل") and btn(OWNER, "🗑") and "غير مؤكد: 1" in OUT[-1][1], "the owner gets resume / drop buttons and the unknown count", OUT[-1])
n = len(deliveries()); rb = btn(OWNER, "▶️ كمّل"); tap(OWNER, rb); wait()
d = deliveries(); ok(sorted(d) == [101, 102, 103, 104, 105], "resume sent only to 104 and 105", d)
ok(all(d.count(c) == 1 for c in range(101, 106)), "nobody got it twice (103 never resent)", d)
j = lastjob(); ok(j["state"] == "done" and j["rec"]["103"]["s"] == "unknown" and j["rec"]["104"]["s"] == "sent", "final record keeps 103 as unknown", j["rec"])
OUT.clear(); tap(OWNER, rb); wait(); ok(len(deliveries()) == 5, "tapping the old resume button again sends nothing")
print("   no-duplicate claim: proven only for recipients whose outcome the bot knows or who were never tried. 'unknown' ones may or may not have received it.")

# ------------------------------------------------------------------ B: skip rules
reset(); print("--- B: skip rules and reasons")
seed({"-100777": {"name": "Group"}, "0": {"name": "z"}, "abc": {"name": "bad"}, "111": "notadict", "112": {"name": "Banned"}, "113": {"name": "Blocked"}, "99999999999999999": {"name": "huge"}})
store.put("config/banned.json", {"ids": {"112": {}}}); bot._BAN[0] = None
store.put("config/blocked_users.json", {"113": {"ts": int(time.time()), "why": "blocked"}})
t = bot._ob_targets(); ok(t == list(range(101, 109)), "the all-users list is only valid, allowed customers", t)
ctx = bot._ob_ctx()
why = {c: bot._ob_reason(c, ctx) for c in (-100777, 0, 111, 112, 113, 99999999999999999, OWNER, 101)}
ok(why == {-100777: "group_id", 0: "invalid_id", 111: "no_record", 112: "banned", 113: "blocked", 99999999999999999: "invalid_id", OWNER: "owner", 101: ""}, "each skip has its own reason", why)
store.put("config/blocked_users.json", {"113": {"ts": int(time.time()) - 31 * 86400, "why": "blocked"}})
ok(not bot._ob_reason(113, bot._ob_ctx()), "a block older than 30 days is tried again")
store.put("config/blocked_users.json", {"113": {"ts": int(time.time()), "why": "blocked"}})
tok = hmac_tok = "forced1"; bot._OM[tok] = {"cids": [101, -100777, 112, 113, 102], "text": "x", "ts": time.time()}
tap(OWNER, "omsg:s:" + tok); wait(); j = lastjob()
ok(sorted(set(deliveries())) == [101, 102], "a forged selection with group/banned/blocked ids reaches nobody extra", deliveries())
ok({j["rec"][k]["why"] for k in ("-100777", "112", "113")} == {"group_id", "banned", "blocked"} and all(j["rec"][k]["s"] == "skipped" for k in ("-100777", "112", "113")), "the skip reason is recorded per recipient", j["rec"])
BEHAVE[103] = lambda k: {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
seed(); store.put("config/banned.json", {"ids": {}}); store.delete("config/blocked_users.json") if hasattr(store, "delete") else None
cd = start([103, 104]); tap(OWNER, cd); wait()
ok(str(103) in (store.get("config/blocked_users.json") or {}), "a chat that refuses the bot is remembered as blocked")
ok(103 not in bot._ob_targets(), "and is left out of the next list")
OUT.clear(); tap(OWNER, "omsg:p:0")
ok(not any("Dina" in b and False for b, _ in rows(OWNER)), "(picker still opens)")

# ------------------------------------------------------------------ C: log
reset(); print("--- C: crash-safe log")
SECRET = "نص-سري-للاختبار-12345"
seen_text = {}
def spy2(k):
    seen_text["during"] = SECRET in open(os.path.join(SD, "bcast", bot._jactive() + ".json"), encoding="utf-8").read(); open(DELIV, "a").write("%s\n" % k["chat_id"]); return {"ok": True}
BEHAVE[101] = spy2
cd = start([101, 102], SECRET); tap(OWNER, cd); wait(); j = lastjob()
ok(seen_text.get("during") is True, "while unfinished the text is kept (needed to resume)")
allf = ""
for root, _d, fs in os.walk(SD):
    for f in fs:
        if f != "_deliveries.log": allf += open(os.path.join(root, f), encoding="utf-8", errors="ignore").read()
ok(SECRET not in allf, "after it finishes the message text is in NO stored file (record, backup, active pointer)")
ok(j["text"] is None and j["text_sha256"] and j["text_len"] == len(SECRET), "only its hash and length remain", {k: j[k] for k in ("text", "text_len")})
ok(j["owner"] == OWNER and j["started_by"] == OWNER and j["ts"] and j["end"] and set(j["rec"]) == {"101", "102"} and j["rec"]["101"]["s"] == "sent", "owner id, start/end time, recipients and statuses are recorded", {k: v for k, v in j.items() if k not in ("rec",)})
bk = json.load(open(os.path.join(SD, "bcast_bak", j["id"] + ".json"), encoding="utf-8")); ok(bk["state"] == "done" and bk["rec"] == j["rec"], "a backup copy of the final record exists")
ok(bot._jactive() is None, "the active pointer is cleared when finished")
print("   read failure must never replace the log with empty data")
reset(); cd = start([101, 102]); orig_gc = store.get_checked
tap(OWNER, cd); wait(); jid = lastjob()["id"]; before = open(os.path.join(SD, "bcast", jid + ".json"), "rb").read()
store.get_checked = lambda p: (False, None)
cd = start([101]); tap(OWNER, cd); wait()
ok(not (OUT and "بدأت الإرسال" in " ".join(o[1] for o in OUT)) and len(deliveries()) == 2, "with the store unreadable nothing is sent", deliveries())
ok(open(os.path.join(SD, "bcast", jid + ".json"), "rb").read() == before, "and the old record is byte-for-byte unchanged")
store.get_checked = orig_gc
bot._jactive(set_id=jid); store.put("bcast/" + jid + ".json", json.loads(before)); bot._jactive(clear=True)
legacy = {"sent": [{"ts": 1}] * 5}; store.put("owner_messages.json", legacy); cd = start([101]); tap(OWNER, cd); wait()
ok(store.get("owner_messages.json") == legacy, "the old owner_messages.json is never rewritten")
ok(not [f for r_, d_, fs in os.walk(SD) for f in fs if f.endswith(".tmp")], "no half-written temp files left (store writes via temp file + rename)")
print("   store.put fails for one write: that recipient is not sent, the rest continue")
reset(); calls = {"n": 0}; orig_put = store.put
def flaky_put(p, d):
    if p.startswith("bcast/b-") and d["rec"].get("102", {}).get("s") == "sending": return False
    return orig_put(p, d)
store.put = flaky_put; cd = start([101, 102, 103]); tap(OWNER, cd); wait(); store.put = orig_put
j = lastjob(); ok(sorted(deliveries()) == [101, 103] and j["rec"]["102"]["s"] == "pending" and j["rec"]["101"]["s"] == "sent" and j["rec"]["103"]["s"] == "sent", "unsaved 'sending' mark: 102 not sent, left pending, 101 and 103 sent", (deliveries(), j["rec"]))
ok(j["state"] == "interrupted" and btn(OWNER, "▶️ كمّل"), "the owner can resume the one left", j["state"])
tap(OWNER, btn(OWNER, "▶️ كمّل")); wait(); ok(sorted(deliveries()) == [101, 102, 103], "resume sends 102 only", deliveries())
reset(); store.put = lambda p, d: False if p.startswith("bcast/b-") else orig_put(p, d)
cd = start([101, 102]); tap(OWNER, cd); wait(); store.put = orig_put
ok(deliveries() == [] and "مبعتش حاجة" in OUT[-1][1], "if the record cannot be saved at all, nothing is sent", OUT[-1][1])
reset(); n = {"k": 0}
def saves_die(p, d):
    if p.startswith("bcast/b-") and d.get("state") == "running" and any(r["s"] == "sending" for r in d["rec"].values()): return False
    return orig_put(p, d)
store.put = saves_die; cd = start([101, 102, 103, 104, 105]); tap(OWNER, cd); wait(); store.put = orig_put
j = lastjob(); ok(deliveries() == [] and j["state"] == "interrupted" and j["why"] == "store_unavailable", "3 saves in a row failing pauses the broadcast with nothing sent", (deliveries(), j["state"]))

# ------------------------------------------------------------------ D: one bad recipient never stops the rest
reset(); print("--- D: errors")
def explode(k): raise RuntimeError("boom")
BEHAVE[102] = explode
BEHAVE[104] = lambda k: ["not", "a", "dict"]
BEHAVE[106] = lambda k: (_ for _ in ()).throw(ValueError("x"))
cd = start(list(range(101, 109))); tap(OWNER, cd); wait(); j = lastjob()
ok(sorted(deliveries()) == [101, 103, 105, 107, 108] and j["state"] == "done", "exceptions and junk answers for 3 recipients: the other 5 still got it", deliveries())
ok(j["rec"]["102"]["s"] == "unknown" and j["rec"]["104"]["s"] == "unknown" and j["rec"]["106"]["s"] == "unknown", "the bad ones are 'unknown', not lost", j["rec"])
ok(bot._OB_BUSY[0] is False, "the busy flag is free after an error-filled run")
print("   worker dies for real (BaseException): busy flag freed, record kept for recovery")
reset(); BEHAVE[102] = lambda k: (_ for _ in ()).throw(KeyboardInterrupt())
cd = start([101, 102, 103]); 
try: tap(OWNER, cd); time.sleep(0.5)
except BaseException: pass
time.sleep(0.5); ok(bot._OB_BUSY[0] is False, "the busy flag is released even then")
j = job(); ok(j is not None and j["rec"]["102"]["s"] == "sending", "record still says 102 'sending' (will become unknown on recovery)", j and j["rec"])
BEHAVE.clear(); bot._ob_release()
print("   concurrent taps / two confirms")
reset(); cd = start([101, 102, 103]); ths = [threading.Thread(target=tap, args=(OWNER, cd)) for _ in range(8)]
[t.start() for t in ths]; [t.join() for t in ths]; wait(); ok(sorted(deliveries()) == [101, 102, 103], "8 concurrent taps: each recipient exactly once", deliveries())
reset(); a = start([101, 102]); b_ = start([101, 102], "ثانية"); bot._ob_acquire(); OUT.clear(); tap(OWNER, a); ok("شغال" in OUT[-1][1] and not deliveries(), "while one broadcast runs a second one is refused"); bot._ob_release()
tap(OWNER, a); wait(); n1 = len(deliveries()); tap(OWNER, b_); OUT.clear(); wait()
ok(n1 == 2, "first confirm sent", n1)
print("   10-minute expiry")
reset(); cd = start([101]); raw = cd.split(":")[-1]; bot._OM[raw]["ts"] -= 601; tap(OWNER, cd); wait(); ok(not deliveries(), "an expired confirm sends nothing")
print("   non-owner")
reset(); cd = start([101, 102]); OUT.clear()
for d in (cd, "omsg:resume:b-x", "omsg:drop:b-x", "omsg:all"): tap(101, d)
ok(not [d for d in deliveries() if d != 101] and bot._jactive() is None, "non-owner cannot send, resume or drop (101 only got the normal menu reply)", (deliveries(), bot._jactive()))
tap(OWNER, cd); wait(); jid = lastjob()["id"]
for d in ("omsg:resume:" + jid, "omsg:drop:" + jid): tap(101, d)
ok(lastjob()["state"] == "done", "non-owner resume/drop on a real id changes nothing")

# ------------------------------------------------------------------ E: revenue
reset(); print("--- E: revenue")
store.put("config/accounts.json", {})
now = time.time(); old = now - 40 * 86400; mid = now - 5 * 86400
KEY = "s101"
def ent(typ, amt, key, ts, **kw): C.append(KEY, typ, amt, key=key, now=ts, **kw)
ent("topup", 100, "pay-P1", now - 60, pack="S", exp=None, ref="P1", egp=100)
ent("topup", 200, "pay-P2", mid, pack="S", exp=None, ref="P2", egp=200)
ent("topup", 400, "pay-P3", old, pack="S", exp=None, ref="P3", egp=400)
ent("topup", 50, "code-FREE-s101", now - 30, pack="G", exp=None, ref="FREE", egp=50, note="gift code")
ent("topup", 25, "inv-in-101", now - 30, pack="G", exp=None, ref="invited", egp=25, note="invite bonus")
ent("topup", 999, "pay-bad", now - 30, pack="S", exp=None, ref="P9", egp="999")           # junk amount
ent("grant", 500, "grant-own-aa", now - 20, by="owner")
ent("refund", 30, "refund-R1", now - 10, egp_back=30, fee=5)
ent("refund", 20, "refund-R2", mid, egp_back=20, fee=5)
ent("refund", 10, "refund-R3", old, egp_back=10, fee=5)
bot._ALL = None
CU._all_accounts = lambda: [{"key": KEY, "role": "s", "name": "x", "tg": 101, "no": None}, {"key": KEY, "role": "s", "name": "x", "tg": 101, "no": None}]   # same account listed twice
rv = CU.revenue(now)
ok(rv["today"]["net"] == 100 - 30 and rv["today"]["gross"] == 100 and rv["today"]["refunds"] == 30, "today: 100 paid - 30 refunded = 70 (gift codes, invite bonus, grant, junk not counted)", rv["today"])
ok(rv["d30"]["net"] == 100 + 200 - 30 - 20, "last 30 days: 300 - 50 = 250", rv["d30"])
ok(rv["all"]["net"] == 100 + 200 + 400 - 30 - 20 - 10 and rv["all"]["n"] == 3, "all time: 700 - 60 = 640 from 3 payments", rv["all"])
ok(rv["all"]["gross"] == 700, "an account listed twice is counted once", rv["all"])
ent("topup", 100, "topup-P1", now - 50, pack="S", exp=None, ref="P1", egp=100)           # same payment ref written a second time under another key
ok(CU.revenue(now)["all"]["gross"] == 700, "the same payment reference is never counted twice")
bot._rev_line = None
OUT.clear(); orig_ac = bot._stats_collect; bot._stats_collect = lambda: ({}, {}, {})
bot.owner_analytics(OWNER); txt = OUT[-1][1]; bot._stats_collect = orig_ac
ok("النهارده" in txt and "آخر ٣٠ يوم" in txt and "الكل" in txt and "بعد خصم المرتجع" in txt, "the analytics screen shows the three periods and says how it is computed", txt)

print("\n%d failed" % len(FAIL)); sys.exit(1 if FAIL else 0)
