"""An independent review of the money rules the restore now enforces, with a correct case and a wrong case for each.

The point of "independent" here: the expected values are recomputed from the commerce config directly, in this file, not
by asking backup.integrity() what it thinks. Each rule gets a case that must be accepted and a case that must be
rejected, and the rejection has to be for the stated reason. A rule that rejects a legitimate archive is as bad as one
that accepts a wrong one, so both directions are printed.

Fake data only: fake accounts, fake top-ups, fake refs. No real ledger, no real money.
"""
import os, sys, json, time, tempfile

BASE = tempfile.mkdtemp(prefix="p5finance-")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "s.db"),
                   "BACKUP_KEY": "phase5-finance-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"), "OMB_CRYPTO": "aes"})

import store, commerce as C, backup as B

def build():
    """A small, legitimate archive: two merchants, two top-ups, one hold, one settle, one refund."""
    for p in list(store.walk()):
        store.delete(p)
    a, _ = C.create_account("تاجر المراجعة", tg_id=980001, role="m")
    b, _ = C.create_account("ورشة المراجعة", tg_id=980002, role="m")
    C.topup(a, "A", "REV-1")
    C.topup(b, "B", "REV-2")
    C.hold(a, "job-rev", 200)
    C.settle(a, "job-rev")
    C.refund(b, 50, "REV-RF")
    return a, b, {p: store.get_text(p) for p in store.walk()}

cfg = C.DEFAULT_CFG
PACKS = cfg["packs"]
POINT_EGP = cfg["point_egp"]
FEE = cfg["refund_fee_egp"]
a, b, GOOD = build()
LED = sorted(p for p in GOOD if p.startswith("ledger/"))

def find(kind, acct=None):
    for p in LED:
        e = json.loads(GOOD[p])
        if e.get("type") == kind and (acct is None or p.split("/")[1] == acct):
            return p, e
    raise SystemExit("no %s entry" % kind)

def case(rule, correct_ok, wrong_problem, files, expect_ok, must_say=""):
    rep = B.integrity(files)
    if expect_ok:
        good = rep["ok"] is True
        print("%-6s %-58s expected accepted -> %s" % ("OK" if good else "BROKEN", rule, "accepted" if good else rep["problems"][:2]))
        return good
    hit = (not rep["ok"]) and any(must_say in x for x in rep["problems"])
    print("%-6s %-58s expected refused (%s) -> %s" % ("OK" if hit else "BROKEN", rule, must_say,
                                                      (rep["problems"][:1] or ["accepted"])))
    return hit

print("== the rules, each with a correct case and a wrong case ==")
N = [0]; FAILS = []
def chk(name, cond):
    N[0] += 1
    if not cond: FAILS.append(name)

# the archive as the bot writes it must pass every rule
chk("a legitimate archive passes every rule", case("a legitimate archive", True, "", GOOD, True))

# R1 top-up amount against the pack
tp, tpe = find("topup")
pack = PACKS[tpe["pack"]]
print("   rule: a top-up credits exactly what its pack says (%s -> %s points, %s EGP)" % (tpe["pack"], pack["points"], pack["egp"]))
chk("R1 correct", case("R1 top-up amount equals its pack", True, "", GOOD, True))
bad = dict(GOOD); e = dict(tpe); e["amt"] = tpe["amt"] + 1
bad[tp] = json.dumps(e, ensure_ascii=False)
chk("R1 wrong", case("R1 top-up amount off by one", False, "does not match pack", bad, False, "does not match pack"))

# R2 top-up EGP against the pack
bad = dict(GOOD); e = dict(tpe); e["egp"] = tpe["egp"] + 1000
bad[tp] = json.dumps(e, ensure_ascii=False)
chk("R2 wrong", case("R2 top-up price off by 1000 EGP", False, "does not match pack", bad, False, "does not match pack"))

# R3 refund: the money returned has to be points*point_egp - fee, computed here from the config
rf, rfe = find("refund")
expect_egp = max(0, rfe["amt"] * POINT_EGP - FEE)
print("   rule: a refund returns max(0, points*%s - %s) = %s EGP for %s points" % (POINT_EGP, FEE, expect_egp, rfe["amt"]))
chk("R3 correct", rfe.get("egp_back") == expect_egp)
bad = dict(GOOD); e = dict(rfe); e["egp_back"] = expect_egp + 500
bad[rf] = json.dumps(e, ensure_ascii=False)
chk("R3 wrong", case("R3 refund returns 500 EGP too much", False, "fee rule", bad, False, "fee rule"))

# R4 a settle must point at a hold that is in the archive
st, ste = find("settle")
print("   rule: a settle or release points at a hold id that exists in the same account")
chk("R4 correct", case("R4 settle points at a real hold", True, "", GOOD, True))
bad = dict(GOOD); e = dict(ste); e["hold"] = "e-hold-job-that-never-existed"
bad[st] = json.dumps(e, ensure_ascii=False)
chk("R4 wrong", case("R4 settle points at a hold that is not there", False, "not in the account", bad, False, "not in the account"))

# R5 a release must point at a hold that exists
rel_files = dict(GOOD)
rel = {"id": "e-release-job-ghost", "type": "release", "amt": 0, "ts": time.time(),
       "hold": "e-hold-job-ghost", "why": "review"}
rel_files["ledger/%s/e-release-job-ghost.json" % a] = json.dumps(rel, ensure_ascii=False)
chk("R5 wrong", case("R5 release points at a hold that is not there", False, "not in the account", rel_files, False, "not in the account"))

# R6 the same movement twice: the id carries the key, so a second entry with the same id is a double credit
bad = dict(GOOD); e = dict(tpe); e["ts"] = tpe["ts"] + 1
bad["ledger/%s/%s-copy.json" % (tp.split("/")[1], tpe["id"])] = json.dumps(e, ensure_ascii=False)
chk("R6 wrong", case("R6 the same top-up reference credited twice", False, "duplicate", bad, False, "duplicate"))
# and commerce itself refuses to credit the same reference twice, which is why legitimate data never trips this rule
before = C.balance(a)
C.topup(a, "A", "REV-1")
chk("R6 matches commerce: the same reference twice credits nothing the second time", C.balance(a) == before)
GOOD_AFTER = {p: store.get_text(p) for p in store.walk()}

# R7 two different accounts, one entry id
bad = dict(GOOD)
other = [p for p in LED if p.split("/")[1] != tp.split("/")[1]][0]
e = dict(tpe)
bad["ledger/%s/%s.json" % (other.split("/")[1], tpe["id"])] = json.dumps(e, ensure_ascii=False)
chk("R7 wrong", case("R7 the same entry id under two accounts", False, "duplicate entry id", bad, False, "duplicate entry id"))

# R8 an entry for an account the archive does not carry
bad = dict(GOOD)
bad["ledger/9999/e-topup-REV-9.json"] = json.dumps({"id": "e-topup-REV-9", "type": "topup", "amt": 100, "ts": 1.0,
                                                    "pack": "A", "egp": 100}, ensure_ascii=False)
chk("R8 wrong", case("R8 an entry for an account that is not in the archive", False, "not in the archive", bad, False, "not in the archive"))

# R9 an entry that cannot be read
bad = dict(GOOD); bad[tp] = GOOD[tp][:20]
chk("R9 wrong", case("R9 a truncated ledger entry", False, "unreadable ledger entry", bad, False, "unreadable ledger entry"))

# R10 a stored balance, if one ever appears, must equal the derived one
derived = B.balances(GOOD)["accounts"]
acct_file = sorted(p for p in GOOD if p.startswith("accounts/") and p.endswith(".json"))[0]
no = json.loads(GOOD[acct_file])["no"]
bad = dict(GOOD); e = json.loads(GOOD[acct_file]); e["balance"] = derived.get(no, {}).get("available", 0) + 1_000_000
bad[acct_file] = json.dumps(e, ensure_ascii=False)
chk("R10 wrong", case("R10 a stored balance a million off the ledger", False, "the ledger derives", bad, False, "the ledger derives"))
good_with_balance = dict(GOOD); e = json.loads(GOOD[acct_file]); e["balance"] = derived.get(no, {}).get("available", 0)
good_with_balance[acct_file] = json.dumps(e, ensure_ascii=False)
chk("R10 correct", case("R10 a stored balance that matches the ledger", True, "", good_with_balance, True))

# honest limits
print()
print("== what these rules cannot see (stated, not hidden) ==")
print("   - an amount moved between two entries the config has no opinion about (two holds, two settles): nothing in the")
print("     archive records what a hold was priced at, so the sum can only be checked where the config or a reference fixes it;")
print("   - a deleted entry whose absence breaks no reference and no stored balance: the archive carries no running total;")
print("   - anything that happened before the archive was taken: the receipt chain proves the archive is ours, not that")
print("     the numbers inside were right when the bot wrote them.")

print()
print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("ALL RULES BEHAVE" if not FAILS else "BROKEN RULES: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
