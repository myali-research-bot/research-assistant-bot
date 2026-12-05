"""The outbox under stress: two processes at once, a corrupt line, a crash between the words and the file, the file mode,
and a path that would be rolled back by a restore.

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

BASE = tempfile.mkdtemp(prefix="t_outbox_hard-")
ADIR = os.path.join(BASE, "anchor")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
OUT = os.path.join(BASE, "outbox", "outbox.jsonl")
for d in (ARCH, REC):
    os.makedirs(d)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-outbox-hard-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": REC,
                   "SIGN_KEYS_DIR": os.path.join(REC, "keys"), "SIGN_KEY_PATH": SIGN,
                   "ANCHOR_DIR": ADIR, "ANCHOR_NOTICE_OUTBOX": OUT, "ANCHOR_TIMEOUT": "5"})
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


def receipt(name="a.omb"):
    p = os.path.join(ARCH, name)
    with open(p, "wb") as f:
        f.write(b"proof-" + name.encode())
    R.record(p)
    return p


def fresh_dir(tag, outbox=True):
    d = os.path.join(BASE, tag)
    os.makedirs(d, exist_ok=True)
    os.environ["ANCHOR_DIR"] = os.path.join(d, "anchor")
    os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(d, "outbox", "outbox.jsonl")
    return os.environ["ANCHOR_NOTICE_OUTBOX"]


a = C.create_account("تاجر البصمة", tg_id=970333, role="m")[0]
C.topup(a, "A", "T1")
C.hold(a, "job-o", 40)
C.settle(a, "job-o")

receipt()
cal = FakeCalendar()
cal.mode = "ok"
e1 = FakeExplorer("one")
e2 = FakeExplorer("two")
os.environ["ANCHOR_CALENDARS"] = cal.url
os.environ["ANCHOR_EXPLORERS"] = e1.url + "," + e2.url
TODAY = time.strftime(anchor.DAY_FMT, time.gmtime())
T0 = time.time()

print("1) two processes, one right to send")
p = fresh_dir("lock")
anchor.outbox_add("notice", "2026-12-10", "✅ إثبات بصمة 2026-12-10 اتأكد", path="/tmp/fake.ots", now=T0)
child = os.path.join(BASE, "worker.py")
with open(child, "w", encoding="utf-8") as f:
    f.write(
        "import json, os, sys, time\n"
        "sys.path.insert(0, __ROOT__)\n"
        "import anchor\n"
        "while not os.path.exists(os.environ['GO']): time.sleep(0.01)\n"
        "def slow(text, path=None):\n"
        "    time.sleep(0.6)\n"
        "    open(os.environ['SENT'], 'a').write('%d\\n' % os.getpid())\n"
        "    return True\n"
        "print(json.dumps(anchor.outbox_flush(slow, now=float(os.environ['NOW']))))\n"
        .replace("__ROOT__", repr(ROOT)))
go = os.path.join(BASE, "go")
sent = os.path.join(BASE, "sent.log")
env = dict(os.environ)
env.update({"GO": go, "SENT": sent, "NOW": repr(T0 + 60), "ANCHOR_DIR": os.environ["ANCHOR_DIR"],
            "ANCHOR_NOTICE_OUTBOX": os.environ["ANCHOR_NOTICE_OUTBOX"]})
if os.path.exists(go):
    os.remove(go)
if os.path.exists(sent):
    os.remove(sent)
kids = [subprocess.Popen([sys.executable, child], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        for _ in range(2)]
time.sleep(0.6)                      # both are waiting at the barrier, with the same task in view
open(go, "w").close()
outs = [k.communicate(timeout=120) for k in kids]
results = []
for o, e in outs:
    try:
        results.append(json.loads(o.strip().splitlines()[-1]))
    except Exception:
        results.append({"bad": o[-200:] + e[-200:]})
sends = open(sent).read().split() if os.path.exists(sent) else []
chk("exactly one process sent the notice", len(set(sends)) == 1, (sends, results))
chk("...and it sent both steps of the task, once each", len(sends) == 2, sends)
chk("the other one says the log was locked and left the task alone",
    sorted(r.get("locked") for r in results) == [False, True], results)
chk("the task ends sent, on its first attempt", [t["state"] for t in anchor.outbox_tasks()] == ["sent"]
    and anchor.outbox_tasks()[0].get("attempts") == 1, anchor.outbox_tasks())

print()
print("2) a JSON line cut in half is reported, kept, and does not stop the rest")
p = fresh_dir("corrupt")
anchor.outbox_add("notice", "2026-12-11", "أول إشعار", now=T0)
with open(p, "a", encoding="utf-8") as f:
    f.write('{"op": "add", "id": "notice:2026-12-12", "kind": "notice", "text": "نص')     # no closing brace
    f.write("\n")
anchor.outbox_add("notice", "2026-12-13", "إشعار تالت", now=T0)
before = open(p, "rb").read()
tasks, problems = anchor.outbox_read()
chk("the two healthy tasks are still readable", [t["id"] for t in tasks] == ["notice:2026-12-11", "notice:2026-12-13"],
    [t["id"] for t in tasks])
chk("the broken line is reported with its line number and a fingerprint",
    len(problems) == 1 and problems[0]["line"] == 2 and "JSON" in problems[0]["why"] and problems[0]["fingerprint"],
    problems)
sent2 = []
anchor.outbox_flush(lambda t, pa=None: (sent2.append(t), True)[1], now=T0 + 60)
chk("the healthy notices still go out", len(sent2) == 2, sent2)
after = open(p, "rb").read()
chk("the file was not rewritten: the broken line is still there, byte for byte",
    after.startswith(before) and len(after) >= len(before), (len(before), len(after)))
chk("nothing was deleted and nothing was added to the broken line",
    before.split(b"\n")[1] in after.split(b"\n"), after[:200])

print()
print("3) a byte that is not UTF-8 does not kill the channel")
p = fresh_dir("utf8")
anchor.outbox_add("notice", "2026-12-14", "إشعار سليم", now=T0)
with open(p, "ab") as f:
    f.write(b'{"op": "add", "id": "notice:2026-12-15", "text": "\xd9\x85\xd8"}\n')      # a broken Arabic byte
before = open(p, "rb").read()
tasks, problems = anchor.outbox_read()
chk("the healthy task is still readable", [t["id"] for t in tasks] == ["notice:2026-12-14"], [t["id"] for t in tasks])
chk("the bad bytes are reported as not valid UTF-8", len(problems) == 1 and "UTF-8" in problems[0]["why"], problems)
got = []
anchor.outbox_flush(lambda t, pa=None: (got.append(t), True)[1], now=T0 + 60)
chk("the channel still delivers the healthy notice", got == ["إشعار سليم"], got)
chk("the bad line is still in the file, unchanged", open(p, "rb").read().startswith(before))
anchor.outbox_add("notice", "2026-12-16", "إشعار جديد بعد الخطأ", now=T0 + 120)
got2 = []
anchor.outbox_flush(lambda t, pa=None: (got2.append(t), True)[1], now=T0 + 180)
chk("a new notice after the bad bytes still goes out", got2 == ["إشعار جديد بعد الخطأ"], got2)

print()
print("4) a crash between the words and the file does not lose the file")
p = fresh_dir("crash")
anchor.outbox_add("notice", "2026-12-17", "✅ إثبات بصمة 2026-12-17 اتأكد", path="/tmp/fake-17.ots", now=T0)
calls = []


def words_only(text, path=None):
    calls.append((text, path))
    return path is None          # the message goes, the document is refused


anchor.outbox_flush(words_only, now=T0 + 60)
t = anchor.outbox_tasks()[0]
chk("the words are recorded as sent", t.get("text_sent") is True, t)
chk("the file is not recorded as sent", not t.get("file_sent"), t)
chk("the task is still owed, not finished", t["state"] == "failed" and t.get("next_try", 0) > T0 + 60, t)
# a different process, as after a restart, finishes the job
child2 = os.path.join(BASE, "worker2.py")
steps_file = os.path.join(BASE, "steps.log")
with open(child2, "w", encoding="utf-8") as f:
    f.write(
        "import json, os, sys\n"
        "sys.path.insert(0, __ROOT__)\n"
        "import anchor\n"
        "def note(text, path=None):\n"
        "    open(os.environ['STEPS'], 'a').write('file\\n' if path else 'text\\n')\n"
        "    return True\n"
        "print(json.dumps(anchor.outbox_flush(note, now=float(os.environ['NOW']))))\n"
        .replace("__ROOT__", repr(ROOT)))
env2 = dict(os.environ)
env2.update({"STEPS": steps_file, "NOW": repr(T0 + 400), "ANCHOR_DIR": os.environ["ANCHOR_DIR"],
             "ANCHOR_NOTICE_OUTBOX": os.environ["ANCHOR_NOTICE_OUTBOX"]})
if os.path.exists(steps_file):
    os.remove(steps_file)
out = subprocess.run([sys.executable, child2], capture_output=True, text=True, env=env2, timeout=120)
steps = open(steps_file).read().split() if os.path.exists(steps_file) else []
t = anchor.outbox_tasks()[0]
chk("after a restart the file is sent and the words are not repeated",
    out.returncode == 0 and steps == ["file"], (out.returncode, steps, out.stderr[-200:]))
chk("the task finishes with both steps recorded", t["state"] == "sent" and t.get("text_sent") and t.get("file_sent"), t)

print()
print("5) the log is 0600 even when it was created wider")
p = fresh_dir("mode")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:
    f.write("")
os.chmod(p, 0o644)
chk("the log starts wider than it should be", stat.S_IMODE(os.stat(p).st_mode) == 0o644)
anchor.outbox_add("notice", "2026-12-18", "إشعار", now=T0)
chk("the first use narrows it to 0600", stat.S_IMODE(os.stat(p).st_mode) == 0o600, oct(os.stat(p).st_mode & 0o777))
chk("...and the narrowing is recorded, not done silently",
    any(e.get("state") == "outbox_mode" and e.get("was") == "0o644" for e in anchor.index_entries()),
    [e for e in anchor.index_entries() if e.get("state") == "outbox_mode"])
p2 = fresh_dir("mode2")
anchor.outbox_add("notice", "2026-12-19", "إشعار", now=T0)
chk("a log created from scratch is 0600", stat.S_IMODE(os.stat(p2).st_mode) == 0o600, oct(os.stat(p2).st_mode & 0o777))
fd = anchor.outbox_lock()
lock = p2 + ".lock"
chk("the lock file is 0600 too", fd is not None and stat.S_IMODE(os.stat(lock).st_mode) == 0o600,
    oct(os.stat(lock).st_mode & 0o777))
anchor.outbox_unlock(fd)

print()
print("6) a path a restore could roll back is refused")
bad = [
    ("the store database itself", os.environ["STORE_SQLITE"]),
    ("inside the receipts", os.path.join(REC, "outbox.jsonl")),
]
for label, path in bad:
    size0 = os.path.getsize(path) if os.path.exists(path) else None
    os.environ["ANCHOR_NOTICE_OUTBOX"] = path
    try:
        anchor.outbox_path()
        ok, why = False, "no error"
    except anchor.OutboxError as ex:
        ok, why = True, str(ex)[:60]
    chk("refused: " + label, ok, why)
    chk("...and nothing was written there",
        (os.path.getsize(path) == size0) if size0 is not None else not os.path.exists(path), path)
os.environ["JOBS_PATH"] = os.path.join(BASE, "jobs", "jobs.json")
os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(BASE, "jobs", "outbox.jsonl")
try:
    anchor.outbox_path()
    ok = False
except anchor.OutboxError:
    ok = True
chk("refused: inside the job cache a restore writes into", ok)
chk("...and no file was created there", not os.path.exists(os.environ["ANCHOR_NOTICE_OUTBOX"]))

print()
print("7) an outbox that refuses its path does not touch the backup or the report")
notes = []
rep = anchor.tick(notify=lambda t, p=None: (notes.append(t), True)[1])
chk("the pass still returns a report", isinstance(rep, dict) and "stamp" in rep and "verifications" in rep,
    list(rep)[:6])
chk("the owner is told the notice log is stopped, in plain words",
    any("سجل إشعارات الإثباتات متوقف" in t for t in notes), notes)
chk("the backup still works with the outbox broken", bool(backup.make(ARCH)[0]))
os.environ.pop("JOBS_PATH", None)

print()
print("8) a corrupt line is reported once, and the backup still works")
p = fresh_dir("once")
anchor.outbox_add("notice", "2026-12-20", "إشعار", now=T0)
with open(p, "a", encoding="utf-8") as f:
    f.write("{ this is not json\n")
notes = []
anchor.tick(notify=lambda t, p=None: (notes.append(t), True)[1])
first = [t for t in notes if "سطر تالف" in t]
notes[:] = []
anchor.tick(notify=lambda t, p=None: (notes.append(t), True)[1])
second = [t for t in notes if "سطر تالف" in t]
chk("the bad line is reported on the first pass", len(first) == 1, first)
chk("...and not again on the next pass", second == [], second)
chk("...and the warning says nothing was deleted and something may be lost",
    "اتمسحت" in first[0] and "ضايع" in first[0], first)
chk("the backup still works with a corrupt log", bool(backup.make(ARCH)[0]))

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
