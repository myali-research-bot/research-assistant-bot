# -*- coding: utf-8 -*-
"""Test the customer management system end to end through the real bot dispatch, with a fake store.

No network, no real users: every message, button and store write goes through the same code the live bot runs.
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "100000001"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, llm, commerce as C, commerce_ui as CU
llm.ask = lambda *a, **k: ""      # no model call anywhere in this test

FAIL = []
N = [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)


class Fake:
    """The private store: create() never overwrites, so a unique id really is unique."""
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def get_checked(s, p): return (True, json.loads(s.f[p]) if p in s.f else None)   # a missing file reads as empty, not as an error
    def get_text(s, p): return s.f.get(p, "")
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix):
        out = []
        for k in sorted(s.f):
            if k.startswith(prefix + "/") and k.count("/") == prefix.count("/") + 1:
                try: out.append(json.loads(s.f[k]))
                except Exception: pass
        return out


F = Fake()
C.S = F; CU.store = F; bot.store = F; crm.store = F
OWNER = int(os.environ["OWNER_ID"])
USERS = {str(OWNER): {"name": "المالك", "username": "owner", "ts": time.time()}}
F.put("users.json", USERS)
F.put("config/banned.json", {"ids": {}})
bot._BAN[0] = None
bot._start_item = lambda cid, item: None          # a started request is recorded, never actually run here

OUT = []
BLOCKED = set()
def tg(m, **k):
    if m in ("sendMessage", "editMessageText"):
        OUT.append((k.get("chat_id"), k.get("text") or "", k.get("reply_markup")))
        if k.get("chat_id") in BLOCKED:
            return {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked by the user"}
    if m == "deleteMessage":
        OUT.append((k.get("chat_id"), "[deleted]", None))
    return {"ok": True, "result": {"message_id": 1}}
bot.tg = tg
FILES = []
bot.sendfile = lambda cid, path, cap="": (FILES.append((cid, path, cap, open(path, encoding="utf-8-sig").read())), True)[1]


def say(uid, text, mid=None, **extra):
    m = {"chat": {"id": uid}, "from": {"id": uid, "first_name": "x"}, "message_id": mid or int(time.time() * 1000) % 10 ** 8, "text": text}
    m.update(extra)
    bot.handle(m)


def contact(uid, phone, mid=None):
    bot.handle({"chat": {"id": uid}, "from": {"id": uid}, "message_id": mid or int(time.time() * 1000) % 10 ** 8,
                "contact": {"user_id": uid, "phone_number": phone}})


def tap(uid, data):
    bot._on_callback_run(uid, data, {"id": "x", "message": {"chat": {"id": uid}, "message_id": 5}, "from": {"id": uid}})


def last(cid):
    for o in reversed(OUT):
        if o[0] == cid and o[1] != "[deleted]": return o[1]
    return ""


def rows(cid):
    for o in reversed(OUT):
        if o[0] == cid and o[2]:
            try: kb = json.loads(o[2])
            except Exception: continue
            if "inline_keyboard" not in kb: continue
            return [(b["text"], b.get("callback_data")) for row in kb["inline_keyboard"] for b in row]
    return []


def rec_of(uid):
    return crm.get(uid)


# ------------------------------------------------------------------ 1. registration of a brand-new user
say(555, "/start")
ok("اكتب اسمك" in last(555), "a new user is asked for the full name before anything else", last(555))
ok(rec_of(555) is None or not rec_of(555).get("onboarded"), "registration is not finished yet")

say(555, "أحمد محمد علي")
ok(rec_of(555) and rec_of(555).get("name") == "أحمد محمد علي", "the full name is stored as typed", rec_of(555))
last_markup = [o for o in OUT if o[0] == 555][-1][2] or ""
ok("request_contact" in last_markup, "the phone step uses Telegram's own share-contact button", last_markup[:120])

n_before = len(OUT)
contact(555, "+201012345678", mid=777)
ok(("555", "[deleted]", None) in [(str(a), b, c) for a, b, c in OUT] or any(o[0] == 555 and o[1] == "[deleted]" for o in OUT),
   "the contact message itself is deleted after the number is read")
r = rec_of(555)
ok(r.get("phone") == "01012345678", "the phone is stored normalized", r.get("phone"))
ok(r.get("phone_verified") is True, "a Telegram contact share counts as a verified number")
ok(any("crm:mk:y" in (o[2] or "") for o in OUT if o[0] == 555), "the marketing consent is asked separately",
   [o[2][:60] for o in OUT if o[0] == 555 and o[2]][-2:])

tap(555, "crm:mk:y")
r = rec_of(555)
ok(r.get("consent_mkt") is True, "the consent choice is stored")
ok(r.get("onboarded") is True, "registration is complete")
ok(any("رقم عميلك" in o[1] for o in OUT if o[0] == 555), "the customer is told their customer id", [o[1][:40] for o in OUT if o[0] == 555][-2:])
ok(any("مش إثبات رسمي للهوية" in o[1] and "مش بنطلب صور بطاقة" in o[1] for o in OUT if o[0] == 555),
   "the data-use notice says what the data is for and that it is not official proof")
ok(r["cid"] == "C000001", "the first customer id is C000001", r.get("cid"))

# ------------------------------------------------------------------ 2. a second user, who skips the phone and refuses marketing
say(556, "/start")
say(556, "منى سعيد")
say(556, "تخطي دلوقتي")
tap(556, "crm:mk:n")
r2 = rec_of(556)
ok(r2 and r2["cid"] == "C000002", "a second customer gets a different id", r2 and r2.get("cid"))
ok(r2.get("phone") == "" and r2.get("onboarded") is True, "skipping the phone still finishes registration (nothing is assumed)")
ok(r2.get("consent_mkt") is False, "refusing marketing is stored as a no")

# ------------------------------------------------------------------ 3. search
tap(OWNER, "crm:find")
say(OWNER, "أحمد")
ok("C000001" in last(OWNER) and "أحمد محمد علي" in last(OWNER), "search by name opens the customer file", last(OWNER)[:120])
tap(OWNER, "crm:find"); say(OWNER, "C000002")
ok("C000002" in last(OWNER), "search by customer id works")
tap(OWNER, "crm:find"); say(OWNER, "556")
ok("C000002" in last(OWNER), "search by telegram id works")
tap(OWNER, "crm:find"); say(OWNER, "01012345678")
ok("C000001" in last(OWNER), "search by phone works")
tap(OWNER, "crm:find"); say(OWNER, "لا أحد بهذا الاسم")
ok("مفيش عميل" in last(OWNER), "an unknown search says so instead of inventing a match")

# ------------------------------------------------------------------ 4. permissions
say(555, "/crm")
ok("إدارة العملاء" not in last(555), "a normal user typing /crm gets the normal menu, not customer data", last(555)[:80])
tap(555, "crm:list:0")
ok("إدارة العملاء" not in last(555), "a normal user pressing a customer button gets nothing", last(555)[:80])
tap(555, "crm:purge:C000001")
ok(rec_of(555) and rec_of(555).get("status") == "active", "a normal user cannot purge anyone")
say(555, "/بياناتي")
ok("C000001" in last(555) and "C000002" not in last(555), "a customer sees only their own record", last(555)[:120])

# ------------------------------------------------------------------ 5. data protection
tap(OWNER, "crm:f:C000001")
t = last(OWNER)
ok("01012345678" not in t, "the customer file masks the phone number", t)
ok("0101" in t and "678" in t, "the masked number is still recognisable to the owner", t)
tap(OWNER, "crm:reveal:C000001")
ok("01012345678" in last(OWNER), "the owner can reveal the full number", last(OWNER))
aud = crm._items("crm/audit/C000001.json", 300)
ok(any(x.get("action") == "phone_revealed" for x in aud), "revealing the number is written to the audit log")

# ------------------------------------------------------------------ 6. the file is built from real work
def delivered(kind, title, fid):
    bot._HOUT.pop(555, None)
    bot._HOUT.setdefault(555, []).append({"fid": fid, "name": fid + ".pdf", "cap": ""})
    return bot.hist_commit(555, kind, title)
ok(delivered("translate", "ملف", "f1") is True, "a delivered result is written to the work history")
delivered("translate", "ملف تاني", "f2")
delivered("job", "بحث", "f3")
crm.requested(555, "cv_build", "سيرة ذاتية")      # started, never delivered
bot.start_or_queue(555, "summarize", {"text": "x"}, "تلخيص")
st = crm.stats(555)
ok(st["kinds"].get("translate") == 2 and st["kinds"].get("job") == 1, "completed services are counted from the work history", st["kinds"])
ok(st["top"] and st["top"][0][0] == "translate", "the most used service is on top", st["top"])
kinds_open = [o.get("kind") for o in st["open"]]
ok("cv_build" in kinds_open and "summarize" in kinds_open, "requests that did not finish are listed separately", kinds_open)
ok("summarize" not in st["kinds"], "a request that only started is not counted as completed", st["kinds"])
crm.done(555, "summarize", "تلخيص")
st = crm.stats(555)
ok(st["kinds"].get("summarize") == 1 and "summarize" not in [o.get("kind") for o in st["open"]],
   "a delivered request moves from open to completed", st["kinds"])
crm.failed(555, "cv_build", "job failed")
st = crm.stats(555)
ok("cv_build" not in st["kinds"] and "cv_build" not in [o.get("kind") for o in st["open"]],
   "a failed request is neither open nor counted as a purchase of work", st)

# the ledger, read only: one settled hold counts, an open hold does not
F.put("roles/555.json", {"role": "s"})
C.append("s555", "topup", 100, key="seed", pack="B", exp=None, ref="seed", egp=100)
C.hold("s555", "j1", 30); C.settle("s555", "j1")
C.hold("s555", "j2", 20)                            # still open: not a completed purchase
st = crm.stats(555)
ok(st["purchases"]["count"] == 1, "only settled payments count as successful purchases", st["purchases"])
ok(st["purchases"]["amount"] == 30, "the amount is the real spend from the ledger", st["purchases"])
ok(st["purchases"]["balance"] == 50, "the balance shown is the live ledger balance (nothing written)", st["purchases"])

# ------------------------------------------------------------------ 7. classifications from data, never guessed
r = rec_of(555)
tag, why = crm.classify(r, st)
ok(tag == "عميل متكرر", "3 completed services make a repeat customer", (tag, why))
r2["ts_reg"] = time.time() - 40 * 86400; r2["last"] = time.time() - 40 * 86400; crm._save(r2)
tag2, _ = crm.classify(r2, {"last": time.time() - 40 * 86400, "total": 0, "open": [], "rems": []})
ok(tag2 == "غير نشط", "40 days of silence makes an inactive customer", tag2)
r3 = crm.ensure(560)
crm._save(r3)
tag3, _ = crm.classify(r3, {"last": time.time(), "total": 0, "open": [], "rems": []})
ok(tag3 == "عميل جديد", "a fresh customer with no work is new", tag3)
old_open = {"last": time.time(), "total": 1, "open": [{"ts": time.time() - 2 * 86400, "kind": "job"}], "rems": []}
tag4, why4 = crm.classify(r, old_open)
ok(tag4 == "يحتاج متابعة", "an unfinished request older than a day needs follow-up", (tag4, why4))

# ------------------------------------------------------------------ 8. reminders, notes and the audit log
rid = crm.rem_add("C000001", OWNER, "2026-12-06", "اتصل بيه بخصوص التجديد")
ok(any(str(x.get("id")) == str(rid) for x in crm.rems("C000001")), "an admin reminder is stored with its date")
tag5, why5 = crm.classify(rec_of(555), {"last": time.time(), "total": 3, "open": [], "rems": crm.rems("C000001")})
ok(tag5 == "يحتاج متابعة" and "تذكير" in why5, "a due reminder puts the customer in needs-follow-up", (tag5, why5))
crm.rem_done("C000001", rid, OWNER)
ok(not crm.rems("C000001"), "a reminder can be closed")
tap(OWNER, "crm:note:C000001"); say(OWNER, "عميل مهم، بيتعامل بسرعة")
ok(any("عميل مهم" in x.get("text", "") for x in crm.notes("C000001")), "an internal note is saved")
ok(any(x.get("action") == "note" for x in crm._items("crm/audit/C000001.json", 300)), "the note is in the audit log")
tap(OWNER, "crm:ename:C000001"); say(OWNER, "أحمد محمد علي حسن")
ok(rec_of(555).get("name") == "أحمد محمد علي حسن", "the owner can correct a name")
ok(any(x.get("action") == "name_edit" and "->" in str(x.get("detail")) for x in crm._items("crm/audit/C000001.json", 300)),
   "the correction keeps the old and the new value in the audit log")

# ------------------------------------------------------------------ 9. individual message with preview, and delivery result
tap(OWNER, "crm:msg:C000001")
say(OWNER, "رسالة خاصة للعميل ده لوحده")
ok("هتتبعت للعميل" in last(OWNER), "the message is previewed before it is sent", last(OWNER)[:100])
ok("crm:send:C000001" in str(rows(OWNER)), "the preview has an explicit send button")
tap(OWNER, "crm:send:C000001")
ok(any(o[0] == 555 and "رسالة خاصة" in o[1] for o in OUT), "the message reached that customer only")
ok(not any(o[0] == 556 and "رسالة خاصة" in o[1] for o in OUT), "no other customer received it")
log = crm._items("crm/msg/C000001.json", 50)
ok(log and log[-1]["ok"] is True, "the delivery result is logged", log[-1:] )

BLOCKED.add(556)
tap(OWNER, "crm:msg:C000002"); say(OWNER, "رسالة مش هتوصل"); tap(OWNER, "crm:send:C000002")
log2 = crm._items("crm/msg/C000002.json", 50)
ok(log2 and log2[-1]["ok"] is False and "blocked" in log2[-1]["err"].lower(), "a failed delivery is recorded, not claimed as sent", log2[-1:])
BLOCKED.discard(556)

# ------------------------------------------------------------------ 10. segment notification respects consent
tap(OWNER, "crm:seg")
tap(OWNER, "crm:seg:all")
say(OWNER, "عرض خاص للعملاء")
ok("1 عميل" in last(OWNER) or "1 عميل" in str(last(OWNER)), "the group preview shows how many consented customers will get it", last(OWNER)[:120])
n_before = len([o for o in OUT if "عرض خاص" in o[1]])
tap(OWNER, "crm:sendseg:all")
got = [o for o in OUT if "عرض خاص" in o[1] and o[0] != OWNER]
ok(len(got) == 1 and got[0][0] == 555, "only the customer who agreed to marketing received it", got)

# ------------------------------------------------------------------ 11. no automatic merging of two customers on one phone
say(557, "/start")
say(557, "سامح فؤاد")
contact(557, "+201012345678")          # the same number as 555
r7 = rec_of(557)
ok(r7 and r7.get("phone") == "", "a number already used by another customer is not attached")
ok(any("رقم موبايل مكرر" in o[1] for o in OUT if o[0] == OWNER), "the owner is told about the duplicate number")
ok(rec_of(555).get("cid") != (r7 or {}).get("cid"), "the two customers were not merged")

# ------------------------------------------------------------------ 12. CSV export, authorised admins only
tap(OWNER, "crm:csv")
ok(FILES and FILES[-1][0] == OWNER, "the CSV goes to the owner chat only", FILES)
csv_txt = FILES[-1][3] if FILES else ""
ok("customer_id,telegram_id,name" in csv_txt, "the CSV has a header", csv_txt[:80])
ok(csv_txt.count("\n") >= 4, "the CSV has one row per customer", csv_txt.count("\n"))
ok(any(x.get("action") == "csv_export" for x in crm._items("crm/audit/C000001.json", 300)), "the export is in the audit log")
FILES.clear()
tap(555, "crm:csv")
ok(not FILES, "a normal user cannot export the customer list")

# ------------------------------------------------------------------ 13. deletion request and purge keep the balance and history
say(555, "/بياناتي")
tap(555, "crm:me:del"); tap(555, "crm:me:delyes")
ok(rec_of(555).get("status") == "deletion_requested", "a customer can request deletion")
ok(any("طلب حذف" in o[1] for o in OUT if o[0] == OWNER), "the owner is told about the deletion request")
bal_before = C.balance("s555")
tap(OWNER, "crm:purge:C000001")
r = rec_of(555)
ok(r.get("name") == "" and r.get("phone") == "", "purging removes the personal fields", r)
ok(C.balance("s555") == bal_before, "the balance is untouched by a data purge", (bal_before, C.balance("s555")))
ok(bool(F.get("hist/555.json")), "the work history is kept after a purge")

# ------------------------------------------------------------------ 14. migrating existing users changes nothing for them
USERS["700"] = {"name": "عميل قديم", "username": "", "ts": time.time() - 90 * 86400}
F.put("users.json", USERS)
n = crm.migrate_page(25)
rm = crm.get(700)
ok(rm is not None, "an existing user is migrated into a customer record", n)
ok(rm.get("phone") == "", "migration assumes no phone number")
ok(rm.get("onboarded") is True, "a migrated user is not interrupted by the registration questions")
ok(rm.get("src") == "migrated", "the record says where it came from", rm.get("src"))
out_before = len(OUT)
say(700, "/start")
ok("اكتب اسمك" not in last(700), "a migrated user keeps using the bot exactly as before", last(700)[:80])
ok(crm.get(700).get("status") == "active", "a migrated account is not disabled")

import backup
ok(all(x in backup.PREFIXES for x in ("crm/", "shots/", "started/")),
   "customer records, receipt fingerprints and paid-start claims are inside the daily backup", backup.PREFIXES)

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
sys.exit(1 if FAIL else 0)
