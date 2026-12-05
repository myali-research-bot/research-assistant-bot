"""Sealing an archive with a real library, a versioned header, and a key id.

The hand-written scheme in this project (scrypt + an HMAC keystream) had no review behind it and no way to be changed
without breaking every archive. This module replaces it for writing, and keeps the old format readable for ever.

- Preferred: age (X25519) through pyrage. The age file format is designed for exactly this: a file that carries its own
  key agreement, no options that can be opened by mistake.
- Fallback: AES-256-GCM through cryptography, with HKDF-SHA256 for the key and the header as additional authenticated
  data, so the header cannot be changed without the ciphertext failing.
- Header: "OMB2" + a 4-byte length + JSON with the version, the algorithm, the key id, and the KDF/nonce parameters.
  A file that starts with anything else is refused by name, not guessed at.
- The key is never stored here. It is passed in, used, and forgotten. Only a registry of key ids and public halves is
  kept, so an archive made with a key we rotated away from can still be recognised and opened with that key.
"""
import os, json, struct, hashlib, secrets, time

MAGIC = b"OMB2"
LEGACY_MAGIC = b"OMB1"
VERSION = 2
ALG_AGE = "age-x25519"
ALG_AES = "aes-256-gcm"
ALGS = (ALG_AGE, ALG_AES)
KDF_INFO = b"omb-archive-v2"


class CryptoError(Exception):
    pass


def _libs():
    """What is actually importable on this host, checked, not assumed."""
    out = {"age": False, "aes": False}
    try:
        import pyrage  # noqa: F401
        out["age"] = True
    except Exception:
        pass
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: F401
        out["aes"] = True
    except Exception:
        pass
    return out


def available():
    return _libs()


def backend(preferred=None):
    """Which backend to write with: OMB_CRYPTO=age|aes-256-gcm forces one; auto prefers age and falls back to AES-GCM.
    Raises instead of silently picking something when the requested one is not importable."""
    want = (preferred or os.environ.get("OMB_CRYPTO", "").strip() or "auto").lower()
    libs = _libs()
    if want in ("auto", ""):
        if libs["age"]:
            return ALG_AGE
        if libs["aes"]:
            return ALG_AES
        raise CryptoError("no encryption library is available: install pyrage (age) or cryptography (AES-256-GCM)")
    if want in ("age", "age-x25519"):
        if not libs["age"]:
            raise CryptoError("OMB_CRYPTO asks for age, but pyrage is not installed")
        return ALG_AGE
    if want in ("aes", "aes-256-gcm"):
        if not libs["aes"]:
            raise CryptoError("OMB_CRYPTO asks for AES-256-GCM, but cryptography is not installed")
        return ALG_AES
    raise CryptoError("OMB_CRYPTO=%r is not a backend this code knows" % want)


# ---- key ids -----------------------------------------------------------------------------------------------------
def _hkdf(secret, salt, length=32):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=KDF_INFO).derive(secret.encode())


def _age_identity(secret):
    import pyrage
    return pyrage.x25519.Identity.from_str(secret.strip())


def age_public(secret):
    """The age recipient (public half) as its age string. Only the public half is ever recorded."""
    return str(_age_identity(secret).to_public())


def key_id(secret, alg=None):
    """A short, stable id for this key. Derived, never stored, and different for the two backends."""
    alg = alg or backend()
    if alg == ALG_AGE:
        return hashlib.sha256(age_public(secret).encode()).hexdigest()[:16]
    return hashlib.sha256(_hkdf(secret, b"omb-key-id", 32)).hexdigest()[:16]


# ---- sealing -----------------------------------------------------------------------------------------------------
def _hdr_bytes(hdr):
    return json.dumps(hdr, sort_keys=True, separators=(",", ":")).encode()


def seal(data, secret, alg=None):
    """The archive bytes: OMB2 header + payload sealed by the library."""
    alg = alg or backend()
    if not secret or not str(secret).strip():
        raise CryptoError("no key: refusing to seal an archive")
    if alg == ALG_AGE:
        import pyrage
        ident = _age_identity(secret)
        hdr = {"v": VERSION, "alg": ALG_AGE, "key_id": key_id(secret, ALG_AGE), "created": int(time.time())}
        payload = pyrage.encrypt(data, [ident.to_public()])
    elif alg == ALG_AES:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        hdr = {"v": VERSION, "alg": ALG_AES, "key_id": key_id(secret, ALG_AES),
               "kdf": {"name": "hkdf-sha256", "salt": salt.hex(), "info": KDF_INFO.decode()},
               "nonce": nonce.hex(), "created": int(time.time())}
        payload = AESGCM(_hkdf(secret, salt)).encrypt(nonce, data, _hdr_bytes(hdr))
    else:
        raise CryptoError("unknown backend: %r" % (alg,))
    hj = _hdr_bytes(hdr)
    return MAGIC + struct.pack(">I", len(hj)) + hj + payload


def header(blob):
    """The header of an archive, or {"error": ...}. Never guesses."""
    if not isinstance(blob, (bytes, bytearray)) or len(blob) < 8:
        return {"error": "not an archive"}
    if bytes(blob[:4]) == LEGACY_MAGIC:
        return {"v": 1, "alg": "omb1-hmac-keystream", "key_id": None}
    if bytes(blob[:4]) != MAGIC:
        return {"error": "not an archive: the first bytes are %r" % bytes(blob[:4])}
    n = struct.unpack(">I", bytes(blob[4:8]))[0]
    if n > 4096 or len(blob) < 8 + n:
        return {"error": "the header is damaged"}
    try:
        hdr = json.loads(bytes(blob[8:8 + n]).decode())
    except Exception:
        return {"error": "the header is not readable"}
    if hdr.get("v") != VERSION:
        return {"error": "unknown archive version %r (this code writes and reads %r)" % (hdr.get("v"), VERSION)}
    if hdr.get("alg") not in ALGS:
        return {"error": "unknown algorithm %r" % (hdr.get("alg"),)}
    return hdr


def describe(blob):
    h = header(blob)
    if h.get("error"):
        return h["error"]
    return "%s, version %s, key %s" % (h.get("alg"), h.get("v"), h.get("key_id") or "-")


def open_any(blob, secrets_list):
    """(plain bytes or None, header). Only the new format: the legacy path stays in backup.py, for ever."""
    h = header(blob)
    if h.get("error") or h.get("v") != VERSION:
        return None, h
    n = struct.unpack(">I", bytes(blob[4:8]))[0]
    payload = bytes(blob[8 + n:])
    if h["alg"] == ALG_AGE:
        try:
            import pyrage
        except Exception:
            return None, h
        for s in secrets_list or []:
            try:
                ident = _age_identity(s)
            except Exception:
                continue
            if key_id(s, ALG_AGE) != h.get("key_id"):
                continue
            try:
                return pyrage.decrypt(payload, [ident]), h
            except Exception:
                return None, h
        return None, h
    if h["alg"] == ALG_AES:
        try:
            from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        except Exception:
            return None, h
        try:
            salt = bytes.fromhex((h.get("kdf") or {}).get("salt") or "")
            nonce = bytes.fromhex(h.get("nonce") or "")
        except Exception:
            return None, h
        for s in secrets_list or []:
            if key_id(s, ALG_AES) != h.get("key_id"):
                continue
            try:
                return AESGCM(_hkdf(s, salt)).decrypt(nonce, payload, _hdr_bytes(h)), h
            except Exception:
                return None, h
        return None, h
    return None, h


# ---- the key registry: ids and public halves only -----------------------------------------------------------------
def keys_dir():
    """Where the key registry lives: BACKUP_KEYS_DIR, else next to the receipts. Never a folder in the code tree: with
    neither set there is no registry, and the caller is told so instead of writing somewhere it should not."""
    d = os.environ.get("BACKUP_KEYS_DIR", "").strip()
    if d:
        return d
    r = os.environ.get("RECEIPTS_DIR", "").strip()
    if r:
        return os.path.join(r, "enc-keys")
    return None


def register(secret, alg=None, created=None):
    """Record that this key exists: id, algorithm, public half (age only), when it was first seen. No secret, ever."""
    alg = alg or backend()
    kid = key_id(secret, alg)
    d = keys_dir()
    if not d:
        raise CryptoError("no key registry: set BACKUP_KEYS_DIR (or RECEIPTS_DIR) before registering a key")
    os.makedirs(d, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except Exception:
        pass
    p = os.path.join(d, kid + ".json")
    if os.path.exists(p):
        return json.loads(open(p, encoding="utf-8").read())
    rec = {"key_id": kid, "alg": alg, "created": created or int(time.time()), "retired": False}
    if alg == ALG_AGE:
        rec["public"] = age_public(secret)
    tmp = p + ".tmp-%d" % os.getpid()
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True, ensure_ascii=False))
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)
    return rec


def entries():
    d = keys_dir()
    if not d or not os.path.isdir(d):
        return []
    out = []
    for f in sorted(os.listdir(d)):
        if f.endswith(".json"):
            try:
                out.append(json.loads(open(os.path.join(d, f), encoding="utf-8").read()))
            except Exception:
                out.append({"key_id": f[:-5], "error": "unreadable entry"})
    return out


def in_use(archives_dir):
    """Which key ids the archives in a folder actually need. A key that is still needed is never removed."""
    need = {}
    if not os.path.isdir(archives_dir):
        return need
    for f in sorted(os.listdir(archives_dir)):
        if not f.endswith(".omb"):
            continue
        try:
            with open(os.path.join(archives_dir, f), "rb") as fh:
                h = header(fh.read(4096))
        except Exception:
            continue
        if h.get("key_id"):
            need.setdefault(h["key_id"], []).append(f)
    return need


def retire(kid, archives_dir=None):
    """Mark a key as retired (still readable, not used for new archives). Refused while an archive still needs it."""
    d = keys_dir()
    if not d:
        raise CryptoError("no key registry: set BACKUP_KEYS_DIR (or RECEIPTS_DIR)")
    if archives_dir:
        need = in_use(archives_dir)
        if kid in need:
            raise CryptoError("key %s is still used by %d archive(s): %s"
                              % (kid, len(need[kid]), ", ".join(need[kid][:3])))
    p = os.path.join(d, kid + ".json")
    if not os.path.exists(p):
        raise CryptoError("no such key: " + kid)
    rec = json.loads(open(p, encoding="utf-8").read())
    rec["retired"] = True
    fd = os.open(p, os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True, ensure_ascii=False))
        f.flush(); os.fsync(f.fileno())
    return rec
