"""A restore that cannot be trusted must not write a single byte, and a restore that runs must be one transaction.

Real archives, real receipts (throwaway Ed25519 key), a real SQLite database, fake money data. Every check is written
against the behaviour the code must have, so the file is able to fail:

 1. every refusal writes nothing: the store fingerprint is identical, and so is every row's version and updated_at;
 2. nothing is written while the archive is being checked (the order, not just the result);
 3. a good archive restores completely, and the store is exactly the archive afterwards;
 4. restoring the same archive twice writes nothing the second time;
 5. left_different / overwrite / the immutable folders, with the counters the owner sees;
 6. paths the backup policy keeps out of an archive are skipped, not written back;
 7. a second restore started while one is running is refused, not run beside it;
 8. a writer working during a restore either lands after it or fails clearly: no half movement, no deadlock;
 9. a backend with no atomic path is refused before anything is attempted;
10. a read-only database refuses the restore and leaves everything as it was;
11. a live job cache is stopped by the restore and reported, with the count it never wrote;
12. a fresh process reads exactly the archive back (COMMIT is on disk, and no old cache can write over it).
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="t_restore_gate-")
DB = os.path.join(BASE, "state.db")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
os.makedirs(ARCH)
os.makedirs(REC)
KEY = "t-restore-gate-fake-key"
SIGN = os.path.join(BASE, "signing-key.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": DB, "BACKUP_KEY": KEY, "TELEGRAM_TOKEN": "1:x",
                   "OWNER_ID": "1", "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"),
                   "RECEIPTS_DIR": REC, "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_OUTBOX": os.path.join(BASE, "anchor", "outbox.jsonl")})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives import serialization  # noqa: E402

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

import store  # noqa: E402
import store_sql  # noqa: E402
import backup  # noqa: E402
import backup_crypto  # noqa: E402
import backup_receipts as R  # noqa: E402
import commerce as C  # noqa: E402

FAILED = []
N = 0


def chk(name, ok, info=""):
    global N
    N += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
    if not ok:
        FAILED.append(name)


def rows():
    c = sqlite3.connect(DB)
    try:
        return {p: (b, v, u) for p, b, v, u in
                c.execute("SELECT path, body, version, updated_at FROM files ORDER BY path").fetchall()}
    finally:
        c.close()


def seal(files, name, manifest_override=None):
    payload = {"v": 2, "ts": time.time(), "name": name, "key_id": backup_crypto.key_id(KEY), "files": files,
               "manifest": manifest_override if manifest_override is not None else backup.manifest(files)}
    return backup.seal(zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9), KEY)


def record(name, blob):
    """Write a crafted archive under a real name and give it a real receipt, so the receipt check passes and the check
    behind it is the one under test."""
    p = os.path.join(ARCH, name)
    with open(p, "wb") as f:
        f.write(blob)
    R.record(p)
    return p


def wiped():
    for p in store.walk():
        store.delete(p)
    return store.walk()


print("fixtures")
a1, _n1, _s1 = C.create_account("تاجر البوابة", tg_id=980001, role="m")
C.topup(a1, "A", "G1")
C.hold(a1, "job-g", 100)
C.settle(a1, "job-g")
store.put("roles/980001.json", {"role": "m"})
p1, n_files, _src = backup.make(ARCH)          # older
store.put("config/x.json", {"owner_test_mode": True})
p2, n_files2, _src2 = backup.make(ARCH)        # newest: the one the owner would restore
blob2 = open(p2, "rb").read()
files2 = backup.read(blob2)
chk("two receipted archives exist", bool(p1 and p2) and backup.verify_archive(p2)["status"] == "verified_latest",
    backup.verify_archive(p2))

print()
print("1) every refusal writes nothing")
cases = []
cases.append(("a flipped byte", blob2[:80] + bytes([blob2[80] ^ 1]) + blob2[81:], None))
cases.append(("the older archive", open(p1, "rb").read(), None))
cases.append(("the same bytes under another name", blob2, "backup-2020-01-01-000000-aaaaaa.omb"))
hostile = seal({"../escape.json": "{}"}, "backup-2020-01-02-000000-bbbbbb.omb")
record("backup-2020-01-02-000000-bbbbbb.omb", hostile)
cases.append(("a path that leaves the store", hostile, "backup-2020-01-02-000000-bbbbbb.omb"))
unknown = seal({"weird/thing.json": "{}"}, "backup-2020-01-03-000000-cccccc.omb")
record("backup-2020-01-03-000000-cccccc.omb", unknown)
cases.append(("a path the policy does not know", unknown, "backup-2020-01-03-000000-cccccc.omb"))
badbody = seal({"users.json": "not json at all"}, "backup-2020-01-04-000000-dddddd.omb")
record("backup-2020-01-04-000000-dddddd.omb", badbody)
cases.append(("a body that is not JSON", badbody, "backup-2020-01-04-000000-dddddd.omb"))
man = backup.manifest({"users.json": "{}"})
man["files"].pop("users.json", None)
mismatch = seal({"users.json": "{}"}, "backup-2020-01-05-000000-eeeeee.omb", manifest_override=man)
record("backup-2020-01-05-000000-eeeeee.omb", mismatch)
cases.append(("a manifest that does not match the contents", mismatch, "backup-2020-01-05-000000-eeeeee.omb"))

wiped()
before_fp, before_rows = backup._store_fingerprint(), rows()
ok_refuse, ok_untouched, reasons = True, True, []
for label, blob, name in cases:
    try:
        backup.restore_verified(blob, name=name)
        ok_refuse = False
        reasons.append(label + ": no refusal")
    except backup.BackupError as ex:
        reasons.append(label + " -> " + str(ex)[:70])
    except Exception as ex:
        ok_refuse = False
        reasons.append(label + ": %s %s" % (type(ex).__name__, ex))
if rows() != before_rows or backup._store_fingerprint() != before_fp:
    ok_untouched = False
chk("every bad archive is refused", ok_refuse, reasons)
chk("not one row changed: same bodies, same versions, same updated_at", ok_untouched,
    sorted(set(rows()) ^ set(before_rows)))

print()
print("2) nothing is written while the archive is being checked")
log = []
real_pre, real_apply = backup.precheck, store.apply_atomic


def spy_pre(*a, **k):
    log.append("precheck-start")
    try:
        return real_pre(*a, **k)
    finally:
        log.append("precheck-done")


def spy_apply(*a, **k):
    log.append("transaction")
    return real_apply(*a, **k)


backup.precheck, store.apply_atomic = spy_pre, spy_apply
try:
    backup.restore_verified(blob2, name=os.path.basename(p2))
finally:
    backup.precheck, store.apply_atomic = real_pre, real_apply
chk("the transaction comes after the whole check", log == ["precheck-start", "precheck-done", "transaction"], log)

print()
print("3) a good archive restores completely")
got = {p: store.get_text(p) for p in store.walk()}
chk("the store is exactly the archive", set(got) == set(files2) and all(
    backup._canon_text(got[p]) == backup._canon_text(files2[p]) for p in files2),
    sorted(set(got) ^ set(files2)))
chk("the balance the ledger derives came back", backup.balances(got)["points"] == backup.balances(files2)["points"],
    (backup.balances(got)["points"], backup.balances(files2)["points"]))

print()
print("4) restoring the same archive twice")
before2 = rows()
rep2 = backup.restore_verified(blob2, name=os.path.basename(p2))
chk("the second restore writes nothing", rep2["written"] == 0 and rep2["counters"]["present_same"] == len(files2),
    rep2["counters"])
chk("...and no row moved", rows() == before2)

print()
print("5) left_different, overwrite, and the immutable folders")
store.put("roles/980001.json", {"role": "s"})
rep3 = backup.restore_verified(blob2, name=os.path.basename(p2))
chk("without overwrite a different file is left as it is",
    rep3["counters"]["left_different"] == 1 and json.loads(store.get_text("roles/980001.json")) == {"role": "s"},
    rep3["counters"])
chk("...and it is named in the report", rep3["left_different_paths"] == ["roles/980001.json"],
    rep3["left_different_paths"])
led = [p for p in files2 if p.startswith("ledger/")][0]
store.put(led, {"id": "tampered"})
rep4 = backup.restore_verified(blob2, name=os.path.basename(p2), overwrite=True)
chk("with overwrite the mutable file is replaced", json.loads(store.get_text("roles/980001.json")) == {"role": "m"},
    store.get_text("roles/980001.json"))
chk("...and the ledger entry is never replaced, and is counted as left different",
    json.loads(store.get_text(led)) == {"id": "tampered"} and rep4["counters"]["left_different"] == 1,
    (store.get_text(led), rep4["counters"]))

print()
print("6) paths the policy keeps out of an archive")
excluded = {"state/5.json": "{}", "queue/1.json": "{}", "users.json": "{}"}
ops, counts, left, exc = backup._plan_restore(excluded, True, lambda p: None)
chk("they are skipped and counted, never written", [o[1] for o in ops] == ["users.json"]
    and counts["skipped_excluded"] == 2 and sorted(exc) == ["queue/1.json", "state/5.json"], (ops, counts, exc))

print()
print("7) a second restore while one is running")
held = backup._RESTORE_LOCK.acquire(blocking=False)
try:
    raised = None
    try:
        backup.restore_verified(blob2, name=os.path.basename(p2))
    except backup.BackupError as ex:
        raised = ex
finally:
    if held:
        backup._RESTORE_LOCK.release()
chk("it is refused, not queued", raised is not None and "already running" in str(raised), raised)

print()
print("8) a writer working during a restore")
wiped()
stop = threading.Event()
written, failed = [], []
t0 = time.time()


def writer():
    n = 0
    while not stop.is_set():
        n += 1
        p = "ledger/980001/e-w%d.json" % n
        try:
            ok = store.put(p, {"id": "w%d" % n, "type": "hold", "amt": 1})
            (written if ok else failed).append(p)
        except Exception as ex:
            failed.append("%s: %r" % (p, ex))
        time.sleep(0.01)


th = threading.Thread(target=writer)
th.start()
time.sleep(0.2)
rep5 = backup.restore_verified(blob2, name=os.path.basename(p2))
stop.set()
th.join(40)
elapsed = time.time() - t0
still = {p: store.get_text(p) for p in store.walk()}
half = [p for p in written if p not in still]
chk("the restore finished while the writer was running", rep5["ok"] and not th.is_alive() and elapsed < 40, elapsed)
chk("no movement it was told it wrote is missing", not half, half)
chk("the archive is complete afterwards", all(p in still for p in files2), sorted(set(files2) - set(still)))
chk("nothing was lost silently: every attempt is in one list or the other",
    all(p in still or p in [x.split(":")[0] for x in failed] for p in written))

print()
print("9) a backend with no atomic path")
class NoAtomic(object):
    ON = True
    def __getattr__(self, k):
        raise AttributeError(k)
real_store = backup.store
backup.store = NoAtomic()
try:
    raised = None
    try:
        backup.restore_verified(blob2, name=os.path.basename(p2))
    except backup.BackupError as ex:
        raised = ex
finally:
    backup.store = real_store
chk("it is refused before anything is attempted", raised is not None and "atomic" in str(raised), raised)

print()
print("10) a read-only database")
backup.restore_verified(blob2, name=os.path.basename(p2))
before3 = rows()
modes = {}
for f in os.listdir(BASE):
    if f.startswith("state.db"):
        fp = os.path.join(BASE, f)
        modes[fp] = os.stat(fp).st_mode
        os.chmod(fp, 0o444)
os.chmod(BASE, 0o555)
raised, left_same = None, None
try:
    try:
        backup.restore_verified(blob2, name=os.path.basename(p2), overwrite=True)
    except backup.BackupError as ex:
        raised = ex
    except Exception as ex:
        raised = ex
finally:
    os.chmod(BASE, 0o755)
    for fp, m in modes.items():
        os.chmod(fp, m)
left_same = (rows() == before3)
chk("the restore is refused when the database cannot be written", raised is not None, raised)
chk("...and the database is exactly as it was", left_same)

print()
print("11) a live job cache is stopped and reported")
cache = store.Cache("gate-job", {"jid": "gate-job", "cid": 980111, "cache": {}}, {"sec:1": "OLD"})
cache.flush_now()
cache["sec:2"] = "NEVER-WRITTEN"
wiped()
rep6 = backup.restore_verified(blob2, name=os.path.basename(p2))
mine = [r for r in (rep6["stopped_jobs"] or []) if r.get("jid") == "gate-job"]
chk("the restore stopped the live cache and reported it", bool(mine) and mine[0].get("cid") == 980111, rep6["stopped_jobs"])
chk("...with the count it never wrote", bool(mine) and mine[0].get("unsaved") == 1, mine)
chk("...and the cache cannot write any more", cache.closed is True and cache.flush_now() is False)
chk("...and the restored file is not overwritten by it", "gate-job" not in json.dumps(
    {p: store.get_text(p) for p in store.walk() if p.startswith("jobs/")}))

print()
print("12) a fresh process reads exactly the archive")
CHILD = r'''
import json, os, sys
sys.path.insert(0, os.environ["OMB_CODE_DIR"])
import store
print(json.dumps({p: store.get_text(p) for p in store.walk()}))
'''
out = subprocess.run([sys.executable, "-c", CHILD], env=dict(os.environ, OMB_CODE_DIR=ROOT),
                     capture_output=True, text=True, timeout=120)
try:
    fresh = json.loads((out.stdout or "").strip().splitlines()[-1])
except Exception:
    fresh = {}
chk("a new process sees every archived file with the archive's bytes",
    all(p in fresh and backup._canon_text(fresh[p]) == backup._canon_text(files2[p]) for p in files2),
    (out.returncode, (out.stderr or "")[-200:]))

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N, "PASS")
