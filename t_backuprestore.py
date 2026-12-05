"""The encrypted backup and a real restore test, fake data only: no real account, no real money, and a throwaway key
(the owner's own key is never used or read here). Proves: the archive is encrypted and carries a checksum manifest,
a restore rebuilds every balance from the ledger and compares counts and sums, and a restore that cannot be trusted
raises an alert instead of passing quietly."""
import os, sys, json, time, tempfile, hashlib

DB = os.environ.get("STORE_SQLITE") or os.path.join(tempfile.mkdtemp(), "state.db")
os.environ["STORE_SQLITE"] = DB
os.environ["STORE_BACKEND"] = "sqlite"
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "5550669288")
os.environ.setdefault("NO_SELF_UPDATE", "1")
ALERTS = tempfile.mkdtemp()
os.environ["ALERTS_DIR"] = ALERTS
KEY = "0" * 8 + hashlib.sha256(b"throwaway-test-key").hexdigest()[:56]
os.environ["BACKUP_KEY"] = KEY          # a throwaway key, for the tests only
# receipts: a throwaway signing key in a temp folder, so an archive made here is a real signed archive
RD = tempfile.mkdtemp()
os.environ["RECEIPTS_DIR"] = os.path.join(RD, "receipts")
os.environ["SIGN_KEYS_DIR"] = os.path.join(RD, "receipts", "keys")
os.environ["ANCHOR_OUTBOX"] = os.path.join(RD, "anchor", "outbox.jsonl")
SIGN_KEY = os.path.join(RD, "throwaway-signing-key.pem")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as _ser
with open(SIGN_KEY, "wb") as _f:
    _f.write(Ed25519PrivateKey.generate().private_bytes(_ser.Encoding.PEM, _ser.PrivateFormat.PKCS8, _ser.NoEncryption()))
os.chmod(SIGN_KEY, 0o600)
os.environ["SIGN_KEY_PATH"] = SIGN_KEY

import store, store_sql, commerce as C, backup as B

FAILS = []
N = [0]
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        FAILS.append(name)

def alerts():
    p = os.path.join(ALERTS, "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

# --- fake state that looks like the real thing: two accounts, packs, holds, a settled job, a refund, config ---
a1, _ = C.create_account("تاجر التجربة", tg_id=970001, role="m")
a2, _ = C.create_account("ورشة النور", tg_id=970002, role="m")
C.topup(a1, "A", "T1")
C.topup(a2, "A", "T2")
C.hold(a1, "job-1", 200)
C.settle(a1, "job-1")
C.hold(a1, "job-2", 100)
C.refund(a2, 50, "RF-1")
store.put("config/x.json", {"owner_test_mode": True})
store.put("jobs/j1.json", {"jid": "j1", "cache": {"step": 2}, "saved_at": time.time()})
store.put("pay/P1.json", {"id": "P1", "status": "approved", "egp": 1000})
live = {p: store.get_text(p) for p in store.walk() if B.wanted(p) and p != "backup_key.json"}
live_bal = B.balances(live)

# --- the archive ---
out = tempfile.mkdtemp()
path, n, src = B.make(out)
blob = open(path, "rb").read()
chk("a backup file is written", os.path.exists(path) and len(blob) > 0, (path, len(blob)))
chk("it covers every state file", n == len(live), (n, len(live)))
chk("the key comes from the owner's own environment, not from the store", src == "env", src)
chk("the archive is really encrypted (no readable path or name inside)", b"ledger/" not in blob and b"accounts/" not in blob and "تاجر".encode() not in blob)
chk("the key itself is not inside the archive", KEY.encode() not in blob and b"backup_key.json" not in blob)

full = B.read_full(blob)
chk("the archive opens with the owner's key", isinstance(full, dict) and isinstance(full.get("files"), dict))
chk("it carries a checksum line for every file", full["manifest"]["count"] == n == len(full["manifest"]["files"]), (full["manifest"]["count"], n))
chk("every checksum matches its file", B.verify(full["files"], full["manifest"]) == (True, []), B.verify(full["files"], full["manifest"])[1][:3])

# --- a real restore test: counts and sums rebuilt from the ledger ---
rep = B.restore_test(blob)
chk("the restore test passes", rep["ok"] is True, rep)
chk("it rebuilds the same number of ledger entries", rep["entries"] == live_bal["entries"], (rep["entries"], live_bal["entries"]))
chk("it rebuilds the same total of points", rep["points"] == live_bal["points"], (rep["points"], live_bal["points"]))
chk("and the same balance per account", all(C.balance(a) == live_bal["accounts"][a]["available"] for a in live_bal["accounts"]), (live_bal["accounts"], {a: C.balance(a) for a in live_bal["accounts"]}))
chk("the balances are computed from the ledger, not copied", live_bal["accounts"][a1]["available"] == C.cfg()["packs"]["A"]["points"] - 200 - 100, live_bal["accounts"][a1])

# --- a restore into an empty store brings back every file, the same counts and the same sums ---
class Fake:
    """An empty store, the way a new database starts: nothing in it."""
    ON = True
    def __init__(self):
        self.f = {}
    def get(self, p, default=None):
        return json.loads(self.f[p]) if p in self.f else default
    def get_text(self, p):
        return self.f.get(p)
    def put(self, p, d):
        self.f[p] = json.dumps(d, ensure_ascii=False)
        return True
    def create(self, p, d):
        if p in self.f:
            return "exists"
        self.f[p] = json.dumps(d, ensure_ascii=False)
        return True
    def delete(self, p):
        self.f.pop(p, None)
    def listdir(self, prefix, strict=False):
        return [json.loads(self.f[p]) for p in sorted(self.f) if p.startswith(prefix + "/")]
    def walk(self):
        return sorted(self.f)

real_store = B.store
fake = Fake()
B.store = fake
try:
    counts = B._restore_files(full["files"])
    after = {p: fake.get_text(p) for p in fake.walk()}
    after_bal = B.balances(after)
finally:
    B.store = real_store
chk("every file missing from the empty store is recreated", counts["created"] == n and counts["failed"] == 0, counts)
chk("nothing was overwritten in the empty store", counts["overwritten"] == 0, counts)
chk("the restored store has the same number of ledger entries", after_bal["entries"] == live_bal["entries"], (after_bal["entries"], live_bal["entries"]))
chk("and the same total of points", after_bal["points"] == live_bal["points"], (after_bal["points"], live_bal["points"]))
chk("and the same balance for every account", after_bal["accounts"] == live_bal["accounts"], (after_bal["accounts"], live_bal["accounts"]))
chk("the restored bytes are identical to the archived ones", all(hashlib.sha256(after[p].encode()).hexdigest() == full["manifest"]["files"][p]["sha256"] for p in full["files"]))

# --- a damaged archive: the restore must fail loudly and alert ---
bad = bytearray(blob)
bad[len(bad) // 2] ^= 0xFF
try:
    B.restore_test(bytes(bad))
    damaged = "no error"
except B.BackupError as ex:
    damaged = str(ex)
chk("a damaged archive fails the restore test", damaged != "no error", damaged)
chk("and raises an alert the owner can see", "restore_failed" in alerts(), alerts()[-200:])
chk("and the alert is also stored where the owner looks", any(p.startswith("alerts/") for p in store.walk()), store.walk()[-3:])

# --- a wrong key: same thing ---
os.environ["BACKUP_KEY"] = "f" * 64
B._all_keys = lambda: ["f" * 64]
try:
    B.restore_test(blob)
    wrong = "no error"
except B.BackupError as ex:
    wrong = str(ex)
chk("the wrong key opens nothing", wrong == "archive unreadable", wrong)
chk("and that also alerts", alerts().count("restore_failed") >= 2, alerts().count("restore_failed"))

# --- an altered file inside an archive the key still opens: the manifest catches it ---
os.environ["BACKUP_KEY"] = KEY
B._all_keys = lambda: [KEY]
tampered = dict(full["files"])
victim = sorted(p for p in tampered if p.startswith("ledger/"))[0]
tampered[victim] = tampered[victim].replace('"amt": ', '"amt": 9', 1)
ok2, probs = B.verify(tampered, full["manifest"])
chk("an altered ledger entry is caught by the checksum manifest", ok2 is False and any(x.startswith("changed:" + victim) for x in probs), probs[:3])

# --- the misleading-green fix: an attacker edits the encrypted bytes, not the dict after decrypting ---
import backup_receipts as R
os.makedirs(os.path.join(RD, "atk"), exist_ok=True)
def copy_archive():
    src = path
    dst = os.path.join(RD, "atk", os.path.basename(src))
    open(dst, "wb").write(open(src, "rb").read())
    return dst
raw_bad = copy_archive()
b2 = bytearray(open(raw_bad, "rb").read()); b2[len(b2) // 2] ^= 0x01
open(raw_bad, "wb").write(bytes(b2))
try:
    B.restore_test(open(raw_bad, "rb").read()); raw_refused = "no error"
except B.BackupError as ex:
    raw_refused = str(ex)
chk("an archive whose encrypted bytes were edited fails the restore test", raw_refused == "archive unreadable", raw_refused)

# --- and the receipt, which travels outside the archive, catches what the archive cannot ---
chk("the archive made here is a signed, verified latest archive",
    R.verify_archive(path)["status"] == "verified_latest", R.verify_archive(path))
lines = [l for l in open(os.path.join(RD, "receipts", "chain.jsonl"), encoding="utf-8").read().splitlines() if l.strip()]
chk("the receipt is written outside the archive and outside the data store",
    os.path.dirname(os.path.join(RD, "receipts", "chain.jsonl")).startswith(RD)
    and not any(p.startswith("receipts/") for p in store.walk()))
edited = json.loads(lines[-1]); edited["sha256"] = "0" * 64
open(os.path.join(RD, "receipts", "chain.jsonl"), "w", encoding="utf-8").write(json.dumps(edited, sort_keys=True) + "\n")
chk("an edited receipt is refused even though the archive itself is untouched",
    R.verify_archive(path)["status"] == "unverified", R.verify_archive(path))

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("FAILED: " + "; ".join(FAILS) if FAILS else "ALL CHECKS PASSED")
sys.exit(1 if FAILS else 0)
