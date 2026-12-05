"""The anchor channel's own behaviour: the canonical line, one stamp a day, a pending proof is not a proof, the channel
never blocks a backup, and nothing is ever deleted.

A fake calendar on 127.0.0.1 speaks the real OpenTimestamps protocol; there is no network and no real key anywhere.
"""
import hashlib
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

BASE = tempfile.mkdtemp(prefix="t_anchor-")
ADIR = os.path.join(BASE, "anchor")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
for d in (ARCH, REC):
    os.makedirs(d)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-anchor-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1", "NO_SELF_UPDATE": "1",
                   "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_NOTICE_OUTBOX": os.path.join(BASE, "anchor-outbox", "outbox.jsonl"),
                   "ANCHOR_DIR": ADIR, "ANCHOR_TIMEOUT": "5"})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

import store  # noqa: E402
import backup  # noqa: E402
import backup_receipts as R  # noqa: E402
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


def use_dir(name):
    d = os.path.join(BASE, name)
    os.environ["ANCHOR_DIR"] = d
    return d


def chain():
    for i in range(2):
        name = "backup-2026-01-0%d-000000-aaaaa%d.omb" % (i + 1, i)
        p = os.path.join(ARCH, name)
        with open(p, "wb") as f:
            f.write(b"proof-%d" % i)
        R.record(p)


chain()
a = C.create_account("تاجر البصمة", tg_id=970111, role="m")[0]
C.topup(a, "A", "T1")
C.hold(a, "job-a", 50)
C.settle(a, "job-a")

cal = FakeCalendar()
os.environ["ANCHOR_CALENDARS"] = cal.url
os.environ["ANCHOR_EXPLORERS"] = "http://127.0.0.1:1"      # nothing in this file needs an explorer
DAY = "2026-12-05"
seq, head = R.head()

print("1) the canonical line")
line = anchor.digest_line(seq, head, DAY)
chk("the line has a fixed shape", line == "omb-anchor-v1\nseq=%d\nhead=%s\nutc=%sT00:00:00Z\n" % (seq, head, DAY), line)
chk("the same head gives the same bytes", anchor.digest_line(seq, head, DAY) == line)
chk("a different seq gives different bytes", anchor.digest_line(seq + 1, head, DAY) != line)
chk("the head is lower case hex", anchor.digest_line(seq, head.upper(), DAY) == line, anchor.digest_line(seq, head.upper(), DAY))

print()
print("2) stamping, and what actually leaves the device")
rep = anchor.stamp(day=DAY)
chk("the proof is pending, not confirmed", rep["state"] == "pending", rep)
with open(os.path.join(ADIR, "anchor-%s.txt" % DAY), encoding="utf-8") as f:
    txt = f.read()
chk("the stamped file is exactly the canonical line", txt == line, txt)
chk("the calendar was told one opaque digest and nothing else",
    cal.digests and cal.digests[0] == hashlib.sha256(line.encode()).digest() and len(cal.digests) == 1, cal.digests)
chk("the proof file is on disk and small", os.path.exists(os.path.join(ADIR, "anchor-%s.txt.ots" % DAY))
    and os.path.getsize(os.path.join(ADIR, "anchor-%s.txt.ots" % DAY)) < 4096)
proof = open(os.path.join(ADIR, "anchor-%s.txt.ots" % DAY), "rb").read()
chk("the proof carries no key material and no store data",
    b"t-anchor-fake-key" not in proof and b"users.json" not in proof and b"/tmp" not in proof)
chk("the index got one line", len(anchor.index_entries()) == 1 and anchor.index_entries()[0]["state"] == "pending",
    anchor.index_entries())

print()
print("3) a pending proof is not a proof")
v = anchor.verify(day=DAY)
chk("verification says pending, never verified", v["state"] == "pending" and "no Bitcoin attestation" in v["reason"], v)
_save_dir = os.environ["ANCHOR_DIR"]
use_dir("fresh-pending")
notes = []
rep_t = anchor.tick(notify=lambda t, p=None: notes.append(t))
chk("the tick notice says the stamp was made, not that it was confirmed",
    rep_t["stamp"]["state"] == "pending" and any("اتختمت" in t for t in notes)
    and not any("اتأكد" in t for t in notes), (rep_t["stamp"]["state"], notes))
os.environ["ANCHOR_DIR"] = _save_dir

print()
print("4) one stamp a day")
hits0 = cal.hits["digest"]
rep2 = anchor.stamp(day=DAY)
chk("a second stamp of the same day is refused", rep2["state"] == "already", rep2)
chk("...and the calendar was not contacted again", cal.hits["digest"] == hits0, cal.hits)
chk("...and the line was not rewritten", open(os.path.join(ADIR, "anchor-%s.txt" % DAY), encoding="utf-8").read() == line)
anchor.tick()
chk("...and a tick does not restamp", cal.hits["digest"] == hits0, cal.hits)

print()
print("5) the calendar is down: the backup still runs")
cal.mode = "fail"
made_before = backup.make(ARCH)[0]
use_dir("cal-down")          # its own folder, so today's line is still unstamped there
notes = []
rep3 = anchor.stamp()
chk("the day is recorded as unstamped, with the reason",
    rep3["state"] == "unstamped" and "500" in rep3["reason"], rep3)
made_after = backup.make(ARCH)[0]
chk("a backup before and after both succeeded", bool(made_before) and bool(made_after))
use_dir("fresh-fail")
notes = []
anchor.tick(notify=lambda t, p=None: notes.append(t))
chk("the owner is told plainly that today was not stamped", any("ماتختمتش" in t for t in notes), notes)
os.environ["ANCHOR_DIR"] = _save_dir

print()
print("6) no network at all")
cal.mode = "ok"
os.environ["ANCHOR_CALENDARS"] = "http://127.0.0.1:1"
use_dir("no-net")
rep4 = anchor.stamp()
chk("an unreachable calendar is unstamped, not an exception", rep4["state"] == "unstamped", rep4)
chk("...and the backup still works", bool(backup.make(ARCH)[0]))
os.environ["ANCHOR_CALENDARS"] = cal.url

print()
print("7) the library is not installed")
real_lib = anchor._lib
use_dir("fresh-nolib")
anchor._lib = lambda: None
try:
    notes = []
    rep5 = anchor.tick(notify=lambda t, p=None: notes.append(t))
    chk("the day is marked unavailable", rep5["stamp"]["state"] == "unavailable", rep5["stamp"])
    chk("the owner is told the channel is off, not left in silence",
        any("مش متاحة" in t for t in notes), notes)
finally:
    anchor._lib = real_lib
os.environ["ANCHOR_DIR"] = _save_dir
chk("...and it recovers when the library is back", anchor._lib() is not None)

print()
print("8) nothing is ever deleted")
for i in range(400):
    d = "2024-%02d-%02d" % (1 + i // 28, 1 + i % 28)
    with open(os.path.join(ADIR, "anchor-%s.txt" % d), "w", encoding="utf-8") as f:
        f.write(anchor.digest_line(1000 + i, head, d))
    with open(os.path.join(ADIR, "anchor-%s.txt.ots" % d), "wb") as f:
        f.write(b"\x00dummy")
before = sorted(os.listdir(ADIR))
anchor.tick()
anchor.stamp(day="2026-12-09")
anchor.upgrade("2024-01-01")
anchor.verify("2024-01-01")
after = sorted(os.listdir(ADIR))
chk("every old file is still there after a full pass", set(before) <= set(after), sorted(set(before) - set(after))[:5])
chk("nothing was pruned", len(after) >= len(before), (len(before), len(after)))

print()
print("9) pending proofs are pushed forward every 6 hours, not on every pass")
use_dir("upgrade-cadence")
t0 = time.time()   # the freshness rule needs the real clock here: today's head, today's line
hits0 = cal.hits["timestamp"]
r1 = anchor.tick(now=t0)
chk("the first pass asks the calendar to push the proof forward", len(r1["upgrades"]) >= 1, r1)
chk("...and the calendar was actually contacted", cal.hits["timestamp"] > hits0, cal.hits)
hits1 = cal.hits["timestamp"]
r2 = anchor.tick(now=t0 + 1800)
chk("half an hour later the calendar is left alone", r2["upgrades"] == [] and cal.hits["timestamp"] == hits1,
    (r2.get("upgrades"), cal.hits))
chk("...and the pass says when the next one is due",
    isinstance(r2.get("next_upgrade_in"), int) and 5 * 3600 < r2["next_upgrade_in"] <= 6 * 3600, r2.get("next_upgrade_in"))
r3 = anchor.tick(now=t0 + 6 * 3600 + 60)
chk("six hours later it is pushed forward again", len(r3["upgrades"]) >= 1 and cal.hits["timestamp"] > hits1,
    (r3.get("upgrades"), cal.hits))
chk("...and a pass with no proof to chase still reports the cadence, not a crash",
    isinstance(anchor.tick(now=t0 + 6 * 3600 + 120).get("upgrades"), list))

cal.close()
print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N[0]))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N[0], "PASS")
