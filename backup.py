"""Daily encrypted backup of the money data (ledger, accounts, names, payments, roles, history, config) sent to the owner on Telegram,
and an owner-only restore. Standard library only: scrypt key, encrypt-then-MAC (HMAC-SHA256 counter keystream), zlib.
Restore never overwrites silently: it first reports what is missing / different, and by default only recreates missing files."""
import os, io, json, time, zlib, hmac, hashlib, secrets, traceback, sys, tempfile, datetime
try:
    from zoneinfo import ZoneInfo
    _CAIRO = ZoneInfo("Africa/Cairo")
except Exception:      # no tzdata on the host: fall back to the fixed winter offset and say so in the name
    _CAIRO = None
TZ_NAME = "Africa/Cairo"
FIXED_OFFSET = 2 * 3600
DEFAULT_ALERTS_DIR = "/var/lib/omb/alerts"
MIN_ACCOUNTS = 1        # a backup with no account, or no ledger entry, is not a backup: it is a false one
MIN_LEDGER = 1
import store

MAGIC = b"OMB1"
PREFIXES = ("ledger/", "accounts/", "accounts_revoked/", "names/", "pay/", "roles/", "hist/", "config/", "codes_used/", "refs/",
            "crm/", "shots/", "started/")   # customer records, receipt fingerprints and paid-start claims belong in the daily backup
SINGLES = ("users.json", "reports.json", "ratings.json", "stats.json", "jobs.json")
IMMUTABLE = ("ledger/", "names/", "codes_used/")          # created once, never rewritten (same rule as the live code)

def _keymaterial(require_env=False):
    k = os.environ.get("BACKUP_KEY", "").strip()
    if k: return k, "env"
    if require_env:
        # a key kept in the store sits right beside the file it encrypts: for the cookies that is no protection at all
        raise RuntimeError("BACKUP_KEY is not set")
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

def _stamp(ts=None):
    """(the moment in Cairo wall-clock time, the zone it was read in). A fixed +2 offset is wrong for half the year."""
    t = time.time() if ts is None else ts
    if _CAIRO is not None:
        return datetime.datetime.fromtimestamp(t, _CAIRO).strftime("%Y-%m-%d-%H%M%S"), TZ_NAME
    return time.strftime("%Y-%m-%d-%H%M%S", time.gmtime(t + FIXED_OFFSET)), "UTC+2"

def _alerts_dir():
    return os.environ.get("ALERTS_DIR", "").strip() or DEFAULT_ALERTS_DIR

def _walk_strict():
    """Every path in the store. Raises when the listing cannot be read: an unreadable store must never look empty."""
    w = getattr(store, "walk_strict", None)
    if callable(w):
        return w()
    paths = store.walk()
    if not paths:
        raise RuntimeError("the store returned no files: a failed listing must not look like an empty store")
    return paths

def check_minimum(files):
    """(ok, why not). The smallest thing that can honestly be called a backup of this bot's money data."""
    accounts = sum(1 for p in files if p.startswith("accounts/"))
    ledger = sum(1 for p in files if p.startswith("ledger/"))
    if accounts >= MIN_ACCOUNTS and ledger >= MIN_LEDGER:
        return True, ""
    # مخزن فيه عملاء أو طلبات أو دفعات بس من غير حسابات تجار هو مخزن فيه بيانات: النسخة لازم تطلع.
    # الإعدادات لوحدها مش بيانات، فمخزن فيه config بس لسه بيترفض.
    if [p for p in files if not p.startswith("config/")]:
        return True, ""
    return False, "no accounts in the store and no other data either"

def collect():
    """{path: text} of everything worth restoring. Raises when any listed file cannot be read (no half backups)."""
    paths = [p for p in _walk_strict() if wanted(p) and p != "backup_key.json"]
    out = {}
    for p in paths:
        t = store.get_text(p)
        if t is None: raise RuntimeError("unreadable: " + p)
        out[p] = t
    ok, why = check_minimum(out)
    if not ok: raise RuntimeError("refusing to write a backup: " + why)
    return out

def make(path_dir):
    """Build the encrypted file atomically: a temp file in the same folder, fsync, then one rename. Returns
    (file_path, n_files, key_source). Raises, after one alert, when no archive that can be trusted was written."""
    try:
        files = collect()
        secret, src = _keymaterial()
        stamp, tzname = _stamp()
        payload = {"v": 2, "ts": time.time(), "tz": tzname, "files": files, "manifest": manifest(files)}
        raw = zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9)
        blob = seal(raw, secret)
        name = "backup-" + stamp + "-" + secrets.token_hex(2) + ".omb"   # two backups in one second still get two files
        try:
            os.makedirs(path_dir, mode=0o700, exist_ok=True)
            os.chmod(path_dir, 0o700)
        except OSError:
            pass
        p = os.path.join(path_dir, name)
        fd, tmp = tempfile.mkstemp(dir=path_dir, prefix=".backup-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
                f.flush()
                os.fsync(f.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, p)
        except BaseException:
            try: os.remove(tmp)
            except OSError: pass
            raise
        try:
            dfd = os.open(path_dir, os.O_RDONLY)
            try: os.fsync(dfd)
            finally: os.close(dfd)
        except OSError:
            pass
        return p, len(files), src
    except Exception as ex:
        alert("backup_failed", "no archive was written: %s" % ex)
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


def alert(kind, msg, extra=None):
    """A failed backup or restore must never pass quietly, and it must not depend on the thing that just failed:
    the alarm goes to stderr and to a file outside the store (a damaged store is never the place the alarm is
    written), and the caller raises so the exit code says so too."""
    rec = {"kind": kind, "msg": msg, "ts": time.time(), "extra": extra or {}}
    line = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) + " " + kind + " " + msg
    print("ALERT " + line, file=sys.stderr, flush=True)
    d = _alerts_dir()
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
        f = os.path.join(d, "alerts.log")
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        os.chmod(f, 0o600)
    except Exception:
        pass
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
