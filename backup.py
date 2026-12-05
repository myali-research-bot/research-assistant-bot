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


MIN_ACCOUNTS = 1          # a backup with no account and no ledger entry is not a backup: refuse it, loudly
MIN_LEDGER = 1


# The policy is an explicit allow-list. Anything else in the store is either a declared exclusion or an unknown path,
# and an unknown path stops the backup instead of being copied silently or dropped silently.
POLICY_FOLDERS = ("accounts", "accounts_revoked", "ledger", "names", "config", "pay", "roles", "usage", "hist",
                  "pending", "reg", "refs", "codes_used", "jobs")
POLICY_SINGLES = ("users.json", "reports.json", "ratings.json", "stats.json", "jobs.json")
EXCLUDED = ("backup_key.json",)            # never inside an archive
EXCLUDED_PREFIXES = ("alerts/",)           # the alert channel keeps its own files


def policy(path):
    """'in' = back it up, 'out' = declared exclusion, 'unknown' = nobody decided, so stop and ask a human."""
    if path in EXCLUDED or any(path.startswith(x) for x in EXCLUDED_PREFIXES):
        return "out"
    if path in POLICY_SINGLES:
        return "in"
    head = path.split("/")[0]
    if "/" in path and head in POLICY_FOLDERS and path.endswith(".json"):
        return "in"
    return "unknown"


def wanted(p):
    """Kept for older callers: true only for a path the policy says goes into an archive. The policy is the one
    definition of that; this never decides anything on its own."""
    return policy(p) == "in"

def collect():
    """({path: text}, snapshot) for everything worth restoring, taken from ONE instant of the store.
    Raises when the snapshot fails, when the store holds a path the policy does not know, or when the result is empty
    or incomplete: no half backups, no empty ones, and no silent drops."""
    snap = store.snapshot()                # one transaction on the database backend; raises on any failure
    files = snap.get("files") or {}
    out, skipped, unknown = {}, [], []
    for p, t in files.items():
        k = policy(p)
        if k == "in":
            out[p] = t
        elif k == "out":
            skipped.append(p)
        else:
            unknown.append(p)
    if unknown:
        alert("backup_policy", "the store holds paths the backup policy does not know: refusing to guess",
              {"count": len(unknown), "paths": sorted(unknown)[:20]})
        raise BackupError("unknown paths in the store: %s" % ", ".join(sorted(unknown)[:5]))
    n_acc = sum(1 for p in out if p.startswith("accounts/") and p.count("/") == 1 and p.endswith(".json"))
    n_led = sum(1 for p in out if p.startswith("ledger/") and p.count("/") == 2 and p.endswith(".json"))
    if n_acc < MIN_ACCOUNTS or n_led < MIN_LEDGER:
        raise BackupError("refusing an empty or incomplete backup: %d accounts, %d ledger entries" % (n_acc, n_led))
    return out, {"atomic": bool(snap.get("atomic")), "backend": snap.get("backend"), "at": snap.get("at"),
                 "seen": len(files), "skipped": len(skipped)}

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
        files, snap = collect()
        if not snap["atomic"]:
            alert("backup_not_snapshot", "this store cannot give a single-instant snapshot: the archive may mix moments",
                  {"backend": snap["backend"]})
        secret, src = _keymaterial()
        payload = {"v": 2, "ts": time.time(), "files": files, "manifest": manifest(files), "snapshot": snap}
        raw = zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9)
        blob = seal(raw, secret)
        name = "backup-" + time.strftime("%Y-%m-%d-%H%M%S", time.gmtime(time.time() + 7200)) + "-" + secrets.token_hex(3) + ".omb"
        p = os.path.join(path_dir, name)
        _write_atomic(p, blob)
        _verify_written(p, len(files))
        _record_receipt(p, name)
        return p, len(files), src
    except Exception as ex:
        if p and os.path.exists(p):
            try: os.unlink(p)          # never leave a file that could be mistaken for a good backup
            except Exception: pass
        alert("backup_failed", "the backup was not created: %s" % ex, {"dir": path_dir})
        raise

def _record_receipt(path, name):
    """Sign a receipt for the archive just written and publish the new chain head. A receipt that cannot be written, or a
    head that cannot be published, never fails the backup: it makes the archive UNVERIFIED, loudly. Silence is the only
    thing that is not allowed here."""
    try:
        import backup_receipts as R
        rec = R.record(path)
        if rec is None:
            alert("backup_unverified", "no signing key was supplied: this archive is not vouched for by a receipt",
                  {"archive": name})
        elif not rec.get("published"):
            alert("backup_anchor_failed",
                  "the chain head could not be published outside the device: the archive stays unverified",
                  {"archive": name, "seq": rec.get("seq")})
    except Exception as ex:
        alert("backup_unverified", "the receipt for this archive could not be written: %s" % ex, {"archive": name})


def verify_archive(path, chain_dir=None):
    """{status, ok, reason, seq}: verified_latest, verified_older or unverified, from the signed chain and the
    published head, both of which live outside the archive."""
    import backup_receipts as R
    return R.verify_archive(path, chain_dir)


def restore_checked(path, scratch=None):
    """A restore that first proves the archive is the one we made and the newest one, then runs the whole restore test.
    An unverified or older archive is refused unless the owner allows that case explicitly, and either way it alerts."""
    v = verify_archive(path)
    if v["status"] != "verified_latest":
        allow = (os.environ.get("ALLOW_UNVERIFIED_RESTORE", "").strip() == "1" if v["status"] == "unverified"
                 else os.environ.get("ALLOW_OLDER_RESTORE", "").strip() == "1")
        if not allow:
            alert("restore_refused", "refusing to restore: %s" % v["reason"],
                  {"status": v["status"], "seq": v.get("seq")})
            raise BackupError("archive not trusted: " + v["reason"])
        alert("restore_untrusted_allowed", "restoring an archive that is not the trusted latest: %s" % v["reason"],
              {"status": v["status"], "seq": v.get("seq")})
    with open(path, "rb") as f:
        blob = f.read()
    rep = restore_test(blob, scratch)
    rep["verification"] = v
    return rep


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
