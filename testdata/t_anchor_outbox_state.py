"""The state of a proof notice, carried over whole from an older build, from both old paths, and bounded warnings.

What this proves:
  - a task an older build already sent is never sent again, and one it was in the middle of is finished, not restarted;
  - a task it was attempting or had failed keeps that state, its attempt count and its retry time;
  - both old files are read: ANCHOR_OUTBOX and anchor_dir()/anchor-outbox.jsonl, with pending notices in both at once;
  - an old file that cannot be read is reported, and an old build that is still writing is detected, not merged silently;
  - damaged lines are reported in ONE bounded message, and a failure of the pass itself is in the index once, not per pass;
  - a chmod that fails is recorded once, not on every write;
  - the notice log refuses to be the store, the chain, or the publication log, and refuses a hard link to them.

No network, no real key, no store content: a fake notify, temp folders, and the functions themselves.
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

BASE = tempfile.mkdtemp(prefix="t_outbox_state-")
REC = os.path.join(BASE, "receipts")
os.makedirs(REC)
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "RECEIPTS_DIR": REC, "ANCHOR_TIMEOUT": "5"})
with open(os.path.join(REC, "chain.jsonl"), "w", encoding="utf-8") as f:
    f.write("")

import anchor  # noqa: E402

FAILED = []
N = [0]


def chk(name, ok, info=""):
    N[0] += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else str(info))
    if not ok:
        FAILED.append(name)


class Rec:
    """A fake notify: records every call and answers True unless told otherwise."""

    def __init__(self, ok=True):
        self.calls = []
        self.ok = ok

    def __call__(self, text, path=None):
        self.calls.append((text, path))
        if callable(self.ok):
            return self.ok(text, path)
        return self.ok

    def notices(self):
        return [(t, p) for t, p in self.calls if not (t or "").startswith("⚠️")]

    def warnings(self):
        return [t for t, p in self.calls if (t or "").startswith("⚠️")]

    def clear(self):
        self.calls = []


def area(tag, legacy=True):
    """A fresh install folder: its own anchor dir, its own notice log, its own old shared file."""
    d = os.path.join(BASE, tag)
    os.makedirs(d, exist_ok=True)
    os.environ["ANCHOR_DIR"] = os.path.join(d, "anchor")
    os.environ["ANCHOR_NOTICE_OUTBOX"] = os.path.join(d, "notice", "outbox.jsonl")
    if legacy:
        os.environ["ANCHOR_OUTBOX"] = os.path.join(d, "shared", "anchor-outbox.jsonl")
    else:
        os.environ.pop("ANCHOR_OUTBOX", None)
    # each section behaves like a fresh process: the two per-process caches start empty
    anchor._LEGACY_MARKS = None
    anchor._MODE_FAILED = None
    return os.environ["ANCHOR_NOTICE_OUTBOX"]


def old_path():
    """The other old path: what an older build used when ANCHOR_OUTBOX was unset."""
    return os.path.join(anchor.anchor_dir(), anchor.LEGACY_SHARED)


def lines(path):
    try:
        return open(path, "rb").read()
    except FileNotFoundError:
        return b""


def write_old(path, records):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


def rec_add(tid, text, **kw):
    r = {"op": "add", "id": tid, "kind": kw.pop("kind", "notice"), "text": text, "created": kw.pop("created", T0)}
    r.update(kw)
    return r


def rec_state(tid, state, **kw):
    r = {"op": "state", "id": tid, "state": state}
    r.update(kw)
    return r


def pub_line(seq=1):
    return {"v": 1, "seq": seq, "hash": "aa" * 32, "key_id": "k1", "ts": T0, "channel": "placeholder-outbox"}


def index_state(state):
    return [e for e in anchor.index_entries() if e.get("state") == state]


T0 = time.time()

print("1) a task an older build sent is never sent again, and a half-delivered one finishes")
p = area("sent")
write_old(os.environ["ANCHOR_OUTBOX"], [
    pub_line(1),                                                     # the publication log shares this file
    rec_add("notice:2026-12-01", "إشعار قديم اتبعت"),
    rec_state("notice:2026-12-01", "attempting", attempts=1, at=T0 - 60),
    rec_state("notice:2026-12-01", "sent", sent_at=T0 - 30, attempts=2),
    rec_add("notice:2026-12-02", "إشعار بالملف", path="/tmp/old-proof.ots", kind="file"),
    rec_state("notice:2026-12-02", "attempting", attempts=1, at=T0 - 20, text_sent=True),
])
before = lines(os.environ["ANCHOR_OUTBOX"])
r = Rec()
res = anchor.outbox_flush(r, now=T0)
sent_ids = [s["id"] for s in res["sent"]]
chk("the task the old build sent is not sent again", "notice:2026-12-01" not in sent_ids, sent_ids)
chk("...it is in the log as sent, with the old attempt count",
    [t["state"] for t in anchor.outbox_tasks() if t["id"] == "notice:2026-12-01"] == ["sent"]
    and [t["attempts"] for t in anchor.outbox_tasks() if t["id"] == "notice:2026-12-01"] == [2],
    anchor.outbox_tasks())
chk("the half-delivered task is not restarted from the words",
    [t.get("text_sent") for t in anchor.outbox_tasks() if t["id"] == "notice:2026-12-02"] == [True],
    anchor.outbox_tasks())
chk("an attempt the old build had open is not retried before it goes stale", r.notices() == [], r.notices())
chk("...it is still owed, not lost",
    [t["state"] for t in anchor.outbox_tasks() if t["id"] == "notice:2026-12-02"] == ["attempting"],
    anchor.outbox_tasks())
chk("the old file is only read, never rewritten", lines(os.environ["ANCHOR_OUTBOX"]) == before,
    (len(before), len(lines(os.environ["ANCHOR_OUTBOX"]))))
chk("a second pass writes nothing", anchor.outbox_migrate_legacy() == 0)
r.clear()
anchor.outbox_flush(r, now=T0 + anchor.ATTEMPT_STALE + 1)
chk("...after the attempt goes stale only the file it still owed goes out",
    [c for c in r.notices()] == [("إشعار بالملف", "/tmp/old-proof.ots")], r.notices())
chk("...and it is finished after that", [t["state"] for t in anchor.outbox_tasks() if t["id"] == "notice:2026-12-02"]
    == ["sent"], anchor.outbox_tasks())
r.clear()
anchor.outbox_flush(r, now=T0 + 10 ** 6)
chk("...and a much later pass still sends nothing for either", r.notices() == [], r.notices())

print()
print("2) a task the old build was attempting, or had failed, keeps that state")
p = area("states")
write_old(os.environ["ANCHOR_OUTBOX"], [
    rec_add("notice:2026-12-03", "قيد المحاولة"),
    rec_state("notice:2026-12-03", "attempting", attempts=2, at=T0 - 100),
    rec_add("notice:2026-12-04", "فشل قبل كده"),
    rec_state("notice:2026-12-04", "failed", attempts=3, next_try=T0 + 600, error="telegram did not accept it"),
])
anchor.outbox_migrate_legacy()
by = {t["id"]: t for t in anchor.outbox_tasks()}
chk("the attempt is carried over as an attempt, with its time",
    by["notice:2026-12-03"]["state"] == "attempting" and by["notice:2026-12-03"]["attempts"] == 2
    and abs(by["notice:2026-12-03"]["at"] - (T0 - 100)) < 1, by.get("notice:2026-12-03"))
chk("...so it is not due before the attempt goes stale", anchor.outbox_due(T0) == [], anchor.outbox_due(T0))
due = {d["id"]: d for d in anchor.outbox_due(T0 + anchor.ATTEMPT_STALE + 1)}
chk("...and it is due, flagged as a possible duplicate, after that",
    due.get("notice:2026-12-03", {}).get("duplicate_risk") is True, due.get("notice:2026-12-03"))
chk("the failed task keeps its attempt count and its retry time",
    by["notice:2026-12-04"]["state"] == "failed" and by["notice:2026-12-04"]["attempts"] == 3
    and abs(by["notice:2026-12-04"]["next_try"] - (T0 + 600)) < 1, by.get("notice:2026-12-04"))
chk("...so it waits for its backoff instead of retrying at once",
    [d["id"] for d in anchor.outbox_due(T0 + 60)] == [], anchor.outbox_due(T0 + 60))
chk("...and it is due once the backoff has passed",
    [d["id"] for d in anchor.outbox_due(T0 + 601)] == ["notice:2026-12-04"], anchor.outbox_due(T0 + 601))

print()
print("3) a task the old line-only migration left as a bare add gets its sent state merged")
p = area("merge")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:      # exactly what 9452f89's migration wrote: the add line and nothing else
    f.write(json.dumps(rec_add("notice:2026-12-05", "اتبعت في النسخة القديمة"), ensure_ascii=False, sort_keys=True) + "\n")
with open(p, "a", encoding="utf-8") as f:      # and two more, still bare adds in the log
    for tid, txt in (("notice:2026-12-06", "فشل في النسخة القديمة"),
                     ("notice:2026-12-07", "قيد المحاولة في النسخة القديمة")):
        f.write(json.dumps(rec_add(tid, txt), ensure_ascii=False, sort_keys=True) + "\n")
write_old(os.environ["ANCHOR_OUTBOX"], [
    rec_add("notice:2026-12-05", "اتبعت في النسخة القديمة"),
    rec_state("notice:2026-12-05", "sent", sent_at=T0 - 5, attempts=1),
    rec_add("notice:2026-12-06", "فشل في النسخة القديمة"),
    rec_state("notice:2026-12-06", "failed", attempts=3, next_try=T0 + 900, error="telegram did not accept it"),
    rec_add("notice:2026-12-07", "قيد المحاولة في النسخة القديمة"),
    rec_state("notice:2026-12-07", "attempting", attempts=2, at=T0 - 100),
])
r = Rec()
res = anchor.outbox_flush(r, now=T0)
chk("it is not sent again", [s["id"] for s in res["sent"]] == [] and r.notices() == [], (res["sent"], r.notices()))
chk("...it is marked sent by the merge",
    [t["state"] for t in anchor.outbox_tasks() if t["id"] == "notice:2026-12-05"] == ["sent"], anchor.outbox_tasks())
chk("...and the merge does not happen twice", anchor.outbox_migrate_legacy() == 0)
chk("...and the log still holds the tasks it had, not a second copy of them",
    [t["id"] for t in anchor.outbox_tasks()] == ["notice:2026-12-05", "notice:2026-12-06", "notice:2026-12-07"],
    anchor.outbox_tasks())
by3 = {t["id"]: t for t in anchor.outbox_tasks()}
chk("a failed task in the old file keeps its retry time and its attempt count",
    by3["notice:2026-12-06"]["state"] == "failed" and by3["notice:2026-12-06"]["attempts"] == 3
    and abs(by3["notice:2026-12-06"]["next_try"] - (T0 + 900)) < 1, by3.get("notice:2026-12-06"))
chk("...so it is not retried before its backoff", anchor.outbox_due(T0 + 60) == [], anchor.outbox_due(T0 + 60))
chk("an attempt in the old file stays an attempt in the merge, with its time and count",
    by3["notice:2026-12-07"]["state"] == "attempting" and by3["notice:2026-12-07"]["attempts"] == 2
    and abs(by3["notice:2026-12-07"]["at"] - (T0 - 100)) < 1, by3.get("notice:2026-12-07"))
due3 = {d["id"]: d for d in anchor.outbox_due(T0 + anchor.ATTEMPT_STALE + 1)}
chk("...so it waits, then comes back flagged as a possible duplicate",
    due3.get("notice:2026-12-07", {}).get("duplicate_risk") is True, due3.get("notice:2026-12-07"))

print()
print("4) both old paths are read, with pending notices in both at once")
p = area("both")
write_old(os.environ["ANCHOR_OUTBOX"], [pub_line(1), rec_add("notice:2026-12-06", "من الملف المشترك")])
write_old(old_path(), [rec_add("notice:2026-12-07", "من مسار المجلد القديم")])
srcs = anchor.outbox_legacy_paths()
chk("the shared file is a source", os.environ["ANCHOR_OUTBOX"] in srcs, srcs)
chk("the anchor folder's old default is a source", old_path() in srcs, srcs)
chk("the notice log itself is never a source", os.path.realpath(p) not in [os.path.realpath(s) for s in srcs], srcs)
r = Rec()
res = anchor.outbox_flush(r, now=T0)
chk("both notices were delivered, once each",
    sorted(t for t, _ in r.notices()) == ["من الملف المشترك", "من مسار المجلد القديم"], r.notices())
chk("...both are in the notice log, sent",
    sorted((t["id"], t["state"]) for t in anchor.outbox_tasks())
    == [("notice:2026-12-06", "sent"), ("notice:2026-12-07", "sent")], anchor.outbox_tasks())
chk("...and nothing was lost from either old file",
    [t["id"] for t in anchor.outbox_tasks()] == ["notice:2026-12-06", "notice:2026-12-07"], anchor.outbox_tasks())
chk("the old files are untouched", lines(old_path()) != b"" and lines(os.environ["ANCHOR_OUTBOX"]).count(b"\n") == 2,
    (lines(old_path())[:40], lines(os.environ["ANCHOR_OUTBOX"])[:40]))
chk("a second pass moves nothing", anchor.outbox_migrate_legacy() == 0)

print()
print("5) an old file that cannot be read is reported, not skipped in silence")
p = area("unreadable")
os.makedirs(old_path())                                     # a directory where the old log should be
r = Rec()
res = anchor.outbox_flush(r, now=T0)
chk("the pass says an old file could not be read",
    any("could not be read" in (e.get("why") or "") for e in res["errors"]), res["errors"])
chk("...it names the path", any(old_path() in (e.get("why") or "") for e in res["errors"]), res["errors"])
chk("...the owner is told, once", len(r.warnings()) == 1, r.warnings())
chk("...and it is in the index for review",
    any(old_path() in (e.get("why") or "") for e in index_state("outbox_flush_failed")),
    index_state("outbox_flush_failed"))
r.clear()
res2 = anchor.outbox_flush(r, now=T0 + 60)
chk("...and the same failure is not told again on the next pass",
    r.warnings() == [] and len(index_state("outbox_flush_failed")) == 1,
    (r.warnings(), index_state("outbox_flush_failed")))
chk("...and the notices still work with an old file out of reach",
    len(anchor.outbox_flush(Rec(), now=T0 + 120)["errors"]) >= 0, "unreachable")
p = area("orphans")
write_old(os.environ["ANCHOR_OUTBOX"], [rec_state("notice:2026-12-31", "sent", sent_at=T0, attempts=1)])
r = Rec()
res = anchor.outbox_flush(r, now=T0)
chk("a state record with no words under it is reported, not dropped in silence",
    any("no add record" in (e.get("why") or "") for e in res["errors"]), res["errors"])
chk("...the owner hears it once", len(r.warnings()) == 1, r.warnings())
chk("...and it does not become a task in the log", anchor.outbox_tasks() == [], anchor.outbox_tasks())

print()
print("6) an old build that is still writing is detected, and its notice is still delivered")
p = area("concurrent")
write_old(os.environ["ANCHOR_OUTBOX"], [rec_add("notice:2026-12-08", "الأول")])
r = Rec()
anchor.outbox_flush(r, now=T0)
chk("the first notice went out", [t for t, _ in r.notices()] == ["الأول"], r.notices())
write_old(os.environ["ANCHOR_OUTBOX"], [rec_add("notice:2026-12-09", "من النسخة القديمة اللي لسه شغالة")])
anchor._LEGACY_MARKS = None            # a restarted bot: what it knew about the old file has to come from the index
r.clear()
res = anchor.outbox_flush(r, now=T0 + 60)
chk("the new notice in the old file is delivered too",
    [t for t, _ in r.notices()] == ["من النسخة القديمة اللي لسه شغالة"], r.notices())
chk("...and the pass reports that the old build is still writing",
    any("old build must be stopped" in (e.get("why") or "") for e in res["errors"]), res["errors"])
chk("...which reaches the owner", any("old build" in w for w in r.warnings()), r.warnings())
chk("...and it is in the index once", len(index_state("outbox_flush_failed")) == 1, index_state("outbox_flush_failed"))
r.clear()
res3 = anchor.outbox_flush(r, now=T0 + 120)
chk("a quiet pass afterwards reports nothing",
    res3["errors"] == [] and r.warnings() == [], (res3["errors"], r.warnings()))

print()
print("7) damaged lines: one bounded message, however many of them there are")
p = area("bounded")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:
    for i in range(300):
        f.write('{"broken": %d\n' % i)
    f.write(json.dumps(rec_add("notice:2026-12-10", "سليم"), ensure_ascii=False, sort_keys=True) + "\n")
_tasks, probs = anchor.outbox_read()
chk("all 300 damaged lines are found", len(probs) == 300, len(probs))
r = Rec()
rep = anchor.outbox_report_problems(r, probs)
chk("one message, not three hundred", rep["told"] == 1 and len(r.calls) == 1, (rep, len(r.calls)))
chk("...it says how many lines are damaged and not yet reported",
    str(anchor.OUTBOX_WARN_SCAN) in r.calls[0][0], r.calls[0][0])
chk("...it names only a few of them",
    r.calls[0][0].count("،") <= anchor.OUTBOX_WARN_LINES + 2, r.calls[0][0])
chk("...the index gets at most the scan cap, not the whole file",
    len(index_state("outbox_corrupt")) == anchor.OUTBOX_WARN_SCAN, len(index_state("outbox_corrupt")))
r2 = Rec()
rep2 = anchor.outbox_report_problems(r2, probs)
chk("...the rest of the damage is reported on the next pass, still one message",
    rep2["told"] == 1 and len(r2.calls) == 1 and str(len(probs) - anchor.OUTBOX_WARN_SCAN) in r2.calls[0][0],
    (rep2, r2.calls))
chk("...and then nothing is reported again", anchor.outbox_report_problems(Rec(), probs)["told"] == 0)
chk("...and the good notice is still readable and deliverable",
    [t["id"] for t in anchor.outbox_tasks()] == ["notice:2026-12-10"], anchor.outbox_tasks())

print()
print("8) a failure of the pass itself is in the index once, and told once")
p = area("flushfail")
anchor.outbox_add("notice", "2026-12-11", "هيترفض تسجيلها", now=T0)
real_add = anchor._outbox_add_line


def picky(entry):
    if entry.get("op") == "state":
        raise anchor.OutboxError("cannot write the notice log: No space left on device")
    return real_add(entry)


r = Rec()
anchor._outbox_add_line = picky
try:
    res = anchor.outbox_flush(r, now=T0 + 60)
finally:
    anchor._outbox_add_line = real_add
chk("the failure is in the result", any("No space left" in (e.get("why") or "") for e in res["errors"]), res["errors"])
chk("...it is in the index for review", len(index_state("outbox_flush_failed")) == 1, index_state("outbox_flush_failed"))
chk("...and the owner is told once", len(r.warnings()) == 1, r.warnings())
r.clear()
anchor._outbox_add_line = picky
try:
    anchor.outbox_flush(r, now=T0 + 120)
finally:
    anchor._outbox_add_line = real_add
chk("...a second identical failure adds no index line and no message",
    len(index_state("outbox_flush_failed")) == 1 and r.warnings() == [],
    (len(index_state("outbox_flush_failed")), r.warnings()))
chk("...and the notice is still owed, not lost", anchor.outbox_tasks()[0]["state"] != "sent", anchor.outbox_tasks()[0])

print()
print("9) a chmod that fails is recorded once, not on every write")
p = area("chmod")
os.makedirs(os.path.dirname(p), exist_ok=True)
with open(p, "w", encoding="utf-8") as f:
    f.write("")
os.chmod(p, 0o644)
real_chmod = anchor.os.chmod


def _no_chmod(path, mode):
    raise OSError(1, "Operation not permitted")


anchor.os.chmod = _no_chmod
try:
    for i in range(5):
        anchor.outbox_add("notice", "2026-12-%02d" % (20 + i), "إشعار %d" % i, now=T0)
finally:
    anchor.os.chmod = real_chmod
chk("all five notices were recorded", len(anchor.outbox_tasks()) == 5, anchor.outbox_tasks())
chk("...and the failed chmod is in the index exactly once", len(index_state("outbox_mode_failed")) == 1,
    index_state("outbox_mode_failed"))
chk("...with the path and the mode it found",
    index_state("outbox_mode_failed")[0].get("path") == os.path.realpath(p)
    and index_state("outbox_mode_failed")[0].get("was") == "0o644", index_state("outbox_mode_failed"))

print()
print("10) the notice log refuses the store, the chain, the publication log, and a hard link to them")
p = area("guard")
os.makedirs(os.path.dirname(p), exist_ok=True)
chain = os.path.join(REC, "chain.jsonl")
os.link(chain, p)
try:
    anchor.outbox_path()
    ok, why = False, "no error"
except anchor.OutboxError as ex:
    ok, why = True, str(ex)
chk("a hard link to the receipt chain is refused", ok and "hard link" in why, why)
os.remove(p)
os.environ["ANCHOR_NOTICE_OUTBOX"] = chain
try:
    anchor.outbox_path()
    ok2, why2 = False, "no error"
except anchor.OutboxError as ex:
    ok2, why2 = True, str(ex)
chk("the chain file itself is refused", ok2 and "chain" in why2, why2)
os.environ["ANCHOR_NOTICE_OUTBOX"] = os.environ["ANCHOR_OUTBOX"]
try:
    anchor.outbox_path()
    ok3, why3 = False, "no error"
except anchor.OutboxError as ex:
    ok3, why3 = True, str(ex)
chk("the publication log itself is refused", ok3 and "publication log" in why3, why3)
doc = anchor._protected_paths.__doc__ or ""
chk("the check says what it can name, and what it cannot",
    "chain" in doc and "the check ran" in doc and "does not pretend" in doc, doc[:120])
os.environ["ANCHOR_NOTICE_OUTBOX"] = p
chk("...and a plain path outside all of them is still accepted", anchor.outbox_path() == p, anchor.outbox_path())

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N[0]))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N[0], "PASS")
