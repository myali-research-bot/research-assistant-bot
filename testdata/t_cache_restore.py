"""A restore must not be undone by a cache that was alive when it happened.

The cases, each one a way a live store.Cache can write over a restored store:
 1. a write that already started must finish before close() returns, and none may start after it;
 1b. a write that already started must finish before the restore barrier lets the files be rewritten;
 2. a cache made before a restore may not write after it;
 3. flush_now() may not get round that;
 4. a job thread that keeps writing may not either;
 5. a job stopped by a restore is recorded and its user is told, with the count that was never written.

The order of a real restore, which this file follows: drain the live caches (store.new_epoch, or
store.stop_caches_for_restore when the jobs have to be reported), then write the files, then record the
stopped jobs and tell their users.

Every case is written against the behaviour the store must have, so this file is red on the code before the
guard exists and green after it. It runs every case and reports all of them, instead of stopping at the first.
"""
import json
import os
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
STORE = tempfile.mkdtemp(prefix="t_cache_restore-")
os.environ.update({"STORE_BACKEND": "local", "STORE_LOCAL_DIR": STORE, "TELEGRAM_TOKEN": "123:abc",
                   "OWNER_ID": "1", "NO_SELF_UPDATE": "1"})
import store  # noqa: E402

FAILED = []
N = 0


def chk(name, ok, info=""):
    global N
    N += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
    if not ok:
        FAILED.append(name)


def read(path):
    p = os.path.join(STORE, path)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def put_file(path, data):
    """What a restore does to the store: the file ends up holding the archive's bytes."""
    p = os.path.join(STORE, path)
    os.makedirs(os.path.dirname(p) or STORE, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f)


def simulate_restore(path, data):
    """A restore in the order a real one must use: shut the door on every cache alive now (which waits for a
    write already inside put), then replace the file."""
    if hasattr(store, "new_epoch"):
        store.new_epoch()
    put_file(path, data)


print("1) a write already inside put must finish before close() returns, and none may start after it")
gate, inside = threading.Event(), threading.Event()
real_put = store.put
writes = []


def slow_put(path, data, **kw):
    writes.append(path)
    inside.set()
    gate.wait(10)
    return real_put(path, data, **kw)


store.put = slow_put
c1 = store.Cache("j1", {"jid": "j1", "cid": 990001, "cache": {}}, {"sec:1": "OLD"})
c1["sec:1"] = "OLD"
inside.wait(6)
closed_at = [None]


def closer():
    c1.close()
    closed_at[0] = time.time()


th = threading.Thread(target=closer)
th.start()
time.sleep(0.6)
returned_while_writing = closed_at[0] is not None
gate.set()
th.join(5)
store.put = real_put
chk("close() does not return while a write is inside put", not returned_while_writing,
    "close() returned 0.6 s after it was called, with put still blocked")
before = len(writes)
c1["sec:2"] = "AFTER-CLOSE"
time.sleep(4.2)
chk("no write starts after close() returned", len(writes) == before, "%d write(s) after close" % (len(writes) - before))

print()
print("1b) a write already inside put must finish before the restore barrier lets the files be rewritten")
has_barrier = hasattr(store, "new_epoch")
gate2, inside2 = threading.Event(), threading.Event()


def slow_put2(path, data, **kw):
    inside2.set()
    gate2.wait(10)
    return real_put(path, data, **kw)


store.put = slow_put2
c1b = store.Cache("j1b", {"jid": "j1b", "cid": 990011, "cache": {}}, {"z": "OLD"})
c1b["z"] = "OLD"
inside2.wait(6)
got_barrier = [None]


def barrier():
    if has_barrier:
        got_barrier[0] = store.new_epoch()


th2 = threading.Thread(target=barrier)
th2.start()
time.sleep(0.6)
crossed = got_barrier[0] is not None
gate2.set()
th2.join(5)
store.put = real_put
chk("the restore barrier waits for a write already inside put", has_barrier and not crossed,
    "store has no new_epoch barrier" if not has_barrier else "the barrier returned while put was still blocked")
old_after_barrier = c1b.flush_now()
chk("an older cache cannot write once the barrier is through", old_after_barrier is False, old_after_barrier)

print()
print("2) a cache made before a restore may not write after it")
c2 = store.Cache("j2", {"jid": "j2", "cid": 990002, "cache": {}}, {"a": "OLD"})
c2.flush_now()
chk("the cache writes normally before the restore", (read("jobs/j2.json") or {}).get("cache") == {"a": "OLD"},
    read("jobs/j2.json"))
simulate_restore("jobs/j2.json", {"jid": "j2", "status": "done", "cache": {"a": "NEW"}})
c2["a"] = "OLD"
time.sleep(4.2)
got = (read("jobs/j2.json") or {}).get("cache")
chk("the stale cache does not write over the restored file", got == {"a": "NEW"}, got)

print()
print("3) flush_now() may not get round it either")
c3 = store.Cache("j3", {"jid": "j3", "cid": 990003, "cache": {}}, {"b": "OLD"})
c3.flush_now()
simulate_restore("jobs/j3.json", {"jid": "j3", "status": "done", "cache": {"b": "NEW"}})
c3["b"] = "OLD"
ok3 = c3.flush_now()
time.sleep(0.3)
got = (read("jobs/j3.json") or {}).get("cache")
chk("flush_now() on a stale cache writes nothing", got == {"b": "NEW"}, got)
chk("flush_now() on a stale cache says it did not write", ok3 is False, ok3)

print()
print("4) a job thread that keeps writing may not either")
c4 = store.Cache("j4", {"jid": "j4", "cid": 990004, "cache": {}}, {"c": "OLD"})
c4.flush_now()
stop = threading.Event()


def busy_writer():
    n = 0
    while not stop.is_set():
        n += 1
        c4["sec:%d" % n] = "OLD"
        time.sleep(0.1)


t4 = threading.Thread(target=busy_writer, daemon=True)
t4.start()
time.sleep(0.5)
simulate_restore("jobs/j4.json", {"jid": "j4", "status": "done", "cache": {"c": "NEW"}})
time.sleep(10)
stop.set()
t4.join(3)
got = (read("jobs/j4.json") or {}).get("cache")
chk("ten seconds of a live job thread wrote nothing over the restore", got == {"c": "NEW"}, got)

print()
print("5) a job stopped by a restore is recorded and its user is told")
chk("a live cache is in the store's registry", hasattr(store, "CACHES") and c4 in store.CACHES,
    "store has no CACHES registry, so a restore cannot find the live caches")
stopfn = getattr(store, "stop_caches_for_restore", None)
markfn = getattr(store, "mark_stopped", None)
msgfn = getattr(store, "stopped_message", None)
chk("the store can stop every live cache", stopfn is not None, "store has no stop_caches_for_restore")
chk("the store can record a stopped job", markfn is not None, "store has no mark_stopped")
chk("the store can word the user's message", msgfn is not None, "store has no stopped_message")
if stopfn and markfn and msgfn:
    reports = stopfn()
    mine = [r for r in reports if r.get("jid") == "j4"]
    chk("the stopped job is reported with its chat", bool(mine) and mine[0].get("cid") == 990004, reports)
    chk("the report counts the keys never written", bool(mine) and mine[0].get("unsaved", 0) > 0, mine)
    written = markfn(reports)
    rec = read("jobs/j4.json")
    chk("the stopped job is on record, not silently gone", bool(rec) and rec.get("status") == "stopped_by_restore", rec)
    chk("the record is not 'running', so nothing resumes it", (rec or {}).get("status") != "running", rec)
    chk("the record keeps the count", (rec or {}).get("unsaved", 0) > 0, rec)
    chk("the record keeps the restored cache, it is not overwritten", (rec or {}).get("cache") == {"c": "NEW"}, rec)
    chk("mark_stopped reports what it wrote", all("written" in w for w in written), written)
    text = msgfn(mine[0])
    chk("the user's message says the restore stopped the job", "الاسترجاع" in text and "ابعت الطلب تاني" in text, text)
    chk("the user's message carries the count", str(mine[0]["unsaved"]) in text, text)

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N, "PASS")
