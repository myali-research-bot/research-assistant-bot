"""Signup: a username of lowercase latin letters, digits and dots, and a password of 8 characters or more.

The rules are checked one by one so each refusal names its exact cause, and the accounts that already exist
(name + 8-character PIN) must keep logging in exactly as before: the PIN rule is never applied to a password
account and the password rule is never applied to a PIN account.

Live path: bot.dispatch (the same entry a Telegram update takes), real commerce/commerce_ui, a fake store, no network.
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, commerce as C, commerce_ui as CU

FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)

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

import teststore
F = Fake(); C._cfg["v"] = None
teststore.install(F)
bot.store = F
F.put("config/limits.json", {"per_hour": 0, "per_day": 0})
bot.RL_MAX = 10 ** 9
bot._stats_touch = lambda c, *a, **k: None
bot.register_user = lambda m: None
OUT = []
bot.tg = lambda m, **k: (OUT.append((m, k)) or {"ok": True, "result": {"message_id": len(OUT)}})
N = [0]
def send(cid, text):
    N[0] += 1; OUT.clear()
    bot.dispatch({"update_id": 9500 + N[0], "message": {"message_id": 80 + N[0], "chat": {"id": cid, "type": "private"},
                                                       "from": {"id": cid, "first_name": "t"}, "text": text}})
    time.sleep(0.3)
    return [k.get("text", "") for m, k in OUT if k.get("text")]
def last(cid):
    return CU.B.state.get(cid, {}).get("await") or ""

# ---------------------------------------------------------------- 1. the username rule, cause by cause
good = ["ali.99", "mohamed", "a.b1", "sara_2004".replace("_", "."), "x" * 20, "abc"]
for u in good:
    ok(C.username_error(u) == "", "username accepted: %s" % u[:24], C.username_error(u))
bad = [("Ali", "upper"), ("ALI", "upper"), ("ali 99", "space"), ("علي", "ar_letters"), ("علي99", "ar_letters"),
       ("ali٩٩", "ar_digits"), ("ali-99", "symbol"), ("ali_99", "symbol"), ("ali@x", "symbol"),
       ("9ali", "start"), (".ali", "start"), ("ab", "length"), ("x" * 21, "length"), ("", "empty")]
for u, want in bad:
    got = C.username_error(u)
    ok(got == want, "username %r refused as %s" % (u[:24], want), got)

# ---------------------------------------------------------------- 2. the password rule: 8 or more, no ceiling
ok(C.password_error("1234567") == "short", "a 7-character password is short")
ok(C.password_error("") == "short", "an empty password is short")
ok(C.password_error("12345678") == "", "8 characters are enough")
ok(C.password_error("x" * 40) == "", "there is no upper limit (40 characters)")
ok(C.password_error("كلماااات") == "", "a long non-latin password is allowed: only the length is a rule")

# ---------------------------------------------------------------- 3. each refusal says its own cause
ok("كبير" in CU.username_error_text("upper"), "the uppercase refusal names the uppercase")
ok("عربي" in CU.username_error_text("ar_letters"), "the Arabic refusal names the Arabic")
ok("نقطة" in CU.username_error_text("symbol"), "the symbol refusal names what is allowed")
ok("20" in CU.username_error_text("length"), "the length refusal names the range")
ok("8" in CU.password_error_text("short"), "the short password refusal names the minimum")

# ---------------------------------------------------------------- 4. an old account (name + 8-char PIN) still logs in
no_old, _ = C.create_account("olduser", None, None, C.pin_record("abcd1234", "abcd1234"), role="s")
a_old = C.get_account(no_old)
ok(not a_old.get("auth"), "an old-style account is not marked as a password account", a_old.get("auth"))
r = C.login("olduser", "abcd1234", 555001)
ok(r[0] == "ok", "the old 8-character PIN still logs in", r)
r = C.login("olduser", "abcd1234", 555002)
ok(r[0] == "ok", "and it logs in again from another chat", r)
r = C.login("olduser", "shortpw", 555003)
ok(r[0] == "bad", "a wrong secret is still refused", r)

# ---------------------------------------------------------------- 5. a new account: username + password of any length >= 8
pw = "this-is-a-long-password-2026"
no_new, _ = C.create_account("new.user", None, None, C.password_record(pw, pw), role="s")
a_new = C.get_account(no_new)
ok(a_new.get("auth") == "password", "the new account is marked as a password account", a_new.get("auth"))
ok(pw not in json.dumps(a_new), "the password itself is never stored")
r = C.login("new.user", pw, 555004)
ok(r[0] == "ok", "the long password logs in (no 8-character ceiling)", r)
r = C.login("new.user", pw[:-1], 555005)
ok(r[0] == "bad", "a wrong password is refused", r)
r = C.login("new.user", "12345678", 555006)
ok(r[0] == "bad", "another 8-character PIN is not accepted for a password account", r)
try:
    C.password_record("short", "short"); ok(False, "a short password is refused when the account is made")
except C.Refused as ex:
    ok(str(ex) == "pw_short", "a short password is refused when the account is made", str(ex))
try:
    C.password_record("longenough1", "longenough2"); ok(False, "the two entries must match")
except C.Refused as ex:
    ok(str(ex) == "pw_mismatch", "the two entries must match", str(ex))

# ---------------------------------------------------------------- 6. the signup screen states the rules before the input
CID = 880001
OUT.clear()
CU.start_student(CID)
msgs = [k.get("text", "") for m, k in OUT if k.get("text")]
ok(any("حروف إنجليزي صغيرة" in t and "20" in t for t in msgs), "the username step shows its rules in one line", msgs)
ok(last(CID) == "cm:sname", "and it waits for the username", last(CID))

# ---------------------------------------------------------------- 7. the name step refuses with the exact cause, and keeps the step open
CU.B.state[CID] = {"await": "cm:sname"}
msgs = send(CID, "Ali")
ok(any(CU.username_error_text("upper") in t for t in msgs), "a capital letter is refused with its own line", msgs)
ok(last(CID) == "cm:sname", "and the username step stays open", last(CID))
msgs = send(CID, "ali.99")
ok(any("ابعت رقمك" in t for t in msgs), "a good username moves on to the phone step", msgs)

# ---------------------------------------------------------------- 8. the password step: short refused, 8+ accepted twice
P = f"r{int(time.time() * 1000)}-{CID}"
CU._reg_put(P, {"id": P, "cid": CID, "kind": "stu", "name": "ali.99", "status": "await_phone", "ts": time.time()})
CU.B.state[CID] = {"await": f"cm:pw1:{P}"}
msgs = send(CID, "1234567")
ok(any(CU.password_error_text("short") in t for t in msgs), "a 7-character password is refused with the minimum", msgs)
ok(last(CID) == f"cm:pw1:{P}", "and the password step stays open", last(CID))
msgs = send(CID, "12345678")
ok(last(CID) == f"cm:pw2:{P}", "8 characters move on to the confirmation", (last(CID), msgs))
msgs = send(CID, "12345678")
ok(any("تم تسجيل حسابك" in t for t in msgs), "the signup finishes", msgs)
acct = CU.acct_of(CID)
rec = C.get_account(acct) if acct else None
ok(bool(rec) and rec.get("auth") == "password", "the finished account is a password account", (acct, (rec or {}).get("auth")))
ok(bool(rec) and rec.get("name") == "ali.99", "and it carries the username he chose", (rec or {}).get("name"))
r = C.login("ali.99", "12345678", 880001) if acct else ("none",)
ok(r[0] == "ok", "the new account logs in with the password he typed", r)

# ---------------------------------------------------------------- 9. the paid merchant request keeps its 8-character PIN
MID = 880002; P2 = "pTEST-merch"
CU._reg_put(P2, {"id": P2, "cid": MID, "kind": "merch", "pack": "A", "name": "مكتب النور", "status": "await_phone", "ts": time.time()})
CU.on_phone({"chat": {"id": MID}, "from": {"id": MID}, "message_id": 91,
             "contact": {"user_id": MID, "phone_number": "+201112223344"}}, MID, P2)
ok((CU.B.state.get(MID) or {}).get("await", "").startswith(f"cm:pin1:{P2}"),
   "the merchant request still asks for its 8-character PIN, not a password", CU.B.state.get(MID))

# ---------------------------------------------------------------- 10. the login screen takes the password exactly as typed
LONG = "x" * 40 + "-tail-1234"          # 49 characters: the signup accepts it, so login must too
no_l, _ = C.create_account("long.pass", None, None, C.password_record(LONG, LONG), role="s")
CID3 = 880003
CU.on_login_no(CID3, "long.pass")
CU.on_login_pin({"chat": {"id": CID3}, "from": {"id": CID3}, "message_id": 5, "text": LONG}, CID3, "long.pass")
ok(CU.acct_of(CID3) == no_l, "a 49-character password logs in from the login screen", (CU.acct_of(CID3), no_l))
SP = "pw-with-space "
no_s, _ = C.create_account("space.pass", None, None, C.password_record(SP, SP), role="s")
CID4 = 880004
CU.on_login_no(CID4, "space.pass")
CU.on_login_pin({"chat": {"id": CID4}, "from": {"id": CID4}, "message_id": 6, "text": SP}, CID4, "space.pass")
ok(CU.acct_of(CID4) == no_s, "a password with a trailing space logs in exactly as typed", (CU.acct_of(CID4), no_s))

# ---------------------------------------------------------------- 11. the old numeric PIN keeps its paste tolerance, and only it
no_p, _ = C.create_account("legacy.pin", None, None, C.pin_record("abcd1234", "abcd1234"), role="s")
r = C.login("legacy.pin", "abcd1234 ", 880005)
ok(r[0] == "ok", "an old numeric PIN pasted with a trailing space still logs in", r)
PW3 = "nospace-pw1"
no_q, _ = C.create_account("plain.pass", None, None, C.password_record(PW3, PW3), role="s")
r = C.login("plain.pass", PW3 + " ", 880006)
ok(r[0] == "bad", "a password account never gets that strip: one extra space is a wrong password", r)

print()
print("ALL SIGNUP USERNAME/PASSWORD CHECKS PASSED" if not FAIL else ("FAILED: %d" % len(FAIL)))
sys.exit(1 if FAIL else 0)
