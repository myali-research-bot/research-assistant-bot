import json, time, sys, re, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the code lives one folder up
import commerce as C
class Fake:
    def __init__(s): s.f = {}; s.fail_create = 0; s.fail_get = False
    def create(s, p, d):
        if s.fail_create > 0: s.fail_create -= 1; return False
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None):
        if s.fail_get: return default
        return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None)
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]
F = Fake(); C.S = F
ok = 0
def chk(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name); ok += bool(cond)
    if not cond: sys.exit(1)
DAY = 86400; T0 = 1_800_000_000
# prices
chk("research 4 pages student 30", C.student_price("research", 4) == 30)
_last_mx, _last_egp = C.cfg()["prices"]["research"][-1]
chk("research above its last band keeps charging by the page (tail)", C.student_price("research", _last_mx + 1) == _last_egp + C.TAIL_EGP)
chk("a service with no tail is not sellable above its last band", C.student_price("cv", C.cfg()["prices"]["cv"][-1][0] + 1) is None)
chk("merchant 40% off: 30 -> 18", C.points_for("research", 4, True) == 18)
chk("student 30 -> 30", C.points_for("research", 4, False) == 30)
chk("cv merchant 60 -> 36", C.points_for("cv", 1, True) == 36)
# account + pin
NM = {}
no, pin = C.create_account("Ahmed"); NM[no] = "Ahmed"
chk("account no is 4 digits non sequential-looking", re.fullmatch(r"[1-9]\d{3}", no) is not None)
chk("pin is 8 characters and passes the pin rules", re.fullmatch(r"[A-Za-z0-9]{8}", pin) is not None and C.valid_pin(pin))
raw = F.f[f"accounts/{no}.json"]
chk("pin never stored plain", pin not in raw)
import hashlib
nos = {C.create_account("shop" + hashlib.md5(str(i).encode()).hexdigest()[:9])[0] for i in range(40)}
chk("40 more accounts all unique numbers", len(nos) == 40 and no not in nos)
r = C.login(NM[no], pin, 111, now=T0)
chk("login ok links tg", r[0] == "ok" and C.get_account(no)["tg"] == 111 and r[2] is None)
r = C.login(NM[no], pin, 222, now=T0 + 10)
chk("login from new tg moves account and reports old tg", r[0] == "ok" and r[2] == 111 and C.get_account(no)["tg"] == 222)
chk("old tg no longer owns account", C.account_of_tg(111) is None and C.account_of_tg(222)["no"] == no)
# lockout: only the account's own chat can escalate it - a stranger who knows the number must never lock him out
bad = "11112222" if pin != "11112222" else "33334444"
own = C.get_account(no)["tg"]      # the chat that holds the account after the device move above
C.TGTRY.clear()
for i in range(3): C.login(NM[no], bad, 333 + i * 1000, now=T0 + 90 + i)
chk("wrong PINs from a stranger chat do not lock the account", C.login(NM[no], pin, own, now=T0 + 95)[0] == "ok")
chk("...and the stranger's attempts are recorded for the owner", C.get_account(no).get("foreign", {}).get("n") == 3)
C.TGTRY.clear()
for i in range(3): C.login(NM[no], bad, own, now=T0 + 100 + i)
chk("3 wrong PINs from the account's own chat = locked 15 min", C.login(NM[no], pin, own, now=T0 + 110)[0] == "locked")
chk("lock survives restart (persisted)", C.get_account(no)["lock_until"] > T0 + 110)
chk("correct pin ok after lock expires", C.login(NM[no], pin, own, now=T0 + 100 + 2 + 901)[0] == "ok")
no2, pin2 = C.create_account("Sara")
for i in range(10):
    C.TGTRY.clear(); C.login("Sara", "00001111", 5, now=T0 + 5000 + i * 5000)
chk("10 wrong = frozen", C.get_account(no2)["status"] == "frozen")
chk("frozen refuses even the right pin", C.login("Sara", pin2, 5, now=T0 + 99999999)[0] == "frozen")
newpin = C.owner_reset_pin(no2)
chk("owner reset unfreezes with new pin", C.login("Sara", newpin, 6, now=T0 + 99999999)[0] == "ok")
C.TGTRY.clear()
for i in range(5): C.login("نيك", "00000000", 77, now=T0 + i)
chk("per-telegram rate limit", C.login("نيك", "00000000", 77, now=T0 + 6)[0] == "slow")
chk("bad number gives generic bad", C.login("abcd", "00000000", 78, now=T0)[0] == "bad")
chk("pin validator rejects trivial", not C.valid_pin("12345678") and not C.valid_pin("11111111") and not C.valid_pin("1234") and C.valid_pin("48201937"))
# ledger
m = no
t = T0
C.topup(m, "A", "VC-1001", now=t)
chk("pack A gives 1000", C.balance(m, t + 1) == 1000)
chk("duplicate transfer ref not credited twice", (C.topup(m, "A", "VC-1001", now=t + 5) is not None) and C.balance(m, t + 6) == 1000)
h = C.hold(m, "job-1", 300, now=t + 10)
chk("hold reserves points", C.balance(m, t + 11) == 700)
chk("hold replay after restart is idempotent", C.hold(m, "job-1", 300, now=t + 12)["id"] == h["id"] and C.balance(m, t + 13) == 700)
C.settle(m, "job-1", now=t + 20); C.settle(m, "job-1", now=t + 21)
chk("settle twice = charged once", C.balance(m, t + 22) == 700)
C.hold(m, "job-2", 200, now=t + 30)
C.release(m, "job-2", now=t + 31, why="failed")
chk("failure releases the hold (refund on failure)", C.balance(m, t + 32) == 700)
chk("release after settle does nothing", C.release(m, "job-1", now=t + 33) is None and C.balance(m, t + 34) == 700)
try: C.hold(m, "job-3", 5000, now=t + 40); chk("insufficient refused", False)
except C.Refused as e: chk("insufficient refused", e.why == "insufficient")
# store failure must refuse, never assume
F.fail_create = 3
try: C.hold(m, "job-4", 10, now=t + 50); chk("write failure refuses", False)
except C.StoreError: chk("write failure raises (job must not start)", C.balance(m, t + 51) == 700)
F.fail_create = 0
# restart: rebuild from files only
C.ENT.clear()
chk("balance identical after restart (rebuilt from files)", C.balance(m, t + 60) == 700)
# expiry and carry-over
t1 = T0 + 40 * DAY
chk("pack A leftover expires after a month if no recharge", C.balance(m, t1) == 0)
n3, _p = C.create_account("Omar")
C.topup(n3, "A", "VC-2001", now=T0); C.hold(n3, "j", 400, now=T0 + 10); C.settle(n3, "j", now=T0 + 11)
C.topup(n3, "A", "VC-2002", now=T0 + 20 * DAY)
chk("timely recharge carries leftover: 600 + 1000", C.balance(n3, T0 + 21 * DAY) == 1600)
chk("carried leftover lives with the new expiry", C.balance(n3, T0 + 49 * DAY) == 1600 and C.balance(n3, T0 + 51 * DAY) == 0)
n4, _p = C.create_account("Mona")
C.topup(n4, "B", "IP-1", now=T0)
chk("pack B never expires", C.balance(n4, T0 + 900 * DAY) == 1000)
C.topup(n4, "A", "IP-2", now=T0 + 1)
C.hold(n4, "x", 1500, now=T0 + 2); C.settle(n4, "x", now=T0 + 3)
chk("consumption uses the expiring bucket first", C.compute(C.entries(n4), T0 + 3)["available"] == 500
    and C.balance(n4, T0 + 60 * DAY) == 500)
# refund
try: C.refund(n4, 100, "R-1", now=T0 + 5 * DAY); chk("refund within balance ok", C.balance(n4, T0 + 5 * DAY + 1) == 400)
except Exception as e: chk("refund ok " + repr(e), False)
rf = [e for e in C.entries(n4) if e["type"] == "refund"][0]
chk("refund records 50 EGP fee: 100 pts -> 50 EGP back", rf["egp_back"] == 50 and rf["fee"] == 50)
# reconcile + stale
C.hold(n4, "stuck", 50, now=T0 + 6 * DAY)
rep = C.reconcile(T0 + 6 * DAY + 3 * 3600)
mine = [r for r in rep if r["no"] == n4][0]
chk("reconcile shows stale hold, no mismatch", mine["stale"] == 1 and not mine["mismatch"])
chk("stale hold can be released by the reaper", C.release(n4, "stuck", now=T0 + 7 * DAY, why="stale") is not None and C.balance(n4, T0 + 7 * DAY + 1) == 400)
# read failure must not look like zero for accounts
F.fail_get = True
chk("unreadable account is None (caller must refuse, not assume)", C.get_account(n4) is None)
F.fail_get = False

# ---- account names: unique, similar refused, Arabic allowed, name is the login
chk("name valid english", C.check_name("Mohamed2026")[0])
for bad,why in (("ab","length"),("a"*25,"length"),("ahmed!","chars"),("12345","letters"),("  ","length"),("a1","length")): chk(f"invalid name {bad!r} -> {why}", C.check_name(bad)==(False,why))
chk("exact same name refused", C.check_name("Ahmed")==(False,"taken"))
chk("case/space differences refused", C.check_name("  AHMED ")[1]=="taken" and C.check_name("a h m e d")[1]=="taken")
chk("symbol differences refused", C.check_name("Ah.med")[1]=="taken" and C.check_name("ahmed_")[1]=="taken")
C.create_account("سارة محمد")
chk("arabic name allowed and stored", C.check_name("ورده")[0] and C.login("سارة محمد","00000000",1,now=T0)[0]=="bad")
chk("arabic letter variants refused", C.check_name("ساره محمد")[1]=="taken" and C.check_name("سارة  مُحَمَّد")[1]=="taken")
C.create_account("أحمد إبراهيم"); chk("أحمد vs احمد refused", C.check_name("احمد ابراهيم")[1]=="taken" and C.check_name("احمد ابراهيمى")[1]=="taken")
C.create_account("مصطفى كمال"); chk("ى vs ي refused", C.check_name("مصطفي كمال")[1]=="taken")
C.create_account("store٧٧٧"); chk("arabic-indic digits equal ascii", C.check_name("store777")[1]=="taken")
chk("one letter apart refused (5+ chars)", C.check_name("Ahmedd")[1]=="taken")
C.create_account("Zoe9"); chk("short names differ by one letter allowed", C.check_name("Zoa9")[0])
chk("same name different trailing digits refused", C.check_name("Ahmed77")[1]=="taken" and C.check_name("Ahmed1")[1]=="taken")
chk("clearly different name allowed", C.check_name("Karim Store")[0])
try: C.create_account("ahmed"); chk("exact duplicate raises", False)
except C.Refused as ex: chk("exact duplicate raises Refused", ex.why=="name_taken")
try: C.create_account("x!"); chk("invalid raises", False)
except C.Refused as ex: chk("invalid name raises Refused", ex.why.startswith("name_"))
chk("login works with name in other case/spacing", C.login("  aHmEd ", "00000000", 4242, now=T0)[0]=="bad" and C.resolve("AHMED")["no"]==no)
chk("account number alone does not log in", C.login(no, pin, 4243, now=T0+1)[0]=="bad")
chk("owner commands resolve by number or name", C.find(no)["no"]==no and C.find("ahmed")["no"]==no and C.find("nobody") is None)
chk("names persisted as files", any(k.startswith("names/") for k in F.f))
F.fail_create = 2
try: C.create_account("Rare Name Co")
except Exception: pass
F.fail_create = 0
chk("failed account write gives the name back", C.check_name("Rare Name Co")[0])
print("ALL", ok, "CHECKS PASS")
