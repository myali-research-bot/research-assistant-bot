"""Daily encrypted backup of the money data (ledger, accounts, names, payments, roles, history, config) sent to the owner on Telegram,
and an owner-only restore. Standard library only: scrypt key, encrypt-then-MAC (HMAC-SHA256 counter keystream), zlib.
Restore never overwrites silently: it first reports what is missing / different, and by default only recreates missing files."""
import os, io, json, time, zlib, hmac, hashlib, secrets, traceback
import store

MAGIC = b"OMB1"
PREFIXES = ("ledger/", "accounts/", "accounts_revoked/", "names/", "pay/", "roles/", "hist/", "config/", "codes_used/", "refs/",
            "crm/", "shots/", "started/")   # customer records, receipt fingerprints and paid-start claims belong in the daily backup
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

def collect():
    """{path: text} of everything worth restoring. Raises when any listed file cannot be read (no half backups)."""
    paths = [p for p in store.walk() if wanted(p) and p != "backup_key.json"]
    out = {}
    for p in paths:
        t = store.get_text(p)
        if t is None: raise RuntimeError("unreadable: " + p)
        out[p] = t
    return out

def make(path_dir):
    """Build the encrypted file. Returns (file_path, n_files, key_source)."""
    files = collect()
    secret, src = _keymaterial()
    raw = zlib.compress(json.dumps({"v": 1, "ts": time.time(), "files": files}, ensure_ascii=False).encode(), 9)
    blob = seal(raw, secret)
    name = "backup-" + time.strftime("%Y-%m-%d-%H%M", time.gmtime(time.time() + 7200)) + ".omb"
    p = os.path.join(path_dir, name)
    with open(p, "wb") as f: f.write(blob)
    return p, len(files), src

def read(blob):
    """Decrypt and parse; returns the files dict or None."""
    raw = None
    for secret in _all_keys():   # the independent key first; older backups made with the store-held key still open
        raw = unseal(blob, secret)
        if raw is not None: break
    if raw is None: return None
    try:
        d = json.loads(zlib.decompress(raw).decode())
        return d["files"] if d.get("v") == 1 and isinstance(d.get("files"), dict) else None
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
