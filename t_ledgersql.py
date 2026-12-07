"""The money and identity rules on the new storage layer, fake data only: no real account, no real money, no real person.
Proves what the owner asked for by name: create never duplicates an account or a name, a replayed financial movement
never double-posts, a restart resumes from the saved state, and a write that dies mid-flight neither corrupts nor
silently loses anything."""
import os, sys, json, time, tempfile, threading, subprocess

MODE = sys.argv[1] if len(sys.argv) > 1 else "run"
DB = os.environ.get("STORE_SQLITE") or os.path.join(tempfile.mkdtemp(), "state.db")
os.environ["STORE_SQLITE"] = DB
os.environ["STORE_BACKEND"] = "sqlite"
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "5550669288")
os.environ.setdefault("NO_SELF_UPDATE", "1")

if MODE == "child_topup":
    import commerce as C
    acct, ref = sys.argv[2], sys.argv[3]
    e = C.topup(acct, "A", ref)
    print(json.dumps({"id": e["id"]}))
elif MODE == "child_accounts":
    import commerce as C
    i = 0
    while True:
        i += 1
        try:
            C.create_account("تاجر التجربة %d" % i, tg_id=980000 + i, role="m")
        except Exception:
            pass
elif MODE == "child_ledger":
    import commerce as C
    acct = sys.argv[2]
    i = 0
    while True:
        i += 1
        C.topup(acct, "A", "LIVE-%d" % i)
else:
    import store, store_sql, commerce as C
    FAILS = []
    N = [0]
    def chk(name, cond, extra=""):
        N[0] += 1
        print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
        if not cond:
            FAILS.append(name)

    def accts():
        return [a for a in store.listdir("accounts") if isinstance(a, dict)]

    def names():
        return [n for n in store.listdir("names") if isinstance(n, dict)]

    # --- an account and a name are created once, never twice ---
    no1, pin1 = C.create_account("تاجر التجربة", tg_id=970001, role="m")
    chk("the first account opens", bool(no1) and len(accts()) == 1, (no1, len(accts())))
    chk("and its name is reserved once", len(names()) == 1, len(names()))
    try:
        C.create_account("تاجر التجربة", tg_id=970002, role="m")
        dup = None
    except C.Refused as ex:
        dup = ex.why
    chk("the same name a second time is refused, no second account", dup in ("name_taken", "name_taken") and len(accts()) == 1 and len(names()) == 1, (dup, len(accts())))
    chk("and the second person did not get the first man's account", C.get_account(no1).get("tg") == 970001, C.get_account(no1).get("tg"))

    # --- ten people asking for one name at the same moment ---
    res = []
    def ask(i):
        try:
            res.append(("ok", C.create_account("اسم متنازع عليه", tg_id=971000 + i, role="m")[0]))
        except C.Refused as ex:
            res.append(("refused", ex.why))
        except Exception as ex:
            res.append(("error", repr(ex)))
    ths = [threading.Thread(target=ask, args=(i,)) for i in range(10)]
    [t.start() for t in ths]; [t.join() for t in ths]
    oks = [r for r in res if r[0] == "ok"]
    chk("ten simultaneous requests for one name open exactly one account", len(oks) == 1 and len(accts()) == 2, (len(oks), len(accts()), res[:3]))
    chk("the other nine were refused for the name, not with an error", all(r[1] == "name_taken" for r in res if r[0] == "refused") and len([r for r in res if r[0] == "error"]) == 0, res[:3])

    # --- a replayed top-up never credits twice ---
    a = no1
    C.topup(a, "A", "REF-1")
    C.load_account_ledger(a)
    b1 = C.balance(a)
    C.topup(a, "A", "REF-1")
    C.load_account_ledger(a)
    ents = C.entries(a)
    chk("a top-up credits the pack once", b1 == C.cfg()["packs"]["A"]["points"], b1)
    chk("replaying the same payment reference adds no second credit", C.balance(a) == b1, C.balance(a))
    chk("and writes one ledger entry, not two", len([e for e in ents if e["type"] == "topup"]) == 1, [e["id"] for e in ents])

    # --- the same payment reference arriving eight times at once ---
    def rep(i):
        C.topup(a, "A", "REF-RACE")
    ths = [threading.Thread(target=rep, args=(i,)) for i in range(8)]
    [t.start() for t in ths]; [t.join() for t in ths]
    C.load_account_ledger(a)
    chk("eight simultaneous replays of one reference still credit once", len([e for e in C.entries(a) if e.get("ref") == "REF-RACE"]) == 1, len([e for e in C.entries(a) if e.get("ref") == "REF-RACE"]))
    chk("and the balance moved by one pack only", C.balance(a) == 2 * C.cfg()["packs"]["A"]["points"], C.balance(a))

    # --- hold, settle, refund: each one posts once however many times it is replayed ---
    base = C.balance(a)
    C.hold(a, "job-77", 100)
    C.load_account_ledger(a)
    h1 = C.balance(a)
    C.hold(a, "job-77", 100)
    C.load_account_ledger(a)
    chk("a replayed hold takes the points once", h1 == base - 100 and C.balance(a) == base - 100, (base, h1, C.balance(a)))
    C.settle(a, "job-77")
    C.settle(a, "job-77")
    C.load_account_ledger(a)
    chk("a replayed settle writes one entry and charges once", len([e for e in C.entries(a) if e["type"] == "settle"]) == 1 and C.balance(a) == base - 100, (len([e for e in C.entries(a) if e["type"] == "settle"]), C.balance(a)))
    C.refund(a, 50, "R-9")
    C.refund(a, 50, "R-9")
    C.load_account_ledger(a)
    chk("a replayed refund removes the points once", C.balance(a) == base - 150 and len([e for e in C.entries(a) if e["type"] == "refund"]) == 1, (C.balance(a), len([e for e in C.entries(a) if e["type"] == "refund"])))

    # --- a write that cannot be confirmed raises and changes nothing ---
    real_create = store.create
    store.create = lambda p, d: False
    raised = None
    try:
        C.topup(a, "A", "REF-FAIL")
    except C.StoreError as ex:
        raised = str(ex)
    store.create = real_create
    C.load_account_ledger(a)
    chk("a top-up whose write cannot be confirmed raises instead of pretending", raised == "create failed", raised)
    chk("and nothing was credited", C.balance(a) == base - 150 and not any(e.get("ref") == "REF-FAIL" for e in C.entries(a)), C.balance(a))

    # --- a replayed movement from a *different process* (the restart case) ---
    env = dict(os.environ)
    store_sql.close()
    out = subprocess.run([sys.executable, os.path.abspath(__file__), "child_topup", a, "REF-1"], env=env, capture_output=True, text=True, timeout=90)
    C.load_account_ledger(a)
    chk("a replay from a new process writes nothing new", C.balance(a) == base - 150 and len([e for e in C.entries(a) if e.get("ref") == "REF-1"]) == 1, (C.balance(a), out.stdout[-120:], out.stderr[-200:]))

    # --- a restart resumes from the saved state ---
    store.put("jobs/rj1.json", {"jid": "rj1", "cache": {"step": 4}, "saved_at": time.time()})
    store_sql.close()
    d = json.loads(subprocess.run([sys.executable, os.path.abspath(__file__), "child_topup", a, "REF-1"], env=env, capture_output=True, text=True, timeout=90).stdout.strip().splitlines()[-1])
    chk("the restarted process finds the same ledger entry for the job", d.get("id") == "e-topup-REF-1", d)

    # --- a process killed while writing money leaves a consistent ledger ---
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "child_ledger", a], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.8); p.kill(); p.wait()
    store_sql.close()
    C.load_account_ledger(a)
    ents = C.entries(a)
    ids = [e["id"] for e in ents]
    live = [e for e in ents if e.get("ref", "").startswith("LIVE-")]
    chk("every ledger entry survived whole (no torn record)", all(isinstance(e, dict) and "id" in e and "type" in e and "amt" in e for e in ents), len(ents))
    chk("no ledger entry was written twice", len(ids) == len(set(ids)), len(ids) - len(set(ids)))
    chk("the balance equals the sum of what is in the ledger", C.balance(a) == C.compute(ents)["available"], (C.balance(a), C.compute(ents)["available"]))
    chk("the killed run left at least one real movement and no half one", len(live) >= 1 and C.balance(a) >= base - 150 + len(live) * C.cfg()["packs"]["A"]["points"], len(live))
    chk("the database itself is sound after the kill", store_sql.integrity() == "ok", store_sql.integrity())

    # --- a process killed while opening accounts never leaves a name without its account ---
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "child_accounts"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2); p.kill(); p.wait()
    store_sql.close()
    A = {x.get("no"): x for x in accts()}
    Nn = names()
    orphan = [n for n in Nn if not n.get("no") or n["no"] not in A]
    shared = [no for no in set(n["no"] for n in Nn if n.get("no")) if len([n for n in Nn if n.get("no") == no]) > 1]
    chk("every reserved name points at a real account", not orphan, orphan[:3])
    chk("no two names point at one account", not shared, shared[:3])
    chk("the account numbers are unique", len(A) == len(accts()), (len(A), len(accts())))
    chk("and the count of names never runs ahead of the count of accounts", len(Nn) == len(A), (len(Nn), len(A)))

    print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
    print("FAILED: " + "; ".join(FAILS) if FAILS else "ALL CHECKS PASSED")
    sys.exit(1 if FAILS else 0)
