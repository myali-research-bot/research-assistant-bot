"""Commercial layer: point ledger (append-only, idempotent, holds), merchant accounts (4-digit number + 8-digit PIN, hashed), price config.
Pure logic over a store object S with create(path,data)->True|'exists'|False, get(path), put(path,data), listdir(prefix). Free, no external service."""
import time, json, secrets, hashlib, hmac, os, re, threading, unicodedata
import store as S
LOCK = threading.RLock()
class StoreError(Exception): pass
class Refused(Exception):
    def __init__(self, why): super().__init__(why); self.why = why

DEFAULT_CFG = {
    "owner_test_mode": True,                      # only OWNER is charged/tested; everyone else stays free
    "student_signup": True,                       # students may open an account and log in; charging stays gated by owner_test_mode
    "point_egp": 1,                               # 1 point = 1 EGP of student price
    "merchant_factor": 0.60,                      # 40% off the student price
    "pay": {"vodafone": "01065504154", "orange": "01212961683", "instapay": "01212961683"},
    "packs": {"A": {"egp": 1000, "points": 1000, "days": 30}, "B": {"egp": 1200, "points": 1000, "days": 0},
              "VIP": {"egp": 2200, "points": 2500, "days": 0}},
    "refund_fee_egp": 50,
    "hold_max_age": 7200,
    "lock": {"t1": [3, 900], "t2": [6, 3600], "freeze": 10, "tg_window": [5, 600]},
    "prices": {   # service -> list of (max_units, student_egp); units = pages, or 1 for flat services
        "research": [[10, 30], [20, 50], [30, 80], [50, 100]],
        "cv": [[1, 60]],
        "translate": [[10, 20], [20, 40], [40, 70], [70, 100], [200, 150]], "summarize": [[15, 20], [35, 40]], "rewrite": [[15, 20], [35, 40]],
        "pptx": [[1, 50]], "format": [[1, 25]], "cite": [[1, 25]], "quiz": [[1, 15]],
        # Fill a price here (list of [max_units, student_egp]) and the service goes live. Empty = not priced yet:
        # the bot refuses the order for everyone except the owner and quotes no number. Master/PhD is priced by design
        # on WhatsApp, so it is not in this table at all.
        # owner-approved prices (7:06 PM): transcribe 20, convert 15, similarity 20, grammar 20, cv_en 60,
        # tsum 20 up to 5 pages and 40 up to 15. Merchants pay 60% of these, as with every other row.
        "transcribe": [[1, 20]], "convert": [[1, 15]], "similarity": [[1, 20]], "grammar": [[1, 20]],
        "cv_en": [[1, 60]], "tsum": [[5, 20], [15, 40]],
        # defence (owner-approved 1:14 PM): questions 20 up to 15 pages and 40 up to 35; deck 30 and 50 the same way,
        # and above 35 pages the same +5 EGP a page as rewrite. Merchants pay 60% and the owner is never charged.
        "defq": [[15, 20], [35, 40]], "defdeck": [[15, 30], [35, 50]],
    },
}
_cfg = {"v": None, "ts": 0}
def cfg():
    """The config for display paths. A read that failed yields the defaults and is NOT cached, so a later money
    decision still sees the failure (cfg_checked) instead of a cached 'looks fine'."""
    if _cfg["v"] is not None and time.time() - _cfg["ts"] < 120: return _cfg["v"]
    ok, c = cfg_checked()
    return c if ok else json.loads(json.dumps(DEFAULT_CFG))

def cfg_checked():
    """(ok, config). ok=False means the config could not be read at all, and a money decision must refuse: the
    defaults carry owner_test_mode=True, so falling back to them would make a paid run free and silent."""
    if _cfg["v"] is not None and time.time() - _cfg["ts"] < 120: return True, _cfg["v"]
    gc = getattr(S, "get_checked", None)
    try:
        if callable(gc):
            ok, o = gc("config/commerce.json")
            if not ok: return False, None
        else:
            o = S.get("config/commerce.json", None)
    except Exception:
        return False, None
    c = json.loads(json.dumps(DEFAULT_CFG))
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, dict) and isinstance(c.get(k), dict): c[k].update(v)
            else: c[k] = v
    _cfg["v"], _cfg["ts"] = c, time.time(); return True, c

# ---------------------------------------------------------------- prices
TAIL_EGP = 5          # per extra page above the last band, for the services that have a tail
TAILED = ("research", "translate", "rewrite", "summarize", "defq", "defdeck")   # defence work is priced by the document size too
def student_price(service, units=1):
    """Student price in EGP for a service and size, or None when the size is above the table and the service has no tail.
    A tailed service keeps charging: the last band's price plus TAIL_EGP for every page beyond that band."""
    tiers = cfg()["prices"].get(service)
    if not tiers: return None
    for mx, egp in tiers:
        if units <= mx: return egp
    if service in TAILED:
        mx, egp = tiers[-1]
        return egp + TAIL_EGP * (units - mx)
    return None
def points_for(service, units, merchant):
    p = student_price(service, units)
    if p is None: return None
    pts = p / cfg()["point_egp"]
    if merchant: pts = pts * cfg()["merchant_factor"]
    return int(round(pts))

# ---------------------------------------------------------------- ledger
def _strict_list(prefix):
    """A failed read must never look like an empty folder (an empty ledger would be cached as a zero balance)."""
    try: return S.listdir(prefix, strict=True)
    except TypeError: return S.listdir(prefix)
    except Exception as ex: raise StoreError("read failed: " + prefix) from ex
ENT = {}   # acct -> list of entries (cache; the files are the truth)
def _safe(s):
    """File-safe id part. Plain keys stay as they are; anything that needed cleaning or cutting gets a hash of the raw value so two different refs never share an id."""
    import hashlib
    s = str(s); clean = re.sub(r"[^A-Za-z0-9_.-]", "_", s)
    if clean == s and len(s) <= 80: return s
    return clean[:60] + "-" + hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:12]
def load_account_ledger(acct):
    with LOCK: ENT[acct] = sorted([e for e in _strict_list(f"ledger/{acct}") if isinstance(e, dict)], key=lambda e: (e.get("ts", 0), e.get("id", "")))
def entries(acct):
    with LOCK:
        if acct not in ENT: load_account_ledger(acct)
        return list(ENT[acct])
def append(acct, typ, amt, key=None, now=None, **kw):
    """Create one immutable entry. With key it is idempotent (same key twice = same entry, no second write). Raises StoreError if the write cannot be confirmed."""
    with LOCK:
        if acct not in ENT: load_account_ledger(acct)
        eid = ("e-" + _safe(key)) if key else ("u-" + secrets.token_hex(6))
        for e in ENT[acct]:
            if e["id"] == eid: return e
        e = {"id": eid, "type": typ, "amt": amt, "ts": now or time.time(), **kw}
        path = f"ledger/{acct}/{eid}.json"
        r = S.create(path, e)
        if r == "exists":
            got = S.get(path, None)
            if isinstance(got, dict): ENT[acct].append(got); return got
            raise StoreError("exists-unreadable")
        if r is not True: raise StoreError("create failed")
        back = S.get(path, None)
        if not isinstance(back, dict) or back.get("id") != eid: raise StoreError("read-back failed")
        ENT[acct].append(e); ENT[acct].sort(key=lambda x: (x.get("ts", 0), x.get("id", ""))); return e

def compute(ents, now=None):
    """Replay entries -> {'available','held','buckets','open_holds'}. Rules: topup creates a bucket (exp or None);
    a pack-A topup before an older pack-A bucket expires extends that bucket (leftover carries only on timely recharge);
    consumption (settled charges and open holds) takes the earliest-expiring live bucket first; expired leftovers vanish."""
    now = now or time.time()
    ev = sorted(ents, key=lambda e: (e.get("ts", 0), e.get("id", "")))
    released = {e["hold"] for e in ev if e["type"] == "release"}
    settled = {e["hold"] for e in ev if e["type"] == "settle"}
    buckets = []; open_holds = {}
    for e in ev:
        t = e["type"]; ts = e.get("ts", 0)
        if t == "topup":
            exp = e.get("exp")
            if e.get("pack") == "A" and exp:
                for b in buckets:
                    if b["pack"] == "A" and b["exp"] and b["exp"] >= ts and b["rem"] > 0: b["exp"] = exp
            buckets.append({"rem": e["amt"], "exp": exp, "pack": e.get("pack")})
        elif t in ("refund", "expiry"):
            _consume(buckets, e["amt"], ts, ignore_exp=True)
        elif t == "adjust":
            if e["amt"] >= 0: buckets.append({"rem": e["amt"], "exp": None, "pack": "adj"})
            else: _consume(buckets, -e["amt"], ts, ignore_exp=True)
        elif t == "grant":     # owner gives points: a bucket that never expires, marked so the ledger shows where it came from
            if e["amt"] >= 0: buckets.append({"rem": e["amt"], "exp": None, "pack": "grant"})
            else: _consume(buckets, -e["amt"], ts, ignore_exp=True)
        elif t == "hold":
            if e["id"] in released: continue
            _consume(buckets, e["amt"], ts)
            if e["id"] not in settled: open_holds[e["id"]] = e
        elif t == "charge":   # direct charge without hold
            _consume(buckets, e["amt"], ts)
    avail = sum(b["rem"] for b in buckets if b["rem"] > 0 and (not b["exp"] or b["exp"] > now))
    held = sum(h["amt"] for h in open_holds.values())
    return {"available": avail, "held": held, "buckets": buckets, "open_holds": open_holds}
def _consume(buckets, n, ts, ignore_exp=False):
    live = [b for b in buckets if b["rem"] > 0 and (ignore_exp or not b["exp"] or b["exp"] > ts)]
    live.sort(key=lambda b: (b["exp"] is None, b["exp"] or 0))
    for b in live:
        if n <= 0: break
        take = min(b["rem"], n); b["rem"] -= take; n -= take
def balance(acct, now=None): return compute(entries(acct), now)["available"]

def topup(acct, pack, ref, now=None, note=""):
    """Owner-approved top-up. The transfer reference makes it idempotent and flags a duplicate payment (same ref twice = no second credit)."""
    p = cfg()["packs"].get(pack)
    if not p: raise Refused("pack")
    now = now or time.time()
    exp = now + p["days"] * 86400 if p.get("days") else None
    return append(acct, "topup", p["points"], key=f"topup-{ref}", now=now, pack=pack, exp=exp, egp=p["egp"], ref=ref, note=note)
def _valid_amount(x):
    """A real positive whole number of points/EGP. Rejects bool, NaN, inf, strings, None, fractions, zero, negatives and absurd sizes."""
    return isinstance(x, int) and not isinstance(x, bool) and 0 < x <= 1_000_000
def hold(acct, job_key, points, now=None):
    now = now or time.time()
    if not _valid_amount(points): raise Refused("price")
    with LOCK:
        for e in entries(acct):
            if e["id"] == "e-" + _safe("hold-" + job_key):
                if any(x["type"] == "release" and x.get("hold") == e["id"] for x in entries(acct)): raise Refused("released")   # a given-back hold never covers new work
                return e   # replay after restart: same open hold
        if points <= 0: raise Refused("price")
        if balance(acct, now) < points: raise Refused("insufficient")
        e = append(acct, "hold", points, key="hold-" + job_key, now=now, job=job_key)
        # Two writers at once can both pass the balance check above (a restart, or a second copy), and the replay only
        # consumes what a bucket actually holds. So the hold is written first and then measured: if it did not consume
        # its full amount the account could not cover it, and it is given back at once and refused instead of the job
        # running on a silently trimmed hold.
        after = compute(entries(acct), now)["available"]
        before = compute([x for x in entries(acct) if x["id"] != e["id"]], now)["available"]
        if after > before - points:
            try: release(acct, job_key, now=now, why="overdraw guard")
            except Exception: pass
            raise Refused("insufficient")
        return e
def settle(acct, job_key, now=None):
    h = "e-" + _safe("hold-" + job_key)
    with LOCK:
        ents = entries(acct)
        if any(e["type"] == "settle" and e.get("hold") == h for e in ents): pass   # replay: append() returns the same entry
        else:
            if not any(e["id"] == h and e["type"] == "hold" for e in ents): raise Refused("nohold")      # nothing was held for this job
            if any(e["type"] == "release" and e.get("hold") == h for e in ents): raise Refused("released")  # the hold was already given back
    return append(acct, "settle", 0, key="settle-" + job_key, now=now, hold=h)
def release(acct, job_key, now=None, why=""):
    h = "e-" + _safe("hold-" + job_key)
    ents = entries(acct)
    if any(e["type"] == "settle" and e["hold"] == h for e in ents): return None   # already paid for delivered work
    return append(acct, "release", 0, key="release-" + job_key, now=now, hold=h, why=why)
def stale_holds(acct, now=None):
    now = now or time.time()
    return [h for h in compute(entries(acct), now)["open_holds"].values() if now - h["ts"] > cfg()["hold_max_age"]]
def release_orphan_holds(now=None, live_jobs=None):
    """Give back points held by jobs that are no longer running (a crash or a killed batch leaves them open forever).
    Two safety rules: a failed read of the job list releases nothing (a read failure must not look like 'no jobs'),
    and a hold whose job still has a record is never touched. Returns [(account, job)] actually released."""
    now = now or time.time()
    if live_jobs is None:
        try: live_jobs = {str(r.get("jid")) for r in S.listdir("jobs", strict=True) if isinstance(r, dict)}
        except Exception: return []
    out = []
    for a in _strict_list("accounts"):
        if not isinstance(a, dict) or not a.get("no"): continue
        try: open_holds = stale_holds(a["no"], now)
        except Exception: continue
        for h in open_holds:
            key = h.get("job") or ""
            if key and str(key) in live_jobs: continue
            try:
                release(a["no"], key, now=now, why="orphan: job gone")
                out.append((a["no"], key))
            except Exception: pass
    return out
def refund(acct, points, ref, now=None, note=""):
    """Manual owner refund: removes points; EGP returned = points*point_egp minus the fixed fee, recorded on the entry."""
    if not _valid_amount(points): raise Refused("amount")
    egp = max(0, points * cfg()["point_egp"] - cfg()["refund_fee_egp"])
    if balance(acct, now) < points: raise Refused("insufficient")
    return append(acct, "refund", points, key=f"refund-{ref}", now=now, egp_back=egp, fee=cfg()["refund_fee_egp"], note=note)

GRANT_MAX = 100000

def grant(acct, points, ref, now=None, note="", by="owner"):
    """Owner gives points to an account (merchant number or student wallet). Append-only, idempotent by ref, marked as an owner grant."""
    if not _valid_amount(points) or points <= 0 or points > GRANT_MAX: raise Refused("amount")
    now = now or time.time()
    return append(acct, "grant", points, key=f"grant-{ref}", now=now, by=by, note=note)

def spent(acct, now=None):
    """Total points consumed: settled holds (the real spend) plus direct charges and manual refunds."""
    ents = entries(acct); byid = {e["id"]: e for e in ents}; tot = 0
    for e in ents:
        if e["type"] == "settle": tot += (byid.get(e.get("hold")) or {}).get("amt", 0) or 0
        elif e["type"] in ("charge", "refund"): tot += e.get("amt", 0) or 0
    return tot

def granted(acct):
    return sum(e.get("amt", 0) or 0 for e in entries(acct) if e["type"] == "grant")

def summary(acct, now=None):
    """Owner view of one account: total balance (available + held), remaining, consumed, granted, last movement."""
    ents = entries(acct); c = compute(ents, now)
    return {"total": c["available"] + c["held"], "available": c["available"], "held": c["held"],
            "spent": spent(acct, now), "granted": granted(acct), "last": (ents[-1].get("ts") if ents else None), "count": len(ents)}

def reconcile(now=None):
    """Owner report: per merchant available, held, open holds, stale holds, last 5 entries, cache-vs-files mismatch."""
    out = []
    for a in S.listdir("accounts"):
        n = a.get("no")
        if not n: continue
        files = sorted([e for e in S.listdir(f"ledger/{n}") if isinstance(e, dict)], key=lambda e: (e.get("ts", 0), e.get("id", "")))
        c_files = compute(files, now); c_mem = compute(entries(n), now)
        out.append({"no": n, "name": a.get("name", ""), "status": a.get("status"), "available": c_files["available"], "held": c_files["held"],
                    "open_holds": len(c_files["open_holds"]), "stale": len(stale_holds(n, now)), "mismatch": c_files["available"] != c_mem["available"],
                    "last": [(e["type"], e["amt"]) for e in files[-5:]]})
    return out

# ---------------------------------------------------------------- accounts / PIN
def _pepper(): return (os.environ.get("PIN_PEPPER") or hashlib.sha256(("pin:" + os.environ.get("TELEGRAM_TOKEN", "")).encode()).hexdigest()).encode()
def _hash(pin, salt): return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt) + _pepper(), n=2 ** 14, r=8, p=1, dklen=32).hex()
_AR_LETTERS = re.compile(r"[\u0621-\u064A\uFB50-\uFDFF\uFE70-\uFEFF]")
_AR_DIGITS = re.compile(r"[\u0660-\u0669\u06F0-\u06F9]")
_WEAK_PINS = ("12345678", "87654321", "01234567", "abcdefgh", "aaaaaaaa", "password")
def pin_error(pin):
    """Why an 8-character PIN is refused: "" when it is fine. A PIN is English letters and digits only, exactly
    8 characters; Arabic letters, Arabic-Indic digits, spaces, symbols and emoji each get their own code so the bot
    can explain the problem instead of silently converting what he typed."""
    p = pin if isinstance(pin, str) else ""
    if len(p) != 8: return "length"
    if _AR_DIGITS.search(p): return "ar_digits"
    if _AR_LETTERS.search(p): return "ar_letters"
    if any(ch.isspace() for ch in p): return "space"
    if any(not ("a" <= ch.lower() <= "z" or "0" <= ch <= "9") for ch in p): return "symbol"
    if len(set(p.lower())) < 3 or p.lower() in _WEAK_PINS: return "weak"
    return ""
def valid_pin(pin): return pin_error(pin) == ""

# ---- new accounts: a username and a password. The old name + 8-character PIN stays valid forever for the accounts
# that already have one: pin_error is untouched, and login picks the rule from the account record, never from the input.
_USERNAME_OK = "abcdefghijklmnopqrstuvwxyz0123456789."
def username_error(u):
    """Why a username is refused: "" when it is fine. Lowercase latin letters, digits and dots only, it starts with a
    letter, and it is 3 to 20 characters. Each problem gets its own code so the bot can name the exact cause."""
    u = u if isinstance(u, str) else ""
    if not u: return "empty"
    if any(ch.isspace() for ch in u): return "space"
    if _AR_LETTERS.search(u): return "ar_letters"
    if _AR_DIGITS.search(u): return "ar_digits"
    if any("A" <= ch <= "Z" for ch in u): return "upper"
    if any(ch not in _USERNAME_OK for ch in u): return "symbol"
    if not ("a" <= u[0] <= "z"): return "start"
    if not (3 <= len(u) <= 20): return "length"
    return ""
def valid_username(u): return username_error(u) == ""
def password_error(pw):
    """Why a password is refused: "" when it is fine. Eight characters or more, and no upper limit at all."""
    pw = pw if isinstance(pw, str) else ""
    return "" if len(pw) >= 8 else "short"
def valid_password(pw): return password_error(pw) == ""
def password_record(pw1, pw2):
    """The stored form of a password typed twice: {salt, h, auth}. Raises Refused with a code; the password itself is never kept."""
    e = password_error(pw1)
    if e: raise Refused("pw_" + e)
    if (pw1 or "") != (pw2 or ""): raise Refused("pw_mismatch")
    salt = secrets.token_hex(16)
    return {"salt": salt, "h": _hash(pw1, salt), "auth": "password"}
def pin_record(pin1, pin2):
    """The stored form of a PIN the merchant typed twice: {salt, h}. Raises Refused with a code. The plain PIN is never kept."""
    e = pin_error(pin1)
    if e: raise Refused("pin_" + e)
    if (pin1 or "") != (pin2 or ""): raise Refused("pin_mismatch")
    salt = secrets.token_hex(16)
    return {"salt": salt, "h": _hash(pin1, salt)}
def set_pin(no, pin1, pin2):
    """Set or replace a merchant PIN from two typed entries. Never returns or stores the PIN itself."""
    rec = pin_record(pin1, pin2)
    with LOCK:
        a = get_account(no)
        if not a: raise Refused("none")
        a.update(rec); a["fails"] = 0; a["lock_until"] = 0
        _save_account(a); return True
def gen_pin():
    while True:
        p = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
        if valid_pin(p): return p
# ---- merchant phone: the verified Telegram contact number, the recovery identity. Stored only in the private store.
def norm_phone(p):
    """An Egyptian mobile in local form (01xxxxxxxxx) however it was typed: +20…, 0020…, 20…, 1xxxxxxxxx, with spaces, dashes or brackets."""
    d = re.sub(r"\D", "", str(p or "").translate(_DIG))
    if d.startswith("00"): d = d[2:]
    if d.startswith("20"): d = "0" + d[2:]
    elif len(d) == 10 and d.startswith("1"): d = "0" + d
    return d
def valid_phone(p): return bool(re.fullmatch(r"01[0125]\d{8}", norm_phone(p)))
def phone_taken(p):
    n = norm_phone(p)
    for a in list(_strict_list("accounts")) + list(_strict_list("accounts_revoked")):
        if isinstance(a, dict) and a.get("phone") and norm_phone(a["phone"]) == n: return True
    return False
def set_phone(no, phone):
    """Attach a verified phone to an account. Refused when it is not a valid Egyptian mobile or already used by another account."""
    n = norm_phone(phone)
    if not valid_phone(n): raise Refused("phone_invalid")
    with LOCK:
        a = get_account(no)
        if not a: raise Refused("none")
        for o in list(S.listdir("accounts")) + list(S.listdir("accounts_revoked")):
            if isinstance(o, dict) and o.get("no") != no and o.get("phone") and norm_phone(o["phone"]) == n: raise Refused("phone_taken")
        a["phone"] = n
        _save_account(a); return n
# ---- one-time reset codes: sent inside Telegram, 5 minutes, 5 tries, 3 per hour, single use. Only a hash is stored.
CODE_TTL, CODE_TRIES, CODE_PER_HOUR = 300, 5, 3
def _code_hash(no, code): return hmac.new(_pepper(), (str(no) + ":" + str(code)).encode(), hashlib.sha256).hexdigest()
def issue_reset_code(no, now=None):
    """(code, status) with status ok | no_phone | rate | none | store. The caller sends the code to the linked chat and
    may only then say it was sent; if the send fails it must call cancel_reset_code so no live code is left behind."""
    now = now or time.time()
    a = get_account(no)
    if not a: return None, "none"
    if not a.get("phone"): return None, "no_phone"
    rec = S.get(f"resets/{no}.json", {}) or {}
    issued = [t for t in (rec.get("issued") or []) if now - t < 3600]
    if len(issued) >= CODE_PER_HOUR: return None, "rate"
    code = "%06d" % secrets.randbelow(10 ** 6)
    issued.append(now)
    if not S.put(f"resets/{no}.json", {"h": _code_hash(no, code), "exp": now + CODE_TTL, "tries": 0, "used": False, "issued": issued}):
        return None, "store"
    return code, "ok"
def cancel_reset_code(no):
    """The code never reached him: drop it so it is neither live nor counted."""
    rec = S.get(f"resets/{no}.json", {}) or {}
    rec["used"] = True; rec["h"] = ""
    S.put(f"resets/{no}.json", rec)
def verify_reset_code(no, code, now=None):
    """ok | bad | expired | used | attempts | none."""
    now = now or time.time()
    rec = S.get(f"resets/{no}.json", None)
    if not isinstance(rec, dict) or not rec.get("h"): return "none"
    if rec.get("used"): return "used"
    if now > float(rec.get("exp") or 0): return "expired"
    if int(rec.get("tries") or 0) >= CODE_TRIES: return "attempts"
    if hmac.compare_digest(rec["h"], _code_hash(no, str(code or "").strip())):
        rec["used"] = True; S.put(f"resets/{no}.json", rec); return "ok"
    rec["tries"] = int(rec.get("tries") or 0) + 1; S.put(f"resets/{no}.json", rec)
    return "bad"
# ---- account names: the login identifier. Unique after normalizing; similar names are refused.
_AR = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ء": "", "ـ": ""})
_DIG = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
def norm_name(n):
    """Case, spaces, symbols, Arabic letter variants (أإآ=ا، ى=ي، ة=ه، ؤ=و، ئ=ي), diacritics and Arabic-Indic digits are all ignored."""
    n = unicodedata.normalize("NFKC", str(n or "")).translate(_DIG).translate(_AR).lower()
    n = "".join(ch for ch in unicodedata.normalize("NFD", n) if not unicodedata.combining(ch))
    return re.sub(r"[^0-9a-z\u0621-\u064A]", "", n)
def valid_name(n):
    """(ok, why). Letters (Arabic or English) and digits, with spaces . _ - allowed; 3 to 24 characters; at least 2 letters."""
    n = (n or "").strip()
    if not (3 <= len(n) <= 24): return False, "length"
    if any(not (ch.isalnum() or ch in " ._-" or unicodedata.combining(ch)) for ch in n): return False, "chars"
    if sum(1 for ch in n if ch.isalpha()) < 2 or len(norm_name(n)) < 3: return False, "letters"
    return True, ""
def _lev(a, b):
    if len(a) < len(b): a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]
def names_similar(a, b):
    """a, b are normalized. Same, one letter apart (names of 5+ characters), or the same name with different trailing digits."""
    if a == b: return True
    if min(len(a), len(b)) >= 5 and _lev(a, b) <= 1: return True
    ba, bb = a.rstrip("0123456789"), b.rstrip("0123456789")
    return len(ba) >= 4 and ba == bb
def _name_key(k): return hashlib.sha1(k.encode()).hexdigest()[:24]
def check_name(name):
    """(ok, why): why is length|chars|letters|taken. Registered, revoked and frozen accounts all count."""
    ok, why = valid_name(name)
    if not ok: return False, why
    k = norm_name(name)
    if S.get(f"names/{_name_key(k)}.json", None): return False, "taken"
    for a in list(_strict_list("accounts")) + list(_strict_list("accounts_revoked")):
        if isinstance(a, dict) and a.get("key") and names_similar(k, a["key"]): return False, "taken"
    return True, ""
def resolve(ident):
    """The account record for a login identifier, or None. The verified phone or the account name both work."""
    if valid_phone(ident):
        n = norm_phone(ident)
        for a in list(S.listdir("accounts")) + list(S.listdir("accounts_revoked")):
            if isinstance(a, dict) and a.get("phone") and norm_phone(a["phone"]) == n: return a
    k = norm_name(ident)
    if not k: return None
    idx = S.get(f"names/{_name_key(k)}.json", None)
    return get_account(str(idx.get("no"))) if isinstance(idx, dict) and idx.get("no") else None
def find(ref):
    """Owner commands: an internal account number or a name."""
    ref = str(ref or "").strip()
    a = get_account(ref) if re.fullmatch(r"\d{4}", ref) else None
    return a or resolve(ref)
def create_account(name, tg_id=None, phone=None, pin_rec=None, role="m", auto=False):
    """Owner approval creates a merchant under a chosen, unique name. Returns (account_id, pin): the id is internal
    (the ledger key). With pin_rec (the merchant typed his own PIN twice) no PIN is generated and the returned pin is
    None; only salt and hash are stored either way."""
    if not auto:
        ok, why = check_name(name)
        if not ok: raise Refused("name_" + why)
    if phone:
        if not valid_phone(phone): raise Refused("phone_invalid")
        if phone_taken(phone): raise Refused("phone_taken")
    k = norm_name(name)
    with LOCK:
        taken = {a.get("no") for a in S.listdir("accounts")} | {a.get("no") for a in S.listdir("accounts_revoked")}
        for _ in range(200):
            no = str(1000 + secrets.randbelow(9000))
            if no not in taken: break
        else: raise Refused("no free number")
        r = S.create(f"names/{_name_key(k)}.json", {"no": no, "name": name.strip()})
        if r == "exists": raise Refused("name_taken")
        if r is not True: raise StoreError("name reserve failed")
        if auto:
            pin, salt, h = None, "", ""      # no PIN yet: the account opens on first contact, the owner sets one later if he wants
        elif pin_rec:
            pin, salt, h = None, pin_rec["salt"], pin_rec["h"]
        else:
            pin = gen_pin(); salt = secrets.token_hex(16); h = _hash(pin, salt)
        rec = {"no": no, "name": name.strip(), "key": k, "salt": salt, "h": h, "tg": tg_id, "status": "active", "fails": 0, "lock_until": 0, "created": time.time(), "role": role}
        if auto: rec["auto"] = True
        if pin_rec and pin_rec.get("auth"): rec["auth"] = pin_rec["auth"]   # a password account, not an 8-character PIN
        if phone: rec["phone"] = norm_phone(phone)
        if S.create(f"accounts/{no}.json", rec) is not True:
            try: S.delete(f"names/{_name_key(k)}.json")   # give the name back
            except Exception: pass
            raise StoreError("account create failed")
        if tg_id: _mark_link(tg_id, no)   # only once the account really exists
        _detach_others(tg_id, no)
        return no, pin
def attach_identity(no, name, phone=None, pin_rec=None):
    """An account the bot opened on first contact gets the name, verified phone and PIN its owner chose. Same account
    number, same balance: nothing is created twice, and the automatic name is given back."""
    with LOCK:
        a = get_account(no)
        if not a: raise Refused("none")
        k = norm_name(name)
        ok, why = check_name(name)
        if not ok and k != a.get("key"): raise Refused("name_" + why)
        if phone:
            if not valid_phone(phone): raise Refused("phone_invalid")
            for o in list(S.listdir("accounts")) + list(S.listdir("accounts_revoked")):
                if isinstance(o, dict) and o.get("no") != no and o.get("phone") and norm_phone(o["phone"]) == norm_phone(phone):
                    raise Refused("phone_taken")
        old = a.get("key")
        if old != k:
            r = S.create(f"names/{_name_key(k)}.json", {"no": no, "name": name.strip()})
            if r == "exists": raise Refused("name_taken")
            if r is not True: raise StoreError("name reserve failed")
        a.update({"name": name.strip(), "key": k, "auto": False})
        if pin_rec:
            a.update({"salt": pin_rec["salt"], "h": pin_rec["h"], "fails": 0, "lock_until": 0})
            if pin_rec.get("auth"): a["auth"] = pin_rec["auth"]
        if phone: a["phone"] = norm_phone(phone)
        _save_account(a)
        if old and old != k:
            try: S.delete(f"names/{_name_key(old)}.json")   # the automatic name is free again
            except Exception: pass
        return a


def get_account(no):
    a = S.get(f"accounts/{no}.json", None)
    return a if isinstance(a, dict) else None
def _save_account(a):
    if not S.put(f"accounts/{a['no']}.json", a): raise StoreError("account save failed")
def _mark_link(tg_id, no):
    """Remember on the chat that it has had an account. Written before the account link itself, so a link whose
    write fails still leaves the chat marked: it must never fall back to the old per-chat wallet and ask the person
    to pay a second time for a balance that is sitting on his account. Best effort: a failed link is caught by the
    caller anyway, and a successful link makes the marker unnecessary."""
    if tg_id is None: return False
    try: return S.put(f"links/{tg_id}.json", {"no": no, "ts": time.time()}) is True
    except Exception: return False
TGTRY = {}   # tg id -> [timestamps] (in memory; the per-account lock below is the persisted defense)
def login(no, pin, tg_id, now=None):
    """Returns ('ok', acct, old_tg) | ('bad',) | ('locked', seconds) | ('frozen',) | ('slow',). Never says which part was wrong."""
    now = now or time.time(); c = cfg()["lock"]
    w = TGTRY.setdefault(tg_id, []); w[:] = [t for t in w if now - t < c["tg_window"][1]]
    if len(w) >= c["tg_window"][0]: return ("slow",)
    w.append(now)
    a = resolve(no)
    if not a:
        _hash("00000000", "00" * 16); return ("bad",)   # same cost as a real check
    with LOCK:
        a = get_account(a["no"])
        if a["status"] == "frozen" or a["status"] == "revoked": return ("frozen",)
        if a.get("lock_until", 0) > now: return ("locked", int(a["lock_until"] - now))
        # any stored PIN stays usable: a rule added later must never lock out an account that already has one
        if a.get("auth") == "password":
            # a password account: the length rule is the one it was created with, and the hash is the real check
            ok = hmac.compare_digest(_hash(pin or "", a["salt"]), a["h"])
        else:
            # an old numeric PIN: a stray space from a paste still logs in, on THIS branch only. A password account
            # above is compared exactly, because a trailing space is part of a password.
            _p = pin or ""
            ok = (pin_error(_p) in ("", "weak")) and hmac.compare_digest(_hash(_p, a["salt"]), a["h"])
            if not ok and _p != _p.strip():
                ok = (pin_error(_p.strip()) in ("", "weak")) and hmac.compare_digest(_hash(_p.strip(), a["salt"]), a["h"])
        if not ok:
            # Only the account's own chat can escalate its lock. A stranger who knows a merchant's number must never be able
            # to freeze his account or lock him out: that is a denial of service on someone's livelihood, not a brute-force
            # defense. A stranger's wrong guess is still throttled per chat (TGTRY above) and counted in `foreign` so the
            # owner can see it. The PIN check itself is untouched.
            if not a.get("tg") or a.get("tg") == tg_id:   # unclaimed account: no owner to deny, keep the old lockout; claimed: only its own chat
                a["fails"] = a.get("fails", 0) + 1
                if a["fails"] >= c["freeze"]: a["status"] = "frozen"
                elif a["fails"] >= c["t2"][0]: a["lock_until"] = now + c["t2"][1]
                elif a["fails"] >= c["t1"][0]: a["lock_until"] = now + c["t1"][1]
            else:
                f = a.get("foreign") if isinstance(a.get("foreign"), dict) else {}
                f["n"] = int(f.get("n", 0)) + 1; f["last_tg"] = tg_id; f["last_ts"] = now
                a["foreign"] = f
            _save_account(a); return ("bad",)
        old = a.get("tg"); a["tg"] = tg_id; a["fails"] = 0; a["lock_until"] = 0; a["last_login"] = now
        _mark_link(tg_id, a["no"])   # before the link write: if that write fails the chat is still marked
        _save_account(a); _detach_others(tg_id, a["no"]); return ("ok", a["no"], old if old != tg_id else None)
def owner_reset_pin(no):
    with LOCK:
        a = get_account(no)
        if not a: raise Refused("none")
        pin = gen_pin(); a["salt"] = secrets.token_hex(16); a["h"] = _hash(pin, a["salt"]); a["fails"] = 0; a["lock_until"] = 0; a["tg"] = None
        if a["status"] == "frozen": a["status"] = "active"
        _save_account(a); return pin
def owner_set_status(no, status):
    with LOCK:
        a = get_account(no)
        if not a: raise Refused("none")
        a["status"] = status
        if status == "active": a["fails"] = 0; a["lock_until"] = 0
        _save_account(a); return a
def account_of_tg(tg_id, strict=False):
    """The account linked to this chat, or None. strict=True: a failed accounts listing raises (via _strict_list)
    instead of looking like 'this customer has no account' - the caller must then refuse, not charge."""
    src = _strict_list("accounts") if strict else S.listdir("accounts")
    for a in src:
        if a.get("tg") == tg_id and a.get("status") == "active": return a
    return None

def _detach_others(tg_id, keep_no):
    """One chat holds one account at a time: any other account linked to this chat is detached."""
    if tg_id is None: return
    for o in S.listdir("accounts"):
        if isinstance(o, dict) and o.get("tg") == tg_id and o.get("no") != keep_no:
            o["tg"] = None; _save_account(o)
def unlink_tg(tg_id):
    """Logout: detach this Telegram chat from every account it holds. Returns how many were detached."""
    n = 0
    with LOCK:
        for a in S.listdir("accounts"):
            if isinstance(a, dict) and a.get("tg") == tg_id:
                a["tg"] = None; _save_account(a); n += 1
    return n
