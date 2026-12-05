"""Phase 4: a real restore, into a second real database, that can fail.

The old restore test restored into a dictionary and then compared the archive with itself, so it proved nothing. This
one fills a second SQLite database in a temporary folder through the same six store functions, then reads that database
back and compares it with the archive: every file, every balance, and the live store untouched. Then it breaks the
archive on purpose in the four ways that matter and expects each one to be refused, naming the file.
Fake data, fake keys, a throwaway folder. No production store is read or written.
"""
import os, sys, json, time, zlib, shutil, tempfile, hashlib, sqlite3

BASE = tempfile.mkdtemp(prefix="p4restore-")
ARCH = os.path.join(BASE, "archives"); REC = os.path.join(BASE, "receipts"); ALERTS = os.path.join(BASE, "alerts")
os.makedirs(ARCH, exist_ok=True)
KEYFILE = os.path.join(BASE, "throwaway-signing-key.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "live.db"),
                   "BACKUP_KEY": "phase4-fake-encryption-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": ALERTS, "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": KEYFILE,
                   "ANCHOR_OUTBOX": os.path.join(BASE, "anchor", "outbox.jsonl")})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
with open(KEYFILE, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(KEYFILE, 0o600)

import store, backup as B, backup_receipts as R, commerce as C

N = [0]; FAILS = []
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(name)

def alerts():
    p = os.path.join(ALERTS, "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

# ---- fake money data ----
a1, _ = C.create_account("تاجر التجربة", tg_id=970001, role="m")
a2, _ = C.create_account("ورشة النور", tg_id=970002, role="m")
C.topup(a1, "A", "T1"); C.topup(a2, "A", "T2")
C.hold(a1, "job-1", 200); C.settle(a1, "job-1"); C.refund(a2, 50, "RF-1")
store.put("config/x.json", {"owner_test_mode": True})

healthy, n_files, src = B.make(ARCH)
live_before = {p: store.get_text(p) for p in store.walk()}

# ---- 1. the real restore ----
rep = B.restore_into(healthy)
chk("a signed archive restores into a second database", rep["ok"] is True, rep.get("missing") or rep.get("different"))
chk("every archived file landed there", rep["landed"] == n_files == rep["files"], (rep["landed"], rep["files"], n_files))
chk("nothing is missing, extra or different", not rep["missing"] and not rep["extra"] and not rep["different"],
    (rep["missing"], rep["extra"], rep["different"]))
n_ledger = sum(1 for p in store.walk() if p.startswith("ledger/"))
chk("the balances are re-derived from the second database and match",
    rep["balances_match"] and rep["entries"] == n_ledger and rep["points"] == 1750,
    (rep["balances_match"], rep["entries"], n_ledger, rep["points"]))
chk("the second database is a separate file, not the live store", rep["second_database"] != os.environ["STORE_SQLITE"],
    rep["second_database"])
chk("the temporary folder was removed afterwards", rep["temp_removed"] and not os.path.exists(rep["temp_dir"]), rep["temp_dir"])
chk("the live store was not touched (same fingerprint before and after)", rep["store_untouched"])
chk("the live store still holds exactly what it held", {p: store.get_text(p) for p in store.walk()} == live_before)
chk("the restore reports its counters separately", all(k in rep["counters"] for k in
    ("created", "present_same", "present_different", "overwritten", "skipped_immutable", "failed", "unreadable")), rep["counters"])
chk("every file was created, none failed", rep["counters"]["created"] == n_files and rep["counters"]["failed"] == 0, rep["counters"])
chk("the archive itself passes the integrity rules", rep["integrity"]["ok"] is True, rep["integrity"]["problems"][:3])
chk("the archive carries no stored balance field, so there is nothing to disagree with the ledger",
    rep["integrity"]["stored_balance_fields"] == 0, rep["integrity"]["stored_balance_fields"])

# ---- 2. restoring again into the same database changes nothing ----
d0 = tempfile.mkdtemp(prefix="omb-again-")
B.restore_into(healthy, target_dir=d0, keep=True)
rep2 = B.restore_into(healthy, target_dir=d0, keep=True)
chk("restoring the same archive again into the same database creates nothing new",
    rep2["counters"]["created"] == 0 and rep2["counters"]["present_same"] == n_files and rep2["ok"], rep2["counters"])
shutil.rmtree(d0, ignore_errors=True)

# ---- 3. the four wrong copies ----
def variant(files, tag):
    """A properly signed archive that is the verified latest, so the refusal has to come from its content."""
    name = "backup-2026-12-05-1200%02d-%s.omb" % (N[0] % 100, tag)
    payload = {"v": 2, "ts": time.time(), "name": name, "files": files, "manifest": B.manifest(files),
               "snapshot": {"atomic": True, "backend": "sqlite", "at": time.time()}}
    raw = zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9)
    p = os.path.join(ARCH, name)
    with open(p, "wb") as f:
        f.write(B.seal(raw, os.environ["BACKUP_KEY"]))
    R.record(p)
    return p

full = B.read_full(open(healthy, "rb").read())
good = dict(full["files"])
led = sorted(p for p in good if p.startswith("ledger/") and "/" + a1 + "/" in p)
entry = led[0]

def refused(path, must_say):
    try:
        B.restore_into(path); return False, "no error"
    except B.BackupError as ex:
        return (must_say in str(ex)), str(ex)

# (a) a ledger entry that cannot be read
broken = dict(good); broken[entry] = good[entry][:len(good[entry]) // 2]
ok, why = refused(variant(broken, "cut"), "unreadable ledger entry")
chk("a truncated ledger entry stops the restore and names the file", ok and entry in why, why)

# (b) a stored balance that disagrees with the ledger by a million
acc = sorted(p for p in good if p.startswith("accounts/") and p.endswith(a1 + ".json"))[0]
lying = dict(good); d = json.loads(lying[acc]); d["balance"] = 1_000_000; lying[acc] = json.dumps(d, ensure_ascii=False)
ok, why = refused(variant(lying, "bal"), "stored balance")
chk("a stored balance a million off the ledger stops the restore", ok and acc in why, why)

# (c) amounts moved between two top-up entries
moved = dict(good)
tp = sorted(p for p in good if p.startswith("ledger/") and json.loads(good[p]).get("type") == "topup")
x, y = json.loads(moved[tp[0]]), json.loads(moved[tp[1]])
delta = min(x["amt"], y["amt"]) - 1
x["amt"] -= delta; y["amt"] += delta
moved[tp[0]] = json.dumps(x, ensure_ascii=False); moved[tp[1]] = json.dumps(y, ensure_ascii=False)
ok, why = refused(variant(moved, "move"), "does not match pack")
chk("amounts moved between two top-ups stop the restore", ok, why)

# (d) a duplicated movement key
dup = dict(good)
h = sorted(p for p in good if p.startswith("ledger/") and json.loads(good[p]).get("type") == "topup")[0]
src_e = json.loads(good[h])
e2 = dict(src_e); e2["ts"] = src_e.get("ts", 0) + 1          # the same id under a second path: the same movement twice
dup["ledger/%s/%s-copy.json" % (h.split("/")[1], src_e["id"])] = json.dumps(e2, ensure_ascii=False)
ok, why = refused(variant(dup, "dup"), "duplicate")
chk("a duplicated movement key stops the restore and names the account",
    ok and (h.split("/")[1] in why) and ("duplicate" in why), why)

# (e) a fresh healthy archive still restores after all that
fresh, _n, _s = B.make(ARCH)
chk("a fresh healthy archive still restores after the four refusals", B.restore_into(fresh)["ok"] is True)
try:
    B.restore_into(healthy); older_refused = False
except B.BackupError as ex:
    older_refused = "moved to" in str(ex) or "not trusted" in str(ex)
chk("the older healthy archive is now refused as older, not silently accepted", older_refused)

# ---- 4. an unreadable file is not counted as created, and one failed write alerts and raises ----
class Fake:
    def __init__(self, fail=None, unreadable=None):
        self.f, self.fail, self.unreadable = {}, fail, unreadable or set()
        self.writes = []
    def get_checked(self, p):
        if p in self.unreadable: return (False, None)
        return (True, self.f.get(p))
    def get_text(self, p):
        return self.f.get(p)
    def put(self, p, d):
        self.writes.append(p)
        if p == self.fail: return False
        self.f[p] = json.dumps(d, ensure_ascii=False); return True
    def create(self, p, d):
        if p in self.f: return "exists"
        return self.put(p, d)
    def walk(self):
        return sorted(self.f)

real = B.store
try:
    unreadable_path = sorted(good)[3]
    fake = Fake(unreadable=set([unreadable_path]))
    B.store = fake
    try:
        B._restore_files(good); raised = False
    except B.BackupError: raised = True
    B.store = real
    chk("a file that cannot be read stops the restore and is never counted as created",
        raised and unreadable_path not in fake.writes and "could not be read" in alerts(),
        (raised, unreadable_path, fake.writes[:4]))
    fake2 = Fake(fail=sorted(good)[2])
    B.store = fake2
    try:
        B._restore_files(good); raised2 = False
    except B.BackupError: raised2 = True
    B.store = real
    chk("one failed write alerts and raises", raised2 and "could not be written during the restore" in alerts(), alerts()[-200:])
finally:
    B.store = real

# ---- 5. overwrite never touches an immutable file, and does replace a mutable one ----
fake3 = Fake()
led_path = sorted(p for p in good if p.startswith("ledger/"))[0]
fake3.f[led_path] = json.dumps({"id": "x", "type": "adjust", "amt": 1})
fake3.f["config/x.json"] = json.dumps({"owner_test_mode": False})
B.store = fake3
try:
    counts = B._restore_files(good, overwrite=True)
finally:
    B.store = real
chk("an immutable ledger entry is left alone even with overwrite", json.loads(fake3.f[led_path])["id"] == "x", fake3.f[led_path])
chk("a differing mutable file is replaced", json.loads(fake3.f["config/x.json"]) == {"owner_test_mode": True}, fake3.f["config/x.json"])
chk("the counters say what happened: one difference skipped, one replaced",
    counts["present_different"] >= 2 and counts["skipped_immutable"] == 1 and counts["overwritten"] == 1, counts)

# ---- 6. the temporary folder is private and cleaned up ----
d = tempfile.mkdtemp(prefix="omb-perm-")
r3 = B.restore_into(fresh, target_dir=d, keep=True)
mode_dir = oct(os.stat(d).st_mode & 0o777)
mode_db = oct(os.stat(r3["second_database"]).st_mode & 0o777)
chk("the second database folder is 700 and the database 600", mode_dir == "0o700" and mode_db == "0o600", (mode_dir, mode_db))
shutil.rmtree(d, ignore_errors=True)

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("ALL CHECKS PASSED" if not FAILS else "FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
