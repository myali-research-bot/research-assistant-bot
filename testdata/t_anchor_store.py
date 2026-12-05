"""The anchor folder stays outside the store: a backup never carries it, a restore can never roll it back, and the
owner's notices carry no key, no token and no store data.
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

BASE = tempfile.mkdtemp(prefix="t_anchor_store-")
ADIR = os.path.join(BASE, "anchor")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
for d in (ARCH, REC):
    os.makedirs(d)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-anchor-store-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_OUTBOX": os.path.join(BASE, "outbox", "published.jsonl"),   # the publication log the restore gate reads
                   "ANCHOR_NOTICE_OUTBOX": os.path.join(BASE, "outbox", "outbox.jsonl"), "ANCHOR_DIR": ADIR,
                   "ANCHOR_TIMEOUT": "5"})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

import store  # noqa: E402
import backup_receipts as R  # noqa: E402
import backup  # noqa: E402
import commerce as C  # noqa: E402
import anchor  # noqa: E402
from ots_fakes import FakeCalendar  # noqa: E402

FAILED = []
N = [0]


def chk(name, ok, info=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info))
    if not ok:
        FAILED.append(name)


a = C.create_account("تاجر البصمة", tg_id=970222, role="m")[0]
C.topup(a, "A", "T1")
C.hold(a, "job-s", 60)
C.settle(a, "job-s")
store.put("roles/970222.json", {"role": "m"})

print("1) the anchor path is a decided exclusion")
chk("policy says anchor/ is out", backup.policy("anchor/x.json") == "out" and backup.policy("anchor/") == "out",
    backup.policy("anchor/x.json"))
store.put("anchor/some-anchor.json", {"seq": 1})
files, snap = backup.collect()
chk("a backup never carries it", not any(p.startswith("anchor/") for p in files), sorted(files)[:3])
chk("...and it is named in the snapshot instead of being dropped silently",
    "anchor/some-anchor.json" in (snap.get("skipped_paths") or []), snap.get("skipped_paths"))
store.delete("anchor/some-anchor.json")

print()
print("2) the anchor folder is outside the store, and a restore cannot touch it")
chk("the anchor folder is not the store, and no store path lives inside it",
    os.path.abspath(ADIR) != os.path.dirname(os.path.abspath(os.environ["STORE_SQLITE"]))
    and not any(os.path.abspath(ADIR) + os.sep in os.path.abspath(p) for p in store.walk()))
cal = FakeCalendar()
os.environ["ANCHOR_CALENDARS"] = cal.url
os.environ["ANCHOR_EXPLORERS"] = "http://127.0.0.1:1"
_p = os.path.join(ARCH, "first.omb"); open(_p, "wb").write(b"first"); R.record(_p)   # a head to stamp
chk("today's line is stamped against today's backup", anchor.stamp()["state"] == "pending", anchor.stamp())
before = {f: open(os.path.join(ADIR, f), "rb").read() for f in sorted(os.listdir(ADIR))}
chk("there is something to protect", bool(before), sorted(before))
made, n_files, _src = backup.make(ARCH)
for p in store.walk():
    store.delete(p)
rep = backup.restore_verified(open(made, "rb").read(), name=os.path.basename(made))
after = {f: open(os.path.join(ADIR, f), "rb").read() for f in sorted(os.listdir(ADIR))}
chk("the restore put the money data back", rep["ok"] and rep["counters"]["created"] == n_files, rep["counters"])
chk("...and left every anchor file exactly as it was", before == after,
    sorted(set(before) ^ set(after)) or [f for f in before if before[f] != after.get(f)])

print()
print("3) the notices carry no secret")
notes = []


def notify(text, path=None):
    notes.append((text, path))
    return True


use = os.path.join(BASE, "anchor-fresh")
os.environ["ANCHOR_DIR"] = use
anchor.tick(notify=notify)
texts = [t for t, _p in notes]
chk("a notice was produced", bool(texts), notes)
chk("no archive key", all("t-anchor-store-fake-key" not in t for t in texts), texts)
chk("no telegram token", all("1:x" not in t for t in texts), texts)
chk("no store path and no user data", all("/tmp" not in t and "users.json" not in t and "roles/" not in t
                                          for t in texts), texts)
chk("no file content", all(len(t) < 400 for t in texts), [len(t) for t in texts])
chk("the .ots attachment path is the only path a notice ever carries",
    all(p is None or p.endswith(".ots") for _t, p in notes), [(t[:20], p) for t, p in notes])

cal.close()
print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N[0]))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N[0], "PASS")
