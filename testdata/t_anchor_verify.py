"""Verification: a proof counts only when a Bitcoin attestation matches a block header that two independent explorers
agree on, and that header passes its own proof of work. Everything else is unverified, with the reason.

Two fake explorers and a fake calendar on 127.0.0.1, a header actually mined in the test, no network, no real key.
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

BASE = tempfile.mkdtemp(prefix="t_anchor_verify-")
ADIR = os.path.join(BASE, "anchor")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
for d in (ARCH, REC):
    os.makedirs(d)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-anchor-verify-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_NOTICE_OUTBOX": os.path.join(BASE, "outbox", "outbox.jsonl"),
                   "ANCHOR_DIR": ADIR, "ANCHOR_TIMEOUT": "5"})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

import backup_receipts as R  # noqa: E402
import anchor  # noqa: E402
from ots_fakes import FakeCalendar, FakeExplorer, mine, sha256d  # noqa: E402

FAILED = []
N = [0]


def chk(name, ok, info=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info))
    if not ok:
        FAILED.append(name)


for i in range(2):
    p = os.path.join(ARCH, "backup-2026-01-0%d-000000-bbbbb%d.omb" % (i + 1, i))
    with open(p, "wb") as f:
        f.write(b"proof-%d" % i)
    R.record(p)

cal = FakeCalendar()
e1, e2 = FakeExplorer("one"), FakeExplorer("two")
os.environ["ANCHOR_CALENDARS"] = cal.url
os.environ["ANCHOR_EXPLORERS"] = e1.url + "," + e2.url
DAY = "2026-12-05"

print("1) a pending proof, then the block exists")
rep = anchor.stamp(day=DAY)
chk("the proof starts pending", rep["state"] == "pending", rep)
chk("it does not verify while there is no block", anchor.verify(day=DAY)["state"] == "pending")
commitment = bytes.fromhex(cal.commitment())
raw = mine(commitment)
HEIGHT = 900001
chk("the mined header commits to the proof's commitment and passes its own target",
    raw[36:68] == commitment and anchor.pow_ok(raw) and anchor.block_hash(raw) == sha256d(raw)[::-1].hex())
cal.upgrade = (HEIGHT, raw)
e1.blocks[HEIGHT] = raw
e2.blocks[HEIGHT] = raw
up = anchor.upgrade(day=DAY)
chk("the calendar gives the Bitcoin attestation", up["state"] == "upgraded", up)
v = anchor.verify(day=DAY)
chk("it verifies, with the block it was committed in", v["state"] == "verified" and v["height"] == HEIGHT, v)
chk("...and the block time is reported", isinstance(v.get("block_time"), int) and v["block_time"] > 0, v)

print()
print("2) the owner is told when the proof is confirmed, with the proof file")
notes = []


def notify(text, path=None):
    notes.append((text, path))
    return True                      # Telegram accepted it


use = os.path.join(BASE, "anchor2")
os.environ["ANCHOR_DIR"] = use
cal.upgrade = None          # the block for THIS day does not exist yet
rep2 = anchor.tick(notify=notify)
chk("a fresh day is stamped pending, so nothing claims confirmation yet",
    rep2["stamp"]["state"] == "pending" and not any("اتأكد" in t for t, _p in notes),
    (rep2["stamp"], rep2["verifications"], notes))
commitment2 = bytes.fromhex(cal.commitment())
raw2 = mine(commitment2)
cal.upgrade = (HEIGHT + 1, raw2)
e1.blocks[HEIGHT + 1] = raw2
e2.blocks[HEIGHT + 1] = raw2
notes[:] = []
anchor._set_last_upgrade(0)      # the six hour rhythm has its own test; here we jump over it
rep3 = anchor.tick(notify=notify)
chk("the next tick upgrades and verifies it", [x.get("state") for x in rep3["verifications"]] == ["verified"],
    rep3["verifications"])
words = [(t, p) for t, p in notes if t and "اتأكد" in t and not p]
files = [(t, p) for t, p in notes if p]
chk("the owner gets the confirmation in words", bool(words), notes)
chk("...and the .ots proof file after it",
    bool(files) and files[0][1].endswith(".ots") and os.path.exists(files[0][1]), notes)
_t = anchor.outbox_tasks()
chk("...and the outbox recorded the words and the file as sent, not just attempted",
    len(_t) == 1 and _t[0]["state"] == "sent" and _t[0].get("text_sent") and _t[0].get("file_sent")
    and _t[0].get("sent_at"), _t)
chk("the notice carries no key, no token and no store path",
    all("t-anchor-verify-fake-key" not in (t or "") and "1:x" not in (t or "") and "/tmp" not in (t or "")
        and "users.json" not in (t or "") for t, _p in notes), notes)
os.environ["ANCHOR_DIR"] = ADIR

print()
print("3) the explorers must agree")
e2.mode = "disagree"
v = anchor.verify(day=DAY)
chk("two different headers mean unverified", v["state"] == "unverified" and "disagree" in v["reason"], v)
e2.mode = "ok"

print()
print("4) a header that fails its own proof of work")
e1.mode = "badpow"
e2.mode = "badpow"
v = anchor.verify(day=DAY)
chk("the same bad header from both is still unverified", v["state"] == "unverified" and "proof of work" in v["reason"], v)
e1.mode = "ok"
e2.mode = "ok"

print()
print("5) a header that does not commit to the proof")
other = mine(b"\x44" * 32)
e1.blocks[HEIGHT] = other
e2.blocks[HEIGHT] = other
v = anchor.verify(day=DAY)
chk("they agree, but on the wrong block: unverified", v["state"] == "unverified" and "merkleroot" in v["reason"], v)
e1.blocks[HEIGHT] = raw
e2.blocks[HEIGHT] = raw
chk("...and it verifies again once the right block is back", anchor.verify(day=DAY)["state"] == "verified")

print()
print("6) no explorer at all")
os.environ["ANCHOR_EXPLORERS"] = "http://127.0.0.1:1"
v = anchor.verify(day=DAY)
chk("with no header source it is unverified, never verified", v["state"] == "unverified", v)
chk("...and it says why", "127.0.0.1:1" in v["reason"] or "no explorer" in v["reason"], v["reason"])
os.environ["ANCHOR_EXPLORERS"] = e1.url + "," + e2.url

cal.close()
e1.close()
e2.close()
print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N[0]))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N[0], "PASS")
