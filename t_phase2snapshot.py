"""Phase 2, real behaviour only: the archive is taken from ONE instant of the store, and the file policy is explicit.

Each scenario runs in its own process against a real SQLite file or the real local-folder backend. The consistency test
uses a real second thread committing a two-file change in one transaction, and it also proves the test can detect the
problem: the same loop reading file by file (the old way) does mix, the snapshot does not.
"""
import os, sys, json, time, tempfile, threading, subprocess, glob

SCEN = sys.argv[1] if len(sys.argv) > 1 else None
BASE = tempfile.mkdtemp(prefix="p2-")
os.environ["ALERTS_DIR"] = os.path.join(BASE, "alerts")
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "5550669288")
os.environ.setdefault("BACKUP_KEY", "p2-test-key-" + "0" * 40)

FAILS = []
N = [0]


def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        FAILS.append(name)


def alert_text():
    p = os.path.join(os.environ["ALERTS_DIR"], "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def ombs(d):
    return sorted(glob.glob(os.path.join(d, "*.omb")))


def state(accounts=2, entries=2):
    import store, commerce as C
    for i in range(accounts):
        no, _ = C.create_account("متجر المرحلة التانية %d" % i, tg_id=993000 + i, role="m", auto=True)
        C.topup(no, "A", "P2-%d" % i)
        for j in range(entries - 1):
            C.hold(no, "job-p2-%d-%d" % (i, j), 10)
            C.settle(no, "job-p2-%d-%d" % (i, j))
        C.load_account_ledger(no)


def pair_store():
    """Two files that a real writer changes together in ONE transaction, so a mixed read is a real defect."""
    import store
    store.put("config/a.json", {"v": 0})
    store.put("config/b.json", {"v": 0})


def s_snapshot_consistency():
    import store, store_sql
    pair_store()
    stop = threading.Event()

    def writer():
        conn = store_sql._conn()          # its own connection, as every thread gets: a real second writer
        v = 0
        while not stop.is_set():
            v += 1
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("UPDATE files SET body=?, updated_at=? WHERE path=?", (json.dumps({"v": v}), time.time(), "config/a.json"))
                conn.execute("UPDATE files SET body=?, updated_at=? WHERE path=?", (json.dumps({"v": v}), time.time(), "config/b.json"))
                conn.execute("COMMIT")
            except Exception:
                try: conn.execute("ROLLBACK")
                except Exception: pass

    t = threading.Thread(target=writer, daemon=True)
    t.start()
    mixed_snap = mixed_naive = rounds = 0
    try:
        for _ in range(300):
            rounds += 1
            snap = store.snapshot()["files"]
            a = json.loads(snap.get("config/a.json") or "{}").get("v")
            b = json.loads(snap.get("config/b.json") or "{}").get("v")
            if a != b:
                mixed_snap += 1
            # the old way: two separate reads, with the pause a real backup spent between files
            a2 = json.loads(store.get_text("config/a.json") or "{}").get("v")
            time.sleep(0.0005)
            b2 = json.loads(store.get_text("config/b.json") or "{}").get("v")
            if a2 != b2:
                mixed_naive += 1
    finally:
        stop.set(); t.join(timeout=5)
    chk("300 snapshots during live writes never mix two moments", mixed_snap == 0, mixed_snap)
    chk("and the same loop reading file by file does mix (so the test can see the defect)", mixed_naive > 0, mixed_naive)
    chk("the snapshot is marked as one instant", store.snapshot()["atomic"] is True)


def s_archive_one_instant():
    import store, store_sql, backup as B
    state()
    pair_store()
    stop = threading.Event()

    def writer():
        conn = store_sql._conn()          # its own connection, as every thread gets: a real second writer
        v = 0
        while not stop.is_set():
            v += 1
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("UPDATE files SET body=?, updated_at=? WHERE path=?", (json.dumps({"v": v}), time.time(), "config/a.json"))
                conn.execute("UPDATE files SET body=?, updated_at=? WHERE path=?", (json.dumps({"v": v}), time.time(), "config/b.json"))
                conn.execute("COMMIT")
            except Exception:
                try: conn.execute("ROLLBACK")
                except Exception: pass

    t = threading.Thread(target=writer, daemon=True)
    t.start()
    mixed = 0
    archives = 0
    try:
        d = tempfile.mkdtemp()
        for _ in range(25):
            p, n, _src = B.make(d)
            archives += 1
            full = B.read_full(open(p, "rb").read())
            a = json.loads(full["files"].get("config/a.json") or "{}").get("v")
            b = json.loads(full["files"].get("config/b.json") or "{}").get("v")
            if a != b:
                mixed += 1
    finally:
        stop.set(); t.join(timeout=5)
    chk("25 archives built during live writes never mix two moments", archives == 25 and mixed == 0, (archives, mixed))
    chk("the archive records that it is one instant", full.get("snapshot", {}).get("atomic") is True, full.get("snapshot"))
    chk("and it records which backend gave it", full["snapshot"].get("backend") == "sqlite", full.get("snapshot"))


def s_policy_unknown():
    import store, backup as B
    state()
    store.put("weird/thing.json", {"x": 1})
    d = tempfile.mkdtemp()
    try:
        B.make(d)
        chk("an unknown path stops the backup", False, "make returned normally")
    except Exception as ex:
        chk("an unknown path stops the backup", "unknown paths" in str(ex) and "weird/thing.json" in str(ex), repr(ex))
    chk("and no archive is written", ombs(d) == [], ombs(d))
    chk("and the alert names the path", "weird/thing.json" in alert_text(), alert_text()[-200:])


def s_policy_exclusions():
    import store, backup as B
    state()
    store.put("alerts/1-x.json", {"kind": "x"})
    store.put("backup_key.json", {"k": "not-a-real-key"})
    store.put("users.json", {"u": 1})
    d = tempfile.mkdtemp()
    p, n, _src = B.make(d)
    full = B.read_full(open(p, "rb").read())
    chk("declared exclusions do not stop the backup", os.path.exists(p), p)
    chk("the alert files are not inside the archive", not any(x.startswith("alerts/") for x in full["files"]), [x for x in full["files"] if "alerts" in x])
    chk("the key file is never inside the archive", "backup_key.json" not in full["files"], "backup_key.json" in full["files"])
    chk("a declared single file is included", "users.json" in full["files"], "users.json" in full["files"])


def s_local_not_atomic():
    import store, backup as B
    root = os.environ["STORE_LOCAL_DIR"]
    for p, body in (("accounts/1.json", {"no": "1"}), ("ledger/1/e1.json", {"id": "e-1", "type": "topup", "amt": 10, "ts": 1})):
        full = os.path.join(root, p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        json.dump(body, open(full, "w", encoding="utf-8"))
    d = tempfile.mkdtemp()
    p, n, _src = B.make(d)
    full = B.read_full(open(p, "rb").read())
    chk("a store that cannot snapshot still backs up", os.path.exists(p) and n == 2, (p, n))
    chk("but the archive says honestly it is not one instant", full["snapshot"]["atomic"] is False, full["snapshot"])
    chk("and that is alerted, not hidden", "backup_not_snapshot" in alert_text(), alert_text()[-200:])


SCENARIOS = [
    ("snapshot_consistency", s_snapshot_consistency, {"STORE_BACKEND": "sqlite"}),
    ("archive_one_instant", s_archive_one_instant, {"STORE_BACKEND": "sqlite"}),
    ("policy_unknown", s_policy_unknown, {"STORE_BACKEND": "sqlite"}),
    ("policy_exclusions", s_policy_exclusions, {"STORE_BACKEND": "sqlite"}),
    ("local_not_atomic", s_local_not_atomic, {"NO_SELF_UPDATE": "1"}),
]

if SCEN:
    for name, fn, extra in SCENARIOS:
        if name == SCEN:
            break
    else:
        raise SystemExit("unknown scenario " + SCEN)
    fn()
    sys.exit(1 if FAILS else 0)
else:
    for name, fn, extra in SCENARIOS:
        d = tempfile.mkdtemp(prefix="p2-" + name + "-")
        env = dict(os.environ)
        for k in ("STORE_BACKEND", "STORE_LOCAL_DIR", "NO_SELF_UPDATE"):
            env.pop(k, None)
        env["STORE_SQLITE"] = os.path.join(d, "state.db")
        env["STORE_LOCAL_DIR"] = os.path.join(d, "localstore")
        env["ALERTS_DIR"] = os.path.join(d, "alerts")
        env.update(extra)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), name], env=env,
                           capture_output=True, text=True, timeout=300)
        out = (r.stdout or "").strip().splitlines()
        passes = [x for x in out if x.startswith("PASS")]
        fails = [x for x in out if x.startswith("FAIL")]
        for line in passes:
            print(line)
        for line in fails:
            print(line)
        if r.returncode != 0 or fails:
            print("--- stderr of %s:" % name)
            print((r.stderr or "").strip()[-800:])
        for x in fails:
            FAILS.append(name + ": " + x[5:])
        if r.returncode != 0 and not fails:
            FAILS.append(name + ": scenario crashed (rc=%d)" % r.returncode)
            N[0] += 1
        N[0] += len(passes) + len(fails)
    print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
    print("FAILED: " + "; ".join(FAILS) if FAILS else "ALL CHECKS PASSED")
    sys.exit(1 if FAILS else 0)
