"""Durable store on a real database (SQLite), decoupled from GitHub.

Same six functions with the same meanings as the GitHub store, so every caller keeps working unchanged:
get(path, default) / get_checked(path) / put(path, data) / delete(path) / listdir(prefix, strict) / create(path, data)
plus walk() and get_text() for the backup.

One table: files(path TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL, updated_at REAL NOT NULL).
- put     : insert or replace the body and bump version (replaces the GitHub sha)
- create  : INSERT ... ON CONFLICT DO NOTHING, returns True / "exists" / False (never a second row, never an overwrite)
- listdir : strict=True raises on a read failure instead of looking like an empty folder
- get_checked: (False, None) when the read fails, (True, None) only when the file is genuinely absent

Chosen with STORE_BACKEND=sqlite; the database file comes from STORE_SQLITE (default /var/lib/omb/state.db).
Standard library only. Every write is one transaction: a dropped connection, a killed process or a full disk rolls back
and leaves the previous value in place, never a half-written body.
"""
import os, json, sqlite3, threading, time

DB = os.environ.get("STORE_SQLITE", "").strip() or "/var/lib/omb/state.db"
ON = True

_lock = threading.Lock()            # global: connection registry + schema init
_plocks = {}                        # one lock per file, as before: a slow write on one file never blocks another
_conns = {}
_HOOK = None                        # test-only: called with (op, path) inside the per-file lock


def _pl(path):
    with _lock:
        return _plocks.setdefault(path, threading.Lock())


def _conn():
    tid = threading.get_ident()
    c = _conns.get(tid)
    if c is not None:
        return c
    d = os.path.dirname(DB)
    if d:
        os.makedirs(d, exist_ok=True)
    c = sqlite3.connect(DB, timeout=30.0, isolation_level=None)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=FULL")      # a confirmed write is on disk
    c.execute("PRAGMA busy_timeout=30000")    # several processes may share the file
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("CREATE TABLE IF NOT EXISTS files("
              "path TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL, updated_at REAL NOT NULL)")
    _conns[tid] = c
    return c


def close():
    """Close this thread's connection (tests and clean shutdown)."""
    tid = threading.get_ident()
    c = _conns.pop(tid, None)
    if c is not None:
        try:
            c.close()
        except Exception:
            pass


def _unwrap(v):
    """An older writer stored some files as a JSON string holding JSON; hand back the real object."""
    if isinstance(v, str) and v.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(v)
        except Exception:
            return v
    return v


def _read(path):
    """(body_text or None). Raises on a database error, so a failure can never be read as 'no data'."""
    r = _conn().execute("SELECT body FROM files WHERE path=?", (path,)).fetchone()
    return None if r is None else r[0]


def get(path, default=None):
    """Parsed JSON, or default when the file is absent OR the read failed (the forgiving read, as before)."""
    if not ON:
        return default
    try:
        t = _read(path)
        return _unwrap(json.loads(t)) if t else default
    except Exception:
        return default


def get_checked(path):
    """(ok, value). ok=False means the read failed; ok=True with value None means the file is simply not there."""
    if not ON:
        return False, None
    try:
        t = _read(path)
        if not t:
            return True, None
        return True, _unwrap(json.loads(t))
    except Exception:
        return False, None


def _write(op, path, sql, args):
    if _HOOK:
        try:
            _HOOK(op, path)
        except Exception:
            pass
    c = _conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        cur = c.execute(sql, args)
        n = cur.rowcount
        c.execute("COMMIT")
        return n
    except Exception:
        try:
            c.execute("ROLLBACK")
        except Exception:
            pass
        raise


def put(path, data):
    """Write the body and bump version. True on success, False when it could not be confirmed (the old value stays)."""
    if not ON:
        return False
    try:
        body = json.dumps(data, ensure_ascii=False)
    except Exception:
        return False
    with _pl(path):
        try:
            _write("put", path,
                   "INSERT INTO files(path,body,version,updated_at) VALUES(?,?,1,?) "
                   "ON CONFLICT(path) DO UPDATE SET body=excluded.body, version=files.version+1, updated_at=excluded.updated_at",
                   (path, body, time.time()))
            return True
        except Exception:
            return False


def create(path, data):
    """Create a NEW file; never overwrites. True = created, 'exists' = already there, False = could not confirm."""
    if not ON:
        return False
    try:
        body = json.dumps(data, ensure_ascii=False)
    except Exception:
        return False
    with _pl(path):
        try:
            n = _write("create", path,
                       "INSERT INTO files(path,body,version,updated_at) VALUES(?,?,1,?) ON CONFLICT(path) DO NOTHING",
                       (path, body, time.time()))
            return True if n == 1 else "exists"
        except Exception:
            return False


def delete(path):
    if not ON:
        return
    with _pl(path):
        try:
            _write("delete", path, "DELETE FROM files WHERE path=?", (path,))
        except Exception:
            pass


def listdir(prefix, strict=False):
    """Every .json file directly inside prefix. strict=True: a database error raises instead of looking like an empty folder."""
    if not ON:
        return []
    p = prefix.rstrip("/")
    try:
        rows = _conn().execute(
            "SELECT body FROM files WHERE path LIKE ? AND path NOT LIKE ? ORDER BY path",
            (p + "/%.json", p + "/%/%")).fetchall()
    except Exception as ex:
        if strict:
            raise RuntimeError("store list failed %s: %s" % (prefix, ex))
        return []
    out = []
    for (b,) in rows:
        try:
            out.append(json.loads(b))
        except Exception:
            pass
    return out


def list_jobs():
    return listdir("jobs")


def walk():
    """Every file path in the store, for the backup. [] when the listing cannot be read."""
    if not ON:
        return []
    try:
        return sorted(r[0] for r in _conn().execute("SELECT path FROM files ORDER BY path").fetchall())
    except Exception:
        return []


def walk_strict():
    """Every file path in the store, for the backup. Raises when the listing cannot be read: a failed listing must
    never look like an empty store, or the backup that follows is a valid file with nothing in it."""
    if not ON:
        raise RuntimeError("store is off")
    try:
        return sorted(r[0] for r in _conn().execute("SELECT path FROM files ORDER BY path").fetchall())
    except Exception as ex:
        raise RuntimeError("store walk failed: %s" % ex)


def snapshot():
    """Every file as one consistent read: a single transaction over one statement, so the result is the store at one
    instant. A writer committing at the same moment is either fully visible or not visible at all, never half."""
    if not ON:
        raise RuntimeError("store is off")
    c = _conn()
    try:
        c.execute("BEGIN DEFERRED")
    except Exception as ex:
        raise RuntimeError("store snapshot failed: %s" % ex)
    try:
        rows = c.execute("SELECT path, body FROM files ORDER BY path").fetchall()
        c.execute("COMMIT")
    except Exception as ex:
        try: c.execute("ROLLBACK")
        except Exception: pass
        raise RuntimeError("store snapshot failed: %s" % ex)
    return {p: b for p, b in rows}


def get_text(path):
    """Raw text of one file, or None."""
    if not ON:
        return None
    try:
        return _read(path)
    except Exception:
        return None


def version(path):
    """The stored version of one file (0 when absent); tests use it to prove the bump."""
    try:
        r = _conn().execute("SELECT version FROM files WHERE path=?", (path,)).fetchone()
        return 0 if r is None else int(r[0])
    except Exception:
        return 0


def count():
    try:
        return int(_conn().execute("SELECT count(*) FROM files").fetchone()[0])
    except Exception:
        return -1


def integrity():
    """SQLite's own verdict on the file: 'ok' or a description of the damage."""
    try:
        return str(_conn().execute("PRAGMA integrity_check").fetchone()[0])
    except Exception as ex:
        return "unreadable: %s" % ex


def apply_atomic(ops=None, plan=None):
    """Write every op as ONE transaction on this thread's connection, or write none of them.

    ops = [(op, path, body)] with op in put / create / delete; body is ignored for delete.
    plan = a callable called INSIDE the transaction with a reader(path)->current body text or None, returning the ops
    to apply. Use it when the decision depends on what is in the store: with BEGIN IMMEDIATE already held, nothing can
    change between the read and the write. Give exactly one of ops / plan.
    - It never calls put / create / delete: each of those opens its own BEGIN IMMEDIATE (see _write), and calling one
      from inside a transaction is a nested transaction. The same statements are executed here instead.
    - BEGIN IMMEDIATE takes the write lock before the first statement, so a second writer waits or fails with a clear
      SQLITE_BUSY after busy_timeout; it can never land half of a restore.
    - Any exception rolls everything back and is raised. It is never turned into False: a caller of a transaction has
      to know that nothing was written.
    - With ops, per-file locks are taken in alphabetical path order and released in reverse, so two concurrent
      apply_atomic calls cannot deadlock and cannot cycle against put/create/delete (one lock each). With plan there is
      nothing to order yet, and BEGIN IMMEDIATE is already the lock: a single-op writer waits for it, and the
      transaction never waits for a per-file lock, so the two cannot cycle.
    - _HOOK is called inside the transaction, one call per op, for tests only: a hook must record, never touch the store.
    Returns one result per op: True, "exists" for a create that found the path already there, or the deleted rowcount.
    """
    if not ON:
        raise RuntimeError("store is off")
    if (ops is None) == (plan is None):
        raise RuntimeError("give exactly one of ops / plan")
    ops = list(ops or [])
    for o, p, _b in ops:
        if o not in ("put", "create", "delete"):
            raise RuntimeError("unknown op: %r" % (o,))
    locks = [_pl(p) for p in sorted({p for _o, p, _b in ops})] if plan is None else []
    for l in locks:
        l.acquire()
    try:
        c = _conn()
        c.execute("BEGIN IMMEDIATE")
        out = []
        try:
            if plan is not None:
                def _reader(path):
                    r = c.execute("SELECT body FROM files WHERE path=?", (path,)).fetchone()
                    return None if r is None else r[0]
                ops = list(plan(_reader) or [])
                for o, p, _b in ops:
                    if o not in ("put", "create", "delete"):
                        raise RuntimeError("unknown op: %r" % (o,))
            now = time.time()
            for o, p, b in ops:
                if _HOOK:
                    try:
                        _HOOK(o, p)
                    except Exception:
                        pass
                if o == "put":
                    c.execute("INSERT INTO files(path,body,version,updated_at) VALUES(?,?,1,?) "
                              "ON CONFLICT(path) DO UPDATE SET body=excluded.body, version=files.version+1, "
                              "updated_at=excluded.updated_at",
                              (p, json.dumps(b, ensure_ascii=False), now))
                    out.append(True)
                elif o == "create":
                    cur = c.execute("INSERT INTO files(path,body,version,updated_at) VALUES(?,?,1,?) "
                                    "ON CONFLICT(path) DO NOTHING", (p, json.dumps(b, ensure_ascii=False), now))
                    out.append(True if cur.rowcount == 1 else "exists")
                else:
                    cur = c.execute("DELETE FROM files WHERE path=?", (p,))
                    out.append(cur.rowcount)
            c.execute("COMMIT")
            return out
        except Exception:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            raise
    finally:
        for l in reversed(locks):
            l.release()
