"""Seven hardening fixes for the notice log: a newline before a record, its own file, a sent task that stays sent, a
warning recorded only after it was sent, one bad task not stopping the rest, a hard link to the store, and a half-written
last line that is ignored instead of being called damage.

A fake calendar and fake explorers on 127.0.0.1; no network, no real key, no store content anywhere in the log.
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

BASE = tempfile.mkdtemp(prefix="t_outbox_seven-")
ADIR = os.path.join(BASE, "anchor")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
SHARED = os.path.join(BASE, "shared", "anchor-outbox.jsonl")
for d in (ARCH, REC):
    os.makedirs(d)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-outbox-seven-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_DIR": ADIR, "ANCHOR_TIMEOUT": "5"})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN, 0o600)

import commerce as C  # noqa: E402
import backup  # noqa: E402
import backup_receipts as R  # noqa: E402
import anchor  # noqa: E402
from ots_fakes import FakeCalendar, FakeExplorer  # noqa: E402

FAILED = []
N = [0]


def chk(name, ok, info=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info))
    if not ok:
        FAILED.append(name)


a = C.create_account("تاجر البصمة", tg_id=970444, role="m")[0]
C.topup(a, "A", "T1")
C.hold(a, "job-x", 30)
C.settle(a, "job-x")

cal = FakeCalendar()
e1 = FakeExplorer("one")
e2 = FakeExplorer("two")
os.environ["ANCHOR_CALENDARS"] = cal.url
os.environ["ANCHOR_EXPLORERS"] = e1.url + "," + e2.url
T0 = time.time()


def area(tag):
    d = os.path.join(BASE, tag)
    os.makedirs(d, exist_ok=True)
    os.environ["ANCHOR_DIR"] = os.path.join(d, "anchor")
    os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(d, "notice", "outbox.jsonl")
    os.environ.pop("ANCHOR_OUTBOX", None)
    return os.environ["ANCHOR_NOTICE_OUTBOX"]


print("1) a newline before a record, a full disk, and a restart")
p = area("newline")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "wb") as f:
    f.write(b'{"op": "add", "id": "notice:half"')          # a record cut off by a crash, no newline
anchor.outbox_add("notice", "2026-12-21", "إشعار بعد سطر مقطوع", now=T0)
raw = open(p, "rb").read()
chk("the half-written record is closed before the new one starts",
    raw.startswith(b'{"op": "add", "id": "notice:half"\n') and raw.count(b"\n") == 2, raw[:120])
tasks, problems = anchor.outbox_read()
chk("the new record is readable", [t["id"] for t in tasks] == ["notice:2026-12-21"], [t["id"] for t in tasks])
chk("the closed half record is reported once, not hidden", len(problems) == 1 and problems[0]["line"] == 1, problems)
real_write = anchor.os.write


def _full(fd, data):
    raise OSError(28, "No space left on device")


anchor.os.write = _full
try:
    anchor.outbox_add("notice", "2026-12-22", "إشعار مش هيتكتب", now=T0)
    raised = None
except anchor.OutboxError as ex:
    raised = str(ex)
anchor.os.write = real_write
chk("a full disk is a clear OutboxError, not a crash", raised is not None and "notice log" in raised, raised)
size_full = os.path.getsize(p)
chk("...and nothing half-written was left behind", size_full == len(raw), (size_full, len(raw)))
anchor.outbox_add("notice", "2026-12-22", "إشعار بعد امتلاء القرص", now=T0)
chk("...and the next write works when space is back",
    [t["id"] for t in anchor.outbox_tasks()] == ["notice:2026-12-21", "notice:2026-12-22"],
    [t["id"] for t in anchor.outbox_tasks()])
child = os.path.join(BASE, "reader.py")
with open(child, "w", encoding="utf-8") as f:
    f.write("import json, os, sys\nsys.path.insert(0, __ROOT__)\nimport anchor\n"
            "got = []\nprint(json.dumps(anchor.outbox_flush(lambda t, p=None: (got.append(t), True)[1], now=float(os.environ['NOW']))))\n"
            .replace("__ROOT__", repr(ROOT)))
env = dict(os.environ)
env["NOW"] = repr(T0 + 60)
out = subprocess.run([sys.executable, child], capture_output=True, text=True, env=env, timeout=120)
res = json.loads(out.stdout.strip().splitlines()[-1]) if out.returncode == 0 else {}
chk("a fresh process picks both notices up and sends them",
    out.returncode == 0 and [s["sent"] for s in res.get("sent", [])] == [True, True], (out.returncode, out.stdout[-200:]))

print()
print("2) the notice log is its own file, and old shared files are carried over")
p = area("separate")
os.environ["ANCHOR_OUTBOX"] = SHARED
os.makedirs(os.path.dirname(SHARED), exist_ok=True)
os.environ.pop("ANCHOR_NOTICE_OUTBOX", None)
chk("with only the shared path set, the notice log gets its own name",
    anchor.outbox_path() != SHARED and anchor.outbox_path().endswith(anchor.OUTBOX)
    and os.path.dirname(anchor.outbox_path()) == os.path.dirname(SHARED), anchor.outbox_path())
# an old install: publication lines and notice records in one file
with open(SHARED, "w", encoding="utf-8") as f:
    f.write(json.dumps({"v": 1, "seq": 1, "hash": "aa" * 32, "key_id": "k1", "ts": T0, "channel": "placeholder-outbox"},
                       sort_keys=True) + "\n")
    f.write(json.dumps({"op": "add", "id": "notice:2026-12-23", "kind": "notice", "day": "2026-12-23",
                        "text": "إشعار قديم", "path": None, "created": T0}, sort_keys=True) + "\n")
    f.write(json.dumps({"op": "state", "id": "notice:2026-12-23", "state": "failed", "attempts": 1, "next_try": T0},
                       sort_keys=True) + "\n")
shared_before = open(SHARED, "rb").read()
sent2 = []
res2 = anchor.outbox_flush(lambda t, p=None: (sent2.append(t), True)[1], now=T0 + 60)
chk("the old notice is carried into the notice log and delivered", sent2 == ["إشعار قديم"], sent2)
chk("...with its state kept, so it is not sent twice",
    [t["state"] for t in anchor.outbox_tasks()] == ["sent"], anchor.outbox_tasks())
chk("the shared file is not rewritten or trimmed", open(SHARED, "rb").read() == shared_before,
    (len(shared_before), os.path.getsize(SHARED)))
chk("a second pass does not migrate it again", anchor.outbox_migrate_legacy() == 0)
R.publish_head(2, "bb" * 32, REC, "k1")
chk("the publication log still works on the same old path", R.published_head() is not None
    and R.published_head().get("seq") == 2, R.published_head())
chk("...and the two logs are different files", os.path.realpath(anchor.outbox_path()) != os.path.realpath(SHARED))
os.environ["ANCHOR_NOTICE_OUTBOX"] = SHARED
try:
    anchor.outbox_read()
    refused, why3 = None, ""
except anchor.OutboxError as ex:
    refused, why3 = ex, str(ex)
chk("pointing the notice log at the publication log is refused, not silently mixed",
    refused is not None and "publication log" in why3, why3)

print()
print("3) a task marked sent is finished, whatever flags it carries")
p = area("sent")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:      # exactly the fe8539f shape: no step flags at all
    f.write(json.dumps({"op": "add", "id": "notice:2026-12-24", "kind": "notice", "text": "قديم", "path": "/tmp/old.ots",
                        "created": T0}, sort_keys=True) + "\n")
    f.write(json.dumps({"op": "state", "id": "notice:2026-12-24", "state": "sent", "sent_at": T0 + 5,
                        "attempts": 2}, sort_keys=True) + "\n")
chk("it is not due", anchor.outbox_due(T0 + 10 ** 6) == [], anchor.outbox_due(T0 + 10 ** 6))
again = []
anchor.outbox_flush(lambda t, p=None: (again.append(t), True)[1], now=T0 + 10 ** 6)
chk("...and a pass sends nothing for it", again == [] and anchor.outbox_tasks()[0]["state"] == "sent", again)

print()
print("4) a warning is recorded only after Telegram took it, and carries the line")
p = area("warn")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:
    f.write("{ broken\n")
    f.write(json.dumps({"op": "add", "id": "notice:2026-12-25", "kind": "notice", "text": "سليم", "created": T0},
                       sort_keys=True) + "\n")


def corrupt_entries():
    return [e for e in anchor.index_entries() if e.get("state") == "outbox_corrupt"]


_tasks, probs = anchor.outbox_read()
r1 = anchor.outbox_report_problems(lambda t, p=None: False, probs)          # Telegram refuses
chk("a refused warning is not recorded as told", r1["told"] == 0 and r1["failed"] == 1 and corrupt_entries() == [],
    (r1, corrupt_entries()))
r2 = anchor.outbox_report_problems(lambda t, p=None: True, probs)           # Telegram accepts
chk("an accepted warning is recorded, with its line number",
    r2["told"] == 1 and corrupt_entries() and corrupt_entries()[0].get("line") == 1, corrupt_entries())
r3 = anchor.outbox_report_problems(lambda t, p=None: True, probs)
chk("...and it is not sent again on the next pass", r3["told"] == 0, r3)

print()
print("5) one task that cannot be recorded does not stop the others")
p = area("isolate")
anchor.outbox_add("notice", "2026-12-26", "الأول", now=T0)
anchor.outbox_add("notice", "2026-12-27", "التاني", now=T0)
real_add = anchor._outbox_add_line


def picky(entry):
    if entry.get("id") == "notice:2026-12-26" and entry.get("op") == "state":
        raise anchor.OutboxError("cannot write the notice log: No space left on device")
    return real_add(entry)


anchor._outbox_add_line = picky
try:
    res5 = anchor.outbox_flush(lambda t, p=None: True, now=T0 + 60)
finally:
    anchor._outbox_add_line = real_add
sent_ids = [s["id"] for s in res5["sent"]]
chk("the second task was still delivered", "notice:2026-12-27" in sent_ids
    and anchor.outbox_tasks()[1]["state"] == "sent", (sent_ids, anchor.outbox_tasks()))
chk("...and the first task's failure was reported, not swallowed",
    any(e.get("id") == "notice:2026-12-26" for e in res5["errors"]), res5["errors"])
chk("...and the first task is still owed, not lost", anchor.outbox_tasks()[0]["state"] != "sent",
    anchor.outbox_tasks()[0])

print()
print("6) a hard link to the store, a chmod that fails, and the environment the path check depends on")
p = area("hardlink")
os.makedirs(os.path.dirname(p), exist_ok=True)
os.link(os.environ["STORE_SQLITE"], p)
try:
    anchor.outbox_path()
    ok, why = False, "no error"
except anchor.OutboxError as ex:
    ok, why = True, str(ex)
chk("a hard link to the store database is refused", ok and "hard link" in why, why)
os.remove(p)
chk("the path check says out loud that it depends on environment variables",
    "STORE_SQLITE" in (anchor._protected_paths.__doc__ or "")
    and "environment" in (anchor._protected_paths.__doc__ or ""), (anchor._protected_paths.__doc__ or "")[:80])
os.environ["ANCHOR_NOTICE_OUTBOX"] = p
with open(p, "w", encoding="utf-8") as f:
    f.write("")
os.chmod(p, 0o644)
real_chmod = anchor.os.chmod


def _no_chmod(path, mode):
    raise OSError(1, "Operation not permitted")


anchor.os.chmod = _no_chmod
try:
    anchor.outbox_add("notice", "2026-12-28", "إشعار مع chmod فاشل", now=T0)
    add_ok = True
except Exception as ex:
    add_ok, why = False, repr(ex)
anchor.os.chmod = real_chmod
chk("a chmod that fails does not stop a new notice from being recorded",
    add_ok and [t["id"] for t in anchor.outbox_tasks()] == ["notice:2026-12-28"], add_ok)
chk("...and the failure is recorded instead of hidden",
    any(e.get("state") == "outbox_mode_failed" for e in anchor.index_entries()),
    [e for e in anchor.index_entries() if e.get("state", "").startswith("outbox_mode")])

print()
print("7) a last line with no newline is an unfinished record, not damage")
p = area("tail")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "wb") as f:
    f.write(json.dumps({"op": "add", "id": "notice:2026-12-29", "kind": "notice", "text": "سليم", "created": T0},
                       sort_keys=True).encode() + b"\n")
    f.write(b'{"op": "add", "id": "notice:2026-12-30", "kind": "no')     # cut off mid-write, no newline
tasks7, problems7 = anchor.outbox_read()
chk("the finished record is read", [t["id"] for t in tasks7] == ["notice:2026-12-29"], [t["id"] for t in tasks7])
chk("the unfinished tail is ignored, not reported as corrupt", problems7 == [], problems7)

print()
print("8) one record is one write, then one fsync")
p = area("write")
writes, syncs, wfds = [], [0], set()
real_w, real_f = anchor.os.write, anchor.os.fsync


def count_w(fd, data):
    writes.append(bytes(data))
    wfds.add(fd)
    return real_w(fd, data)


def count_f(fd):
    if fd in wfds:                      # only the record's own file, not the index the migration marks
        syncs[0] += 1
    return real_f(fd)


anchor.os.write, anchor.os.fsync = count_w, count_f
try:
    anchor.outbox_add("notice", "2026-12-31", "إشعار", now=T0)
finally:
    anchor.os.write, anchor.os.fsync = real_w, real_f
chk("the record went out in a single write", len(writes) == 1, writes)
chk("...and it was flushed to disk once", syncs[0] == 1, syncs)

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
