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
 8. a writer working during a restore lands after it or waits: no half movement, no deadlock;
 9. a backend with no atomic path is refused before anything is attempted;
10. a transaction that fails half way leaves the store exactly as it was;
11. a live job cache is stopped by the restore and reported, with the count it never wrote, and its late flush cannot
    put the old state back;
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
TMP = os.path.join(BASE, "tmp")
DB = os.path.join(BASE, "state.db")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
for d in (TMP, ARCH, REC):
    os.makedirs(d)
os.environ["TMPDIR"] = TMP
tempfile.tempdir = TMP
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
import backup  # noqa: E402
import backup_crypto  # noqa: E402
import backup_receipts as R  # noqa: E402
import commerce as C  # noqa: E402

FAILED = []
N = [0]


def chk(name, ok, info=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info))
    if not ok:
        FAILED.append(name)


def rows():
    c = sqlite3.connect(DB)
    try:
        return {p: (b, v, u) for p, b, v, u in
                c.execute("SELECT path, body, version, updated_at FROM files ORDER BY path").fetchall()}
    finally:
        c.close()


def seal(files, name, man=None):
    payload = {"v": 2, "ts": time.time(), "name": name, "key_id": backup_crypto.key_id(KEY), "files": files,
               "manifest": backup.manifest(files) if man is None else man}
    return backup_crypto.seal(zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9), KEY)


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
a1 = C.create_account("تاجر البوابة", tg_id=980001, role="m")[0]
C.topup(a1, "A", "G1")
C.hold(a1, "job-g", 100)
C.settle(a1, "job-g")
store.put("roles/980001.json", {"role": "m"})
n_before = len(store.walk())

# crafted archives first (each takes the head in turn), then the two real ones, so the newest real one is the head
hostile = seal({"../escape.json": "{}"}, "backup-2020-01-02-000000-bbbbbb.omb")
record("backup-2020-01-02-000000-bbbbbb.omb", hostile)
unknown = seal({"weird/thing.json": "{}"}, "backup-2020-01-03-000000-cccccc.omb")
record("backup-2020-01-03-000000-cccccc.omb", unknown)
badbody = seal({"users.json": "not json at all"}, "backup-2020-01-04-000000-dddddd.omb")
record("backup-2020-01-04-000000-dddddd.omb", badbody)
man = backup.manifest({"users.json": "{}"})
man["files"].pop("users.json", None)
mismatch = seal({"users.json": "{}"}, "backup-2020-01-05-000000-eeeeee.omb", man)
record("backup-2020-01-05-000000-eeeeee.omb", mismatch)

p1, n1, _s1 = backup.make(ARCH)                 # older
store.put("config/x.json", {"owner_test_mode": True})
p2, n2, _s2 = backup.make(ARCH)                 # newest: the one the owner would restore
blob2 = open(p2, "rb").read()
files2 = backup.read(blob2)
nm2 = os.path.basename(p2)
chk("two real archives exist and the newest is the trusted one",
    n2 == len(files2) and backup.verify_archive(p2)["status"] == "verified_latest", backup.verify_archive(p2))
chk("the fixtures the gate has to judge are all receipted",
    all(backup.verify_archive(os.path.join(ARCH, x))["status"] in ("verified_latest", "verified_older")
        for x in ("backup-2020-01-02-000000-bbbbbb.omb", "backup-2020-01-04-000000-dddddd.omb")))
chk("the fixture data is in the archive", "roles/980001.json" in files2 and "config/x.json" in files2)

print()
print("1) every refusal writes nothing")
cases = [
    ("a flipped byte", blob2[:80] + bytes([blob2[80] ^ 1]) + blob2[81:], nm2),
    ("the older archive", open(p1, "rb").read(), os.path.basename(p1)),
    ("the same bytes under another name", blob2, "backup-2020-01-01-000000-aaaaaa.omb"),
    ("a path that leaves the store", hostile, "backup-2020-01-02-000000-bbbbbb.omb"),
    ("a path the policy does not know", unknown, "backup-2020-01-03-000000-cccccc.omb"),
    ("a body that is not JSON", badbody, "backup-2020-01-04-000000-dddddd.omb"),
    ("a manifest that does not match the contents", mismatch, "backup-2020-01-05-000000-eeeeee.omb"),
    ("an empty file", b"", nm2),
    ("a wrong key", seal({"users.json": "{}"}, "backup-2020-01-06-000000-ffffff.omb"), nm2),
]
wiped()
before_fp, before_rows = backup._store_fingerprint(), rows()
tmp_before = set(os.listdir(TMP))
ok_refuse, reasons = True, []
for label, blob, name in cases:
    try:
        backup.restore_verified(blob, name=name)
        ok_refuse = False
        reasons.append(label + ": NO REFUSAL")
    except backup.BackupError as ex:
        reasons.append(label + " -> " + str(ex)[:64])
    except Exception as ex:
        ok_refuse = False
        reasons.append(label + ": %s %s" % (type(ex).__name__, ex))
print("   " + "\n   ".join(reasons))
chk("every bad archive is refused", ok_refuse, reasons)
chk("not one row changed: same bodies, same versions, same updated_at",
    rows() == before_rows and backup._store_fingerprint() == before_fp, sorted(set(rows()) ^ set(before_rows)))
chk("no leftover temporary folder", set(os.listdir(TMP)) == tmp_before, set(os.listdir(TMP)) ^ tmp_before)
chk("the store is still empty", store.walk() == [])

print()
print("2) nothing is written while the archive is being checked")
log = []
real_pre, real_apply = backup.precheck, store.apply_atomic
real_put, real_create, real_delete = store.put, store.create, store.delete


def spy_pre(*a, **k):
    log.append("precheck-start")
    try:
        return real_pre(*a, **k)
    finally:
        log.append("precheck-done")


def spy_apply(*a, **k):
    log.append("transaction")
    return real_apply(*a, **k)


def spy_write(kind, fn):
    def f(*a, **k):
        log.append("write:" + kind)
        return fn(*a, **k)
    return f


backup.precheck, store.apply_atomic = spy_pre, spy_apply
store.put, store.create, store.delete = spy_write("put", real_put), spy_write("create", real_create), spy_write("delete", real_delete)
try:
    rep = backup.restore_verified(blob2, name=nm2)
finally:
    backup.precheck, store.apply_atomic = real_pre, real_apply
    store.put, store.create, store.delete = real_put, real_create, real_delete
chk("the whole check runs before the one transaction, and no file is written outside it",
    log == ["precheck-start", "precheck-done", "transaction"], log)

print()
print("3) a good archive restores completely")
got = {p: store.get_text(p) for p in store.walk()}
chk("every file in the archive was created", rep["counters"]["created"] == len(files2) and rep["written"] == len(files2),
    rep["counters"])
chk("the store is exactly the archive", set(got) == set(files2) and all(
    backup._canon_text(got[p]) == backup._canon_text(files2[p]) for p in files2), sorted(set(got) ^ set(files2)))
chk("the balance the ledger derives came back",
    backup.balances(got)["points"] == backup.balances(files2)["points"],
    (backup.balances(got)["points"], backup.balances(files2)["points"]))
chk("the report says it was the trusted latest", rep["verification"]["status"] == "verified_latest", rep["verification"])

print()
print("4) restoring the same archive twice")
before2 = rows()
rep2 = backup.restore_verified(blob2, name=nm2)
chk("the second restore writes nothing",
    rep2["written"] == 0 and rep2["counters"]["present_same"] == len(files2), rep2["counters"])
chk("...and no row moved", rows() == before2)

print()
print("5) left_different, overwrite, and the immutable folders")
store.put("roles/980001.json", {"role": "s"})
rep3 = backup.restore_verified(blob2, name=nm2)
chk("without overwrite a different file is left as it is",
    rep3["counters"]["left_different"] == 1 and json.loads(store.get_text("roles/980001.json")) == {"role": "s"},
    rep3["counters"])
chk("...and it is named in the report", rep3["left_different_paths"] == ["roles/980001.json"],
    rep3["left_different_paths"])
led = sorted(p for p in files2 if p.startswith("ledger/"))[0]
store.put(led, {"id": "tampered"})
rep4 = backup.restore_verified(blob2, name=nm2, overwrite=True)
chk("with overwrite the mutable file is replaced",
    json.loads(store.get_text("roles/980001.json")) == {"role": "m"}, store.get_text("roles/980001.json"))
chk("...and the ledger entry is never replaced, and is counted as left different",
    json.loads(store.get_text(led)) == {"id": "tampered"} and rep4["counters"]["left_different"] == 1
    and rep4["left_different_paths"] == [led], (store.get_text(led), rep4["counters"], rep4["left_different_paths"]))
chk("...and it says why: skipped as immutable",
    rep4["counters"]["skipped_immutable"] == 1 and rep4["counters"]["overwritten"] == 1, rep4["counters"])

print()
print("6) paths the policy keeps out of an archive")
excluded = {"state/5.json": "{}", "queue/1.json": "{}", "users.json": "{}"}
ops, counts, left, exc = backup._plan_restore(excluded, True, lambda p: None)
chk("they are skipped and counted, never written",
    [o[1] for o in ops] == ["users.json"] and counts["skipped_excluded"] == 2
    and sorted(exc) == ["queue/1.json", "state/5.json"], (ops, counts, exc))
chk("a path nobody decided about is refused outright",
    backup.policy("weird/thing.json") == "unknown" and backup.policy("jobs/1.json") == "out")

print()
print("7) a second restore while one is running")
before7 = rows()
held = backup._RESTORE_LOCK.acquire(blocking=False)
try:
    raised = None
    try:
        backup.restore_verified(blob2, name=nm2)
    except backup.BackupError as ex:
        raised = ex
finally:
    if held:
        backup._RESTORE_LOCK.release()
chk("it is refused, not queued", raised is not None and "already running" in str(raised), raised)
chk("...and the refused one changed nothing", rows() == before7)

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
rep5 = backup.restore_verified(blob2, name=nm2)
stop.set()
th.join(40)
elapsed = time.time() - t0
still = {p: store.get_text(p) for p in store.walk()}
missing = [p for p in written if p not in still]
chk("the restore finished while the writer was running", rep5["ok"] and not th.is_alive() and elapsed < 40, elapsed)
chk("the writer was not corrupted: it waited, then wrote", not missing and bool(written), (len(written), missing[:5]))
chk("the archive is complete afterwards", all(p in still for p in files2), sorted(set(files2) - set(still)))

print()
print("9) a backend with no atomic path")
class NoAtomic(object):
    def __getattr__(self, k):
        raise AttributeError(k)


real_store = backup.store
backup.store = NoAtomic()
try:
    raised = None
    try:
        backup.restore_verified(blob2, name=nm2)
    except backup.BackupError as ex:
        raised = ex
finally:
    backup.store = real_store
chk("it is refused before anything is attempted", raised is not None and "atomic" in str(raised), raised)

print()
print("10) a transaction that fails half way")
backup.restore_verified(blob2, name=nm2)
before3 = rows()
real_plan = backup._plan_restore


def half_plan(files, overwrite, reader):
    return [("put", "config/x.json", {"changed": 1}),
            ("put", "config/y.json", {"unwritable": object()})], \
           {"created": 0, "present_same": 0, "present_different": 0, "overwritten": 2, "skipped_immutable": 0,
            "left_different": 0, "skipped_excluded": 0, "failed": 0, "unreadable": 0}, [], []


backup._plan_restore = half_plan
raised = None
try:
    try:
        backup.restore_verified(blob2, name=nm2, overwrite=True)
    except backup.BackupError as ex:
        raised = ex
finally:
    backup._plan_restore = real_plan
chk("the failure is reported, never swallowed", raised is not None and "nothing was written" in str(raised), raised)
_after3 = rows()
_new3 = sorted(set(_after3) - set(before3))
chk("the first half of the transaction is rolled back too",
    all(_after3.get(k) == before3[k] for k in before3) and all(p.startswith("alerts/") for p in _new3),
    {k: (before3.get(k), _after3.get(k)) for k in set(before3) ^ set(_after3)})
chk("...and the only new row is the alert, written after the transaction, not inside it",
    _new3 and all(p.startswith("alerts/") for p in _new3), _new3)

print()
print("11) a live job cache is stopped and reported")
store.delete("jobs/gate-job.json")
cache = store.Cache("gate-job", {"jid": "gate-job", "cid": 980111, "cache": {}}, {"sec:1": "OLD"})
cache.flush_now()
cache["sec:2"] = "NEVER-WRITTEN"
wiped()
rep6 = backup.restore_verified(blob2, name=nm2)
mine = [r for r in (rep6["stopped_jobs"] or []) if r.get("jid") == "gate-job"]
chk("the restore stopped the live cache and reported it", bool(mine) and mine[0].get("cid") == 980111,
    rep6["stopped_jobs"])
chk("...with the count it never wrote", bool(mine) and mine[0].get("unsaved") == 1, mine)
chk("...and the cache cannot write any more", cache.closed is True and cache.flush_now() is False)
time.sleep(3.5)                       # the debounced flush thread wakes up here: it must find itself closed
chk("...and its late flush did not bring the job file back", store.get_text("jobs/gate-job.json") is None,
    store.get_text("jobs/gate-job.json"))

print()
print("12) a fresh process reads exactly the archive")
CHILD = r'''
import json, os, sys
sys.path.insert(0, os.environ["OMB_CODE_DIR"])
import store
print(json.dumps({p: store.get_text(p) for p in store.walk()}))
'''
out = subprocess.run([sys.executable, "-c", CHILD], env=dict(os.environ, OMB_CODE_DIR=ROOT),
                     capture_output=True, text=True, timeout=180)
try:
    fresh = json.loads((out.stdout or "").strip().splitlines()[-1])
except Exception:
    fresh = {}
chk("a new process sees every archived file with the archive's bytes",
    all(p in fresh and backup._canon_text(fresh[p]) == backup._canon_text(files2[p]) for p in files2),
    (out.returncode, (out.stderr or "")[-300:]))

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N[0]))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N[0], "PASS")
