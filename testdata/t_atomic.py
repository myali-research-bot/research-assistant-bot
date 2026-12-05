"""One restore is one transaction: everything lands, or nothing does.

On a real SQLite database, not a mock:
 1. every op in one transaction: all rows present after, an existing row's version bumped once;
 2. an op that fails rolls the whole thing back, and the failure is raised, never turned into False;
 3. it never calls put/create/delete (each of those opens its own BEGIN: a nested transaction);
 4. a create on a path that is already there reports "exists" and leaves the old body alone;
 5. two transactions over the same paths, in opposite order, both finish (no deadlock);
 6. a process killed after k statements leaves the database exactly as it was, for every k;
 7. the local folder backend is all-or-nothing too, and the GitHub backend refuses instead of half-restoring.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="t_atomic-")
DB = os.path.join(BASE, "state.db")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": DB, "TELEGRAM_TOKEN": "123:abc",
                   "OWNER_ID": "1", "NO_SELF_UPDATE": "1"})
import store  # noqa: E402
import store_sql  # noqa: E402

FAILED = []
N = 0


def chk(name, ok, info=""):
    global N
    N += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
    if not ok:
        FAILED.append(name)


def rows():
    """What is actually in the file, read through a connection of its own."""
    import sqlite3
    c = sqlite3.connect(DB)
    try:
        return {p: b for p, b in c.execute("SELECT path, body FROM files ORDER BY path").fetchall()}
    finally:
        c.close()


print("1) every op in one transaction")
store_sql.put("keep/a.json", {"v": 1})
v0 = store_sql.version("keep/a.json")
res = store.apply_atomic([("put", "keep/a.json", {"v": 2}), ("create", "new/b.json", {"n": 1}),
                          ("put", "new/c.json", {"c": 1})])
r = rows()
chk("all three ops landed", r.get("new/b.json") and r.get("new/c.json") and json.loads(r["keep/a.json"]) == {"v": 2},
    sorted(r))
chk("the version of the replaced file bumped exactly once", store_sql.version("keep/a.json") == v0 + 1,
    (v0, store_sql.version("keep/a.json")))
chk("one result per op, in order", res == [True, True, True], res)

print()
print("2) a failing op rolls everything back")
before = rows()
raised = None
try:
    store_sql.apply_atomic([("put", "roll/x.json", {"a": 1}), ("put", "roll/y.json", {"bad": {1, 2}}),
                            ("put", "roll/z.json", {"c": 3})])
except Exception as ex:
    raised = ex
after = rows()
chk("the failure is raised, not swallowed into False", isinstance(raised, TypeError), repr(raised))
chk("nothing from that transaction landed", after == before, sorted(set(after) - set(before)))
chk("the connection still works after a rollback",
    store_sql.apply_atomic([("put", "roll/ok.json", {"ok": 1})]) == [True] and "roll/ok.json" in rows())

print()
print("3) it never calls put/create/delete")
orig = (store_sql.put, store_sql.create, store_sql.delete)


def boom(*a, **k):
    raise AssertionError("apply_atomic called a single-op writer")


store_sql.put = store_sql.create = store_sql.delete = boom
try:
    ok = store_sql.apply_atomic([("put", "iso/a.json", {"a": 1}), ("create", "iso/b.json", {"b": 1}),
                                 ("delete", "roll/ok.json", None)])
finally:
    store_sql.put, store_sql.create, store_sql.delete = orig
chk("it never calls a single-op writer (no nested BEGIN)", ok == [True, True, 1], ok)
chk("...and the ops still took effect", "iso/a.json" in rows() and "iso/b.json" in rows() and "roll/ok.json" not in rows())

print()
print("4) a create on a path that is already there")
store_sql.put("dup/a.json", {"old": True})
res = store_sql.apply_atomic([("create", "dup/a.json", {"new": True})])
chk("create says exists", res == ["exists"], res)
chk("...and the old body is untouched", json.loads(rows()["dup/a.json"]) == {"old": True}, rows().get("dup/a.json"))

print()
print("5) two transactions over the same paths in opposite order")
out = []


def run(order, i):
    try:
        store_sql.apply_atomic([("put", p, {"t": i}) for p in order])
        out.append(True)
    except Exception as ex:
        out.append(ex)


ts = [threading.Thread(target=run, args=(["d/1.json", "d/2.json", "d/3.json"], 1)),
      threading.Thread(target=run, args=(["d/3.json", "d/1.json", "d/2.json"], 2))]
for t in ts:
    t.start()
for t in ts:
    t.join(40)
chk("both finish, neither deadlocks", out == [True, True] and not any(t.is_alive() for t in ts), out)

print()
print("6) a process killed after k statements")
CHILD = r'''
import os, sys
sys.path.insert(0, os.environ["OMB_CODE_DIR"])
import store_sql
K = int(os.environ["KILL_AFTER"])
n = [0]
def hook(op, path):
    n[0] += 1
    if n[0] == K:
        os._exit(9)
store_sql._HOOK = hook
store_sql.apply_atomic([("put", "kill/f%d.json" % i, {"i": i}) for i in range(5)])
print("DONE")
'''
store_sql.put("seed/a.json", {"a": 1})
ok_kill = True
for k in range(1, 6):
    before = rows()
    r2 = subprocess.run([sys.executable, "-c", CHILD],
                        env=dict(os.environ, OMB_CODE_DIR=ROOT, KILL_AFTER=str(k)),
                        capture_output=True, text=True, timeout=120)
    after = rows()
    if not (after == before and r2.returncode == 9):
        ok_kill = False
        print("   k=%d rc=%s added=%s lost=%s" % (k, r2.returncode, sorted(set(after) - set(before)),
                                                   sorted(set(before) - set(after))))
    if store_sql.integrity() != "ok":
        ok_kill = False
        print("   k=%d integrity=%s" % (k, store_sql.integrity()))
chk("for every k, the database is exactly as it was and still intact", ok_kill)
r3 = subprocess.run([sys.executable, "-c", CHILD], env=dict(os.environ, OMB_CODE_DIR=ROOT, KILL_AFTER="0"),
                    capture_output=True, text=True, timeout=120)
chk("control: the same child that is not killed does write all five",
    "DONE" in (r3.stdout or "") and all("kill/f%d.json" % i in rows() for i in range(5)), (r3.returncode, r3.stderr[-300:]))

print()
print("7) the other backends")
LOCALDIR = os.path.join(BASE, "localstore")
LOCAL_CHILD = r'''
import json, os, sys
sys.path.insert(0, os.environ["OMB_CODE_DIR"])
import store
D = os.environ["STORE_LOCAL_DIR"]
def read(p):
    try:
        return json.load(open(os.path.join(D, p), encoding="utf-8"))
    except Exception:
        return None
store.put("l/a.json", {"old": 1})
print("HAS " + str(hasattr(store, "apply_atomic")))
try:
    store.apply_atomic([("put", "l/a.json", {"new": 1}), ("put", "l/b.json", {"bad": {1, 2}})])
    print("NO-RAISE")
except Exception as ex:
    print("RAISED " + type(ex).__name__)
print("AFTER-FAIL " + json.dumps({"a": read("l/a.json"), "b": read("l/b.json")}))
print("RES " + json.dumps(store.apply_atomic([("put", "l/a.json", {"new": 1}), ("create", "l/b.json", {"b": 1})])))
print("AFTER-OK " + json.dumps({"a": read("l/a.json"), "b": read("l/b.json")}))
'''
out = subprocess.run([sys.executable, "-c", LOCAL_CHILD],
                     env=dict(os.environ, OMB_CODE_DIR=ROOT, STORE_BACKEND="local", STORE_LOCAL_DIR=LOCALDIR),
                     capture_output=True, text=True, timeout=120)
lines = (out.stdout or "").splitlines()
get = lambda tag: next((l[len(tag) + 1:] for l in lines if l.startswith(tag + " ")), "")
chk("the local backend has an atomic path", get("HAS") == "True", lines)
chk("a failing op leaves the local store exactly as it was",
    get("RAISED") == "TypeError" and json.loads(get("AFTER-FAIL") or "{}") == {"a": {"old": 1}, "b": None},
    get("AFTER-FAIL"))
chk("a good transaction writes both files",
    json.loads(get("AFTER-OK") or "{}") == {"a": {"new": 1}, "b": {"b": 1}}, get("AFTER-OK"))

GH_CHILD = r'''
import os, sys
sys.path.insert(0, os.environ["OMB_CODE_DIR"])
import store
print("LOCAL " + str(store.LOCAL) + " ON " + str(store.ON))
try:
    store.apply_atomic([("put", "x/y.json", {"a": 1})])
    print("NO-RAISE")
except Exception as ex:
    print("RAISED " + str(ex))
'''
env = {k: v for k, v in os.environ.items() if k not in ("STORE_BACKEND", "STORE_SQLITE", "NO_SELF_UPDATE")}
env.update({"OMB_CODE_DIR": ROOT, "STORE_TOKEN": "fake-token-never-used", "STORE_REPO": "fake/repo-never-used"})
out = subprocess.run([sys.executable, "-c", GH_CHILD], env=env, capture_output=True, text=True, timeout=120)
chk("the GitHub backend refuses instead of half-restoring",
    "LOCAL False ON True" in (out.stdout or "") and "RAISED restore is not available on this backend" in (out.stdout or ""),
    (out.stdout, out.stderr[-300:]))

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N, "PASS")
