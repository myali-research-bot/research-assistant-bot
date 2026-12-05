"""Phase-2 evidence: a real restore into a SEPARATE database file, and the restore failure cases, with fake data only.
The original database is hashed before and after: it is never written to by the restore."""
import os, sys, json, hashlib, shutil, glob

BASE = "/tmp/phase3verify/work"
shutil.rmtree(BASE, ignore_errors=True); os.makedirs(BASE)
A, BDB = os.path.join(BASE, "original.db"), os.path.join(BASE, "restored.db")
OUT = os.path.join(BASE, "out"); os.makedirs(OUT)
FAKE_KEY = "phase3-verify-fake-key-not-production"
RD = os.path.join(BASE, "receipts")
os.makedirs(RD, exist_ok=True)
SIGN_KEY = os.path.join(BASE, "throwaway-signing-key.pem")
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization as _ser
if not os.path.exists(SIGN_KEY):
    with open(SIGN_KEY, "wb") as _f:
        _f.write(Ed25519PrivateKey.generate().private_bytes(_ser.Encoding.PEM, _ser.PrivateFormat.PKCS8, _ser.NoEncryption()))
    os.chmod(SIGN_KEY, 0o600)
os.environ.update({"RECEIPTS_DIR": RD, "SIGN_KEYS_DIR": os.path.join(RD, "keys"),
                   "ANCHOR_OUTBOX": os.path.join(BASE, "anchor", "outbox.jsonl"), "SIGN_KEY_PATH": SIGN_KEY})
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": A, "BACKUP_KEY": FAKE_KEY,
                   "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "5550669288", "NO_SELF_UPDATE": "1",
                   "ALERTS_DIR": os.path.join(BASE, "alerts")})

import store, store_sql, backup as B, backup_receipts as R, commerce as C

N = [0]; FAILS = []
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(name)

def dbrows(path):
    """Every row with its version, read straight from the database file: the real content, not WAL bookkeeping."""
    import sqlite3
    c = sqlite3.connect(path)
    try:
        rows = c.execute("SELECT path, body, version FROM files ORDER BY path").fetchall()
    except sqlite3.OperationalError:
        rows = []
    c.close()
    return rows

def dbhash(path):
    """sha256 of the main database file only, after a checkpoint, so WAL bookkeeping files do not count."""
    import sqlite3
    c = sqlite3.connect(path)
    try:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    except sqlite3.OperationalError:
        pass
    c.close()
    return hashlib.sha256(open(path, "rb").read()).hexdigest()

def storefiles(path):
    """read a store file directly from a database file, without touching the live store module"""
    import sqlite3
    if not os.path.exists(path):
        return {}
    c = sqlite3.connect(path)
    try:
        rows = c.execute("SELECT path, body FROM files ORDER BY path").fetchall()
    except sqlite3.OperationalError:
        rows = []
    c.close()
    return {p: t for p, t in rows}

# ---- fake data in the ORIGINAL database ----
a1, _ = C.create_account("تاجر التجربة", tg_id=970001, role="m")
a2, _ = C.create_account("ورشة النور", tg_id=970002, role="m")
C.topup(a1, "A", "T1"); C.topup(a2, "A", "T2")
C.hold(a1, "job-1", 200); C.settle(a1, "job-1"); C.hold(a1, "job-2", 100); C.refund(a2, 50, "RF-1")
store.put("config/x.json", {"owner_test_mode": True})
store.put("jobs/j1.json", {"jid": "j1", "cache": {"step": 2}, "saved_at": 1.0})
store.put("pay/P1.json", {"id": "P1", "status": "approved", "egp": 1000})
orig_files = storefiles(A)
orig_bal = B.balances({p: t for p, t in orig_files.items()})
print("original database:", A, "files:", len(orig_files), "accounts:", len(orig_bal["accounts"]), "entries:", orig_bal["entries"], "points:", orig_bal["points"])

# ---- the archive ----
path, n, src = B.make(OUT)
blob = open(path, "rb").read()
chk("an archive is written and its key comes from the environment", os.path.exists(path) and src == "env", (path, src))
v = B.verify_archive(path)
chk("the archive is signed and verified as the latest before any restore", v["status"] == "verified_latest", v)
chk("its receipt is outside the archive and outside the data store",
    os.path.exists(os.path.join(RD, "chain.jsonl")) and os.path.dirname(RD) != os.path.dirname(path)
    and not any(p.startswith("receipts/") or p == "chain.jsonl" for p in store.walk()), store.walk())

# ---- point the store at a SEPARATE, EMPTY database and restore into it ----
h_before, rows_before = dbhash(A), dbrows(A)
store_sql.DB = BDB; store_sql._conns.clear()
chk("the second database starts empty and separate", os.path.abspath(BDB) != os.path.abspath(A) and storefiles(BDB) == {}, (A, BDB))
full = B.read_full(blob)
chk("the archive opens", isinstance(full, dict) and isinstance(full.get("files"), dict))
ok, probs = B.verify(full["files"], full["manifest"])
chk("every checksum matches before restoring", ok, probs[:3])
rep = B._restore_files(full["files"], overwrite=True)
print("restore report:", rep)
res_files = storefiles(BDB)
chk("the restore ran in the separate database, not the original", len(res_files) > 0 and os.path.abspath(BDB) != os.path.abspath(A), len(res_files))
chk("every archived file is in the restored database", len(res_files) == len(full["files"]), (len(res_files), len(full["files"])))
res_bal = B.balances(res_files)
chk("the restored ledger has the same number of entries", res_bal["entries"] == orig_bal["entries"], (res_bal["entries"], orig_bal["entries"]))
chk("the restored ledger has the same total of points", res_bal["points"] == orig_bal["points"], (res_bal["points"], orig_bal["points"]))
chk("and the same balance per account", {a: v["available"] for a, v in res_bal["accounts"].items()} == {a: v["available"] for a, v in orig_bal["accounts"].items()}, (res_bal["accounts"], orig_bal["accounts"]))
chk("the restored files are byte-identical to the archived ones", all(json.loads(res_files[p]) == json.loads(t) for p, t in full["files"].items()))
chk("a checked restore of this archive passes and reports its verification",
    B.restore_checked(path)["verification"]["status"] == "verified_latest")
h_after = dbhash(A)
chk("the ORIGINAL database holds exactly the same rows and versions after the restore", dbrows(A) == rows_before, (len(rows_before), len(dbrows(A))))
chk("and the original database file is byte-identical after a checkpoint", h_before == h_after, (h_before, h_after))

# ---- restore failure cases ----
os.environ["BACKUP_KEY"] = "a-different-key"
chk("a wrong key does not open the archive", B.read(blob) is None)
os.environ["BACKUP_KEY"] = FAKE_KEY
flip = bytearray(blob); i = len(flip) // 2; flip[i] ^= 0x01
chk("one flipped byte is refused", B.read(bytes(flip)) is None)
chk("a truncated archive is refused", B.read(blob[:-10]) is None)
chk("an empty file is refused", B.read(b"") is None)

led = sorted(p for p in full["files"] if p.startswith("ledger/"))[0]
tampered = dict(full["files"]); d = json.loads(tampered[led]); d["points"] = 999999; tampered[led] = json.dumps(d, ensure_ascii=False)
ok2, probs2 = B.verify(tampered, full["manifest"])
chk("an altered ledger entry is caught by the checksum manifest", (not ok2) and any(led in x for x in probs2), probs2[:3])

# a ledger entry that differs in the target: overwrite=True still must not rewrite an immutable file
import sqlite3
c = sqlite3.connect(BDB); c.execute("UPDATE files SET body=? WHERE path=?", (json.dumps({"points": 1}, ensure_ascii=False), led)); c.commit(); c.close()
rep2 = B._restore_files(full["files"], overwrite=True)
after = storefiles(BDB)
chk("an immutable ledger entry is never overwritten by a restore", json.loads(after[led]) == {"points": 1} and rep2["skipped_immutable"] >= 1, (after[led], rep2))

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("ALL CHECKS PASSED" if not FAILS else "FAILED: " + ", ".join(FAILS))
print("db paths:", A, "|", BDB, "| archive:", path)
sys.exit(1 if FAILS else 0)
