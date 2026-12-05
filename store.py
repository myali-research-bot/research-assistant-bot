"""Private durable store for running jobs (a PRIVATE GitHub repo, via the contents API). Disabled when env is missing."""
import os, json, base64, threading, time, weakref, requests
TOKEN = os.environ.get("STORE_TOKEN", "").strip(); REPO = os.environ.get("STORE_REPO", "").strip()
API = f"https://api.github.com/repos/{REPO}/contents/"
H = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
# Test bot only: no private repo in that workflow, so a local folder stands in for it (same functions, same semantics, lives for the run).
LOCAL = (not (TOKEN and REPO)) and os.environ.get("NO_SELF_UPDATE", "").strip() == "1"
LDIR = os.environ.get("STORE_LOCAL_DIR", "/tmp/teststore")
ON = bool(TOKEN and REPO) or LOCAL
def _lp(path): return os.path.join(LDIR, path)
_lock = threading.Lock(); _sha = {}
_plocks = {}
def _pl(path):
    """One lock per file: slow GitHub calls on one file never block reads or writes of another."""
    with _lock: return _plocks.setdefault(path, threading.Lock())
def _get(path):
    r = requests.get(API + path, headers=H, timeout=30)
    if r.status_code == 404: return None, None
    r.raise_for_status(); j = r.json(); c = j.get("content") or ""
    if not c.strip() and j.get("size", 0) > 0 and j.get("git_url"):   # contents API leaves big files (over 1 MB) empty: read the blob instead, never mistake that for "no data"
        br = requests.get(j["git_url"], headers=H, timeout=60); br.raise_for_status(); c = br.json().get("content") or ""
        if not c.strip(): raise RuntimeError("big file unreadable")
    return base64.b64decode(c).decode(), j["sha"]
def _unwrap(v):
    """An older writer stored some files as a JSON string holding JSON; hand back the real object."""
    if isinstance(v, str) and v.lstrip()[:1] in ("{", "["):
        try: return json.loads(v)
        except Exception: return v
    return v
def get(path, default=None):
    """JSON read helper: _get returns raw text; get parses it. default when missing or unparseable."""
    if not ON: return default
    if LOCAL:
        try: return _unwrap(json.load(open(_lp(path), encoding="utf-8")))
        except Exception: return default
    try:
        t, _s = _get(path)
        return _unwrap(json.loads(t)) if t else default
    except Exception: return default
def get_checked(path):
    """(ok, value). ok=False means the read failed (network, parse, unreadable); ok=True with value None means the file
    is simply not there. Callers that write back what they read must use this: a failed read must never look like an
    empty file, or the write that follows erases the real data."""
    if not ON: return False, None
    if LOCAL:
        p = _lp(path)
        if not os.path.exists(p): return True, None
        try: return True, _unwrap(json.load(open(p, encoding="utf-8")))
        except Exception: return False, None
    try:
        t, _s = _get(path)
        if not t: return True, None
        return True, _unwrap(json.loads(t))
    except Exception: return False, None
def put(path, data):
    if not ON: return False
    if LOCAL:
        try:
            os.makedirs(os.path.dirname(_lp(path)), exist_ok=True); tmp = _lp(path) + ".tmp"
            with _lock: json.dump(data, open(tmp, "w", encoding="utf-8"), ensure_ascii=False); os.replace(tmp, _lp(path))
            return True
        except Exception: return False
    with _pl(path):
        body = {"message": "state", "content": base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()}
        for _ in range(3):
            try:
                if path not in _sha:
                    _, s = _get(path); _sha[path] = s
                if _sha.get(path): body["sha"] = _sha[path]
                r = requests.put(API + path, headers=H, json=body, timeout=40)
                if r.status_code in (200, 201): _sha[path] = r.json()["content"]["sha"]; return True
                if r.status_code in (409, 422): _sha.pop(path, None); body.pop("sha", None); continue
                return False
            except Exception: time.sleep(2)
    return False
def delete(path):
    if not ON: return
    if LOCAL:
        try: os.remove(_lp(path))
        except Exception: pass
        return
    with _pl(path):
        try:
            _, s = _get(path)
            if s: requests.delete(API + path, headers=H, json={"message": "done", "sha": s}, timeout=30)
            _sha.pop(path, None)
        except Exception: pass
def apply_atomic(ops=None, plan=None):
    """All of it or none of it on the local folder: every body is staged in a temp file, then swapped in, and if
    anything fails the files already swapped are put back byte for byte. The GitHub backend has no such path, so it
    refuses: a restore is never attempted there.
    Give exactly one of ops / plan. plan(reader) is called with the folder lock held, so nothing else in this process
    can write between the decision and the swap."""
    if not ON:
        raise RuntimeError("store is off")
    if not LOCAL:
        raise RuntimeError("restore is not available on this backend")
    if (ops is None) == (plan is None):
        raise RuntimeError("give exactly one of ops / plan")
    ops = list(ops or [])
    for o, _p, _b in ops:
        if o not in ("put", "create", "delete"):
            raise RuntimeError("unknown op: %r" % (o,))
    with _lock:
        if plan is not None:
            def _reader(path):
                try:
                    with open(_lp(path), encoding="utf-8") as f: return f.read()
                except Exception: return None
            ops = list(plan(_reader) or [])
            for o, _p, _b in ops:
                if o not in ("put", "create", "delete"):
                    raise RuntimeError("unknown op: %r" % (o,))
        steps = []
        for o, p, b in ops:
            lp = _lp(p); old = None
            if os.path.exists(lp):
                with open(lp, "rb") as f: old = f.read()
            tmp = None
            if o == "create" and old is not None:
                steps.append((o, p, lp, old, None)); continue
            if o in ("put", "create"):
                d = os.path.dirname(lp)
                if d: os.makedirs(d, exist_ok=True)
                tmp = lp + ".atomic-tmp"
                with open(tmp, "w", encoding="utf-8") as f: json.dump(b, f, ensure_ascii=False)
            steps.append((o, p, lp, old, tmp))
        done = []
        try:
            for o, p, lp, old, tmp in steps:
                if o == "create" and tmp is None: continue
                if o == "delete":
                    if os.path.exists(lp): os.remove(lp)
                else:
                    os.replace(tmp, lp)
                done.append((lp, old))
        except Exception:
            for lp, old in reversed(done):
                try:
                    if old is None: os.remove(lp)
                    else:
                        with open(lp, "wb") as f: f.write(old)
                except Exception: pass
            for o, p, lp, old, tmp in steps:
                if tmp and os.path.exists(tmp):
                    try: os.remove(tmp)
                    except Exception: pass
            raise
        return [("exists" if (o == "create" and tmp is None) else True) for o, p, lp, old, tmp in steps]
def listdir(prefix, strict=False):
    """strict=True: a GitHub error raises instead of looking like an empty folder (a missing folder is still empty)."""
    if not ON: return []
    if LOCAL:
        out = []
        try:
            for n in sorted(os.listdir(_lp(prefix))):
                if n.endswith(".json"):
                    try: out.append(json.load(open(os.path.join(_lp(prefix), n), encoding="utf-8")))
                    except Exception: pass
        except Exception: pass
        return out
    try:
        r = requests.get(API + prefix, headers=H, timeout=30)
        if r.status_code == 404: return []
        if r.status_code != 200:
            if strict: raise RuntimeError("store list failed %s %s" % (prefix, r.status_code))
            return []
        out = []
        for f in r.json():
            if f["name"].endswith(".json"):
                t, s = _get(prefix + "/" + f["name"]); _sha[prefix + "/" + f["name"]] = s
                try: out.append(json.loads(t))
                except Exception: pass
        return out
    except Exception:
        if strict: raise
        return []
def list_jobs():
    return listdir("jobs")
CACHES = weakref.WeakSet()          # every live cache, so a restore can find them all
EPOCH = 0                           # bumped by every restore: a cache made before it may not write after it
_WRITE_LOCK = threading.RLock()     # one lock around every cache write, so a restore can wait for all of them
_MISS = object()
def new_epoch():
    """Shut the door on every cache alive now. Waits for a write already inside put to finish, so once this returns
    no write that started before it can still land. Call it BEFORE the restored files are written."""
    global EPOCH
    with _WRITE_LOCK:
        EPOCH += 1
        return EPOCH
class Cache(dict):
    """dict that persists itself (debounced, in a thread) every time a part is stored. It remembers the epoch it was
    made in: after a restore it may not write again, because its contents are from before the restore and would put
    the old state back on top of the restored one."""
    __hash__ = object.__hash__      # a dict is unhashable; the registry needs identity hashing
    def __init__(self, jid, record, init=None):
        super().__init__(init or {})
        self.jid = jid; self.record = record; self._t = None; self.closed = False; self._cl = threading.Lock()
        self._epoch = EPOCH; self._written = dict(init or {}); self.stopped_by_restore = False
        CACHES.add(self)
    def _live(self):
        return (not self.closed) and self._epoch == EPOCH
    def _write(self):
        """Write, if this cache is still allowed to. The caller holds _WRITE_LOCK, so the epoch it reads is the one the
        write happens under: a restore cannot slip in between the check and the write."""
        if not self._live(): return False
        self.record["cache"] = dict(self); self.record["saved_at"] = time.time()
        ok = put(f"jobs/{self.jid}.json", self.record)
        if ok: self._written = dict(self)
        return bool(ok)
    def unsaved(self):
        """How many keys this cache holds that were never written to the store."""
        return sum(1 for k, v in dict(self).items() if self._written.get(k, _MISS) != v)
    def _flush(self):
        time.sleep(3)
        with self._cl:
            self._t = None
            with _WRITE_LOCK:
                self._write()
    def close(self):
        """Stop all further writes (call before deleting the job file, so a late flush cannot bring it back).
        Waits for a write already inside put: it does not return while one is running."""
        with self._cl: self.closed = True
        CACHES.discard(self)
    def __setitem__(self, k, v):
        super().__setitem__(k, v)
        if ON and not self._t and self._live(): self._t = threading.Thread(target=self._flush, daemon=True); self._t.start()
    def flush_now(self):
        """Write now. False when this cache may not write any more: closed, or a restore happened since it was made."""
        with self._cl:
            with _WRITE_LOCK:
                return self._write()
def stop_caches_for_restore():
    """Stop every live cache before a restore, and report the jobs that lose work that was never written.
    Call it before the files are rewritten. Returns [{jid, cid, unsaved}] for each cache holding unwritten keys."""
    with _WRITE_LOCK:
        new_epoch()
        out = []
        for c in list(CACHES):
            c.closed = True; c.stopped_by_restore = True
            n = c.unsaved()
            if n:
                out.append({"jid": c.jid, "cid": (c.record or {}).get("cid"), "unsaved": n})
            CACHES.discard(c)
        return out
def mark_stopped(reports):
    """Record each job a restore stopped, so it is not lost silently: the status and the count that never got written.
    Reads the restored record first, so the restored cache is kept and only the status is added."""
    out = []
    for r in reports or []:
        jid = r.get("jid")
        rec = get(f"jobs/{jid}.json") or {}
        if not isinstance(rec, dict): rec = {}
        rec.setdefault("jid", jid)
        if r.get("cid") and not rec.get("cid"): rec["cid"] = r["cid"]
        rec["status"] = "stopped_by_restore"; rec["unsaved"] = int(r.get("unsaved") or 0); rec["stopped_at"] = time.time()
        out.append({"jid": jid, "unsaved": rec["unsaved"], "written": bool(put(f"jobs/{jid}.json", rec))})
    return out
def stopped_message(report):
    """The words the user gets when a restore stopped their running job."""
    n = int((report or {}).get("unsaved") or 0)
    return ("وقفنا الطلب اللي كان شغال وقت الاسترجاع، عشان مايكتبش فوق النسخة اللي رجّعناها.\n"
            "الخطوات اللي كان لسه فاضل تتسجل: %d.\n"
            "ابعت الطلب تاني لما تحب." % n)
def create(path, data):
    """Create a NEW file; never overwrites. True = created, 'exists' = already there (GitHub 422), False = could not confirm."""
    if not ON: return False
    if LOCAL:
        try:
            os.makedirs(os.path.dirname(_lp(path)), exist_ok=True)
            with _lock:
                fd = os.open(_lp(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(data, f, ensure_ascii=False)
            return True
        except FileExistsError: return "exists"
        except Exception: return False
    with _pl(path):
        body = {"message": "ledger", "content": base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()}
        for _ in range(3):
            try:
                r = requests.put(API + path, headers=H, json=body, timeout=40)
                if r.status_code == 201: _sha[path] = r.json()["content"]["sha"]; return True
                if r.status_code == 422: return "exists"
                if r.status_code in (403, 429) or r.status_code >= 500: time.sleep(2 * (_ + 1)); continue
                return False
            except Exception: time.sleep(2)
    return False

def walk():
    """Every file path in the store (all folders), for the backup. [] when the listing cannot be read."""
    if not ON: return []
    if LOCAL:
        out = []
        for d, _ds, fs in os.walk(LDIR):
            for f in fs:
                if f.endswith(".json") or f.endswith(".txt"): out.append(os.path.relpath(os.path.join(d, f), LDIR).replace(os.sep, "/"))
        return sorted(out)
    try:
        base = f"https://api.github.com/repos/{REPO}"
        br = requests.get(base, headers=H, timeout=30).json().get("default_branch") or "main"
        r = requests.get(f"{base}/git/trees/{br}?recursive=1", headers=H, timeout=60).json()
        if r.get("truncated"): return []   # incomplete listing: refuse rather than back up half
        return sorted(t["path"] for t in r.get("tree", []) if t.get("type") == "blob")
    except Exception: return []
def walk_strict():
    """Every file path in the store; raises when the listing cannot be read (never an empty list for a failure)."""
    if not ON:
        raise RuntimeError("store is off")
    if LOCAL:
        if not os.path.isdir(LDIR):
            raise RuntimeError("local store folder missing: " + LDIR)
        out = []
        for d, _ds, fs in os.walk(LDIR):
            for f in fs:
                if f.endswith(".json") or f.endswith(".txt"):
                    out.append(os.path.relpath(os.path.join(d, f), LDIR).replace(os.sep, "/"))
        return sorted(out)
    base = f"https://api.github.com/repos/{REPO}"
    r = requests.get(base, headers=H, timeout=30)
    r.raise_for_status()
    br = r.json().get("default_branch") or "main"
    t = requests.get(f"{base}/git/trees/{br}?recursive=1", headers=H, timeout=60)
    t.raise_for_status()
    j = t.json()
    if j.get("truncated"):
        raise RuntimeError("store listing truncated: refusing a partial backup")
    return sorted(x["path"] for x in j.get("tree", []) if x.get("type") == "blob")


def snapshot():
    """Every file with a flag saying whether it came from one instant. The database backend reads in a single
    transaction (atomic=True); the folder and GitHub backends read file by file and cannot promise that (atomic=False),
    so the backup records the difference instead of pretending."""
    import time as _t
    if not ON:
        raise RuntimeError("store is off")
    paths = walk_strict()
    out = {}
    for p in paths:
        t = get_text(p)
        if t is None:
            raise RuntimeError("unreadable: " + p)
        out[p] = t
    return {"files": out, "atomic": False, "backend": "local" if LOCAL else "github", "at": _t.time()}


def get_text(path):
    """Raw text of one file, or None."""
    if LOCAL:
        try: return open(_lp(path), encoding="utf-8").read()
        except Exception: return None
    try: t, _s = _get(path); return t
    except Exception: return None


# ---- storage backend ---------------------------------------------------------------------------------------------
# STORE_BACKEND=sqlite swaps the inside of this module for a real database (store_sql.py) and keeps every name and
# meaning above: get / get_checked / put / delete / listdir / create, plus walk and get_text for the backup.
# Callers do not change. STORE_BACKEND unset (or "github") keeps today's GitHub behaviour exactly as it is.
BACKEND = (os.environ.get("STORE_BACKEND", "").strip().lower() or "github")
if BACKEND == "sqlite":
    import store_sql

    def get(path, default=None):
        return store_sql.get(path, default) if ON else default

    def get_checked(path):
        return store_sql.get_checked(path) if ON else (False, None)

    def put(path, data):
        return store_sql.put(path, data) if ON else False

    def delete(path):
        return store_sql.delete(path) if ON else None

    def apply_atomic(ops=None, plan=None):
        return store_sql.apply_atomic(ops, plan) if ON else None

    def listdir(prefix, strict=False):
        return store_sql.listdir(prefix, strict) if ON else []

    def create(path, data):
        return store_sql.create(path, data) if ON else False

    def walk():
        return store_sql.walk() if ON else []

    def walk_strict():
        return store_sql.walk_strict() if ON else []

    def snapshot():
        import time as _t
        return {"files": store_sql.snapshot() if ON else {}, "atomic": True, "backend": "sqlite", "at": _t.time()}

    def get_text(path):
        return store_sql.get_text(path) if ON else None

    def list_jobs():
        return listdir("jobs")

    LOCAL = False
    ON = True
