"""The same four inputs, against whatever code tree it is run in: the old live restore path, or the gate.

Run it twice, once in the old tree and once on the branch, and compare the four lines:

    cd /tmp/old1        && python3 /tmp/red_gate.py      # the old code: the bot's own confirm path
    cd /tmp/phase1store && python3 /tmp/red_gate.py      # the gate

The old bot kept the archive's files in memory at preview time and wrote them later with backup.restore(files), so
nothing was checked at the moment of writing. This script calls exactly that, and on the branch calls
backup.restore_verified(blob, name). Fake data, throwaway key, temporary store.
"""
import json
import os
import sqlite3
import sys
import tempfile
import time
import zlib

BASE = tempfile.mkdtemp(prefix="red-gate-")
DB = os.path.join(BASE, "state.db")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
for d in (ARCH, REC):
    os.makedirs(d)
KEY = "red-gate-fake-key"
SIGN = os.path.join(BASE, "signing-key.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": DB, "BACKUP_KEY": KEY, "TELEGRAM_TOKEN": "1:x",
                   "OWNER_ID": "1", "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"),
                   "RECEIPTS_DIR": REC, "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_OUTBOX": os.path.join(BASE, "anchor", "outbox.jsonl")})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

sys.path.insert(0, os.getcwd())
import store
import backup
import backup_crypto
import backup_receipts as R
import commerce as C

GATED = hasattr(backup, "restore_verified")
print("code tree:", os.getcwd(), "| gate:", "restore_verified" if GATED else "none (old live path)")


def count():
    c = sqlite3.connect(DB)
    try:
        return c.execute("SELECT count(*) FROM files WHERE path NOT LIKE 'alerts/%'").fetchone()[0]
    finally:
        c.close()


def wipe():
    for p in store.walk():
        store.delete(p)


def seal(files, name):
    payload = {"v": 2, "ts": time.time(), "name": name, "key_id": backup_crypto.key_id(KEY), "files": files,
               "manifest": backup.manifest(files)}
    return backup_crypto.seal(zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9), KEY)


def record(name, blob):
    p = os.path.join(ARCH, name)
    with open(p, "wb") as f:
        f.write(blob)
    R.record(p)
    return blob


a1 = C.create_account("تاجر التجربة", tg_id=970001, role="m")[0]
C.topup(a1, "A", "T1")
C.hold(a1, "job-1", 200)
C.settle(a1, "job-1")
store.put("roles/970001.json", {"role": "m"})

hostile_name = "backup-2020-01-02-000000-bbbbbb.omb"
hostile = record(hostile_name, seal({"../escape.json": "{}"}, hostile_name))
mix_name = "backup-2020-01-03-000000-cccccc.omb"
mix = record(mix_name, seal({"config/aaa.json": "{}", "users.json": "not json at all"}, mix_name))

old_path, n_old, _s = backup.make(ARCH)
store.put("config/x.json", {"owner_test_mode": True})
new_path, n_new, _s2 = backup.make(ARCH)
blob_old, blob_new = open(old_path, "rb").read(), open(new_path, "rb").read()
files_old, files_new = backup.read(blob_old), backup.read(blob_new)
print("archives:", os.path.basename(old_path), n_old, "|", os.path.basename(new_path), n_new)
print("head:", R.verify_archive(new_path)["status"])

cases = [
    ("the same bytes under another name", blob_new, "backup-2020-01-01-000000-aaaaaa.omb", files_new),
    ("an older archive", blob_old, os.path.basename(old_path), files_old),
    ("a path that leaves the store", hostile, hostile_name, {"../escape.json": "{}"}),
    ("a good file before an unreadable one", mix, mix_name, {"config/aaa.json": "{}", "users.json": "not json at all"}),
]

for label, blob, name, files in cases:
    wipe()
    before = count()
    try:
        if GATED:
            backup.restore_verified(blob, name=name, overwrite=True)
            res = "ACCEPTED"
        else:
            backup.restore(files, overwrite=True)
            res = "ACCEPTED"
    except Exception as ex:
        res = "refused: " + type(ex).__name__ + ": " + str(ex)[:70]
    wrote = count() - before
    print("%-40s wrote %d rows | %s" % (label, wrote, res))
    if wrote:
        print("    rows now:", sorted(p for p in store.walk() if not p.startswith("alerts/"))[:6])
