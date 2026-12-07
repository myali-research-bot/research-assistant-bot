"""Phase 1 guards for the daily backup, fake data only: no real account, no real money, a throwaway key.
Proves four things: a backup that cannot be trusted is never written (a damaged store, or a store with no accounts
and no ledger, refuses instead of writing an empty "successful" archive), the alarm never depends on the store that
just failed, the write is atomic (a killed writer never leaves a half file that looks like an archive), and the
archive and the alarm are private to their owner (600/700)."""
import os, sys, json, time, tempfile, subprocess, hashlib, datetime, stat, shutil

DB = os.environ.get("STORE_SQLITE") or os.path.join(tempfile.mkdtemp(), "state.db")
os.environ["STORE_SQLITE"] = DB
os.environ["STORE_BACKEND"] = "sqlite"
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "5550669288")
os.environ.setdefault("NO_SELF_UPDATE", "1")
ALERTS = tempfile.mkdtemp()
os.environ["ALERTS_DIR"] = ALERTS
KEY = "0" * 8 + hashlib.sha256(b"throwaway-guard-key").hexdigest()[:56]
os.environ["BACKUP_KEY"] = KEY          # a throwaway key, for the tests only

MODE = sys.argv[1] if len(sys.argv) > 1 else "run"

if MODE == "child_make":
    import backup as B
    out = sys.argv[2]
    while True:                          # the parent kills this process mid-write on purpose
        try:
            B.make(out)
        except Exception:
            pass

else:
    import store, store_sql, commerce as C, backup as B

    FAILS = []
    N = [0]
    def chk(name, cond, extra=""):
        N[0] += 1
        print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
        if not cond:
            FAILS.append(name)

    def use_db(path):
        """Point the store at another database file (each case gets its own)."""
        store_sql.close()
        store_sql.DB = path
        return path

    def alerts_text():
        p = os.path.join(ALERTS, "alerts.log")
        return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

    def alert_lines(kind):
        return [l for l in alerts_text().splitlines() if (" " + kind + " ") in l]

    def archives(d):
        return [f for f in os.listdir(d) if f.endswith(".omb")]

    # --- a real store: two accounts, packs, a settled job, config ---
    a1, _ = C.create_account("تاجر الحرس", tg_id=980001, role="m")
    a2, _ = C.create_account("ورشة الحرس", tg_id=980002, role="m")
    C.topup(a1, "A", "G1")
    C.hold(a1, "job-g1", 100)
    C.settle(a1, "job-g1")
    store.put("config/x.json", {"owner_test_mode": True})
    GOOD = DB

    out = tempfile.mkdtemp()
    p, n, src = B.make(out)
    chk("a full store writes an archive", os.path.exists(p) and n > 0, (p, n))
    chk("the archive is private to its owner (600)", stat.S_IMODE(os.stat(p).st_mode) == 0o600, oct(stat.S_IMODE(os.stat(p).st_mode)))
    chk("and so is the folder holding it (700)", stat.S_IMODE(os.stat(out).st_mode) == 0o700, oct(stat.S_IMODE(os.stat(out).st_mode)))
    p2, _, _ = B.make(out)
    chk("two backups in the same second are two files, not one overwriting the other", p2 != p and os.path.exists(p2), (p, p2))
    chk("and both open", B.read_full(open(p, "rb").read()) is not None and B.read_full(open(p2, "rb").read()) is not None)

    # --- the name carries real Cairo time, summer and winter (a fixed +2 is wrong for half the year) ---
    from zoneinfo import ZoneInfo
    CAI = ZoneInfo("Africa/Cairo")
    for month, label in ((7, "summer"), (1, "winter")):
        ts = datetime.datetime(2026, month, 15, 12, 0, tzinfo=datetime.timezone.utc).timestamp()
        want = datetime.datetime.fromtimestamp(ts, CAI).strftime("%Y-%m-%d-%H%M%S")
        got, tz = B._stamp(ts)
        chk("the archive name is Cairo wall-clock time in the %s" % label, got == want and tz == "Africa/Cairo", (got, want, tz))

    # --- a store with no accounts and no ledger: refuse, do not write an empty "successful" archive ---
    use_db(os.path.join(tempfile.mkdtemp(), "empty.db"))
    store.put("config/only.json", {"a": 1})
    before = len(alert_lines("backup_failed"))
    out2 = tempfile.mkdtemp()
    try:
        B.make(out2)
        refused = "no error"
    except RuntimeError as ex:
        refused = str(ex)
    chk("a store with config only is refused, not backed up as empty", refused != "no error" and "no accounts" in refused, refused)
    chk("and nothing that looks like an archive is left behind", not archives(out2), os.listdir(out2))
    chk("and the failure raises exactly one alarm", len(alert_lines("backup_failed")) == before + 1, alert_lines("backup_failed")[-2:])

    # --- a damaged store: the listing raises, no archive is written, and the alarm still lands ---
    bad = use_db(os.path.join(tempfile.mkdtemp(), "bad.db"))
    store_sql.close()
    with open(bad, "wb") as f:
        f.write(b"this is not a database" * 500)
    before = len(alert_lines("backup_failed"))
    try:
        B.make(out2)
        damaged = "no error"
    except RuntimeError as ex:
        damaged = str(ex)
    chk("a damaged store writes no archive at all", damaged != "no error" and not archives(out2), (damaged, os.listdir(out2)))
    chk("and the alarm is raised once", len(alert_lines("backup_failed")) == before + 1, alert_lines("backup_failed")[-2:])

    # --- the alarm never travels through the store it is reporting about ---
    use_db(GOOD)
    chk("no alarm is ever written into the store", not any(x.startswith("alerts/") for x in store.walk()), [x for x in store.walk() if x.startswith("alerts/")])

    # --- the default alarm folder, when nothing is configured, and its permissions ---
    d = tempfile.mkdtemp()
    B.DEFAULT_ALERTS_DIR = os.path.join(d, "alerts")
    os.environ.pop("ALERTS_DIR", None)
    B.alert("guard_test", "a test alarm")
    ap = os.path.join(d, "alerts", "alerts.log")
    chk("with no ALERTS_DIR the alarm goes to the default folder", os.path.exists(ap), ap)
    chk("the alarm folder is 700 and the file 600",
        os.path.exists(ap) and stat.S_IMODE(os.stat(os.path.join(d, "alerts")).st_mode) == 0o700 and stat.S_IMODE(os.stat(ap).st_mode) == 0o600)
    os.environ["ALERTS_DIR"] = ALERTS

    # --- a writer killed mid-write never leaves a half file that looks like an archive ---
    kill_db = os.path.join(tempfile.mkdtemp(), "kill.db")
    shutil.copy(GOOD, kill_db)
    kout = tempfile.mkdtemp()
    env = dict(os.environ)
    env["STORE_SQLITE"] = kill_db
    for _i in range(3):
        pr = subprocess.Popen([sys.executable, os.path.abspath(__file__), "child_make", kout], env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.35)
        pr.kill()
        pr.wait()
    torn = [f for f in archives(kout) if B.read_full(open(os.path.join(kout, f), "rb").read()) is None]
    chk("a killed writer leaves no torn file that looks like an archive", not torn, torn[:3])
    chk("and the archives that did land open", bool(archives(kout)), os.listdir(kout)[:5])
    chk("and no temporary file was left under an archive name", not [f for f in os.listdir(kout) if f.startswith(".backup-") and f.endswith(".omb")], os.listdir(kout)[:5])

    print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
    print("FAILED: " + "; ".join(FAILS) if FAILS else "ALL CHECKS PASSED")
    sys.exit(1 if FAILS else 0)
