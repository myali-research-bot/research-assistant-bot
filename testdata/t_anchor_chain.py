"""The chain of daily heads cannot go backwards, and a proof we recorded that has gone missing is what a rewritten
history looks like. Days that never got a proof at all are a failure the stamp notice already reports, not a second
alert here.
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

BASE = tempfile.mkdtemp(prefix="t_anchor_chain-")
ADIR = os.path.join(BASE, "anchor")
REC = os.path.join(BASE, "receipts")
os.makedirs(REC)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-anchor-chain-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_NOTICE_OUTBOX": os.path.join(BASE, "outbox", "outbox.jsonl"), "ANCHOR_DIR": ADIR,
                   "ANCHOR_CALENDARS": "http://127.0.0.1:1", "ANCHOR_TIMEOUT": "2"})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

import anchor  # noqa: E402

FAILED = []
N = [0]


def chk(name, ok, info=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info))
    if not ok:
        FAILED.append(name)


import backup_receipts as R  # noqa: E402

ARCH = os.path.join(BASE, "archives")
os.makedirs(ARCH, exist_ok=True)
for i in range(5):                      # a real chain, so today's stamp gets seq 5
    p = os.path.join(ARCH, "backup-2026-01-0%d-000000-ccccc%d.omb" % (i + 1, i))
    with open(p, "wb") as f:
        f.write(b"proof-%d" % i)
    R.record(p)
HEAD = "ab" * 32
os.makedirs(ADIR, exist_ok=True)


def day(d, seq, proof=True, entry=True, head=None):
    with open(os.path.join(ADIR, "anchor-%s.txt" % d), "w", encoding="utf-8") as f:
        f.write(anchor.digest_line(seq, head or HEAD, d))
    if proof:
        with open(os.path.join(ADIR, "anchor-%s.txt.ots" % d), "wb") as f:
            f.write(b"\x00dummy")
    if entry:
        anchor._index({"day": d, "seq": seq, "head": HEAD, "state": "pending", "at": time.time()})


print("1) a straight chain")
day("2026-11-01", 1)
day("2026-11-02", 2)
day("2026-11-03", 3)
c = anchor.continuity()
chk("three days that go up are fine", c["ok"] and c["days"] == 3, c)

print()
print("2) a day that goes backwards")
day("2026-11-03", 1)
c = anchor.continuity()
chk("the chain is refused", not c["ok"] and "backwards" in c["problem"], c)
notes = []
anchor.tick(notify=lambda t, p=None: notes.append(t))
chk("the owner is told the chain was rewritten", any("اتعادت كتابتها" in t for t in notes), notes)

print()
print("2b) the same seq with a different head is a fork")
day("2026-11-03", 2, head="cd" * 32)
c = anchor.continuity()
chk("two heads at the same seq is refused", not c["ok"] and "two heads" in c["problem"], c)

print()
print("3) a proof we recorded is gone")
day("2026-11-03", 3)
chk("...the chain is fine again", anchor.continuity()["ok"])
os.remove(os.path.join(ADIR, "anchor-2026-11-01.txt.ots"))
c = anchor.continuity()
chk("a missing recorded proof is refused", not c["ok"] and "gone" in c["problem"], c)
notes = []
anchor.tick(notify=lambda t, p=None: notes.append(t))
chk("...and the owner hears about it", any("اتعادت كتابتها" in t for t in notes), notes)

print()
print("4) a day that never got a proof is not reported twice")
with open(os.path.join(ADIR, "anchor-2026-11-01.txt.ots"), "wb") as f:
    f.write(b"\x00dummy")
day("2026-11-04", 4, proof=False, entry=False)      # a stamp that failed: no proof, no index entry
c = anchor.continuity()
chk("it does not trip the rewrite alarm", c["ok"], c)
notes = []
rep = anchor.tick(notify=lambda t, p=None: notes.append(t))
chk("...and the alarm is not raised by the tick either", not any("اتعادت كتابتها" in t for t in notes), notes)
chk("...while the failed day is still visible as an unstamped day", rep["stamp"]["state"] in ("unstamped", "already"),
    rep["stamp"])

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N[0]))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N[0], "PASS")
