"""Server-side proof for the login gate: the refusal must happen in commerce.login, not in the keyboard.

Nothing here goes through bot.py or a chat handler. Every check calls the same function the bot calls
and looks at what it returns, so a UI that hides a button cannot make any of these pass.
"""
import os, sys, json

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]


F = Fake()
import commerce as C
C.S = F

ok = 0; bad = 0
def chk(name, cond, info=""):
    global ok, bad
    if cond: ok += 1; print("PASS " + name)
    else: bad += 1; print("FAIL " + name, "" if cond else info)

PIN = "Ab12Cd34"
SALT = "aa" * 16
NO = "1001"
OWNER_CHAT = 700
STRANGER = 702
T0 = 1_800_000_000


_NO, _ = C.create_account("Test Merchant", tg_id=OWNER_CHAT, phone="01012345678",
                           pin_rec=C.pin_record(PIN, PIN), role="m")
NO = str(_NO)
IDENT = "Test Merchant"   # login takes the name or the phone, the same identifier the user types


def fresh(tg=OWNER_CHAT):
    """The same merchant account, claimed by one chat, with no failed attempts."""
    a = C.get_account(NO)
    a.update({"tg": tg, "status": "active", "fails": 0, "lock_until": 0})
    a.pop("foreign", None)
    F.put(f"accounts/{NO}.json", a)
    C.TGTRY.clear()


def acct(): return F.get(f"accounts/{NO}.json")


# 1. the positive control: the gate does open for the right PIN, so a refusal below means something
fresh()
r = C.login(IDENT, PIN, OWNER_CHAT, now=T0)
chk("correct account + correct PIN opens the session", r[0] == "ok" and r[1] == NO, r)

# 2. twelve wrong PINs from the account's own chat, with time passing so the per-chat throttle
#    and the lock window are not what stops it: the lock ladder itself must
fresh()
codes = []
t = T0
for i in range(12):
    t += 700                      # outside the 600 s per-chat window, and past any 15-minute lock
    codes.append(C.login(IDENT, "Wr0ngPin%d" % i, OWNER_CHAT, now=t)[0])
chk("12 wrong PINs never open a session", "ok" not in codes, codes)
chk("the account is locked or frozen by then", acct().get("status") == "frozen" or acct().get("lock_until", 0) > 0, acct())
chk("wrong PINs are counted on the account, not only per chat", acct().get("fails", 0) >= 3 or acct().get("status") == "frozen", acct().get("fails"))

# 3. while locked, the RIGHT PIN is still refused: the lock is server-side state, not a hidden button
r = C.login(IDENT, PIN, OWNER_CHAT, now=t + 1)
chk("the right PIN is refused while the account is locked", r[0] in ("locked", "frozen"), r)

# 4. an account number that does not exist gets the same answer as a wrong PIN
C.TGTRY.clear()
r = C.login("No Such Name", PIN, OWNER_CHAT, now=T0)
chk("unknown account is refused with the same answer", r[0] == "bad", r)

# 5. a stranger guessing cannot lock or freeze the owner's account, and never gets in
fresh()
outs = []
t = T0
for i in range(12):
    t += 700
    outs.append(C.login(IDENT, "Wr0ng%d" % i, STRANGER, now=t)[0])
chk("a stranger's 12 guesses never open a session", "ok" not in outs, outs)
chk("a stranger cannot lock the owner out", acct().get("status") == "active" and acct().get("lock_until", 0) == 0, acct())
chk("a stranger's guesses are recorded on the account", acct().get("foreign", {}).get("n", 0) > 0, acct().get("foreign"))
chk("the owner's own PIN still works afterwards", C.login(IDENT, PIN, OWNER_CHAT, now=t + 1)[0] == "ok")

# 6. the per-chat throttle stops a fast burst before any PIN comparison
fresh()
burst = [C.login(IDENT, "Wr0ng%d" % i, OWNER_CHAT, now=T0 + i)[0] for i in range(8)]
chk("a fast burst is throttled", burst.count("slow") > 0, burst)
chk("no burst attempt opens a session", "ok" not in burst, burst)

print("TOTAL", ok + bad, "PASSED", ok, "FAILED", bad)
sys.exit(1 if bad else 0)
