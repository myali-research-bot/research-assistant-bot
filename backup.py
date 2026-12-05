"""Daily encrypted backup of the money data (ledger, accounts, names, payments, roles, history, config) sent to the owner on Telegram,
and an owner-only restore. Standard library only: scrypt key, encrypt-then-MAC (HMAC-SHA256 counter keystream), zlib.
Restore never overwrites silently: it first reports what is missing / different, and by default only recreates missing files."""
import os, io, json, re, sys, threading, time, zlib, hmac, hashlib, secrets, traceback
import store

MAGIC = b"OMB1"                 # the old format: read for ever, never written again
PREFIXES = ("ledger/", "accounts/", "accounts_revoked/", "names/", "pay/", "roles/", "hist/", "config/", "codes_used/", "refs/")
SINGLES = ("users.json", "reports.json", "ratings.json", "stats.json", "jobs.json")
IMMUTABLE = ("ledger/", "names/", "codes_used/")
_RESTORE_LOCK = threading.Lock()   # one restore at a time: a second one is refused, never run beside the first          # created once, never rewritten (same rule as the live code)

import backup_crypto


def seal(data, secret):
    """Seal with the library (age, or AES-256-GCM), behind a versioned header that names the algorithm and the key id."""
    return backup_crypto.seal(data, secret)


def unseal(blob, secret):
    """Plain bytes from a NEW-format archive, or None. The old format is opened by _legacy_unseal only."""
    raw, _h = backup_crypto.open_any(blob, [secret])
    return raw


def _legacy_unseal(blob, secret):
    """The old hand-built scheme (scrypt + HMAC keystream). Read-only, kept for ever so no archive becomes unreadable."""
    if len(blob) < 4 + 16 + 16 + 32 or blob[:4] != MAGIC:
        return None
    salt, nonce, ct, tag = blob[4:20], blob[20:36], blob[36:-32], blob[-32:]
    try:
        enc, mac = _legacy_keys(secret, salt)
    except Exception:
        return None
    if not hmac.compare_digest(tag, hmac.new(mac, blob[:-32], hashlib.sha256).digest()):
        return None
    return bytes(a ^ b for a, b in zip(ct, _legacy_stream(enc, nonce, len(ct))))


def _legacy_keys(secret, salt):
    m = hashlib.scrypt(secret.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=64)
    return m[:32], m[32:]


def _legacy_stream(enc, nonce, n):
    out = bytearray(); i = 0
    while len(out) < n:
        out += hmac.new(enc, nonce + i.to_bytes(8, "big"), hashlib.sha256).digest(); i += 1
    return bytes(out[:n])


def _keymaterial():
    """The archive key: from the environment, and nowhere else. A missing key refuses the backup: this code never invents
    a key and never writes one into the store, because a key that lives with the data it protects protects nothing."""
    k = os.environ.get("BACKUP_KEY", "").strip()
    if not k:
        raise BackupError("no archive key: BACKUP_KEY is not set, so no archive is written")
    return k, "env"


def _all_keys():
    """Every key this process may try when opening an archive: the environment's, plus an older one the owner passes in
    OLD_BACKUP_KEY while archives made with it still exist. Nothing is read from the store."""
    out = []
    for name in ("BACKUP_KEY", "OLD_BACKUP_KEY"):
        k = os.environ.get(name, "").strip()
        if k and k not in out:
            out.append(k)
    return out


def _open(blob):
    """(plain bytes or None, header). New format first, then the old one, for ever."""
    raw, hdr = backup_crypto.open_any(blob, _all_keys())
    if raw is None and isinstance(blob, (bytes, bytearray)) and bytes(blob[:4]) == MAGIC:
        for s in _all_keys():
            raw = _legacy_unseal(blob, s)
            if raw is not None:
                break
    return raw, hdr


def crypto_status():
    """What this host can actually do: which backends are importable, and which one would be used to write."""
    libs = backup_crypto.available()
    try:
        chosen = backup_crypto.backend()
    except Exception as ex:
        chosen = "none: %s" % ex
    return {"age": libs["age"], "aes": libs["aes"], "write_with": chosen}


# The policy is an explicit allow-list. Anything else in the store is either a declared exclusion or an unknown path,
# and an unknown path stops the backup instead of being copied silently or dropped silently.
POLICY_FOLDERS = ("accounts", "accounts_revoked", "ledger", "names", "config", "pay", "roles", "usage", "hist",
                  "pending", "reg", "refs", "codes_used",
                  "kb")                    # the persistent-keyboard version per chat: an integer, harmless to restore
POLICY_SINGLES = ("users.json", "reports.json", "ratings.json", "stats.json", "jobs.json",
                  "prefs.json")            # the only root file that is the user's own data: their preferences
# Root files and folders that are deliberately NOT in an archive, each for a stated reason. A path here is skipped and
# named in snapshot["skipped_paths"], never dropped silently; a path in none of these lists still stops the backup.
EXCLUDED = ("backup_key.json",             # the key never travels inside the archive it opens
            "backup_state.json",           # which day was last backed up: a stale value could skip a real backup
            "report_state.json",           # which day the daily report was sent: same reason
            "menu_mids.json",              # message ids of menus already sent: meaningless after a restart
            "handover_cids.json",          # who was told about an update: a stale list re-sends to people
            "unmet.json",                  # unmet-request log, carries the user's own words: analytics, not state
            "build.json",                  # the commit this process runs: a restored value would be a lie
            "boot.txt",                    # last boot notice time: a moment that has passed
            "handover.txt",                # the environment handover flag: tied to this process, not to the data
            "stats_seed_v2.txt",           # the one-time stats seed marker: restoring it re-runs the seed and doubles counts
            "users_fix2.txt")              # the one-time users repair marker: same reason
EXCLUDED_PREFIXES = ("alerts/",           # the alert channel keeps its own files
                     "anchor/",           # the daily chain-head proofs: they live outside the store, and an old one
                                          # restored over a new one would hide exactly what it exists to show
                     "jobs/",             # a running job's own cache: the job is gone after a restore, and its cache
                                          # writing back is exactly what can undo a restore (store.Cache guard)
                     "state/",            # conversations in flight: resuming a stale step would resume work that is gone
                     "queue/",            # the waiting queue: stale items would re-run work
                     "ask/",              # pending button prompts: a stale question must not come back
                     "tr/",               # saved transcript summaries: private content, large, not recovery state
                     "bcast/",            # broadcast jobs, including the active one: a restored job could re-send
                     "bcast_bak/")        # the broadcast job backups: same reason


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


MIN_ACCOUNTS = 1          # a backup with no account and no ledger entry is not a backup: refuse it, loudly
MIN_LEDGER = 1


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
                 "seen": len(files), "skipped": len(skipped),
                 "skipped_paths": sorted(skipped)[:50]}   # what was left out, by name, so an exclusion is visible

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


def _verify_written(path, n_files, keys=None):
    """Read the archive back from disk and prove it opens, carries every file and passes its own checksums. `keys` is the
    exact key list to open with: a caller that sealed under a key it did not put in the environment passes it here, so the
    file it just wrote is checked with the key it was sealed with, not with whatever the environment happens to hold."""
    with open(path, "rb") as f:
        blob = f.read()
    d = _read_full_keys(blob, keys) if keys is not None else read_full(blob)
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
        secret, src = _keymaterial()          # no key: stop before collecting anything
        files, snap = collect()
        if not snap["atomic"]:
            alert("backup_not_snapshot", "this store cannot give a single-instant snapshot: the archive may mix moments",
                  {"backend": snap["backend"]})
        st = crypto_status()
        if st["write_with"] == backup_crypto.ALG_AES and not st["age"]:
            alert("backup_crypto_fallback", "pyrage (age) is not installed: archives are written with AES-256-GCM", st)
        try:
            backup_crypto.register(secret)
        except Exception as ex:
            alert("backup_key_registry", "the key registry could not be updated: %s" % ex, {})
        name = "backup-" + time.strftime("%Y-%m-%d-%H%M%S", time.gmtime(time.time() + 7200)) + "-" + secrets.token_hex(3) + ".omb"
        payload = {"v": 2, "ts": time.time(), "name": name, "key_id": backup_crypto.key_id(secret),
                   "files": files, "manifest": manifest(files), "snapshot": snap}
        raw = zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9)
        blob = seal(raw, secret)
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

def _record_receipt(path, name, extra=None):
    """Sign a receipt for the archive just written and publish the new chain head. A receipt that cannot be written, or a
    head that cannot be published, never fails the backup: it makes the archive UNVERIFIED, loudly. Silence is the only
    thing that is not allowed here."""
    try:
        import backup_receipts as R
        rec = R.record(path, extra=extra) if extra else R.record(path)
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


def reencrypt(path, new_secret=None, out_dir=None, allow_untrusted=None):
    """Seal a VERIFIED archive again under a new key, as a NEW archive with its own receipt, leaving the old file exactly
    as it is. This is how a key that has to be replaced stops being needed without rewriting history.

    The gate is the point of the whole function: an archive that is not the trusted latest is refused, because sealing it
    again would turn content nobody vouched for into a receipt that says it is ours. allow_untrusted (or
    ALLOW_UNTRUSTED_REKEY=1) opens that gate only when the owner says so explicitly, and even then the new receipt carries
    source_verified=False, so the archive it produces stays unverified for ever: re-encryption never upgrades a source.

    The new archive carries the sha256, the size and the receipt sequence of the file it came from, and the same binding
    is signed inside the new receipt, so anyone can tell which archive this one came from and whether that archive was
    itself trusted. Nothing is written in place and no existing file is ever replaced: the new archive is written to a
    temporary file, checked, and published under a name that was free, atomically (os.link), so a file that appears at
    that name is left alone and the operation stops. A failure removes the temporary file this call created and nothing
    else: a published archive whose receipt could not be written is left in place, unverified, with an alert, because a
    file whose ownership cannot be proven is never deleted."""
    src = os.path.abspath(path)
    with open(src, "rb") as f:
        blob = f.read()
    src_sha, src_size = hashlib.sha256(blob).hexdigest(), len(blob)
    allow = (allow_untrusted if allow_untrusted is not None
             else os.environ.get("ALLOW_UNTRUSTED_REKEY", "").strip() == "1")
    v = verify_archive(src)
    trusted = v["status"] == "verified_latest"
    if not trusted:
        if not allow:
            alert("reencrypt_refused",
                  "refusing to re-encrypt an archive that is not the trusted latest: %s" % v["reason"],
                  {"path": src, "status": v["status"], "seq": v.get("seq")})
            raise BackupError("archive not trusted: " + v["reason"])
        alert("reencrypt_untrusted_allowed",
              "re-encrypting an archive that is not the trusted latest, and the result stays unverified: %s" % v["reason"],
              {"path": src, "status": v["status"], "seq": v.get("seq")})
    d = read_full(blob)                        # open it before writing anything
    if d is None:
        alert("reencrypt_failed", "the archive could not be opened, so it was not re-encrypted", {"path": src})
        raise BackupError("archive unreadable: " + os.path.basename(src))
    ok, problems = verify(d["files"], d.get("manifest") or {})
    if not ok:
        alert("reencrypt_source_invalid", "the source archive fails its own checksums",
              {"path": src, "problems": problems[:20]})
        raise BackupError("source archive fails its own checksums: %s" % ", ".join(problems[:5]))
    integ = integrity(d["files"])
    if not integ["ok"]:
        alert("reencrypt_source_invalid", "the source archive fails its own integrity rules",
              {"path": src, "problems": integ["problems"][:20]})
        raise BackupError("source archive fails its integrity rules: %s" % "; ".join(integ["problems"][:3]))
    secret = (new_secret or os.environ.get("BACKUP_KEY", "")).strip()
    if not secret:
        raise BackupError("no new key: BACKUP_KEY is not set")
    out_dir = out_dir or os.path.dirname(src)
    stem = os.path.basename(src).replace(".omb", "") + "-rekey-"
    name = p = None
    for _ in range(8):                     # a name that is free now; publishing below is what actually claims it
        cand = stem + secrets.token_hex(3) + ".omb"
        if not os.path.lexists(os.path.join(out_dir, cand)):
            name, p = cand, os.path.join(out_dir, cand)
            break
    if p is None:
        raise BackupError("no unused name for the re-encrypted archive in " + out_dir)
    payload = {k: d[k] for k in ("v", "ts", "files", "manifest", "snapshot") if k in d}
    payload["name"] = name
    payload["key_id"] = backup_crypto.key_id(secret)
    payload["reencrypted_from"] = os.path.basename(src)
    payload["source"] = {"archive": os.path.basename(src), "sha256": src_sha, "size": src_size,
                         "seq": v.get("seq"), "key_id": v.get("key_id"), "verified": trusted}
    raw = zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9)
    tmp = os.path.join(out_dir, ".rekey-%d-%s.tmp" % (os.getpid(), secrets.token_hex(4)))
    tmp_id = None                          # (device, inode) of the temporary file this call creates, and only it
    published = False                      # set once the new archive is visible under its final name
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)   # O_EXCL: this temporary name is ours or nothing
        st = os.fstat(fd)
        tmp_id = (st.st_dev, st.st_ino)
        sealed = seal(raw, secret)
        with os.fdopen(fd, "wb") as f:
            f.write(sealed)
            f.flush()
            os.fsync(f.fileno())
        _verify_written(tmp, len(payload["files"]), keys=[secret])   # with the key it was sealed under, not the environment's
        with open(src, "rb") as f:                                   # the source must still be the file we read
            if hashlib.sha256(f.read()).hexdigest() != src_sha:
                alert("reencrypt_source_changed", "the source archive changed while it was being re-encrypted",
                      {"path": src})
                raise BackupError("the source archive changed during re-encryption")
        try:
            os.link(tmp, p)            # atomic: the finished file appears under the name, or the name stays untouched
        except FileExistsError:
            alert("reencrypt_name_taken", "a file appeared at the output name during re-encryption: nothing was written there",
                  {"path": p})
            raise BackupError("the output name was taken during re-encryption: nothing was replaced")
        except OSError as ex:
            alert("reencrypt_publish_failed", "this filesystem cannot publish an archive atomically: nothing was written",
                  {"path": p, "error": str(ex)})
            raise BackupError("cannot publish the archive atomically, so nothing was written: %s" % ex)
        published = True
        _verify_written(p, len(payload["files"]), keys=[secret])
        os.unlink(tmp)
        tmp_id = None                          # the temporary copy is gone; the published archive is not ours to delete
        _record_receipt(p, name, extra={"source_archive": os.path.basename(src), "source_sha256": src_sha,
                                        "source_size": src_size, "source_seq": v.get("seq"),
                                        "source_key_id": v.get("key_id"), "source_verified": trusted})
        # The receipt is what makes an archive a backup at all. A published archive whose receipt could not be written is
        # LEFT in place: deleting a file we cannot prove we own is worse than leaving one that is not vouched for, so the
        # operation fails, the file stays, and the alert says exactly what is on disk and why.
        try:
            import backup_receipts as _R
            chain = _R.load_chain(_R.receipts_dir(os.path.dirname(os.path.abspath(p))))
        except Exception:
            chain = []
        with open(p, "rb") as f:
            written_sha = hashlib.sha256(f.read()).hexdigest()
        if not any(r.get("archive") == name and r.get("sha256") == written_sha for r in chain):
            alert("reencrypt_leftover_file",
                  "the receipt for the new archive could not be written: the archive is left in place without a receipt, "
                  "and it is not a verified backup", {"archive": name, "path": p, "sha256": written_sha})
            raise BackupError("the new archive was left without a verification receipt: " + p)
        return p
    except Exception as ex:
        # Only the temporary file this call created is ever removed, and only while it is still that file. The published
        # archive is not deleted on any failure: without reliable proof of ownership, leaving it with an alert wins.
        if tmp_id is not None:
            try:
                st = os.stat(tmp)
                if (st.st_dev, st.st_ino) == tmp_id:
                    os.unlink(tmp)         # never leave a temporary file behind that could be mistaken for an archive
            except FileNotFoundError:
                pass
            except Exception as ex2:
                alert("reencrypt_cleanup_failed",
                      "the temporary file of this re-encryption could not be removed: %s" % ex2, {"path": tmp})
        if published and not isinstance(ex, BackupError):
            alert("reencrypt_leftover_file",
                  "the new archive was published and then the re-encryption failed: it is left in place without a receipt: %s" % ex,
                  {"path": p})
        if not isinstance(ex, BackupError):
            alert("reencrypt_failed", "re-encryption failed: %s" % ex, {"path": src})
        raise


def read(blob):
    """Decrypt and parse; returns the files dict or None."""
    raw, _hdr = _open(blob)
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

def _restore_files(files, overwrite=False):
    """The per-file writer, internal: it is what fills a SECOND database during a restore test, and what the old
    verifiers exercise. It is never the way into the live store any more: that is restore_verified(), which checks the
    archive first and then applies every file in one transaction."""
    """Recreate the archive's files in the target store: missing ones created, differing ones replaced only with
    overwrite (and never ledger/names/codes_used, which are immutable). Every write is read back and compared, and any
    unreadable existing file, failed write or bad body raises after an alert. Counters are kept apart so a file that
    could not be read is never counted as created."""
    counts = {"created": 0, "present_same": 0, "present_different": 0, "overwritten": 0,
              "skipped_immutable": 0, "left_different": 0, "failed": 0, "unreadable": 0}
    checked = getattr(store, "get_checked", None)
    for p in sorted(files):
        try:
            want = json.loads(files[p])
        except Exception:
            counts["failed"] += 1
            alert("restore_failed", "a file in the archive has no usable body", {"path": p})
            raise BackupError("unreadable body in the archive: " + p)
        if checked is not None:
            ok_read, cur = checked(p)
        else:
            cur = store.get_text(p)
            ok_read = True
        if ok_read is False:
            counts["unreadable"] += 1
            alert("restore_failed", "an existing file could not be read: it is not treated as missing", {"path": p})
            raise BackupError("unreadable existing file: " + p)
        if cur is not None:
            if _canon_text(cur if isinstance(cur, str) else json.dumps(cur, ensure_ascii=False)) == _canon_text(files[p]):
                counts["present_same"] += 1
                continue
            counts["present_different"] += 1
            if not overwrite or p.startswith(IMMUTABLE):
                counts["skipped_immutable"] += 1
                counts["left_different"] += 1     # present, different, and deliberately left as it is
                continue
            try:
                ok = store.put(p, want)
            except Exception:
                ok = False
            if ok:
                counts["overwritten"] += 1
        else:
            try:
                ok = store.create(p, want) if p.startswith(IMMUTABLE) else store.put(p, want)
            except Exception:
                ok = False
            if ok is True:
                counts["created"] += 1
            elif ok == "exists":          # it appeared between the read and the write: read it back and compare
                back = store.get_text(p)
                if back is not None and _canon_text(back) == _canon_text(files[p]):
                    counts["present_same"] += 1
                    continue
                counts["failed"] += 1
                alert("restore_failed", "a file already existed and differs from the archive", {"path": p})
                raise BackupError("already exists and differs: " + p)
        if ok is not True:
            counts["failed"] += 1
            alert("restore_failed", "a file could not be written during the restore", {"path": p, "result": ok})
            raise BackupError("write failed during restore: " + p)
        back = store.get_text(p)
        if back is None or _canon_text(back) != _canon_text(files[p]):
            counts["failed"] += 1
            alert("restore_failed", "a file did not come back as it was written", {"path": p})
            raise BackupError("read-back mismatch after restore: " + p)
    if counts["failed"] or counts["unreadable"]:
        alert("restore_failed", "the restore did not complete", counts)
        raise BackupError("restore incomplete: %r" % (counts,))
    return counts


# ---- the only way into the live store: check the archive completely, then write it in one transaction --------------
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}\.omb$")


def safe_archive_name(name):
    """The archive's own file name, cut down to something that cannot leave the folder it is written in: no directory
    part, no '..', no separator, no leading dot, and the .omb extension. Anything else becomes archive.omb."""
    base = os.path.basename(str(name or "").replace("\\", "/")).strip()
    if _NAME_RE.match(base) and ".." not in base:
        return base
    return "archive.omb"


def _safe_store_path(p):
    """A path an archive is allowed to write into the store: relative, no '..' or '.', no empty part, no backslash,
    no absolute path, no control characters, and short. A restore writes exactly the paths an archive names, so this is
    the last place that can refuse one that would land outside the store."""
    if not isinstance(p, str) or not p or len(p) > 200:
        return False
    if p.startswith("/") or "\\" in p or "\x00" in p or p.startswith("."):
        return False
    parts = p.split("/")
    if any(x in ("", ".", "..") for x in parts):
        return False
    return all(ord(ch) >= 32 for ch in p)


def precheck(blob, name=None, allow_older=False):
    """Everything an archive must pass before one byte reaches the live store, in this order: it opens with the keys we
    hold, every path in it is a path a store may hold and every body is readable JSON (structure first, so a hostile
    archive is refused for what it is), its receipt vouches for it by name AND checksum, its manifest matches its
    contents, and its own integrity rules hold. Returns {"files","manifest","verification","integrity","name"};
    raises BackupError with a plain reason otherwise. Writes nothing to the store and leaves nothing behind."""
    import tempfile, shutil
    if not isinstance(blob, (bytes, bytearray)) or not blob:
        raise BackupError("empty archive")
    nm = safe_archive_name(name)
    d = tempfile.mkdtemp(prefix="omb-precheck-")
    try:
        os.chmod(d, 0o700)
    except Exception:
        pass
    try:
        d0 = read_full(blob)
        if d0 is None:
            raise BackupError("the archive could not be opened: wrong key, or the file was altered or damaged")
        files, man = d0.get("files") or {}, d0.get("manifest") or {}
        excluded = []
        unknown = []
        for q in sorted(files):
            if not _safe_store_path(q):
                raise BackupError("the archive holds a path a store may not have: %r" % (q,))
            try:
                json.loads(files[q])
            except Exception:
                raise BackupError("unreadable body in the archive: " + q)
            k = policy(q)
            if k == "out":
                excluded.append(q)          # a path this bot deliberately keeps out of an archive: never written back
            elif k == "unknown":
                unknown.append(q)           # nobody decided about it: refuse rather than guess
        if unknown:
            raise BackupError("the archive holds paths the backup policy does not know: %s"
                              % ", ".join(sorted(unknown)[:5]))
        p = os.path.join(d, nm)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        v = verify_archive(p)          # by name and checksum: the receipt has to vouch for this exact file
        ok = ("verified_latest", "verified_older") if allow_older else ("verified_latest",)
        if v.get("status") not in ok:
            raise BackupError("archive not trusted: %s" % v.get("reason"))
        good, problems = verify(files, man)
        if not good:
            raise BackupError("manifest mismatch: %s" % ", ".join(problems[:5]))
        integ = integrity(files)
        if not integ.get("ok"):
            raise BackupError("integrity: %s" % "; ".join((integ.get("problems") or [])[:3]))
        return {"files": files, "manifest": man, "verification": v, "integrity": integ, "name": nm,
                "excluded": excluded}
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _plan_restore(files, overwrite, reader):
    """Decide every file inside the transaction. reader(path) gives the body that is in the store right now, read on the
    same connection the writes will use, so nothing can change between the decision and the write."""
    counts = {"created": 0, "present_same": 0, "present_different": 0, "overwritten": 0,
              "skipped_immutable": 0, "left_different": 0, "skipped_excluded": 0, "failed": 0, "unreadable": 0}
    ops, left, excluded = [], [], []
    for p in sorted(files):
        if policy(p) == "out":
            counts["skipped_excluded"] += 1
            excluded.append(p)
            continue
        cur = reader(p)
        if cur is not None:
            if _canon_text(cur) == _canon_text(files[p]):
                counts["present_same"] += 1
                continue
            counts["present_different"] += 1
            if not overwrite or p.startswith(IMMUTABLE):
                counts["skipped_immutable"] += 1
                counts["left_different"] += 1
                left.append(p)
                continue
            ops.append(("put", p, json.loads(files[p])))
            counts["overwritten"] += 1
        else:
            ops.append(("create", p, json.loads(files[p])))
            counts["created"] += 1
    return ops, counts, left, excluded


def restore_verified(blob, name=None, overwrite=False, allow_older=False):
    """The only public way to restore into the live store, and the order is the point:
      1. the archive opens (a cheap read with no side effects: a file that cannot even be opened must not stop jobs);
      2. every live job cache is stopped, so none of them can put an old copy back over what we restore;
      3. the full precheck: receipt by name and checksum, manifest, readable bodies, integrity;
      4. every file is applied in ONE transaction, and the plan is decided inside it;
      5. every written file is read back and compared with the archive.
    Anything that fails raises after an alert, and steps 2..4 either all landed or none did. Returns the counters, the
    files deliberately left different, the verification, and the jobs that were stopped.
    One restore at a time: a second one started while the first is running is refused, never run beside it,
    because two transactions would each undo half of the other.
    """
    if not _RESTORE_LOCK.acquire(blocking=False):
        raise BackupError("another restore is already running: nothing was changed")
    try:
        return _restore_locked(blob, name, overwrite, allow_older)
    finally:
        _RESTORE_LOCK.release()


def _restore_locked(blob, name=None, overwrite=False, allow_older=False):
    """The body of a restore. Called with _RESTORE_LOCK held."""
    ap = getattr(store, "apply_atomic", None)
    if ap is None:
        raise BackupError("restore is not available on this backend: there is no atomic write path")
    if read_full(blob) is None:
        raise BackupError("the archive could not be opened: wrong key, or the file was altered or damaged")
    stopped = []
    stopfn = getattr(store, "stop_caches_for_restore", None)
    if stopfn:
        stopped = stopfn() or []
    pre = precheck(blob, name=name, allow_older=allow_older)
    files = pre["files"]
    got = {}

    def plan(reader):
        ops, counts, left, excluded = _plan_restore(files, overwrite, reader)
        got["counts"], got["left"], got["ops"], got["excluded"] = counts, left, ops, excluded
        return ops

    try:
        ap(plan=plan)
    except Exception as ex:
        alert("restore_failed", "the restore transaction failed: nothing was written", {"error": repr(ex)})
        raise BackupError("restore transaction failed, nothing was written: %s" % ex)
    counts = got.get("counts") or {}
    bad = []
    for op, p, _b in got.get("ops") or []:
        back = store.get_text(p)
        if back is None or _canon_text(back) != _canon_text(files[p]):
            bad.append(p)
    if bad:
        alert("restore_failed", "a restored file did not come back as the archive has it", {"paths": bad[:10]})
        raise BackupError("read-back mismatch after restore: %s" % ", ".join(bad[:5]))
    return {"ok": True, "counters": counts, "left_different_paths": got.get("left") or [],
            "excluded_paths": got.get("excluded") or pre.get("excluded") or [],
            "written": len(got.get("ops") or []), "files": len(files), "verification": pre["verification"],
            "integrity": pre["integrity"], "stopped_jobs": stopped, "name": pre["name"]}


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


def _read_full_keys(blob, keys):
    """The whole archive opened with exactly these keys, the new format first and then the old one. None when none of
    them opens it, or the payload is damaged. read_full() is this with the keys the environment offers."""
    raw = None
    try:
        raw, _h = backup_crypto.open_any(blob, keys)
    except Exception:
        raw = None
    if raw is None and isinstance(blob, (bytes, bytearray)) and bytes(blob[:4]) == MAGIC:
        for s in keys or []:
            raw = _legacy_unseal(blob, s)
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


def read_full(blob):
    """The whole archive: {v, ts, files, manifest}. None when the key is wrong or the archive was altered or damaged."""
    return _read_full_keys(blob, _all_keys())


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
    for p, t in sorted(files.items()):
        if not p.startswith("ledger/"):
            continue
        parts = p.split("/")
        if len(parts) != 3 or not parts[2].endswith(".json"):
            alert("restore_failed", "a ledger path in the archive is not shaped like an entry", {"path": p})
            raise BackupError("unexpected ledger path: " + p)
        try:
            e = json.loads(t)
        except Exception:
            alert("restore_failed", "a ledger entry in the archive cannot be read", {"path": p})
            raise BackupError("unreadable ledger entry: " + p)
        if not (isinstance(e, dict) and e.get("id")):
            alert("restore_failed", "a ledger entry in the archive has no id", {"path": p})
            raise BackupError("ledger entry without an id: " + p)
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


# ---- what the archive's own content has to satisfy before it is restored -----------------------------------------
def _cfg_from(files):
    """The commerce config as the archive carries it, so the checks use the archive's own prices, not today's."""
    import commerce as C
    c = json.loads(json.dumps(C.DEFAULT_CFG))
    t = files.get("config/commerce.json")
    if t:
        try:
            o = json.loads(t)
        except Exception:
            return c
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, dict) and isinstance(c.get(k), dict):
                    c[k].update(v)
                else:
                    c[k] = v
    return c


def integrity(files):
    """Rules the archive has to satisfy on its own: every entry readable and shaped like an entry, entry ids unique,
    movement keys unique inside an account, every entry belonging to an account that is in the archive, every settle or
    release pointing at a hold that exists, and every amount the config can check matching the config (a top-up's points
    and EGP against its pack, a refund's returned EGP against the fee rule). A stored balance, if one ever appears in an
    account record, must equal the balance the ledger derives. Returns a report; any problem makes it not ok."""
    cfgd = _cfg_from(files)
    problems = []
    accts = {p.split("/")[1][:-5] for p in files if p.startswith("accounts/") and p.endswith(".json") and p.count("/") == 1}
    revoked = {p.split("/")[1][:-5] for p in files if p.startswith("accounts_revoked/") and p.endswith(".json") and p.count("/") == 1}
    ids, keys, by_acct = {}, {}, {}
    for p, t in sorted(files.items()):
        if not p.startswith("ledger/"):
            continue
        parts = p.split("/")
        if len(parts) != 3 or not parts[2].endswith(".json"):
            problems.append("unexpected ledger path: " + p)
            continue
        try:
            e = json.loads(t)
        except Exception:
            problems.append("unreadable ledger entry: " + p)
            continue
        if not (isinstance(e, dict) and e.get("id")):
            problems.append("ledger entry without an id: " + p)
            continue
        acct = parts[1]
        if acct not in accts and acct not in revoked:
            problems.append("ledger entry for an account that is not in the archive: " + p)
        if e["id"] in ids:
            problems.append("duplicate entry id %s in %s and %s" % (e["id"], ids[e["id"]], p))
        ids[e["id"]] = p
        # the movement key is the id itself for keyed entries: commerce builds "e-" + the key (topup-<ref>, hold-<job>, ...)
        k = e.get("key") or (e["id"][2:] if str(e["id"]).startswith("e-") else None)
        if k:
            if (acct, k) in keys:
                problems.append("duplicate movement key %s in account %s: %s and %s" % (k, acct, keys[(acct, k)], p))
            keys[(acct, k)] = p
        by_acct.setdefault(acct, []).append((p, e))

    packs = cfgd.get("packs") or {}
    for acct, ents in sorted(by_acct.items()):
        holds = {e["id"] for _p, e in ents if e.get("type") == "hold"}
        for p, e in ents:
            t = e.get("type")
            if t == "topup":
                pack = packs.get(e.get("pack") or "")
                if not isinstance(pack, dict):
                    problems.append("topup with a pack the config does not know: " + p)
                else:
                    if e.get("amt") != pack.get("points"):
                        problems.append("topup amount %r does not match pack %r (%r points): %s"
                                        % (e.get("amt"), e.get("pack"), pack.get("points"), p))
                    if "egp" in e and e.get("egp") != pack.get("egp"):
                        problems.append("topup egp %r does not match pack %r (%r): %s"
                                        % (e.get("egp"), e.get("pack"), pack.get("egp"), p))
            elif t == "refund":
                try:
                    want = max(0, int(e.get("amt") or 0) * int(cfgd.get("point_egp") or 0)
                               - int(cfgd.get("refund_fee_egp") or 0))
                except Exception:
                    want = None
                if want is not None and "egp_back" in e and e.get("egp_back") != want:
                    problems.append("refund gives back %r EGP, the fee rule says %r: %s" % (e.get("egp_back"), want, p))
            elif t in ("settle", "release"):
                h = e.get("hold")
                if h and h not in holds:
                    problems.append("%s points at a hold that is not in the account: %s" % (t, p))

    import commerce as C
    derived = {a: C.compute([e for _p, e in ents]) for a, ents in by_acct.items()}
    stored_fields = 0
    for p, t in sorted(files.items()):
        if not (p.startswith("accounts/") and p.endswith(".json") and p.count("/") == 1):
            continue
        try:
            a = json.loads(t)
        except Exception:
            problems.append("unreadable account record: " + p)
            continue
        if not isinstance(a, dict):
            problems.append("account record is not an object: " + p)
            continue
        d = derived.get(str(a.get("no")), {})
        for fld, dk in (("balance", "available"), ("available", "available"), ("held", "held")):
            if fld in a:
                stored_fields += 1
                if a.get(fld) != d.get(dk):
                    problems.append("stored %s %r in %s, the ledger derives %r" % (fld, a.get(fld), p, d.get(dk)))
    return {"ok": not problems, "problems": problems, "entries": len(ids), "accounts": len(accts),
            "movement_keys": len(keys), "stored_balance_fields": stored_fields}


def _canon_text(t):
    try:
        return json.dumps(json.loads(t), sort_keys=True, ensure_ascii=False)
    except Exception:
        return t


def _store_fingerprint():
    """A hash of everything in the live store, so a restore can prove it did not touch it."""
    try:
        snap = store.snapshot()
        return hashlib.sha256(json.dumps(snap.get("files") or {}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    except Exception as ex:
        return "unavailable: %r" % (ex,)


def _read_db_rows(db):
    """Every row of a second database, read straight from the file: what actually landed there."""
    import sqlite3
    c = sqlite3.connect(db)
    try:
        rows = c.execute("SELECT path, body FROM files ORDER BY path").fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        c.close()
    return {p: t for p, t in rows}


# ---- a real restore, into a second real database ------------------------------------------------------------------
CHILD = """
import os, sys, json
sys.path.insert(0, os.environ.get("OMB_CODE_DIR") or ".")
import backup as B
blob = open(os.environ["OMB_ARCHIVE"], "rb").read()
files = B.read(blob)
if files is None:
    print(json.dumps({"error": "archive unreadable"})); sys.exit(3)
rep = B._restore_files(files, overwrite=os.environ.get("OMB_OVERWRITE") == "1")
print(json.dumps(rep))
"""


def restore_into(archive_path, target_dir=None, overwrite=False, keep=False):
    """Restore an archive into a SECOND, empty database in a temporary folder (0700, database 0600), using the same six
    store functions in a separate process, then prove what landed there: every file byte-for-byte against the archive,
    every balance re-derived from the second database's own ledger, and the live store untouched (fingerprint before and
    after). The temporary folder is removed unless keep. Returns a report; anything wrong raises after an alert."""
    import subprocess, tempfile, shutil
    with open(archive_path, "rb") as f:
        blob = f.read()
    d = read_full(blob)                       # open it first: a damaged or wrongly-keyed file says so, plainly
    if d is None:
        alert("restore_failed", "the archive could not be opened: wrong key, or the file was altered or damaged")
        raise BackupError("archive unreadable")
    v = verify_archive(archive_path)          # then prove it is the one we made, and the newest one
    if v["status"] != "verified_latest":
        allow = (os.environ.get("ALLOW_UNVERIFIED_RESTORE", "").strip() == "1" if v["status"] == "unverified"
                 else os.environ.get("ALLOW_OLDER_RESTORE", "").strip() == "1")
        if not allow:
            alert("restore_refused", "refusing to restore: %s" % v["reason"], {"status": v["status"], "seq": v.get("seq")})
            raise BackupError("archive not trusted: " + v["reason"])
        alert("restore_untrusted_allowed", "restoring an archive that is not the trusted latest: %s" % v["reason"],
              {"status": v["status"], "seq": v.get("seq")})
    files, man = d["files"], d.get("manifest") or {}
    ok, problems = verify(files, man)
    if not ok:
        alert("restore_failed", "the checksum manifest does not match the contents", {"problems": problems[:20]})
        raise BackupError("manifest mismatch: %s" % ", ".join(problems[:5]))
    integ = integrity(files)
    if not integ["ok"]:
        alert("restore_failed", "the archive fails its own integrity rules", {"problems": integ["problems"][:20]})
        raise BackupError("integrity: %s" % "; ".join(integ["problems"][:3]))

    tmp = target_dir or tempfile.mkdtemp(prefix="omb-restore-")
    os.makedirs(tmp, mode=0o700, exist_ok=True)
    try:
        os.chmod(tmp, 0o700)
    except Exception:
        pass
    db = os.path.join(tmp, "restored.db")
    fp_before = _store_fingerprint()
    env = dict(os.environ, STORE_BACKEND="sqlite", STORE_SQLITE=db, OMB_ARCHIVE=archive_path,
               OMB_OVERWRITE="1" if overwrite else "0",
               OMB_CODE_DIR=os.path.dirname(os.path.abspath(__file__)))
    try:
        r = subprocess.run([sys.executable, "-c", CHILD], env=env, capture_output=True, text=True, timeout=600)
    except Exception as ex:
        alert("restore_failed", "the second database could not be filled: %s" % ex, {"dir": tmp})
        raise BackupError("second database failed: %r" % (ex,))
    if r.returncode != 0:
        tail = (r.stderr or "").strip().splitlines()[-3:]
        alert("restore_failed", "the restore into the second database failed", {"rc": r.returncode, "stderr": tail})
        raise BackupError("restore into the second database failed: " + " | ".join(tail))
    try:
        rep = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:
        alert("restore_failed", "the second database reported nothing usable", {"stdout": (r.stdout or "")[-200:]})
        raise BackupError("second database reported nothing usable")
    if rep.get("error"):
        alert("restore_failed", "the second database could not read the archive", rep)
        raise BackupError("second database: " + str(rep["error"]))
    try:
        os.chmod(db, 0o600)
    except Exception:
        pass

    rows = _read_db_rows(db)
    missing = sorted(p for p in files if p not in rows)
    extra = sorted(p for p in rows if p not in files)
    different = sorted(p for p in files if p in rows and _canon_text(rows[p]) != _canon_text(files[p]))
    bal_archive = balances(files)
    bal_second = balances(rows) if rows else {"accounts": {}, "entries": 0, "points": 0}
    bal_same = (bal_archive["entries"] == bal_second["entries"] and bal_archive["points"] == bal_second["points"]
                and all(bal_archive["accounts"][a]["available"] == bal_second["accounts"].get(a, {}).get("available")
                        and bal_archive["accounts"][a]["held"] == bal_second["accounts"].get(a, {}).get("held")
                        for a in bal_archive["accounts"]))
    fp_after = _store_fingerprint()
    removed = False
    if not keep:
        try:
            shutil.rmtree(tmp)
            removed = not os.path.exists(tmp)
        except Exception as ex:
            alert("restore_cleanup_failed", "the temporary restore folder could not be removed: %s" % ex, {"dir": tmp})
    report = {"ok": (not missing and not extra and not different and bal_same and fp_before == fp_after),
              "verification": v, "second_database": db, "temp_dir": tmp, "temp_removed": removed,
              "files": len(files), "landed": len(rows), "missing": missing[:10], "extra": extra[:10],
              "different": different[:10], "balances_match": bal_same,
              "entries": bal_second["entries"], "points": bal_second["points"],
              "accounts": len(bal_second["accounts"]), "integrity": integ,
              "store_untouched": fp_before == fp_after, "counters": rep,
              "manifest": man.get("count"), "checksums": True}
    if not report["ok"]:
        alert("restore_failed", "the restore into the second database does not match the archive",
              {"missing": report["missing"], "extra": report["extra"], "different": report["different"],
               "balances_match": bal_same, "store_untouched": report["store_untouched"]})
        raise BackupError("restore mismatch: %s" % (report["missing"] or report["different"] or report["extra"]
                                                    or ("balances" if not bal_same else "store touched")))
    return report


def restore_test(blob, scratch=None):
    """The real thing now: write the archive to a temporary file and restore it into a second database, then compare.
    Kept as a function so every existing caller keeps working; `scratch` is accepted and ignored (there is no in-memory
    stand-in any more).
    The file is written under the archive's OWN name, but only after that name is reduced to a bare .omb file name by
    safe_archive_name: the name comes from inside the archive, so a hostile one ('../x.omb', '/tmp/x.omb', 300 bytes of
    it) must never decide where the file lands. The folder is private (0700), the file is created with O_EXCL and 0600
    so an existing file is never reused, and the folder is removed whatever happens."""
    import tempfile, shutil
    d = tempfile.mkdtemp(prefix="omb-blob-")
    try:
        os.chmod(d, 0o700)
        nm = safe_archive_name((read_full(blob) or {}).get("name"))
        p = os.path.join(d, nm)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        return restore_into(p, keep=True)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def restore_checked(path, scratch=None):
    """A restore that proves the archive first (signed receipt chain + published head), then restores it for real."""
    return restore_into(path)
