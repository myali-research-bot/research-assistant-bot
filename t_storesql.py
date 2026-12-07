"""The new storage layer on a real database, fake data only: same six functions, same meanings as the GitHub store.
Proves the four things that matter for money: a failed read never looks like "no data", create never duplicates,
a write that dies mid-flight leaves the old value (never a half body), and a restart resumes from what was saved."""
import os, sys, json, time, tempfile, threading, subprocess, shutil

MODE = sys.argv[1] if len(sys.argv) > 1 else "run"
DB = os.environ.get("STORE_SQLITE") or os.path.join(tempfile.mkdtemp(), "state.db")
os.environ["STORE_SQLITE"] = DB
os.environ["STORE_BACKEND"] = "sqlite"
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "5550669288")
os.environ.setdefault("NO_SELF_UPDATE", "1")

if MODE == "child_put":
    import store
    body = "x" * 200000
    i = 0
    while True:
        i += 1
        store.put("jobs/k%d.json" % i, {"i": i, "pad": body})
elif MODE == "child_read":
    import store
    print(json.dumps({"checked": list(store.get_checked("accounts/1.json")), "get": store.get("accounts/1.json", "DEFAULT")}))
else:
    import store, store_sql
    FAILS = []
    N = [0]
    def chk(name, cond, extra=""):
        N[0] += 1
        print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
        if not cond:
            FAILS.append(name)

    # --- the six functions keep their meanings ---
    chk("put writes and the version starts at 1", store.put("accounts/1.json", {"no": "1", "name": "أ"}) is True and store_sql.version("accounts/1.json") == 1)
    chk("a second put bumps the version instead of duplicating", store.put("accounts/1.json", {"no": "1", "name": "ب"}) is True and store_sql.version("accounts/1.json") == 2)
    chk("get returns the new body", store.get("accounts/1.json") == {"no": "1", "name": "ب"}, store.get("accounts/1.json"))
    chk("get of a missing file returns the default", store.get("accounts/2.json", "D") == "D")
    chk("get_checked: absent is ok+None", store.get_checked("accounts/2.json") == (True, None), store.get_checked("accounts/2.json"))
    chk("get_checked: present is ok+value", store.get_checked("accounts/1.json") == (True, {"no": "1", "name": "ب"}))
    chk("create makes a new file", store.create("names/abc.json", {"name": "أ"}) is True)
    chk("create on an existing file says exists and does not overwrite", store.create("names/abc.json", {"name": "ز"}) == "exists" and store.get("names/abc.json") == {"name": "أ"})
    chk("listdir lists only the files directly inside the folder", store.listdir("names") == [{"name": "أ"}], store.listdir("names"))
    chk("listdir of a missing folder is empty, not an error", store.listdir("nothing") == [])
    chk("listdir strict on a good database is the same", store.listdir("names", strict=True) == [{"name": "أ"}])
    chk("the strict listing lists every path on a sound store", store_sql.walk_strict() == store.walk() and len(store.walk_strict()) > 0)
    store.delete("names/abc.json")
    chk("delete removes it and is safe to repeat", store.get_checked("names/abc.json") == (True, None) and store.delete("names/abc.json") is None)

    # --- create never duplicates, even under a race ---
    got = []
    def mk(i):
        got.append(store.create("accounts/9001.json", {"no": "9001", "who": i}))
    ths = [threading.Thread(target=mk, args=(i,)) for i in range(12)]
    [t.start() for t in ths]; [t.join() for t in ths]
    chk("twelve simultaneous creates make exactly one account", got.count(True) == 1 and got.count("exists") == 11, got)
    chk("the account body is a real record, not a mix", isinstance(store.get("accounts/9001.json"), dict), store.get("accounts/9001.json"))

    # --- many writers on one file keep every write ---
    def pu(i):
        store.put("jobs/one.json", {"n": i})
    ths = [threading.Thread(target=pu, args=(i,)) for i in range(20)]
    [t.start() for t in ths]; [t.join() for t in ths]
    chk("twenty writes to one file = twenty versions, no lost update", store_sql.version("jobs/one.json") == 20, store_sql.version("jobs/one.json"))

    # --- one slow file does not block another (the per-file lock is still there) ---
    def hook(op, path):
        if path == "jobs/slow.json":
            time.sleep(0.8)
    store_sql._HOOK = hook
    t1 = threading.Thread(target=lambda: store.put("jobs/slow.json", {"a": 1}))
    t1.start(); time.sleep(0.05)
    t0 = time.time(); ok = store.put("jobs/fast.json", {"b": 2}); fast = time.time() - t0
    t1.join(); store_sql._HOOK = None
    chk("a write on another file finishes while a slow one is still running", ok is True and fast < 0.4, round(fast, 3))

    # --- a write that cannot be serialized changes nothing ---
    before = store_sql.version("accounts/1.json")
    chk("an impossible body is refused", store.put("accounts/1.json", {"bad": object()}) is False)
    chk("and the old body and version are untouched", store.get("accounts/1.json") == {"no": "1", "name": "ب"} and store_sql.version("accounts/1.json") == before)

    # --- a connection that drops after the statement but before the commit rolls the write back ---
    real_conn = store_sql._conn
    class DropConn:
        def __init__(self, c):
            self.c = c
        def execute(self, sql, *a):
            if sql.strip().upper().startswith("COMMIT"):
                raise OSError("connection lost")
            return self.c.execute(sql, *a)
    store_sql._conn = lambda: DropConn(real_conn())
    r = store.put("accounts/1.json", {"no": "1", "name": "خ"})
    store_sql._conn = real_conn
    chk("a dropped connection makes the write fail loudly", r is False, r)
    chk("and the previous value survives whole", store.get("accounts/1.json") == {"no": "1", "name": "ب"}, store.get("accounts/1.json"))
    chk("and the version did not move", store_sql.version("accounts/1.json") == before, store_sql.version("accounts/1.json"))
    chk("the database itself is still sound", store_sql.integrity() == "ok", store_sql.integrity())

    # --- a killed process mid-write leaves complete bodies, never a torn one ---
    env = dict(os.environ)
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "child_put"], env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.6); p.kill(); p.wait()
    store_sql.close()
    walk = store.walk()
    bad = []
    for path in walk:
        if path.startswith("jobs/k"):
            try:
                d = json.loads(store.get_text(path))
                if not isinstance(d, dict) or len(d.get("pad", "")) != 200000:
                    bad.append(path)
            except Exception:
                bad.append(path)
    chk("a process killed mid-write leaves no torn or half body", not bad, bad[:3])
    chk("and the database passes its own integrity check", store_sql.integrity() == "ok", store_sql.integrity())
    chk("and the writes that did land are there", any(x.startswith("jobs/k") for x in walk), len(walk))

    # --- a restart resumes from what was saved ---
    store.put("jobs/resume.json", {"jid": "r1", "cache": {"step": 3}, "saved_at": time.time()})
    store_sql.close()
    out = subprocess.run([sys.executable, os.path.abspath(__file__), "child_read"], env=env,
                         capture_output=True, text=True, timeout=60)
    d = json.loads(out.stdout.strip().splitlines()[-1])
    chk("a new process reads the saved state back unchanged", d["checked"] == [True, {"no": "1", "name": "ب"}] and d["get"] == {"no": "1", "name": "ب"}, d)

    # --- a read failure is not "no data": the danger the whole design guards against ---
    store.put("accounts/1.json", {"no": "1", "name": "ب"})
    shutil.copy(DB, DB + ".keep")
    store_sql.close()
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(DB + suffix)
        except OSError:
            pass
    with open(DB, "wb") as f:
        f.write(b"this is not a database" * 400)
    out = subprocess.run([sys.executable, os.path.abspath(__file__), "child_read"], env=env,
                         capture_output=True, text=True, timeout=60)
    d = json.loads(out.stdout.strip().splitlines()[-1])
    chk("an unreadable store says 'read failed', never 'no data'", d["checked"] == [False, None], d)
    chk("the forgiving read still hands back the default, as before", d["get"] == "DEFAULT", d["get"])
    os.replace(DB + ".keep", DB)
    store_sql.close()
    chk("once the file is back, the data is intact", store.get("accounts/1.json") == {"no": "1", "name": "ب"}, store.get("accounts/1.json"))

    # --- the strict listing raises on a damaged store instead of looking empty (the backup depends on it) ---
    shutil.copy(DB, DB + ".keep2")
    store_sql.close()
    for suffix in ("-wal", "-shm"):
        try:
            os.remove(DB + suffix)
        except OSError:
            pass
    with open(DB, "wb") as f:
        f.write(b"this is not a database" * 400)
    chk("the forgiving listing returns nothing on a damaged store", store.walk() == [], store.walk())
    raised = ""
    try:
        store_sql.walk_strict()
    except Exception as ex:
        raised = str(ex)
    chk("the strict listing raises on a damaged store instead of looking empty", raised != "", raised)
    os.replace(DB + ".keep2", DB)
    store_sql.close()

    print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
    print("FAILED: " + "; ".join(FAILS) if FAILS else "ALL CHECKS PASSED")
    sys.exit(1 if FAILS else 0)
