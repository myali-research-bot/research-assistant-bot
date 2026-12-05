"""Signed receipt chain and an outside anchor: proof that an archive is the one we made, from outside the archive.

The problem this solves: a checksum manifest inside the archive, and a receipt file next to it, both travel with the
archive. Anyone who can replace the archive can replace its proof too. So the proof has to be a chain that is signed
with a key that is NOT on the device and NOT in the store, and the head of that chain has to be published somewhere
outside the device and compared on every restore.

What a receipt holds: the archive's name, its sha256 and size, the time, a sequence number, the hash of the receipt
before it, the id of the signing key, and a signature over all of that. The chain is one JSON line per receipt, written
outside the archive and outside the data store.

What is deliberately NOT here: the private key. It is read at run time from a file the owner keeps outside the device
and outside the repository (SIGN_KEY_PATH), used for one signature, and never written anywhere by this module. Only
public keys are kept, in a small registry (SIGN_KEYS_DIR) so an old receipt can still be checked after rotation.

The outside channel is a placeholder in this phase: one line per publication, appended to ANCHOR_OUTBOX, standing in for
the email line the owner will get later. It is a real interface with a real comparison; only the transport is not wired
yet, and that is stated here instead of being pretended.
"""
import os, json, time, hashlib, secrets

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    CRYPTO_OK = True
except Exception:                      # pragma: no cover - the dependency is documented in STORAGE.md
    CRYPTO_OK = False
    InvalidSignature = Exception

GENESIS = "0" * 64
CHAIN_NAME = "chain.jsonl"
CHANNEL = "placeholder-outbox"


class ReceiptError(Exception):
    pass


# ---- keys: private key is read, never written; only public keys are kept ------------------------------------------
def key_path():
    return (os.environ.get("SIGN_KEY_PATH", "").strip() or "")


def _read_private():
    """The owner's signing key, read at run time. Returns (Ed25519PrivateKey, key_id) or (None, None) when absent.
    Accepted forms: a PEM file, or a file holding the 32-byte seed as hex or base64. Never stored, never logged."""
    p = key_path()
    inline = os.environ.get("SIGN_KEY", "").strip()
    raw = None
    if p:
        with open(p, "rb") as f:
            raw = f.read().strip()
    elif inline:
        raw = inline.encode()
    else:
        return None, None
    if not CRYPTO_OK:
        raise ReceiptError("the signing library is not available")
    if raw.startswith(b"-----BEGIN"):
        from cryptography.hazmat.primitives import serialization
        k = serialization.load_pem_private_key(raw, password=None)
    else:
        seed = _decode_seed(raw)
        k = Ed25519PrivateKey.from_private_bytes(seed)
    return k, key_id(_public_raw(k))


def _decode_seed(raw):
    try:
        if len(raw) == 64:
            return bytes.fromhex(raw.decode())
    except Exception:
        pass
    import base64
    try:
        b = base64.b64decode(raw, validate=True)
        if len(b) == 32:
            return b
    except Exception:
        pass
    raise ReceiptError("the signing key file is neither a PEM key nor a 32-byte seed in hex or base64")


def _public_raw(k):
    from cryptography.hazmat.primitives import serialization
    return k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def key_id(pub_raw):
    return hashlib.sha256(pub_raw).hexdigest()[:16]


def keys_dir(chain_dir=None):
    """A chain folder keeps its own key registry next to it, so a copy of a chain can be checked on its own.
    Without a chain folder the registry is SIGN_KEYS_DIR, else <receipts>/keys."""
    if chain_dir:
        return os.path.join(chain_dir, "keys")
    d = os.environ.get("SIGN_KEYS_DIR", "").strip()
    if d:
        return d
    return os.path.join(receipts_dir(), "keys")


def register_public(key_id_, pub_raw, chain_dir=None):
    """Only public keys are kept, so an old receipt stays checkable after a rotation. 0644: a public key is not a secret."""
    d = keys_dir(chain_dir)
    os.makedirs(d, mode=0o755, exist_ok=True)
    p = os.path.join(d, key_id_ + ".pub")
    if os.path.exists(p):
        return p
    tmp = p + ".tmp-%d" % os.getpid()
    with open(tmp, "w", encoding="ascii") as f:
        f.write(pub_raw.hex())
        f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)
    return p


def public_key(key_id_, chain_dir=None):
    p = os.path.join(keys_dir(chain_dir), key_id_ + ".pub")
    if not os.path.exists(p):
        return None
    try:
        raw = bytes.fromhex(open(p, encoding="ascii").read().strip())
    except Exception:
        return None
    if len(raw) != 32:
        return None
    return Ed25519PublicKey.from_public_bytes(raw)


# ---- the chain ---------------------------------------------------------------------------------------------------
def receipts_dir(default=None):
    d = os.environ.get("RECEIPTS_DIR", "").strip()
    if d:
        return d
    if default:
        return default
    raise ReceiptError("no receipts directory: set RECEIPTS_DIR")


def chain_path(chain_dir=None):
    return os.path.join(chain_dir or receipts_dir(), CHAIN_NAME)


def _canon(rec):
    return json.dumps({k: v for k, v in rec.items() if k != "sig"}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode()


def receipt_hash(rec):
    return hashlib.sha256(json.dumps(rec, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def load_chain(chain_dir=None):
    """Every receipt, in order. Raises when a line is unreadable or the sequence is not exactly 1..N."""
    p = chain_path(chain_dir)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                raise ReceiptError("receipt line %d is not readable" % n)
            if rec.get("seq") != len(out) + 1:
                raise ReceiptError("receipt line %d has sequence %r, expected %d" % (n, rec.get("seq"), len(out) + 1))
            out.append(rec)
    return out


def head(chain_dir=None):
    c = load_chain(chain_dir)
    return (c[-1]["seq"], receipt_hash(c[-1])) if c else (0, GENESIS)


def active_key_id(chain):
    """Which key is allowed to sign the next receipt. A new key only becomes active through a rotation record signed by
    the key that was active before it: registering a public key never authorises it on its own."""
    if not chain:
        return None
    last = chain[-1]
    return last.get("new_key_id") if last.get("kind") == "rotate" else last.get("key_id")


def record(archive_path, chain_dir=None, publish=True, extra=None):
    """Append a signed receipt for this archive and publish the new head.
    Returns the receipt, or None when there is no signing key (the archive is then unverified, and the caller says so).
    `extra` adds fields that are signed with the rest of the receipt, such as the binding of a re-encrypted archive to
    the file it came from. A field that would overwrite one the receipt owns is refused, so a caller cannot rewrite what
    the receipt says about the archive itself."""
    k, kid = _read_private()
    if k is None:
        return None
    if not CRYPTO_OK:
        raise ReceiptError("the signing library is not available")
    d = chain_dir or receipts_dir(os.path.dirname(os.path.abspath(archive_path)))
    os.makedirs(d, mode=0o700, exist_ok=True)
    with open(archive_path, "rb") as f:
        blob = f.read()
    chain = load_chain(d)
    act = active_key_id(chain)
    if act is not None and act != kid:
        raise ReceiptError("this is not the active signing key (%s is): rotate first" % act)
    register_public(kid, _public_raw(k), d)      # only after the key is known to be the authorised one
    seq, prev = head(d)
    rec = {"v": 1, "kind": "receipt", "seq": seq + 1, "archive": os.path.basename(archive_path),
           "sha256": hashlib.sha256(blob).hexdigest(), "size": len(blob), "ts": time.time(),
           "prev": prev, "key_id": kid}
    for f, val in (extra or {}).items():
        if f in rec or f == "sig":
            raise ReceiptError("a receipt field cannot be overwritten: %s" % f)
        rec[f] = val
    rec["sig"] = k.sign(_canon(rec)).hex()
    p = chain_path(d)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")
        f.flush(); os.fsync(f.fileno())
    rec["published"] = publish_head(rec["seq"], receipt_hash(rec), d, kid) if publish else False
    return rec


def rotate(new_key_path, chain_dir=None):
    """Authorise a new signing key: a record signed by the CURRENT active key, naming the new one. The new key's public
    half goes into the registry; its private half is never read here beyond deriving the public half, and never written.
    Returns the rotation record."""
    d = chain_dir or receipts_dir()
    k, kid = _read_private()
    if k is None:
        raise ReceiptError("no signing key: a rotation has to be signed by the current active key")
    chain = load_chain(d)
    act = active_key_id(chain)
    if act is not None and act != kid:
        raise ReceiptError("a rotation has to be signed by the active key (%s), not by %s" % (act, kid))
    old_path, old_env = key_path(), os.environ.get("SIGN_KEY_PATH")
    os.environ["SIGN_KEY_PATH"] = new_key_path
    try:
        nk, nkid = _read_private()
    finally:
        if old_env is None:
            os.environ.pop("SIGN_KEY_PATH", None)
        else:
            os.environ["SIGN_KEY_PATH"] = old_env
    if nk is None:
        raise ReceiptError("the new key file could not be read")
    register_public(nkid, _public_raw(nk), d)
    seq, prev = head(d)
    rec = {"v": 1, "kind": "rotate", "seq": seq + 1, "new_key_id": nkid, "ts": time.time(),
           "prev": prev, "key_id": kid}
    rec["sig"] = k.sign(_canon(rec)).hex()
    p = chain_path(d)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True, ensure_ascii=False) + "\n")
        f.flush(); os.fsync(f.fileno())
    rec["published"] = publish_head(rec["seq"], receipt_hash(rec), d, nkid)
    return rec


# ---- the outside anchor (placeholder transport, real comparison) --------------------------------------------------
def anchor_outbox():
    return os.environ.get("ANCHOR_OUTBOX", "").strip()


def publish_head(seq, h, chain_dir=None, key_id_=None):
    """One line per publication, outside the device in a real deployment. Returns True only when it was written."""
    p = anchor_outbox()
    if not p:
        return False
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        line = json.dumps({"v": 1, "seq": seq, "hash": h, "key_id": key_id_, "ts": time.time(), "channel": CHANNEL},
                          sort_keys=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as f:
            f.write(line + "\n")
            f.flush(); os.fsync(f.fileno())
        return True
    except Exception:
        return False


def published_head():
    """The last head the channel published, or None when nothing was ever published."""
    p = anchor_outbox()
    if not p or not os.path.exists(p):
        return None
    last = None
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if isinstance(rec.get("seq"), int) and isinstance(rec.get("hash"), str):
                last = rec
    return last


# ---- checking a chain and an archive -----------------------------------------------------------------------------
def check_chain(chain_dir=None):
    """(ok, problems). Every receipt signed by a known key, sequence 1..N, and each prev pointing at the one before."""
    problems = []
    if not CRYPTO_OK:
        return False, ["the signing library is not available"]
    try:
        c = load_chain(chain_dir)
    except ReceiptError as ex:
        return False, [str(ex)]
    prev = GENESIS
    active = None
    for i, rec in enumerate(c, 1):
        if rec.get("prev") != prev:
            problems.append("chain broken before seq %d" % i)
        kind = rec.get("kind") or "receipt"
        signer = rec.get("key_id") or ""
        if active is not None and signer != active:
            problems.append("seq %d is signed by %s, which was never authorised (the active key is %s)"
                            % (i, signer, active))
        if not isinstance(rec.get("sig"), str) or len(rec["sig"]) != 128:
            problems.append("seq %d has no usable signature" % i)
        else:
            pk = public_key(signer, chain_dir)
            if pk is None:
                problems.append("seq %d is signed by a key we do not know: %s" % (i, signer))
            else:
                try:
                    pk.verify(bytes.fromhex(rec["sig"]), _canon(rec))
                except InvalidSignature:
                    problems.append("seq %d signature does not match its content" % i)
                except Exception:
                    problems.append("seq %d signature could not be checked" % i)
        if kind == "rotate":
            nk = rec.get("new_key_id")
            if not nk:
                problems.append("seq %d rotates to no key" % i)
            elif public_key(nk, chain_dir) is None:
                problems.append("seq %d rotates to a key we do not know: %s" % (i, nk))
            active = nk
        elif kind == "receipt":
            if active is None:
                active = signer
        else:
            problems.append("seq %d has an unknown kind: %r" % (i, kind))
        prev = receipt_hash(rec)
    return (not problems), problems


def verify_archive(archive_path, chain_dir=None, published=None):
    """{status, ok, reason, seq}. status is verified_latest, verified_older, or unverified.
    An archive is only trusted when its own bytes match a signed receipt in an unbroken chain whose head is the head
    the outside channel published."""
    res = {"status": "unverified", "ok": False, "reason": "", "seq": None}
    if not os.path.exists(archive_path):
        res["reason"] = "archive not found"
        return res
    ok, problems = check_chain(chain_dir)
    if not ok:
        res["reason"] = "chain not trusted: " + "; ".join(problems[:3])
        return res
    try:
        c = load_chain(chain_dir)
    except ReceiptError as ex:
        res["reason"] = str(ex)
        return res
    if not c:
        res["reason"] = "no receipts: nothing vouches for this archive"
        return res
    with open(archive_path, "rb") as f:
        blob = f.read()
    h = hashlib.sha256(blob).hexdigest()
    name = os.path.basename(archive_path)
    match = [r for r in c if r.get("sha256") == h and r.get("archive") == name]
    if not match:
        same_name = [r for r in c if r.get("archive") == name]
        res["reason"] = ("the archive does not match the receipt for its name" if same_name
                         else "no receipt names this archive")
        return res
    rec = match[-1]
    res["seq"] = rec["seq"]
    res["key_id"] = rec.get("key_id")
    pub = published if published is not None else published_head()
    if pub is None:
        res["reason"] = "nothing was ever published by the outside channel"
        return res
    if pub.get("seq") != c[-1]["seq"] or pub.get("hash") != receipt_hash(c[-1]):
        res["reason"] = ("the chain head (seq %s) is not the head the outside channel published (seq %s)"
                         % (c[-1]["seq"], pub.get("seq")))
        return res
    if pub.get("key_id") and pub.get("key_id") != active_key_id(c):
        res["reason"] = ("the published head names key %s, the chain is on key %s"
                         % (pub.get("key_id"), active_key_id(c)))
        return res
    if rec.get("source_verified") is False:
        res["reason"] = ("re-encrypted from a source that was not verified: this archive carries its source's doubt, "
                         "not a proof of it")
        return res
    if rec["seq"] != c[-1]["seq"]:
        res["status"] = "verified_older"
        res["reason"] = "this archive is seq %d, the chain has moved to seq %d" % (rec["seq"], c[-1]["seq"])
        return res
    res["status"] = "verified_latest"
    res["ok"] = True
    res["reason"] = "signed by key %s, chained to the published head" % rec.get("key_id")
    return res


# ---- owner commands ----------------------------------------------------------------------------------------------
def _newkey(out_path):
    """Create a signing key file the OWNER keeps outside the device. Refuses to write inside the repository or store."""
    if not CRYPTO_OK:
        raise ReceiptError("the signing library is not available")
    ap = os.path.abspath(out_path)
    here = os.path.dirname(os.path.abspath(__file__))
    if ap.startswith(here + os.sep) or os.path.exists(os.path.join(os.path.dirname(ap), ".git")):
        raise ReceiptError("refusing to write a signing key inside the repository: keep it outside the device")
    if os.path.exists(ap):
        raise ReceiptError("refusing to overwrite an existing key file")
    k = Ed25519PrivateKey.generate()
    from cryptography.hazmat.primitives import serialization
    pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                          serialization.NoEncryption())
    fd = os.open(ap, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(pem)
        f.flush(); os.fsync(f.fileno())
    print(json.dumps({"key_id": key_id(_public_raw(k)), "path": ap, "mode": "0600"}))
    return 0


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "newkey" and len(sys.argv) > 2:
        sys.exit(_newkey(sys.argv[2]))
    elif cmd == "head":
        print(json.dumps({"seq": head()[0], "hash": head()[1]}))
    elif cmd == "verify" and len(sys.argv) > 2:
        print(json.dumps(verify_archive(sys.argv[2]), ensure_ascii=False))
        sys.exit(0 if verify_archive(sys.argv[2])["ok"] else 1)
    else:
        print("usage: backup_receipts.py newkey <path outside the repo> | head | verify <archive>")
        sys.exit(2)
