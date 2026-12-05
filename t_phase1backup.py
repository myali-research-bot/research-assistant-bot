"""Phase 1, real behaviour only: an empty or incomplete backup is refused, a failure of collection or creation is
reported as a failure (never as a fake success), and the local alert is delivered even when the data store is broken.

Every scenario runs in its own process against a real store (a real SQLite file, or the real local-folder backend) and
real files on disk. Two scenarios inject a fault on purpose (a failing rename, a broken seal) because the code path they
prove only exists when something fails; both still check the real outcome on disk.
"""
import os, sys, json, stat, time, tempfile, subprocess, glob

SCEN = sys.argv[1] if len(sys.argv) > 1 else None
BASE = tempfile.mkdtemp(prefix="p1-")
ALERTS = os.path.join(BASE, "alerts")
os.environ["ALERTS_DIR"] = ALERTS
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "5550669288")
os.environ.setdefault("BACKUP_KEY", "p1-test-key-" + "0" * 40)

FAILS = []
N = [0]


def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        FAILS.append(name)


def alert_text():
    p = os.path.join(ALERTS, "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""


def ombs(d):
    return sorted(glob.glob(os.path.join(d, "*.omb")))


def tmps(d):
    return sorted(glob.glob(os.path.join(d, ".tmp-*")))


def state(accounts=2, entries=2):
    import store, commerce as C
    for i in range(accounts):
        no, _ = C.create_account("متجر المرحلة %d" % i, tg_id=991000 + i, role="m", auto=True)
        C.topup(no, "A", "P1-%d" % i)
        for j in range(entries - 1):
            C.hold(no, "job-p1-%d-%d" % (i, j), 10)
            C.settle(no, "job-p1-%d-%d" % (i, j))
        C.load_account_ledger(no)


# ------------------------------------------------------------------ scenarios
def s_sqlite_empty():
    import backup as B
    d = tempfile.mkdtemp()
    try:
        B.make(d)
        chk("an empty store is refused", False, "make returned normally")
    except Exception as ex:
        chk("an empty store is refused", "empty or incomplete" in str(ex), repr(ex))
    chk("and no archive file is left behind", ombs(d) == [], ombs(d))
    chk("and the refusal is alerted locally", "backup_failed" in alert_text(), alert_text()[-160:])


def s_allow_empty_ignored():
    """The old escape hatch is gone: the environment variable is ignored, and the string cannot come back silently."""
    import backup as B
    d = tempfile.mkdtemp()
    try:
        B.make(d)
        chk("the old escape hatch cannot produce an empty backup", False, "make returned normally")
    except Exception as ex:
        chk("the old escape hatch cannot produce an empty backup", "empty or incomplete" in str(ex), repr(ex))
    chk("and still no archive file is written", ombs(d) == [], ombs(d))
    chk("and no 'allowed' alert exists any more", "backup_empty_allowed" not in alert_text(), alert_text()[-160:])
    src = open(B.__file__, encoding="utf-8").read()
    chk("and the variable name is gone from the code", "BACKUP_ALLOW_EMPTY" not in src, [l for l in src.splitlines() if "ALLOW_EMPTY" in l][:2])


def s_sqlite_no_ledger():
    import store, commerce as C, backup as B
    C.create_account("متجر بلا قيود", tg_id=992001, role="m", auto=True)
    d = tempfile.mkdtemp()
    try:
        B.make(d)
        chk("accounts without any ledger entry are refused", False, "make returned normally")
    except Exception as ex:
        chk("accounts without any ledger entry are refused", "empty or incomplete" in str(ex), repr(ex))
    chk("and no archive file is left behind", ombs(d) == [], ombs(d))


def s_sqlite_ok():
    import backup as B
    state()
    d = tempfile.mkdtemp()
    p, n, src = B.make(d)
    chk("a real store produces a backup", os.path.exists(p) and n > 0, (p, n))
    chk("the file is the only archive in the folder", ombs(d) == [p], ombs(d))
    chk("no temporary file is left behind", tmps(d) == [], tmps(d))
    chk("the archive opens and carries every file", (B.read_full(open(p, "rb").read()) or {}).get("manifest", {}).get("count") == n, n)
    chk("the file is readable by its owner only", stat.S_IMODE(os.stat(p).st_mode) == 0o600, oct(stat.S_IMODE(os.stat(p).st_mode)))
    p2, n2, _ = B.make(d)
    chk("two backups in the same second are two files, not one overwritten", p2 != p and len(ombs(d)) == 2, ombs(d))
    chk("a good run raises no alert", "backup_failed" not in alert_text(), alert_text()[-160:])


def s_sqlite_corrupt():
    import store_sql, backup as B
    state()
    d = tempfile.mkdtemp()
    db = os.environ["STORE_SQLITE"]
    store_sql.close()
    for suffix in ("-wal", "-shm"):
        try: os.remove(db + suffix)
        except OSError: pass
    with open(db, "wb") as f:
        f.write(b"not a database" * 500)
    try:
        B.make(d)
        chk("a store that cannot be listed is a failure, not an empty backup", False, "make returned normally")
    except Exception as ex:
        chk("a store that cannot be listed is a failure, not an empty backup", "walk failed" in str(ex) or "not a database" in str(ex), repr(ex))
    chk("and no archive file is written", ombs(d) == [], ombs(d))
    chk("and the failure is alerted", "backup_failed" in alert_text(), alert_text()[-160:])


def s_local_unreadable():
    import store, backup as B
    d = tempfile.mkdtemp()
    root = os.environ["STORE_LOCAL_DIR"]
    for p, body in (("accounts/1.json", {"no": "1"}), ("ledger/1/e1.json", {"id": "e-1", "type": "topup", "amt": 10, "ts": 1}),
                    ("ledger/1/bad.json", {"id": "e-bad", "type": "topup", "amt": 5, "ts": 2})):
        full = os.path.join(root, p)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        json.dump(body, open(full, "w", encoding="utf-8"))
    os.chmod(os.path.join(root, "ledger/1/bad.json"), 0o000)      # a real unreadable file, not a mock
    try:
        B.make(d)
        chk("an unreadable file stops the backup", False, "make returned normally")
    except Exception as ex:
        chk("an unreadable file stops the backup", "unreadable" in str(ex) and "bad.json" in str(ex), repr(ex))
    chk("and no archive file is written", ombs(d) == [], ombs(d))
    chk("and it is alerted", "backup_failed" in alert_text(), alert_text()[-160:])


def s_readonly_store_alert():
    import store, backup as B
    store.get("anything")                       # open the database for real, so the file exists before it is locked down
    db = os.environ["STORE_SQLITE"]
    d = tempfile.mkdtemp()
    os.chmod(db, 0o444)
    os.chmod(os.path.dirname(db), 0o555)          # the store cannot be written at all
    try:
        B.make(d)                                   # the store is empty, so collection refuses
        chk("an empty store is still refused when the store is read-only", False, "make returned normally")
    except Exception as ex:
        chk("an empty store is still refused when the store is read-only", "empty or incomplete" in str(ex), repr(ex))
    finally:
        os.chmod(os.path.dirname(db), 0o755)
        os.chmod(db, 0o644)
    chk("the local alert still arrives when the store refuses the copy", "backup_failed" in alert_text(), alert_text()[-160:])


def s_alert_dir_unwritable():
    import backup as B
    ro = os.path.join(BASE, "ro-alerts")
    os.makedirs(ro, exist_ok=True)
    os.chmod(ro, 0o500)
    os.environ["ALERTS_DIR"] = ro
    rec = None
    try:
        rec = B.alert("test_alert", "the alert folder cannot be written")
        chk("an alert never raises, even with an unwritable folder", isinstance(rec, dict), rec)
        chk("and it still reports where it went", "stderr" in (rec or {}).get("delivered", []), rec)
    finally:
        os.chmod(ro, 0o700)


def s_fault_replace():
    import backup as B
    state()
    d = tempfile.mkdtemp()
    real = os.replace
    os.replace = lambda a, b: (_ for _ in ()).throw(OSError("rename failed"))
    try:
        B.make(d)
        chk("a failed rename fails the backup", False, "make returned normally")
    except Exception as ex:
        chk("a failed rename fails the backup", "rename failed" in str(ex), repr(ex))
    finally:
        os.replace = real
    chk("and neither an archive nor a temporary file is left", ombs(d) == [] and tmps(d) == [], (ombs(d), tmps(d)))
    chk("and it is alerted", "backup_failed" in alert_text(), alert_text()[-160:])


def s_fault_bad_archive():
    import backup as B
    state()
    d = tempfile.mkdtemp()
    real = B.seal
    B.seal = lambda data, secret: b"this is not an age archive"
    try:
        B.make(d)
        chk("an archive that cannot be opened back is a failure", False, "make returned normally")
    except Exception as ex:
        chk("an archive that cannot be opened back is a failure", "cannot be opened" in str(ex), repr(ex))
    finally:
        B.seal = real
    chk("and the bad file is deleted, not left looking valid", ombs(d) == [], ombs(d))
    chk("and it is alerted", "backup_failed" in alert_text(), alert_text()[-160:])


SCENARIOS = [
    ("sqlite_empty", s_sqlite_empty, {"STORE_BACKEND": "sqlite"}),
    ("allow_empty_ignored", s_allow_empty_ignored, {"STORE_BACKEND": "sqlite", "BACKUP_ALLOW_EMPTY": "1"}),
    ("sqlite_no_ledger", s_sqlite_no_ledger, {"STORE_BACKEND": "sqlite"}),
    ("sqlite_ok", s_sqlite_ok, {"STORE_BACKEND": "sqlite"}),
    ("sqlite_corrupt", s_sqlite_corrupt, {"STORE_BACKEND": "sqlite"}),
    ("local_unreadable", s_local_unreadable, {"NO_SELF_UPDATE": "1"}),
    ("readonly_store_alert", s_readonly_store_alert, {"STORE_BACKEND": "sqlite"}),
    ("alert_dir_unwritable", s_alert_dir_unwritable, {"STORE_BACKEND": "sqlite"}),
    ("fault_replace", s_fault_replace, {"STORE_BACKEND": "sqlite"}),
    ("fault_bad_archive", s_fault_bad_archive, {"STORE_BACKEND": "sqlite"}),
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
        d = tempfile.mkdtemp(prefix="p1-" + name + "-")
        env = dict(os.environ)
        env.pop("STORE_BACKEND", None)
        env.pop("STORE_LOCAL_DIR", None)
        env.pop("NO_SELF_UPDATE", None)
        env["STORE_SQLITE"] = os.path.join(d, "state.db")
        env["STORE_LOCAL_DIR"] = os.path.join(d, "localstore")
        env["ALERTS_DIR"] = os.path.join(d, "alerts")
        env.update(extra)
        r = subprocess.run([sys.executable, os.path.abspath(__file__), name], env=env,
                           capture_output=True, text=True, timeout=180)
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
