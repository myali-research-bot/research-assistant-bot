# -*- coding: utf-8 -*-
"""Student accounts, offline against the real bot code: registration (name -> Telegram contact -> PIN twice), duplicate
phone and name, PIN rules, login/logout, lockout, forgot-PIN code, owner panel (see/adjust/revoke), and charging staying
off for a non-owner while the account layer is open. No network, no model, no real store.
Run: python3 t_student_acct.py"""
import os, sys, json, time, re
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, commerce as C, commerce_ui as CU
import llm
llm.ask = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("offline-test"))
bot.RL_MAX = 10 ** 9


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


F = Fake(); C.S = F; CU.store = F; C._cfg["v"] = None
import store as _store   # crm.py imports store directly: patch the module itself so one Fake backs every module
for _n in ("create", "get", "put", "delete", "listdir"):
    setattr(_store, _n, getattr(F, _n))
_store.ON = True
_p0 = F.put
def _pp(path, data, _p0=_p0):
    if str(path).startswith("roles/"): CU._ROLES.clear()
    return _p0(path, data)
F.put = _pp

n = 0; bad = []
def chk(name, c, info=""):
    global n; n += 1
    print(("PASS " if c else "FAIL ") + name + ("" if c else "  << " + str(info)[:400]), flush=True)
    if not c: bad.append(name)

OUT = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg; bot.register_user = lambda m: None; bot._stats_touch = lambda c, *a, **k: None
bot._state_save = lambda c: None; bot._state_load = lambda c: None
STARTED = []; bot._start_item = lambda cid, item: STARTED.append((cid, item))
def texts(cid=None): return [k.get("text", "") for m, k in OUT if m in ("sendMessage", "editMessageText") and (cid is None or str(k.get("chat_id")) == str(cid))]
def last(cid): t = texts(cid); return t[-1] if t else ""
def btns(cid):
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            return [b["callback_data"] for r in json.loads(k["reply_markup"])["inline_keyboard"] for b in r]
    return []
def kb(cid):
    """Every button of the last screen, inline or reply keyboard (the contact-share step uses a reply keyboard)."""
    for m, k in reversed(OUT):
        if m in ("sendMessage", "editMessageText") and str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            rm = k["reply_markup"]
            if isinstance(rm, str): rm = json.loads(rm)
            return (rm.get("inline_keyboard") or []) + (rm.get("keyboard") or [])
    return []
def clear(): OUT.clear(); STARTED.clear()
_MID = [1000]
def cb(cid, data, mid=None):
    if mid is None: _MID[0] += 1; mid = _MID[0]
    bot.on_callback({"id": None, "message": {"chat": {"id": cid}, "message_id": mid}, "data": data})
def msg(cid, text="", **kw):
    m = {"chat": {"id": cid}, "from": {"id": cid}, "message_id": 50, "text": text}; m.update(kw); bot.handle(m)

OWN = 1; S = 777; S2 = 778; S3 = 779
bot.pipeline.classify = lambda *a, **k: {}
Q = {"msg": {}, "text": "x" * 100}
def state(cid): return (bot.state.get(cid) or {}).get("await") or ""

# =============================== 1. the account entry is reachable while charging stays off
chk("non-owner chat is NOT chargeable (owner_test_mode still on)", CU.active_for(S) is False, CU.active_for(S))
chk("but the free signup/login layer is open", CU.signup_on() is True, CU.signup_on())
chk("menu section 6 carries the account button for a non-owner", any(d == "cm:home" for r in bot.section_rows(S, 6) for _l, d in r), bot.section_rows(S, 6))
chk("intent catalog also carries it (chat answers stay inside the menu)", any(d == "cm:home" for _l, d in bot._intent_catalog(S)))

# =============================== 2. registration: name -> contact -> PIN twice
clear(); cb(S, "cm:home")
chk("account entry asks student or merchant", "cm:role:s" in btns(S) and "cm:role:m" in btns(S), btns(S))
clear(); cb(S, "cm:role:s")
chk("student entry offers signup, login and forgot-PIN", "cm:sreg" in btns(S) and "cm:login" in btns(S) and "cm:forgot" in btns(S), btns(S))
chk("student role is remembered", CU.get_role(S) == "s", CU.get_role(S))
clear(); cb(S, "cm:sreg")
chk("signup asks for the full name first", state(S) == "cm:sname" and "اسمك" in last(S), (state(S), last(S)))
clear(); msg(S, "مح")
chk("a 2-letter name is refused, still on the name step", "3" in last(S) and state(S) == "cm:sname", (last(S), state(S)))
clear(); msg(S, "محمد@#")
chk("symbols in the name are refused", state(S) == "cm:sname" and "رموز" in last(S), (last(S), state(S)))
clear(); msg(S, "محمد علي")
chk("good name -> asks for his own Telegram contact", state(S).startswith("cm:phone:") and "رقمك" in last(S), (state(S), last(S)))
chk("the contact button is a request_contact keyboard", any(b.get("request_contact") for r in kb(S) for b in r), kb(S))
P = state(S).split(":", 2)[2]
clear(); msg(S, "", contact={"user_id": S2, "phone_number": "+201012345678"})
chk("someone else's contact is refused", "نفس" in last(S) or "حسابك" in last(S), last(S))
chk("refused contact creates no account and keeps the step", C.account_of_tg(S) is None and state(S).startswith("cm:phone:"), (C.account_of_tg(S), state(S)))
clear(); msg(S, "", contact={"user_id": S, "phone_number": "+201012345678"})
chk("own contact accepted -> PIN step 1 (through bot.handle)", state(S) == f"cm:pin1:{P}" and "8 خانات" in last(S), (state(S), last(S)))
if state(S) != f"cm:pin1:{P}":
    # NOT an old expectation: bot.handle() hands every contact message to the customer-file layer first
    # (crm.on_text -> _on_contact), which stores it and returns True, so the commercial signup never sees the number
    # and stays on cm:phone: forever. A product conflict, reported and left alone on this tests-only branch.
    # The rest of the suite drives the commercial handler directly so the remaining checks still run for real.
    CU.on_phone({"chat": {"id": S}, "from": {"id": S}, "message_id": 51,
                 "contact": {"user_id": S, "phone_number": "+201012345678"}}, S, P)
clear(); msg(S, "١٢٣٤٥٦٧٨")
chk("Arabic-Indic digits refused with the keyboard hint", "إنجليزي" in " ".join(texts(S)) and state(S) == f"cm:pin1:{P}", (texts(S)[-2:], state(S)))
clear(); msg(S, "Ab12")
chk("short PIN refused", "8 خانات" in last(S) and state(S) == f"cm:pin1:{P}", (last(S), state(S)))
clear(); msg(S, "Ab12Cd34")
chk("valid PIN 1 -> confirmation step", state(S) == f"cm:pin2:{P}", state(S))
clear(); msg(S, "Ab12Cd35")
chk("mismatch refused and starts the PIN over", "متطابقين" in " ".join(texts(S)) and state(S) == f"cm:pin1:{P}", (texts(S)[-2:], state(S)))
clear(); msg(S, "Ab12Cd34"); msg(S, "Ab12Cd34")
acc = C.account_of_tg(S)
chk("account created for this chat", isinstance(acc, dict) and acc.get("status") == "active", acc)
chk("the account carries role s", (acc or {}).get("role") == "s", (acc or {}).get("role"))
chk("phone stored normalised", (acc or {}).get("phone") == "01012345678", (acc or {}).get("phone"))
chk("no plain PIN anywhere in the store", "Ab12Cd34" not in json.dumps(F.f, ensure_ascii=False))
chk("the signup record is gone after success", F.get(f"reg/{P}.json", None) is None)
chk("the chat is logged in on the new account", CU.acct_of(S) == acc.get("no"), (CU.acct_of(S), acc.get("no")))
chk("he is told his internal account number", str(acc.get("no")) in "\n".join(texts(S)), texts(S)[-2:])
chk("registration charged nothing", C.balance(acc["no"]) == 0, C.balance(acc["no"]))

# =============================== 3. student menu after registration
clear(); cb(S, "cm:home")
chk("student home carries my-balance and top-up", "cm:bal" in btns(S) and "cm:recharge" in btns(S), btns(S))
chk("student home carries logout", "cm:logout" in btns(S), btns(S))
chk("menu section 6 still shows the account button", any(d == "cm:home" for r in bot.section_rows(S, 6) for _l, d in r))

# =============================== 4. charging stays off: a priced job runs free for a non-owner student
clear(); bot.start_or_queue(S, "quiz", dict(Q), "❓ أسئلة")
chk("no price screen for a student while charging is off", "جنيه" not in "\n".join(texts(S)), texts(S))
chk("the job went straight through", len(STARTED) == 1, STARTED)
chk("nothing was held or charged", C.balance(acc["no"]) == 0)
STARTED.clear(); bot.active.pop(S, None)

# =============================== 5. duplicate phone and duplicate name
clear(); cb(S2, "cm:home"); cb(S2, "cm:role:s"); cb(S2, "cm:sreg")
msg(S2, "سارة أحمد")
clear(); msg(S2, "", contact={"user_id": S2, "phone_number": "+201012345678"})
P2 = state(S2).split(":", 2)[2] if state(S2).startswith("cm:phone:") else None
if P2 and "متسجل" not in last(S2):   # the customer-file layer took the contact again (same conflict as above)
    CU.on_phone({"chat": {"id": S2}, "from": {"id": S2}, "message_id": 52,
                 "contact": {"user_id": S2, "phone_number": "+201012345678"}}, S2, P2)
chk("a phone already on an account is refused at the contact step", "متسجل" in last(S2), last(S2))
chk("no second account on the duplicate phone", C.account_of_tg(S2) is None, C.account_of_tg(S2))
clear(); msg(S2, "", contact={"user_id": S2, "phone_number": "+201112223344"})
if not state(S2).startswith("cm:pin1:"):
    CU.on_phone({"chat": {"id": S2}, "from": {"id": S2}, "message_id": 53,
                 "contact": {"user_id": S2, "phone_number": "+201112223344"}}, S2, P2)
chk("a fresh phone goes through to the PIN step", state(S2).startswith("cm:pin1:"), state(S2))
clear(); msg(S2, "Xy7Kp2Lm"); msg(S2, "Xy7Kp2Lm")
a2 = C.account_of_tg(S2)
chk("second student registered", isinstance(a2, dict) and a2.get("role") == "s", a2)
chk("the second student's phone is stored normalised", (a2 or {}).get("phone") == "01112223344", (a2 or {}).get("phone"))
clear(); cb(S3, "cm:home"); cb(S3, "cm:role:s"); cb(S3, "cm:sreg")
clear(); msg(S3, "محمد علي")
chk("a taken name is refused with the taken message", "مستخدم" in last(S3) and state(S3) == "cm:sname", (last(S3), state(S3)))
chk("the refused name did not create a record for this chat", not [v for kk, v in F.f.items() if kk.startswith("reg/") and json.loads(v).get("cid") == S3], list(F.f))

# =============================== 6. logout and login (name or phone), wrong PIN
clear(); cb(S, "cm:logout")
chk("logout detaches the chat from the account", CU.acct_of(S) is None, CU.acct_of(S))
chk("logout goes back to the student/merchant choice", "cm:role:s" in btns(S), btns(S))
clear(); cb(S, "cm:role:s")
chk("after logout the student sees login and signup again", "cm:login" in btns(S) and "cm:sreg" in btns(S), btns(S))
clear(); cb(S, "cm:login")
chk("login asks for the name or phone", state(S) == "cm:no", state(S))
clear(); msg(S, "01012345678")
chk("login by verified phone asks for the PIN", state(S) == "cm:pin:01012345678", state(S))
clear(); msg(S, "Ab12Cd34")
chk("login by phone + PIN works", CU.acct_of(S) == acc["no"], (CU.acct_of(S), acc["no"]))
chk("the login message states the balance", any("رصيدك" in t for t in texts(S)), texts(S)[-3:])
clear(); cb(S, "cm:logout"); cb(S, "cm:role:s"); cb(S, "cm:login"); msg(S, "محمد علي")
clear(); msg(S, "Ab12Cd99")
chk("a wrong PIN is refused without saying which part was wrong", "مش مظبوط" in last(S), last(S))
chk("and the chat is not logged in", CU.acct_of(S) is None, CU.acct_of(S))

# =============================== 7. lockout after repeated wrong PINs
C.owner_set_status(acc["no"], "active"); C.TGTRY.pop(S, None)
for i in range(3): C.login("محمد علي", "Wr0ngWr0ng", S)
chk("three wrong PINs set a lock", C.get_account(acc["no"]).get("lock_until", 0) > time.time(), C.get_account(acc["no"]).get("lock_until"))
r = C.login("محمد علي", "Ab12Cd34", S)
chk("even the right PIN is refused while locked", r[0] == "locked", r)
clear(); C.TGTRY.pop(S, None); cb(S, "cm:login"); msg(S, "محمد علي"); msg(S, "Ab12Cd34")
chk("the chat is told the account is locked for a while", "مقفول" in last(S) or "اتقفل" in last(S), last(S))
C.owner_set_status(acc["no"], "active")
r = C.login("محمد علي", "Ab12Cd34", S)
chk("the owner unlocking restores login", r[0] == "ok", r)

# =============================== 8. forgot-PIN code inside Telegram
clear(); C.TGTRY.pop(S, None); cb(S, "cm:forgot")
chk("forgot-PIN asks for the name or phone", state(S) == "cm:fgno", state(S))
clear(); msg(S, "محمد علي")
sent = [k.get("text", "") for m, k in OUT if m == "sendMessage"]
code = None
for t in sent:
    mm = re.search(r"كود استرجاع الرقم السري: (\S+)", t)
    if mm: code = mm.group(1)
chk("a code is sent to the linked chat", code is not None, sent)
chk("the code goes to the student's own chat", all(str(k.get("chat_id")) == str(S) for m, k in OUT if m == "sendMessage" and "كود" in str(k.get("text"))), OUT)
chk("the bot says the code is valid 5 minutes", "5 دقايق" in last(S), last(S))
clear(); msg(S, "000000")
chk("a wrong code is refused", "مش صح" in last(S), last(S))
clear(); msg(S, code)
chk("the right code moves to the new PIN", state(S) == f"cm:npin1:{acc['no']}", state(S))
clear(); msg(S, "Aa1Bb2Cc"); msg(S, "Aa1Bb2Cc")
r = C.login("محمد علي", "Aa1Bb2Cc", S)
chk("the PIN was replaced", r[0] == "ok", r)
chk("the old PIN no longer works", C.login("محمد علي", "Ab12Cd34", S)[0] == "bad")
chk("the same code cannot be used twice", C.verify_reset_code(acc["no"], code) == "used", C.verify_reset_code(acc["no"], code))
chk("after the reset he stays on his own account screen: he was logged in and only wanted a new PIN", "cm:logout" in btns(S) and "cm:bal" in btns(S) and str(CU.acct_of(S)) == str(acc["no"]), btns(S))
PIN = "Aa1Bb2Cc"

# =============================== 9. owner panel: see, adjust, revoke
rows = CU._all_accounts()
mine = [r for r in rows if r["key"] == acc["no"]]
chk("the owner list shows the student with role s", mine and mine[0]["role"] == "s", mine)
chk("the student row is labelled as a student", mine and CU._acct_label(mine[0]).startswith("🎓"), mine and CU._acct_label(mine[0]))
chk("the student row carries the chat that hears about it", mine and int(mine[0].get("tg") or 0) == S, mine)
clear(); CU.owner_give(OWN)
chk("the owner can pick the student to add points", f"cmo:gv:{acc['no']}" in btns(OWN), btns(OWN))
clear(); cb(OWN, f"cmo:gv:{acc['no']}")
chk("the owner is asked for the amount, one question", state(OWN) == f"cm:giveamt:{acc['no']}", state(OWN))
clear(); msg(OWN, "50")
chk("a confirmation card appears before any credit", any(d.startswith("cmo:gy:") for d in btns(OWN)) and C.balance(acc["no"]) == 0, (btns(OWN), C.balance(acc["no"])))
tok = [d for d in btns(OWN) if d.startswith("cmo:gy:")][0].split(":")[2]
clear(); cb(OWN, f"cmo:gy:{tok}")
chk("confirmed: the student balance is 50", C.balance(acc["no"]) == 50, C.balance(acc["no"]))
chk("the student is told about the points", any("تمت إضافة" in t and "نقطة" in t for t in texts(S)), (texts(S), [str(k.get("chat_id")) for m, k in OUT]))
clear(); cb(OWN, f"cmo:gy:{tok}")
chk("the same confirmation cannot credit twice", C.balance(acc["no"]) == 50, C.balance(acc["no"]))
clear(); CU.owner_pstats(OWN)
chk("owner stats show the student row", "🎓" in last(OWN), last(OWN))

# refund of a consumed job, ledger level
C.hold(acc["no"], "job-x", 15); C.settle(acc["no"], "job-x")
chk("a settled job took 15 points", C.balance(acc["no"]) == 35, C.balance(acc["no"]))
e = C.refund(acc["no"], 15, "own-refund-1")
chk("refund takes the points back and returns 15-50 -> 0 EGP (never negative)", e.get("egp_back") == 0 and C.balance(acc["no"]) == 20, (e, C.balance(acc["no"])))
e2 = C.refund(acc["no"], 20, "own-refund-2")
chk("a bigger refund also never returns a negative amount", e2.get("egp_back") == 0 and C.balance(acc["no"]) == 0, (e2, C.balance(acc["no"])))
C.grant(acc["no"], 100, ref="own-grant-2", note="owner grant")
e3 = C.refund(acc["no"], 100, "own-refund-3")
chk("a 100-point refund returns 100 - 50 = 50 EGP", e3.get("egp_back") == 50, e3)

# revoke
C.owner_set_status(acc["no"], "frozen")
r = C.login("محمد علي", PIN, S)
chk("a revoked (frozen) student cannot log in", r[0] == "frozen", r)
chk("a revoked account is no longer the chat's account", CU.acct_of(S) is None, CU.acct_of(S))
clear(); cb(S, "cm:home")
chk("the revoked student sees login/signup again, not the balance", "cm:bal" not in btns(S) and ("cm:sreg" in btns(S) or "cm:login" in btns(S)), btns(S))
C.owner_set_status(acc["no"], "active")
r = C.login("محمد علي", PIN, S)
chk("un-freezing restores login", r[0] == "ok", r)

# =============================== 10. the owner switch and the merchant path are untouched
F.put("config/commerce.json", {"student_signup": False}); C._cfg["v"] = None
chk("owner can close student signup with one config flag", CU.signup_on() is False and not any(d == "cm:home" for r in bot.section_rows(S, 6) for _l, d in r))
F.delete("config/commerce.json"); C._cfg["v"] = None
chk("reopening brings the entry back", CU.signup_on() is True and any(d == "cm:home" for r in bot.section_rows(S, 6) for _l, d in r))
no_m = C.create_account("مكتب النور", 5551, None, None)[0]
chk("a merchant account keeps role m", (C.get_account(no_m) or {}).get("role") == "m", C.get_account(no_m))

# =============================== 11. an account exists from the first message, no form
N = 901; N2 = 902
clear(); msg(N, "/start")
chk("first contact opens with the customer-file name question", "اسمك" in last(N), last(N))
msg(N, "نور"); msg(N, "تخطي دلوقتي"); cb(N, "crm:mk:n")   # the customer file takes the first messages, by design
msg(N, "/start")                                          # the next message opens the account, still with no form
a_new = C.account_of_tg(N)
chk("first contact opens an account for the chat", isinstance(a_new, dict), a_new)
chk("that account is a student account", (a_new or {}).get("role") == "s", (a_new or {}).get("role"))
chk("it is marked automatic (no name or PIN yet)", (a_new or {}).get("auto") is True, a_new)
chk("it starts at zero balance", C.balance((a_new or {}).get("no")) == 0, C.balance((a_new or {}).get("no")))
chk("the chat is already placed as a student", CU.get_role(N) == "s", CU.get_role(N))
chk("no PIN works yet", C.login(f"طالب {N}", "Ab12Cd34", N)[0] == "bad", C.login(f"طالب {N}", "Ab12Cd34", N))
clear(); cb(N, "cm:home")
chk("the account screen is available at once, with the balance row", "cm:bal" in btns(N), btns(N))
chk("and no signup wall in the way", "cm:sreg" not in btns(N) or "cm:bal" in btns(N), btns(N))
clear(); msg(N2, "/start"); msg(N2, "سارة"); msg(N2, "تخطي دلوقتي"); cb(N2, "crm:mk:n"); msg(N2, "/start")
a_new2 = C.account_of_tg(N2)
chk("a second chat gets its own account with its own name", isinstance(a_new2, dict) and a_new2.get("no") != a_new.get("no"), (a_new2 or {}).get("no"))
chk("the two automatic names do not clash", a_new2.get("key") != a_new.get("key"), (a_new.get("key"), a_new2.get("key")))
# named registration fills the same account instead of making a second one
clear(); cb(N, "cm:sreg")
chk("named registration still opens on request", state(N) == "cm:sname", state(N))
clear(); msg(N, "نور الدين")
clear(); msg(N, "", contact={"user_id": N, "phone_number": "+201555666778"})
if not state(N).startswith("cm:pin1:"):
    CU.on_phone({"chat": {"id": N}, "from": {"id": N}, "message_id": 54,
                 "contact": {"user_id": N, "phone_number": "+201555666778"}}, N, state(N).split(":", 2)[2])
chk("contact step accepted", state(N).startswith("cm:pin1:"), state(N))
PN = state(N).split(":", 2)[2]
clear(); msg(N, "Kk3Mm7Nn"); msg(N, "Kk3Mm7Nn")
a_after = C.account_of_tg(N)
chk("the same account number is kept, not a second account", (a_after or {}).get("no") == a_new.get("no"), ((a_after or {}).get("no"), a_new.get("no")))
chk("it is no longer automatic and carries the chosen name", (a_after or {}).get("auto") is False and (a_after or {}).get("name") == "نور الدين", a_after)
chk("the phone is stored normalised", (a_after or {}).get("phone") == "01555666778", (a_after or {}).get("phone"))
chk("login by the chosen name and PIN works", C.login("نور الدين", "Kk3Mm7Nn", N)[0] == "ok", C.login("نور الدين", "Kk3Mm7Nn", N))
chk("the balance survived the registration", C.balance(a_new.get("no")) == 0, C.balance(a_new.get("no")))
chk("no second account was left behind for that chat", len([1 for x in C.S.listdir("accounts") if x.get("tg") == N]) == 1)
chk("the automatic name's index entry was released", not [kk for kk in F.f if kk.startswith("names/") and json.loads(F.f[kk]).get("no") == a_new.get("no") and json.loads(F.f[kk]).get("name") == f"طالب {N}"], [kk for kk in F.f if kk.startswith("names/")])

print("")
print("total %d, failed %d" % (n, len(bad)))
if bad:
    print("FAILED: " + ", ".join(bad)); sys.exit(1)
print("ALL PASS")
