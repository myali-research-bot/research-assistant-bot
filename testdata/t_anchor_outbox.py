"""The proof notice is not "sent" until Telegram took it: a durable outbox, a retry that backs off, a restart that picks
the work up again, and an honest record of the one case where a message can arrive twice.

A fake calendar and fake explorers on 127.0.0.1; no network, no real key, no store content anywhere in the log.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)

BASE = tempfile.mkdtemp(prefix="t_anchor_outbox-")
ADIR = os.path.join(BASE, "anchor")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
OUT = os.path.join(BASE, "outbox", "outbox.jsonl")
for d in (ARCH, REC):
    os.makedirs(d)
SIGN = os.path.join(BASE, "sign.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": "t-anchor-outbox-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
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

import backup_receipts as R  # noqa: E402
import anchor  # noqa: E402
from ots_fakes import FakeCalendar, FakeExplorer, mine  # noqa: E402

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


receipt()
cal = FakeCalendar()
e1 = FakeExplorer("one")
e2 = FakeExplorer("two")
os.environ["ANCHOR_CALENDARS"] = cal.url
os.environ["ANCHOR_EXPLORERS"] = e1.url + "," + e2.url
TODAY = time.strftime(anchor.DAY_FMT, time.gmtime())
T0 = time.time()


def verifiable():
    """Make today's proof one that a mined block proves, so a pass can reach 'verified'."""
    cal.mode = "ok"
    cal.upgrade = None
    st = anchor.stamp(day=TODAY)
    assert st["state"] in ("pending", "already"), st
    raw = mine(bytes.fromhex(cal.commitment()))
    h = 920001
    cal.upgrade = (h, raw)
    e1.blocks[h] = raw
    e2.blocks[h] = raw
    return h


print("1) the send fails: nothing is called sent, and the task stays")
verifiable()
dead = lambda text, path=None: False        # Telegram refuses
rep1 = anchor.tick(notify=dead, now=T0)
tasks = anchor.outbox_tasks()
chk("one task carries the words and the .ots file together",
    len(tasks) == 1 and tasks[0]["kind"] == "notice" and bool(tasks[0]["text"])
    and (tasks[0]["path"] or "").endswith(".ots"), tasks)
chk("the task is not marked sent", tasks[0]["state"] == "failed", tasks)
chk("...and it carries no sent_at", not tasks[0].get("sent_at"), tasks)
chk("...and the pass reports it as unsent", [r["sent"] for r in rep1["outbox"]["sent"]] == [False], rep1.get("outbox"))
chk("it now has a time to try again", tasks[0].get("next_try", 0) > T0, tasks)
chk("the local record says when the proof verified, separately from any send",
    any(e.get("state") == "verified" and e.get("at") for e in anchor.index_entries()), anchor.index_entries()[-2:])
chk("...and the task carries that verification time too", all(t.get("verified_at") for t in tasks), tasks)

print()
print("2) the retry backs off, and does not fire early")
now = T0
gaps = []
for want in (300, 900, 1800):
    early = anchor.outbox_due(now + want - 1) == []
    anchor.outbox_flush(dead, now=now + want)
    t = anchor.outbox_tasks()[0]
    gaps.append((early, int(t.get("next_try", 0) - (now + want))))
    now = now + want
chk("a retry never fires before its backoff is up", all(g[0] for g in gaps), gaps)
chk("the wait grows: 5m, then 15m, then 30m", [g[1] for g in gaps] == [900, 1800, 3600], gaps)

print("3) the send works: marked sent, once")
sent = []


def good(text, path=None):
    sent.append((text, path))
    return True


at = now + 3600
rep3 = anchor.outbox_flush(good, now=at)
tasks = anchor.outbox_tasks()
chk("the task is sent now, words and file", [t["state"] for t in tasks] == ["sent"]
    and tasks[0].get("text_sent") and tasks[0].get("file_sent"), tasks)
chk("...each with the time Telegram took it", all(t.get("sent_at") == at for t in tasks), tasks)
chk("...and the attempt count is honest", all(t.get("attempts") == 5 for t in tasks), [t.get("attempts") for t in tasks])
chk("the owner got the words and then the file", len(sent) == 2 and sent[1][1].endswith(".ots"), sent)
again = anchor.outbox_flush(good, now=at + 100000)
chk("a later pass sends nothing again", again["sent"] == [] and len(sent) == 2, (again, len(sent)))
chk("a second verification of the same day cannot queue a second copy",
    anchor.outbox_add("notice", TODAY, "x", now=at) is None and len(anchor.outbox_tasks()) == 1,
    anchor.outbox_tasks())

print()
print("4) a restart picks up what was left")
os.environ["ANCHOR_DIR"] = os.path.join(BASE, "anchor2")
os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(BASE, "outbox", "outbox2.jsonl")
anchor.outbox_add("notice", "2026-12-08", "✅ إثبات بصمة 2026-12-08 اتأكد · بلوك 1 · وقت", now=T0)
anchor.outbox_add("file", "2026-12-08", "📎 إثبات بصمة 2026-12-08", path="/tmp/fake.ots", now=T0)
left = anchor.outbox_tasks()
chk("the notice is on disk and unsent before the restart", len(left) == 2 and all(t["state"] == "pending" for t in left),
    left)
child = (
    "import sys, json; sys.path.insert(0, %r); sys.path.insert(0, %r)\n"
    "import anchor\n"
    "got = []\n"
    "anchor.outbox_flush(lambda t, p=None: (got.append(t), True)[1], now=time_now)\n"
    "print(json.dumps([t['state'] for t in anchor.outbox_tasks()]))\n"
) % (ROOT, HERE)
env = dict(os.environ)
env["ANCHOR_DIR"] = os.environ["ANCHOR_DIR"]
env["ANCHOR_NOTICE_OUTBOX"] = os.environ["ANCHOR_NOTICE_OUTBOX"]
out = subprocess.run([sys.executable, "-c", child.replace("time_now", repr(T0 + 60))], capture_output=True, text=True,
                     env=env, timeout=120)
chk("a fresh process reads the log and finishes the work", out.returncode == 0 and out.stdout.strip().endswith('["sent", "sent"]'),
    (out.returncode, out.stdout[-200:], out.stderr[-300:]))

print()
print("5) a crash after Telegram took it: the outcome is unknown, and it says so")
os.environ["ANCHOR_DIR"] = os.path.join(BASE, "anchor3")
os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(BASE, "outbox", "outbox3.jsonl")
anchor.outbox_add("notice", "2026-12-09", "✅ إثبات بصمة 2026-12-09 اتأكد", now=T0)
anchor.outbox_mark("notice:2026-12-09", "attempting", attempts=1, at=T0, duplicate_risk=False)   # then the process died
chk("an attempt in flight is not retried immediately", anchor.outbox_due(T0 + 60) == [], anchor.outbox_due(T0 + 60))
due = anchor.outbox_due(T0 + anchor.ATTEMPT_STALE + 1)
chk("...but after the stale window it is due again, flagged as a possible duplicate",
    len(due) == 1 and due[0].get("duplicate_risk") is True, due)
got = []
anchor.outbox_flush(lambda t, p=None: (got.append(t), True)[1], now=T0 + anchor.ATTEMPT_STALE + 1)
t = anchor.outbox_tasks()[0]
chk("it is sent, and the log keeps the duplicate risk visible",
    t["state"] == "sent" and t.get("duplicate_risk") is True, t)
chk("...so a second copy is possible and is not hidden", len(got) == 1, got)

print()
print("6) a line has to be today's backup before it is stamped")
os.environ["ANCHOR_DIR"] = os.path.join(BASE, "anchor4")
os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(BASE, "outbox", "outbox4.jsonl")
os.environ["RECEIPTS_DIR"] = os.path.join(BASE, "receipts-empty")
os.makedirs(os.environ["RECEIPTS_DIR"], exist_ok=True)
st = anchor.stamp()
chk("no backup at all: no line is written", st["state"] == "stale" and not os.path.exists(anchor._txt(TODAY)), st)
os.environ["RECEIPTS_DIR"] = REC
st2 = anchor.stamp(now=T0 + 3 * 86400)
chk("a day with no backup of its own is refused instead of stamping an older head",
    st2["state"] == "stale" and st2.get("head_day") == TODAY and "nothing new to stamp" in st2["reason"], st2)
chk("...and no line for that day was written", not os.path.exists(anchor._txt(st2["day"])), st2["day"])
chk("today's own backup unlocks today's line",
    anchor.stamp()["state"] == "pending" and anchor.head_of_day(TODAY) is not None, anchor.head_of_day(TODAY))

print("7) the proof from before the upgrade is kept")
os.environ["ANCHOR_DIR"] = os.path.join(BASE, "anchor5")
os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(BASE, "outbox", "outbox5.jsonl")
cal.upgrade = None
cal.mode = "ok"
st = anchor.stamp(day=TODAY)
before = open(anchor._ots(TODAY), "rb").read()
raw = mine(bytes.fromhex(cal.commitment()))
h = 930001
cal.upgrade = (h, raw)
e1.blocks[h] = raw
e2.blocks[h] = raw
up = anchor.upgrade(day=TODAY)
after = open(anchor._ots(TODAY), "rb").read()
kept = anchor._ots(TODAY) + ".v1"
chk("the upgrade reports the copy it kept", up.get("state") == "upgraded" and up.get("kept") == kept, up)
chk("the copy is the proof exactly as it was", os.path.exists(kept) and open(kept, "rb").read() == before, kept)
chk("...and the live proof grew, it did not shrink", len(after) >= len(before) and after != before, (len(before), len(after)))

print()
print("8) the log carries no secret")
blob = ""
for f in (OUT, os.environ["ANCHOR_NOTICE_OUTBOX"], os.path.join(BASE, "outbox", "outbox2.jsonl"),
          os.path.join(BASE, "outbox", "outbox3.jsonl")):
    if os.path.exists(f):
        blob += open(f, encoding="utf-8").read()
texts = [t.get("text") or "" for t in anchor.outbox_tasks()]
chk("no archive key", "t-anchor-outbox-fake-key" not in blob, blob[:200])
chk("no telegram token", "1:x" not in blob, blob[:200])
chk("no store path and no user data",
    all("/tmp" not in t and "users.json" not in t and "roles/" not in t for t in texts), texts)
chk("no file content: every notice is short", all(len(t) < 200 for t in texts), [len(t) for t in texts])

print()
print("9) the bot's answer is what decides 'sent'")
import bot  # noqa: E402
seen = []
bot.tg = lambda m, **k: (seen.append(m), {"ok": True})[1]
chk("telegram saying ok is a success", bot._anchor_notify("x") is True and seen == ["sendMessage"], seen)
bot.tg = lambda m, **k: {"ok": False, "error_code": 401}
chk("a refused message is not a success", bot._anchor_notify("x") is False)


def _boom(m, **k):
    raise RuntimeError("no network")


bot.tg = _boom
chk("an exception is a failure, not a crash", bot._anchor_notify("x") is False)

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
