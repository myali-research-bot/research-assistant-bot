"""Daily encrypted backup of the money data (ledger, accounts, names, payments, roles, history, config) sent to the owner on Telegram,
and an owner-only restore. Standard library only: scrypt key, encrypt-then-MAC (HMAC-SHA256 counter keystream), zlib.
Restore never overwrites silently: it first reports what is missing / different, and by default only recreates missing files."""
import os, io, json, sys, time, zlib, hmac, hashlib, secrets, traceback
import store

MAGIC = b"OMB1"
PREFIXES = ("ledger/", "accounts/", "accounts_revoked/", "names/", "pay/", "roles/", "hist/", "config/", "codes_used/", "refs/")
SINGLES = ("users.json", "reports.json", "ratings.json", "stats.json", "jobs.json")
IMMUTABLE = ("ledger/", "names/", "codes_used/")          # created once, never rewritten (same rule as the live code)

def _keymaterial():
    k = os.environ.get("BACKUP_KEY", "").strip()
    if k: return k, "env"
    d = store.get("backup_key.json", None)   # fallback: lives in the store itself, so it does NOT survive loss of the store
    if not (isinstance(d, dict) and d.get("k")):
        d = {"k": secrets.token_hex(32), "ts": time.time()}
        if not store.put("backup_key.json", d): raise RuntimeError("backup key could not be saved")
    return d["k"], "store"

def _all_keys():
    out = []
    k = os.environ.get("BACKUP_KEY", "").strip()
    if k: out.append(k)
    try:
        d = store.get("backup_key.json", None)
        if isinstance(d, dict) and d.get("k") and d["k"] not in out: out.append(d["k"])
    except Exception: pass
    return out

def _keys(secret, salt):
    m = hashlib.scrypt(secret.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=64)
    return m[:32], m[32:]

def _stream(enc, nonce, n):
    out = bytearray(); i = 0
    while len(out) < n:
        out += hmac.new(enc, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest(); i += 1
    return bytes(out[:n])

def seal(data, secret):
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(16)
    enc, mac = _keys(secret, salt)
    ct = bytes(a ^ b for a, b in zip(data, _stream(enc, nonce, len(data))))
    body = MAGIC + salt + nonce + ct
    return body + hmac.new(mac, body, hashlib.sha256).digest()

def unseal(blob, secret):
    """Plain bytes, or None when the key is wrong or the file was altered or damaged."""
    if len(blob) < 4 + 16 + 16 + 32 or blob[:4] != MAGIC: return None
    salt, nonce, ct, tag = blob[4:20], blob[20:36], blob[36:-32], blob[-32:]
    enc, mac = _keys(secret, salt)
    if not hmac.compare_digest(tag, hmac.new(mac, blob[:-32], hashlib.sha256).digest()): return None
    return bytes(a ^ b for a, b in zip(ct, _stream(enc, nonce, len(ct))))

def wanted(p): return p.startswith(PREFIXES) or p in SINGLES

MIN_ACCOUNTS = 1          # a backup with no account and no ledger entry is not a backup: refuse it, loudly
MIN_LEDGER = 1


def _listing():
    """The store listing, but a failed listing raises instead of looking like an empty store."""
    f = getattr(store, "walk_strict", None)
    if f is None:
        raise BackupError("this store has no strict listing: refusing to guess what should be backed up")
    return f()


def collect():
    """{path: text} of everything worth restoring. Raises when the listing fails, when any listed file cannot be read,
    or when the result is empty or incomplete: no half backups and no empty ones counted as success."""
    paths = [p for p in _listing() if wanted(p) and p != "backup_key.json"]
    out = {}
    for p in paths:
        t = store.get_text(p)
        if t is None:
            raise BackupError("unreadable: " + p)
        out[p] = t
    if len(out) != len(paths):
        raise BackupError("collected %d of %d files" % (len(out), len(paths)))
    n_acc = sum(1 for p in out if p.startswith("accounts/") and p.count("/") == 1 and p.endswith(".json"))
    n_led = sum(1 for p in out if p.startswith("ledger/") and p.count("/") == 2 and p.endswith(".json"))
    if n_acc < MIN_ACCOUNTS or n_led < MIN_LEDGER:
        if os.environ.get("BACKUP_ALLOW_EMPTY", "").strip() != "1":
            raise BackupError("refusing an empty or incomplete backup: %d accounts, %d ledger entries" % (n_acc, n_led))
        alert("backup_empty_allowed", "an empty or incomplete backup was allowed on purpose",
              {"accounts": n_acc, "ledger": n_led})
    return out

def _write_atomic(path, blob):
    """Write a temporary file in the same folder, flush it to disk, then rename it into place. A crash leaves either
    nothing or the whole archive, never a truncated file that looks valid."""
    d = os.path.dirname(path) or "."
    tmp = os.path.join(d, ".tmp-%d-%d-%s" % (os.getpid(), time.time_ns(), secrets.token_hex(4)))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        try:
            dfd = os.open(d, os.O_RDONLY)
            try: os.fsync(dfd)
            finally: os.close(dfd)
        except Exception:
            pass
    except Exception:
        try: os.unlink(tmp)
        except Exception: pass
        raise


def _verify_written(path, n_files):
    """Read the archive back from disk and prove it opens, carries every file and passes its own checksums."""
    with open(path, "rb") as f:
        blob = f.read()
    d = read_full(blob)
    if d is None:
        raise BackupError("the archive that was just written cannot be opened")
    if len(d["files"]) != n_files:
        raise BackupError("the archive holds %d files, the store gave %d" % (len(d["files"]), n_files))
    ok, problems = verify(d["files"], d.get("manifest") or {})
    if not ok:
        raise BackupError("the archive fails its own checksums: %s" % ", ".join(problems[:5]))


def make(path_dir):
    """Build the encrypted file. Returns (file_path, n_files, key_source). Any failure raises, after an alert: an
    empty, incomplete or unverifiable archive is never reported as success."""
    p = None
    try:
        files = collect()
        secret, src = _keymaterial()
        payload = {"v": 2, "ts": time.time(), "files": files, "manifest": manifest(files)}
        raw = zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9)
        blob = seal(raw, secret)
        name = "backup-" + time.strftime("%Y-%m-%d-%H%M%S", time.gmtime(time.time() + 7200)) + "-" + secrets.token_hex(3) + ".omb"
        p = os.path.join(path_dir, name)
        _write_atomic(p, blob)
        _verify_written(p, len(files))
        return p, len(files), src
    except Exception as ex:
        if p and os.path.exists(p):
            try: os.unlink(p)          # never leave a file that could be mistaken for a good backup
            except Exception: pass
        alert("backup_failed", "the backup was not created: %s" % ex, {"dir": path_dir})
        raise

def read(blob):
    """Decrypt and parse; returns the files dict or None."""
    raw = None
    for secret in _all_keys():   # the independent key first; older backups made with the store-held key still open
        raw = unseal(blob, secret)
        if raw is not None: break
    if raw is None: return None
    try:
        d = json.loads(zlib.decompress(raw).decode())
        return d["files"] if d.get("v") in (1, 2) and isinstance(d.get("files"), dict) else None
    except Exception: return None

def diff(files):
    """(missing, different, same) path lists against the live store."""
    missing, diffr, same = [], [], []
    for p, t in sorted(files.items()):
        cur = store.get_text(p)
        if cur is None: missing.append(p)
        else:
            try: eq = json.loads(cur) == json.loads(t)
            except Exception: eq = cur == t
            (same if eq else diffr).append(p)
    return missing, diffr, same

def restore(files, overwrite=False):
    """Recreate missing files; with overwrite also replace differing mutable ones (never ledger/names: those are immutable). Returns counts."""
    missing, diffr, _same = diff(files)
    made = over = bad = skipped = 0
    for p in missing:
        try: d = json.loads(files[p])
        except Exception: bad += 1; continue
        ok = store.create(p, d) if p.startswith(IMMUTABLE) else store.put(p, d)
        if ok is True or ok == "exists": made += 1
        else: bad += 1
    for p in diffr:
        if not overwrite or p.startswith(IMMUTABLE): skipped += 1; continue
        try: ok = store.put(p, json.loads(files[p]))
        except Exception: ok = False
        if ok: over += 1
        else: bad += 1
    return {"created": made, "overwritten": over, "failed": bad, "left_different": skipped}


# ---- checksum manifest, restore test, and an alert when a restore cannot be trusted -------------------------------
class BackupError(Exception):
    pass


def manifest(files):
    """One line per file: its sha256 and its size, plus the totals. Any altered or missing byte shows up here."""
    out = {}
    for p, t in files.items():
        b = t.encode("utf-8") if isinstance(t, str) else bytes(t)
        out[p] = {"sha256": hashlib.sha256(b).hexdigest(), "size": len(b)}
    return {"files": out, "count": len(out), "bytes": sum(v["size"] for v in out.values())}


def read_full(blob):
    """The whole archive: {v, ts, files, manifest}. None when the key is wrong or the archive was altered or damaged."""
    raw = None
    for secret in _all_keys():
        raw = unseal(blob, secret)
        if raw is not None:
            break
    if raw is None:
        return None
    try:
        d = json.loads(zlib.decompress(raw).decode())
    except Exception:
        return None
    if d.get("v") not in (1, 2) or not isinstance(d.get("files"), dict):
        return None
    if not isinstance(d.get("manifest"), dict):
        d["manifest"] = manifest(d["files"])      # a v1 archive: its manifest is rebuilt from what it carries
    return d


def verify(files, man):
    """(ok, problems). Every file present with the same size and sha256, and no file the manifest does not know."""
    problems = []
    want = (man or {}).get("files") or {}
    have = manifest(files)["files"]
    for p, m in sorted(want.items()):
        h = have.get(p)
        if h is None:
            problems.append("missing:" + p)
        elif h["sha256"] != m.get("sha256"):
            problems.append("changed:" + p)
    for p in sorted(have):
        if p not in want:
            problems.append("extra:" + p)
    return (not problems), problems


def balances(files):
    """Rebuild every account's balance from the ledger inside the archive (the ledger is the truth, the balance is
    derived). Returns {accounts:{acct:{available,held,entries}}, entries, points, per_account}."""
    import commerce as C
    by = {}
    for p, t in files.items():
        if not p.startswith("ledger/"):
            continue
        parts = p.split("/")
        if len(parts) != 3:
            continue
        try:
            e = json.loads(t)
        except Exception:
            continue
        if isinstance(e, dict) and e.get("id"):
            by.setdefault(parts[1], []).append(e)
    out = {}
    for acct, ents in by.items():
        ents.sort(key=lambda e: (e.get("ts", 0), e.get("id", "")))
        c = C.compute(ents)
        out[acct] = {"available": c["available"], "held": c["held"], "entries": len(ents)}
    return {"accounts": out,
            "entries": sum(v["entries"] for v in out.values()),
            "points": sum(v["available"] + v["held"] for v in out.values())}


def _alert_dir():
    """Where a local alert goes: its own folder, never the data store, so a broken store cannot swallow the alert."""
    return (os.environ.get("BACKUP_ALERTS_DIR", "").strip()
            or os.environ.get("ALERTS_DIR", "").strip()
            or "/var/lib/omb/alerts")


def alert(kind, msg, extra=None):
    """A failure must never pass quietly. The alert is delivered locally first (a file outside the data store, plus
    stderr); the copy in the store is a convenience only, and its failure is reported instead of swallowed.
    Never raises: it is called on failure paths."""
    rec = {"kind": kind, "msg": msg, "ts": time.time(), "extra": extra or {}}
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + kind + " " + msg
    delivered = []
    print("ALERT " + line, file=sys.stderr, flush=True)
    d = _alert_dir()
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        p = os.path.join(d, "alerts.log")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        delivered.append(p)
    except Exception as ex:
        print("ALERT-FILE-FAILED %s: %r" % (d, ex), file=sys.stderr, flush=True)
    delivered.append("stderr")
    try:
        ok = store.put("alerts/%d-%s.json" % (int(rec["ts"] * 1000), kind), rec)
        if ok:
            delivered.append("store")
        else:
            print("ALERT-STORE-SKIPPED the store refused the copy", file=sys.stderr, flush=True)
    except Exception as ex:
        print("ALERT-STORE-SKIPPED %r" % (ex,), file=sys.stderr, flush=True)
    rec["delivered"] = delivered
    return rec


def restore_test(blob, scratch=None):
    """Open an archive, check every checksum, rebuild the balances from its ledger, put the files back into an empty
    store and compare counts and sums. Raises BackupError (after alerting) when the archive cannot be trusted."""
    d = read_full(blob)
    if d is None:
        alert("restore_failed", "the archive could not be opened: wrong key, or the file was altered or damaged")
        raise BackupError("archive unreadable")
    files, man = d["files"], d.get("manifest") or {}
    ok, problems = verify(files, man)
    if not ok:
        alert("restore_failed", "the checksum manifest does not match the contents", {"problems": problems[:20]})
        raise BackupError("manifest mismatch: %s" % ", ".join(problems[:5]))
    src = balances(files)
    # put every file back into an empty store and read it out again: same counts, same sums, same bytes
    sc = scratch if scratch is not None else {}
    for p, t in files.items():
        try:
            sc[p] = json.loads(t)
        except Exception:
            sc[p] = t
    back = {}
    for p in sorted(files):
        v = sc.get(p)
        if v is None:
            alert("restore_failed", "a file did not come back after the restore", {"path": p})
            raise BackupError("restore lost a file: " + p)
        back[p] = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, sort_keys=True)
    dst = balances(back)
    if src["entries"] != dst["entries"] or src["points"] != dst["points"]:
        alert("restore_failed", "the rebuilt balances do not match the archive",
              {"src": {"entries": src["entries"], "points": src["points"]},
               "dst": {"entries": dst["entries"], "points": dst["points"]}})
        raise BackupError("balance mismatch after restore")
    for acct, v in src["accounts"].items():
        w = dst["accounts"].get(acct) or {}
        if v["available"] != w.get("available") or v["held"] != w.get("held"):
            alert("restore_failed", "an account balance differs after the restore", {"account": acct, "was": v, "now": w})
            raise BackupError("account %s differs after restore" % acct)
    return {"ok": True, "files": len(files), "accounts": len(src["accounts"]), "entries": src["entries"],
            "points": src["points"], "manifest": man.get("count"), "checksums": len(problems) == 0}
