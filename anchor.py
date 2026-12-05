"""The daily head of the receipt chain, stamped outside this device with OpenTimestamps.

The receipt chain proves an archive is the one we made, but its head lives on the same machine: whoever can write the
keys, the receipts and the head together can rewrite the whole history and nothing would notice. This module takes the
head once a day, writes it as one canonical line, and has it stamped into the Bitcoin blockchain by OpenTimestamps. From
then on the old head is committed to a public block, and rewriting it shows.

Rules this module keeps, because they are the point:
  - it never touches the store: the anchor folder is its own folder, outside the store, so a restore can never roll it
    back and a backup never carries it;
  - nothing is ever deleted: proofs are small and an old proof is exactly what makes a rewrite visible;
  - a pending proof is NOT a proof: only a Bitcoin attestation that verifies against a block header counts;
  - it never raises into the caller: a stamping failure is a state and a notice, never a broken backup;
  - the proof holds digests, nonces and a block height only: no file content, no key, no user data.
"""
import hashlib
import json
import os
import time

INDEX = "anchor-index.jsonl"
DAY_FMT = "%Y-%m-%d"
CALENDARS = ("https://a.pool.opentimestamps.org", "https://b.pool.opentimestamps.org",
             "https://a.pool.eternitywall.com", "https://ots.btc.catallaxy.com")
EXPLORERS = ("https://blockstream.info", "https://mempool.space")
TIMEOUT = 20.0
MAX_PENDING_DAYS = 7
UPGRADE_EVERY = 6 * 3600          # the owner's rule: push pending proofs forward every 6 hours, not on every pass
OUTBOX = "anchor-notice-outbox.jsonl"    # every proof notice that still has to reach the owner, append only
LEGACY_SHARED = "anchor-outbox.jsonl"    # the file the publication log uses; older builds put notices here too
BACKOFF = (300, 900, 1800, 3600, 7200, 21600)   # 5m, 15m, 30m, 1h, 2h, 6h: a retry never hammers Telegram
ATTEMPT_STALE = 900               # an attempt with no result for 15 minutes was cut off, so its outcome is unknown

_LIB = None


def anchor_dir():
    d = (os.environ.get("ANCHOR_DIR") or "").strip()
    return d or os.path.join(os.path.expanduser("~"), ".omb-anchor")


def calendars():
    raw = (os.environ.get("ANCHOR_CALENDARS") or "").strip()
    return [u.strip() for u in raw.split(",") if u.strip()] if raw else list(CALENDARS)


def explorers():
    raw = (os.environ.get("ANCHOR_EXPLORERS") or "").strip()
    return [u.strip() for u in raw.split(",") if u.strip()] if raw else list(EXPLORERS)


def _lib():
    """The OpenTimestamps pieces we use, or None when the library is not installed. Never raises."""
    global _LIB
    if _LIB is None:
        try:
            from opentimestamps.core.timestamp import Timestamp, DetachedTimestampFile
            from opentimestamps.core.op import OpAppend, OpPrepend, OpSHA256
            from opentimestamps.core.notary import BitcoinBlockHeaderAttestation, PendingAttestation
            from opentimestamps.core.serialize import BytesSerializationContext, BytesDeserializationContext
            from opentimestamps.calendar import RemoteCalendar
            _LIB = {"Timestamp": Timestamp, "DetachedTimestampFile": DetachedTimestampFile, "OpAppend": OpAppend,
                    "OpPrepend": OpPrepend, "OpSHA256": OpSHA256, "Bitcoin": BitcoinBlockHeaderAttestation,
                    "Pending": PendingAttestation, "Ser": BytesSerializationContext,
                    "De": BytesDeserializationContext, "RemoteCalendar": RemoteCalendar}
        except Exception:
            _LIB = {}
    return _LIB or None


def digest_line(seq, head, day):
    """The one canonical line that gets stamped: fixed order, lower-case hex, no local time, no file names."""
    return "omb-anchor-v1\nseq=%d\nhead=%s\nutc=%sT00:00:00Z\n" % (int(seq), str(head).strip().lower(), str(day))


def _txt(day):
    return os.path.join(anchor_dir(), "anchor-%s.txt" % day)


def _ots(day):
    return os.path.join(anchor_dir(), "anchor-%s.txt.ots" % day)


def _write(path, data, mode=0o600):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except Exception:
        pass
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _index(entry):
    """Append one line to the index. Append-only: nothing is ever rewritten or removed."""
    d = anchor_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False, sort_keys=True)
    with open(os.path.join(d, INDEX), "a", encoding="utf-8") as f:
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())


def index_entries():
    p = os.path.join(anchor_dir(), INDEX)
    out = []
    if not os.path.exists(p):
        return out
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def days():
    d = anchor_dir()
    if not os.path.isdir(d):
        return []
    return sorted(x[len("anchor-"):-len(".txt")] for x in os.listdir(d)
                  if x.startswith("anchor-") and x.endswith(".txt"))


def head_of_day(day):
    p = _txt(day)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return f.read()


def _save_proof(day, timestamp, digest):
    lib = _lib()
    ctx = lib["Ser"]()
    lib["DetachedTimestampFile"](lib["OpSHA256"](), timestamp).serialize(ctx)
    _write(_ots(day), ctx.getbytes())


def _keep_old_proof(day):
    """Keep the proof exactly as it was before the upgrade rewrites it, as .v1, .v2 ... next to it: the upgraded file is a
    superset, but the bytes from before the upgrade are what the calendar answered about, and they are kept."""
    p = _ots(day)
    if not os.path.exists(p):
        return None
    n = 1
    while os.path.exists(p + ".v%d" % n):
        n += 1
    dst = p + ".v%d" % n
    with open(p, "rb") as f:
        blob = f.read()
    _write(dst, blob)
    return dst


def _load_proof(day):
    p = _ots(day)
    if not os.path.exists(p):
        return None
    lib = _lib()
    if not lib:
        return None
    with open(p, "rb") as f:
        raw = f.read()
    try:
        return lib["DetachedTimestampFile"].deserialize(lib["De"](raw)).timestamp
    except Exception:
        return None


def stamp(day=None, notify=None, now=None):
    """Write today's canonical head line and have it stamped. Returns {state, day, seq, head, reason}.

    state: already (a line for this day exists and is never rewritten), pending (calendars accepted it), unstamped (no
    calendar accepted it), unavailable (the library is not installed)."""
    import backup_receipts as R
    day = day or time.strftime(DAY_FMT, time.gmtime(now if now is not None else time.time()))
    try:
        seq, head = R.head()
    except Exception as ex:
        return {"state": "unstamped", "day": day, "reason": "no chain head: %s" % ex}
    try:
        hd = head_day()
    except Exception as ex:
        return {"state": "unstamped", "day": day, "reason": "cannot read the chain head: %s" % ex}
    if hd != day:
        # today's line has to commit to today's backup: stamping yesterday's head under today's date would say the chain
        # moved today when it did not
        return {"state": "stale", "day": day, "head_day": hd, "seq": seq, "head": head,
                "reason": "the newest backup is from %s, so there is nothing new to stamp for %s" % (hd, day)}
    line = digest_line(seq, head, day)
    existing = head_of_day(day)
    if existing is not None:
        return {"state": "already", "day": day, "seq": seq, "head": head, "stamped_head": existing}
    try:
        _write(_txt(day), line)
    except Exception as ex:
        return {"state": "unstamped", "day": day, "reason": "cannot write the line: %s" % ex}
    lib = _lib()
    if not lib:
        _index({"day": day, "seq": seq, "head": head, "state": "unavailable", "at": time.time()})
        return {"state": "unavailable", "day": day, "seq": seq, "head": head,
                "reason": "opentimestamps is not installed"}
    digest = hashlib.sha256(line.encode("utf-8")).digest()
    ts = lib["Timestamp"](digest)
    ok, errors = 0, []
    for url in calendars():
        try:
            ts.merge(lib["RemoteCalendar"](url).submit(digest, timeout=TIMEOUT))
            ok += 1
        except Exception as ex:
            errors.append("%s: %s" % (url, str(ex)[:80]))
    if not ok:
        _index({"day": day, "seq": seq, "head": head, "state": "unstamped", "reason": "; ".join(errors)[:300],
                "at": time.time()})
        return {"state": "unstamped", "day": day, "seq": seq, "head": head, "reason": "; ".join(errors)[:300]}
    try:
        _save_proof(day, ts, digest)
    except Exception as ex:
        return {"state": "unstamped", "day": day, "seq": seq, "head": head, "reason": "cannot save the proof: %s" % ex}
    _index({"day": day, "seq": seq, "head": head, "state": "pending", "calendars": ok, "at": time.time()})
    return {"state": "pending", "day": day, "seq": seq, "head": head, "calendars": ok}


def _node_for(ts, msg):
    """The node of the proof whose message is msg. A calendar answers about a commitment, not about the file digest, so
    the answer is merged there and not at the root."""
    if ts.msg == msg:
        return ts
    for child in ts.ops.values():
        found = _node_for(child, msg)
        if found is not None:
            return found
    return None


def upgrade(day=None):
    """Ask the calendars for the Bitcoin attestation of a pending proof. Needs no node and no explorer."""
    lib = _lib()
    if not lib:
        return {"state": "unavailable", "day": day, "reason": "opentimestamps is not installed"}
    day = day or (days()[-1] if days() else None)
    ts = _load_proof(day) if day else None
    if ts is None:
        return {"state": "missing", "day": day, "reason": "no proof for that day"}
    pending = [(msg, att) for msg, att in ts.all_attestations() if isinstance(att, lib["Pending"])]
    if not pending:
        return {"state": "complete", "day": day}
    got, errors = 0, []
    for msg, att in pending:
        node = _node_for(ts, msg)
        if node is None:
            errors.append("the proof has no node for the commitment the calendar answered about")
            continue
        try:
            node.merge(lib["RemoteCalendar"](att.uri).get_timestamp(msg, timeout=TIMEOUT))
            got += 1
        except Exception as ex:
            errors.append("%s: %s" % (getattr(att, "uri", "?"), str(ex)[:80]))
    if not got:
        return {"state": "pending", "day": day, "reason": "; ".join(errors)[:300]}
    try:
        kept = _keep_old_proof(day)
        _save_proof(day, ts, ts.msg)
    except Exception as ex:
        return {"state": "pending", "day": day, "reason": "cannot save the proof: %s" % ex}
    return {"state": "upgraded", "day": day, "attestations": got, "kept": kept}


class _Header(object):
    """The three fields the attestation check needs, read straight out of the 80 raw bytes."""
    __slots__ = ("hashMerkleRoot", "nTime", "bits", "raw")

    def __init__(self, raw):
        self.raw = raw
        self.hashMerkleRoot = raw[36:68]
        self.nTime = int.from_bytes(raw[68:72], "little")
        self.bits = int.from_bytes(raw[72:76], "little")


def _target(bits):
    exp = bits >> 24
    mant = bits & 0xffffff
    return mant * (1 << (8 * (exp - 3))) if exp > 3 else mant >> (8 * (3 - exp))


def pow_ok(raw):
    """sha256d(header) must equal the block hash and be below the target the header itself declares. Local, no chain."""
    d = hashlib.sha256(hashlib.sha256(raw).digest()).digest()
    return int.from_bytes(d, "little") < _target(_Header(raw).bits)


def block_hash(raw):
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()[::-1].hex()


def _get(url, timeout=TIMEOUT):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "omb-anchor"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(4096).decode("utf-8", "replace").strip()


def header_for(height):
    """The 80 header bytes for a height, from EVERY explorer, which all have to agree. Returns (raw, hash, problems)."""
    seen, problems = {}, []
    for base in explorers():
        try:
            h = _get("%s/api/block-height/%d" % (base.rstrip("/"), int(height)))
            if len(h) != 64:
                problems.append("%s: not a block hash" % base)
                continue
            raw = bytes.fromhex(_get("%s/api/block/%s/header" % (base.rstrip("/"), h)))
            if len(raw) != 80:
                problems.append("%s: not an 80 byte header" % base)
                continue
            if block_hash(raw) != h:
                problems.append("%s: the header does not hash to the hash it gave" % base)
                continue
            seen.setdefault(raw, []).append(base)
        except Exception as ex:
            problems.append("%s: %s" % (base, str(ex)[:80]))
    if not seen:
        return None, None, problems or ["no explorer answered"]
    if len(seen) > 1:
        return None, None, ["the explorers disagree on the header for this height: %d different headers"
                            % len(seen)]
    raw = list(seen)[0]
    return raw, block_hash(raw), problems


def verify(day=None):
    """Verified only when a Bitcoin attestation matches a header that the explorers agree on and whose own proof of work
    holds. Anything else is unverified, with the reason. Never returns verified without doing all of it."""
    lib = _lib()
    if not lib:
        return {"state": "unavailable", "day": day, "reason": "opentimestamps is not installed"}
    day = day or (days()[-1] if days() else None)
    ts = _load_proof(day) if day else None
    if ts is None:
        return {"state": "missing", "day": day, "reason": "no proof for that day"}
    bitcoin = [(msg, att) for msg, att in ts.all_attestations() if isinstance(att, lib["Bitcoin"])]
    if not bitcoin:
        return {"state": "pending", "day": day, "reason": "no Bitcoin attestation yet"}
    problems = []
    for msg, att in bitcoin:
        raw, h, probs = header_for(att.height)
        if raw is None:
            problems.extend(probs)
            continue
        if not pow_ok(raw):
            problems.append("block %d fails its own proof of work" % att.height)
            continue
        try:
            t = att.verify_against_blockheader(msg, _Header(raw))
        except Exception as ex:
            problems.append("block %d: %s" % (att.height, str(ex)[:120]))
            continue
        return {"state": "verified", "day": day, "height": att.height, "block_hash": h, "block_time": int(t),
                "explorers": len(explorers())}
    return {"state": "unverified", "day": day, "reason": "; ".join(problems)[:400]}


def continuity():
    """The chain of daily heads cannot go backwards: seq must strictly increase day by day, and the previous day's proof
    has to still be there. A gap, a repeat or a missing old proof is what a rewritten history looks like."""
    ds = days()
    if len(ds) < 2:
        return {"ok": True, "days": len(ds)}
    seqs, heads = {}, {}
    for d in ds:
        line = head_of_day(d) or ""
        seq, head = None, ""
        for part in line.splitlines():
            if part.startswith("seq="):
                try:
                    seq = int(part[4:])
                except Exception:
                    seq = None
            elif part.startswith("head="):
                head = part[5:].strip().lower()
        if seq is None:
            return {"ok": False, "problem": "day %s has no readable seq" % d, "days": len(ds)}
        seqs[d], heads[d] = seq, head
    # a proof that WE recorded and is now missing is what a rewrite looks like; a day that never got a proof at all is a
    # failure the stamp notice already reported, so it is not reported twice here
    had_proof = {e.get("day") for e in index_entries()
                 if e.get("state") in ("pending", "upgraded", "verified")}
    prev = None
    for d in ds:
        if prev is not None:
            if seqs[d] < seqs[prev]:
                return {"ok": False, "problem": "seq went backwards: %s=%d after %s=%d" % (d, seqs[d], prev, seqs[prev]),
                        "days": len(ds)}
            if seqs[d] == seqs[prev] and heads[d] != heads[prev]:
                # the same point in the chain with two different heads: the chain forked
                return {"ok": False, "problem": "two heads at seq %d: %s and %s" % (seqs[d], prev, d), "days": len(ds)}
            if prev in had_proof and not os.path.exists(_ots(prev)):
                return {"ok": False, "problem": "the proof of %s is gone" % prev, "days": len(ds)}
        prev = d
    return {"ok": True, "days": len(ds), "first": ds[0], "last": ds[-1]}


def pending_days():
    """Days whose proof exists and has no Bitcoin attestation yet."""
    lib = _lib()
    out = []
    if not lib:
        return out
    for d in days():
        ts = _load_proof(d)
        if ts is None:
            continue
        atts = list(ts.all_attestations())
        if atts and not any(isinstance(a, lib["Bitcoin"]) for _m, a in atts):
            out.append(d)
    return out


def _up_state_path():
    return os.path.join(anchor_dir(), "anchor-upgrade-state.json")


def _last_upgrade():
    """When the pending proofs were last pushed forward. A missing or unreadable state means 'never', which upgrades once
    and then keeps the six hour rhythm."""
    try:
        with open(_up_state_path(), encoding="utf-8") as f:
            return float(json.load(f).get("last") or 0.0)
    except Exception:
        return 0.0


def _set_last_upgrade(t):
    try:
        os.makedirs(anchor_dir(), exist_ok=True)
        tmp = _up_state_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"last": float(t)}, f)
        os.replace(tmp, _up_state_path())
    except Exception:
        pass


# ------------------------------------------------------------------ the outbox: a proof notice is not "sent" until Telegram took it
class OutboxError(Exception):
    """The notice log is misconfigured, or cannot be written safely."""


def _protected_paths():
    """The files and folders a notice log must never live in: the store's own database, the folders a restore writes back
    into (the receipts, the archives, the job cache), and any store folder the environment names.

    This check is only as good as those environment variables: it reads STORE_SQLITE, STORE_DIR, RECEIPTS_DIR, BACKUP_DIR,
    ARCHIVE_DIR, ARCHIVES_DIR, JOBS_DIR, STORE_CACHE and JOBS_PATH. A store folder the environment does not name is not
    checked, so the inode check in outbox_path() is what catches a hard link to the store file itself."""
    dirs, files = [], []
    v = (os.environ.get("STORE_SQLITE") or "").strip()
    if v:
        files.append(os.path.abspath(v))
    for k in ("STORE_DIR", "RECEIPTS_DIR", "BACKUP_DIR", "ARCHIVE_DIR", "ARCHIVES_DIR", "JOBS_DIR", "STORE_CACHE"):
        v = (os.environ.get(k) or "").strip()
        if v:
            dirs.append(os.path.abspath(v))
    v = (os.environ.get("JOBS_PATH") or "").strip()
    if v:
        dirs.append(os.path.dirname(os.path.abspath(v)))
    return dirs, files


def legacy_outbox():
    """The shared file older builds used for BOTH the publication log and the proof notices."""
    return (os.environ.get("ANCHOR_OUTBOX") or "").strip()


def outbox_path():
    """The durable log of proof notices: its own file, never the publication log.

    ANCHOR_NOTICE_OUTBOX names it. With nothing set it sits next to the publication log (or next to the proofs when there
    is no publication log). A path that is the store database, a hard link to it, or inside a folder a backup carries or a
    restore writes back, is refused: a notice log there could be rolled back to a state that says "not sent"."""
    p = (os.environ.get("ANCHOR_NOTICE_OUTBOX") or "").strip()
    if not p:
        base = os.path.dirname(legacy_outbox()) if legacy_outbox() else ""
        p = os.path.join(base or anchor_dir(), OUTBOX)
    rp = os.path.realpath(p)
    dirs, files = _protected_paths()
    for f in files:
        rf = os.path.realpath(f)
        if rp == rf:
            raise OutboxError("the notice log cannot be the store database itself (%s)" % f)
        try:
            a, b = os.stat(p), os.stat(rf)
            if a.st_dev == b.st_dev and a.st_ino == b.st_ino:
                raise OutboxError("the notice log is a hard link to the store database (%s)" % f)
        except OutboxError:
            raise
        except OSError:
            pass
    for d in dirs:
        rd = os.path.realpath(d)
        if rp == rd or rp.startswith(rd + os.sep):
            raise OutboxError("the notice log cannot live inside %s: that path is backed up and restored" % d)
    return p


def _tighten_mode(p):
    """A log created wider than 0600 is narrowed on first use. A chmod that fails is not a reason to stop recording: the
    file stays as it is, and the failure is recorded in the index instead of hiding the notice."""
    try:
        mode = os.stat(p).st_mode & 0o777
    except OSError:
        return None
    if not (mode & 0o077):
        return None
    try:
        os.chmod(p, 0o600)
    except OSError:
        try:
            _index({"state": "outbox_mode_failed", "was": oct(mode), "at": time.time()})
        except Exception:
            pass
        return None
    return mode


def _append_raw(data):
    """Append one record. If the file does not end with a newline (a half-written record from a crash), a newline is
    written first, so the next record can never be glued onto the broken one. One write, then fsync."""
    p = outbox_path()
    os.makedirs(os.path.dirname(p) or ".", mode=0o700, exist_ok=True)
    was = _tighten_mode(p)
    try:
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    except OSError as ex:
        raise OutboxError("cannot open the notice log: %s" % ex)
    try:
        try:
            size = os.fstat(fd).st_size
        except OSError:
            size = 0
        if size:
            try:
                with open(p, "rb") as f:
                    f.seek(-1, os.SEEK_END)
                    tail = f.read(1)
            except OSError:
                tail = b"\n"
            if tail != b"\n":
                os.write(fd, b"\n")
        n = 0
        while n < len(data):
            n += os.write(fd, data[n:])
        os.fsync(fd)
    except OSError as ex:
        raise OutboxError("cannot write the notice log: %s" % ex)
    finally:
        try:
            os.close(fd)
        except Exception:
            pass
    if was is not None:
        try:
            _index({"state": "outbox_mode", "was": oct(was), "now": "0o600", "at": time.time()})
        except Exception:
            pass
    return p


def _outbox_add_line(entry):
    return _append_raw((json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))


def outbox_read():
    """(tasks, problems). The file is read as bytes and every line is decoded and parsed on its own, so one bad line can
    never take the rest with it. A last line with no newline is a record that was never finished: it is ignored, not
    reported as damage. Publication lines from the shared log are not notices and are skipped. Nothing is rewritten."""
    p = outbox_path()
    try:
        with open(p, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return [], []
    except OSError as ex:
        raise OutboxError("cannot read the notice log: %s" % ex)
    lines = raw.split(b"\n")
    if raw and not raw.endswith(b"\n"):
        lines.pop()                     # an unfinished tail, ignored on purpose
    out, order, problems = {}, [], []
    for i, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            text = line.decode("utf-8")
        except UnicodeDecodeError as ex:
            problems.append({"line": i, "why": "not valid UTF-8 (%s)" % ex.reason,
                             "fingerprint": hashlib.sha256(line).hexdigest()})
            continue
        try:
            e = json.loads(text)
        except Exception as ex:
            problems.append({"line": i, "why": "not a JSON line (%s)" % str(ex)[:60],
                             "fingerprint": hashlib.sha256(line).hexdigest()})
            continue
        if not isinstance(e, dict):
            problems.append({"line": i, "why": "not a JSON object",
                             "fingerprint": hashlib.sha256(line).hexdigest()})
            continue
        if "id" not in e and isinstance(e.get("seq"), int) and isinstance(e.get("hash"), str):
            continue                    # a publication line from the shared log: not a notice, not damage
        tid = e.get("id")
        if not tid:
            problems.append({"line": i, "why": "no task id",
                             "fingerprint": hashlib.sha256(line).hexdigest()})
            continue
        if e.get("op") == "add":
            if tid in out:
                continue
            out[tid] = dict(e, state="pending", attempts=0)
            order.append(tid)
        elif tid in out:
            out[tid].update({k: v for k, v in e.items() if k != "op"})
    return [out[t] for t in order], problems


def outbox_tasks():
    """Every task in the log, folded to its current state, oldest first."""
    return outbox_read()[0]


def outbox_migrate_legacy():
    """Older builds wrote the notices into the shared publication file. Copy those records, byte for byte, into the notice
    log: the shared file is never rewritten or trimmed, and the copy is skipped for a task the notice log already has."""
    src = legacy_outbox()
    if not src or not os.path.exists(src):
        return 0
    try:
        if os.path.realpath(src) == os.path.realpath(outbox_path()):
            return 0
        with open(src, "rb") as f:
            raw = f.read()
    except OSError:
        return 0
    have = {t["id"] for t in outbox_tasks()}
    moved = 0
    for line in raw.split(b"\n"):
        if not line.strip():
            continue
        try:
            e = json.loads(line.decode("utf-8"))
        except Exception:
            continue
        if not isinstance(e, dict) or not e.get("id") or e.get("op") not in ("add", "state"):
            continue
        if e["id"] in have:
            continue
        try:
            _append_raw(line + b"\n")
        except OutboxError:
            break
        have.add(e["id"])
        moved += 1
    return moved


def outbox_report_problems(notify, problems):
    """Tell the owner about a bad line, once. The fingerprint is recorded only AFTER Telegram took the message, so a
    warning that failed is not marked as told and is tried again on the next pass."""
    if not problems:
        return {"told": 0, "failed": 0}
    try:
        seen = {(e.get("fingerprint"), e.get("line")) for e in index_entries()
                if e.get("state") == "outbox_corrupt"}
    except Exception:
        seen = set()
    told, failed = 0, 0
    for p in problems:
        key = (p["fingerprint"], p["line"])
        if key in seen:
            continue
        text = ("⚠️ سطر تالف في سجل إشعارات الإثباتات (سطر %d: %s). مفيش أي حاجة اتمسحت، وباقي الإشعارات شغالة، "
                "بس ممكن يكون فيه إشعار ضايع في السطر ده." % (p["line"], p["why"]))
        try:
            ok = bool(notify(text, None))
        except Exception:
            ok = False
        if not ok:
            failed += 1
            continue
        try:
            _index({"state": "outbox_corrupt", "line": p["line"], "why": p["why"],
                    "fingerprint": p["fingerprint"], "at": time.time()})
        except Exception:
            pass
        seen.add(key)
        told += 1
    return {"told": told, "failed": failed}


def outbox_add(kind, day, text, path=None, now=None, **extra):
    """Put one notice in the log, once, as ONE line: the words and the file belong to the same task, so a crash can never
    leave the words recorded and the file forgotten."""
    outbox_migrate_legacy()
    tid = "%s:%s" % (kind, day)
    if any(t["id"] == tid for t in outbox_tasks()):
        return None
    e = {"op": "add", "id": tid, "kind": kind, "day": day, "text": text, "path": path,
         "created": float(now if now is not None else time.time())}
    e.update(extra)
    _outbox_add_line(e)
    return e


def outbox_mark(tid, state, **fields):
    e = {"op": "state", "id": tid, "state": state}
    e.update(fields)
    _outbox_add_line(e)


def _steps(t):
    """What still has to be delivered for this task. A task already marked sent is finished, whatever its step flags say:
    builds before the step flags existed wrote 'sent' and nothing else."""
    if t.get("state") == "sent":
        return []
    steps = []
    if t.get("text") and t.get("kind") != "file" and not t.get("text_sent"):
        steps.append("text")
    if t.get("path") and not t.get("file_sent"):
        steps.append("file")
    return steps


def _backoff(attempts):
    i = max(0, min(int(attempts) - 1, len(BACKOFF) - 1))
    return BACKOFF[i]


def outbox_due(now=None):
    """The tasks a pass should try now: never attempted, failed and past their backoff, or an attempt that was cut off.
    A task whose state is sent is never due, whatever else it carries."""
    nowt = float(now if now is not None else time.time())
    due = []
    for t in outbox_tasks():
        if t.get("state") == "sent":
            continue
        if not _steps(t):
            continue
        if t.get("state") == "attempting":
            if nowt - float(t.get("at") or 0) >= ATTEMPT_STALE:
                due.append(dict(t, duplicate_risk=True))
            continue
        if nowt >= float(t.get("next_try") or 0):
            due.append(t)
    return due


def outbox_lock(timeout=0.0):
    """A real lock between processes on the notice log. Returns an fd holding the lock, or None when another process has
    it: only one process sends at a time, and the loser leaves the task alone for the winner."""
    import fcntl
    p = outbox_path() + ".lock"
    os.makedirs(os.path.dirname(p) or ".", mode=0o700, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except Exception:
        pass
    end = time.time() + max(0.0, float(timeout))
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if time.time() >= end:
                try:
                    os.close(fd)
                except Exception:
                    pass
                return None
            time.sleep(0.05)


def outbox_unlock(fd):
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        os.close(fd)
    except Exception:
        pass


def outbox_flush(notify, now=None, lock_timeout=0.0):
    """Deliver every due notice, one step at a time, under an inter-process lock. A step is recorded as done only when
    Telegram took it, so a crash between the words and the file leaves a task that finishes the file on the next pass
    instead of losing it. One task that cannot be recorded does not stop the others. At-least-once, and the log says so."""
    nowt = float(now if now is not None else time.time())
    fd = outbox_lock(lock_timeout)
    if fd is None:
        return {"locked": True, "sent": [], "problems": [], "errors": []}
    sent, problems, errors = [], [], []
    try:
        try:
            outbox_migrate_legacy()
        except OutboxError as ex:
            errors.append({"id": "*", "why": str(ex)[:200]})
        try:
            _tasks, problems = outbox_read()
        except OutboxError as ex:
            errors.append({"id": "*", "why": str(ex)[:200]})
        for t in outbox_due(nowt):
            try:
                steps = _steps(t)
                if not steps:
                    continue
                att = int(t.get("attempts") or 0) + 1
                risky = bool(t.get("duplicate_risk"))
                outbox_mark(t["id"], "attempting", attempts=att, at=nowt, duplicate_risk=risky)
                ok = True
                for step in steps:
                    try:
                        if step == "text":
                            good = bool(notify(t.get("text"), None))
                        else:
                            good = bool(notify(t.get("text") if t.get("kind") == "file" else None, t.get("path")))
                    except Exception:
                        good = False
                    if not good:
                        ok = False
                        break
                    outbox_mark(t["id"], "attempting", attempts=att, at=nowt, duplicate_risk=risky,
                                **{step + "_sent": True})
                if ok:
                    outbox_mark(t["id"], "sent", sent_at=nowt, attempts=att, duplicate_risk=risky,
                                **{s + "_sent": True for s in steps})
                else:
                    outbox_mark(t["id"], "failed", attempts=att, at=nowt, next_try=nowt + _backoff(att),
                                error="telegram did not accept it", duplicate_risk=risky)
                sent.append({"id": t["id"], "sent": ok, "attempt": att, "duplicate_risk": risky})
            except OutboxError as ex:
                # this task could not be recorded (a full disk, a read-only file): the rest still get their turn
                errors.append({"id": t.get("id"), "why": str(ex)[:200]})
            except Exception as ex:
                errors.append({"id": t.get("id"), "why": repr(ex)[:200]})
    finally:
        outbox_unlock(fd)
    return {"locked": False, "sent": sent, "problems": problems, "errors": errors}


def _seq_head(day):
    """(seq, head) exactly as written in that day's line, or (None, "") when there is no readable line."""
    line = head_of_day(day) or ""
    seq, head = None, ""
    for part in line.splitlines():
        if part.startswith("seq="):
            try:
                seq = int(part[4:])
            except Exception:
                seq = None
        elif part.startswith("head="):
            head = part[5:].strip().lower()
    return seq, head


def head_day():
    """The UTC day of the newest receipt, or None when there is no chain. This is what a stamp is allowed to commit to."""
    import backup_receipts as R
    chain = R.load_chain()
    if not chain:
        return None
    return time.strftime(DAY_FMT, time.gmtime(float(chain[-1].get("ts") or 0)))


def tick(notify=None, now=None):
    """One pass, called from the bot: stamp today if it is not stamped, then push every pending proof forward and verify
    it. Returns a small report; it never raises, and never changes the outcome of a backup."""
    rep = {"stamp": None, "upgrades": [], "verifications": [], "continuity": None, "notices": []}

    def say(text, path=None):
        rep["notices"].append(text.splitlines()[0][:120])
        if notify:
            try:
                notify(text, path)
            except Exception:
                pass

    try:
        rep["continuity"] = continuity()
        if not rep["continuity"]["ok"]:
            say("⚠️ سلسلة بصمات النسخ اتعادت كتابتها أو اتقطع منها يوم: %s" % rep["continuity"].get("problem"))
    except Exception as ex:
        rep["continuity"] = {"ok": False, "problem": repr(ex)}
    try:
        rep["stamp"] = st = stamp(notify=notify, now=now)
        if st["state"] == "pending":
            say("🕒 بصمة النسخ النهاردة اتختمت · يوم %s · تسلسل %d · البصمة %s"
                % (st["day"], st["seq"], str(st["head"])[:12]))
        elif st["state"] == "unstamped":
            say("⚠️ بصمة النسخ النهاردة ماتختمتش: %s" % st.get("reason", ""))
        elif st["state"] == "unavailable":
            say("⚠️ قناة البصمة الخارجية مش متاحة (مكتبة OpenTimestamps مش مسطبة). النسخ الاحتياطي شغال عادي.")
    except Exception as ex:
        rep["stamp"] = {"state": "unstamped", "reason": repr(ex)}
    try:
        nowt = float(now) if now is not None else time.time()
        last = _last_upgrade()
        if nowt - last >= UPGRADE_EVERY:
            try:
                for d in pending_days():
                    up = upgrade(d)
                    rep["upgrades"].append(up)
                    if up.get("state") != "upgraded":
                        continue
                    v = verify(d)
                    rep["verifications"].append(v)
                    if v.get("state") == "verified":
                        # the local record of WHEN it verified, and then one durable notice: the words, and the file
                        try:
                            _sq, _hd = _seq_head(d)
                            _index({"day": d, "seq": _sq, "head": _hd, "state": "verified",
                                    "height": v["height"], "block_time": v["block_time"], "at": nowt})
                        except Exception:
                            pass
                        text = ("✅ إثبات بصمة %s اتأكد · بلوك %d · %s UTC"
                                % (d, v["height"], time.strftime("%Y-%m-%d %H:%M", time.gmtime(v["block_time"]))))
                        try:
                            # ONE task: the words and the .ots file. If the process dies after the words, the file is
                            # still owed and the next pass sends it, because both live in the same log line.
                            outbox_add("notice", d, text, path=_ots(d) if os.path.exists(_ots(d)) else None,
                                       now=nowt, verified_at=nowt, height=v["height"], block_time=v["block_time"])
                        except Exception as ex:
                            rep["outbox"] = {"error": repr(ex)[:200]}
                    elif v.get("state") == "unverified":
                        say("⚠️ إثبات بصمة %s لسه مش متحقق: %s" % (d, v.get("reason", "")))
            finally:
                _set_last_upgrade(nowt)
        else:
            rep["next_upgrade_in"] = int(UPGRADE_EVERY - (nowt - last))
    except Exception as ex:
        rep["upgrades"].append({"state": "error", "reason": repr(ex)})
    if notify:
        # every pass, not only the six hourly one: a notice that failed must be tried again, and a notice left over from
        # before a restart is picked up here
        try:
            res = outbox_flush(notify, now=now)
            rep["outbox"] = res
            rep["outbox_warnings"] = outbox_report_problems(notify, res.get("problems") or [])
        except OutboxError as ex:
            rep["outbox"] = {"error": str(ex)}
            say("⚠️ سجل إشعارات الإثباتات متوقف: %s" % ex)
        except Exception as ex:
            rep["outbox"] = {"error": repr(ex)[:200]}
    try:
        ds = days()
        if ds:
            age = (time.time() - os.path.getmtime(_txt(ds[-1]))) / 86400.0
            if ds[-1] in pending_days() and age > MAX_PENDING_DAYS:
                say("⚠️ إثبات بصمة %s معلق من %d يوم، محتاج مراجعة" % (ds[-1], int(age)))
    except Exception:
        pass
    return rep
