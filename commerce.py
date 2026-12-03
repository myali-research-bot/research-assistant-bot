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
    "point_egp": 1,                               # 1 point = 1 EGP of student price
    "merchant_factor": 0.60,                      # 40% off the student price
    "pay": {"vodafone": "01065504154", "orange": "01212961683", "instapay": "01212961683"},
    "packs": {"A": {"egp": 1000, "points": 1000, "days": 30}, "B": {"egp": 1500, "points": 1000, "days": 0}},
    "refund_fee_egp": 50,
    "hold_max_age": 7200,
    "lock": {"t1": [3, 900], "t2": [6, 3600], "freeze": 10, "tg_window": [5, 600]},
    "prices": {   # service -> list of (max_units, student_egp); units = pages, or 1 for flat services
        "research": [[5, 30], [10, 50], [20, 80], [30, 120]],
        "cv": [[1, 60]],
        "translate": [[5, 20], [15, 40]], "summarize": [[5, 20], [15, 40]], "rewrite": [[5, 20], [15, 40]],
        "pptx": [[1, 50]], "format": [[1, 25]], "cite": [[1, 25]], "quiz": [[1, 15]],
    },
}
_cfg = {"v": None, "ts": 0}
def cfg():
    if _cfg["v"] is not None and time.time() - _cfg["ts"] < 120: return _cfg["v"]
    c = json.loads(json.dumps(DEFAULT_CFG))
    try:
        o = S.get("config/commerce.json", None)
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, dict) and isinstance(c.get(k), dict): c[k].update(v)
                else: c[k] = v
    except Exception: pass
    _cfg["v"], _cfg["ts"] = c, time.time(); return c

# ---------------------------------------------------------------- prices
def student_price(service, units=1):
    """Student price in EGP for a service and size, or None when the size is above the table (not sellable)."""
    tiers = cfg()["prices"].get(service)
    if not tiers: return None
    for mx, egp in tiers:
        if units <= mx: return egp
    return None
def points_for(service, units, merchant):
    p = student_price(service, units)
    if p is None: return None
    pts = p / cfg()["point_egp"]
    if merchant: pts = pts * cfg()["merchant_factor"]
    return int(round(pts))

# ---------------------------------------------------------------- ledger
ENT = {}   # acct -> list of entries (cache; the files are the truth)
def _safe(s): return re.sub(r"[^A-Za-z0-9_.-]", "_", str(s))[:80]
def load_account_ledger(acct):
    with LOCK: ENT[acct] = sorted([e for e in S.listdir(f"ledger/{acct}") if isinstance(e, dict)], key=lambda e: (e.get("ts", 0), e.get("id", "")))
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
            if e["id"] == "e-" + _safe("hold-" + job_key): return e   # replay after restart: same hold
        if points <= 0: raise Refused("price")
        if balance(acct, now) < points: raise Refused("insufficient")
        return append(acct, "hold", points, key="hold-" + job_key, now=now, job=job_key)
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
def refund(acct, points, ref, now=None, note=""):
    """Manual owner refund: removes points; EGP returned = points*point_egp minus the fixed fee, recorded on the entry."""
    if not _valid_amount(points): raise Refused("amount")
    egp = max(0, points * cfg()["point_egp"] - cfg()["refund_fee_egp"])
    if balance(acct, now) < points: raise Refused("insufficient")
    return append(acct, "refund", points, key=f"refund-{ref}", now=now, egp_back=egp, fee=cfg()["refund_fee_egp"], note=note)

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
def valid_pin(pin): return bool(re.fullmatch(r"\d{8}", pin or "")) and len(set(pin)) > 2 and pin not in ("12345678", "87654321", "01234567")
def gen_pin():
    while True:
        p = "".join(str(secrets.randbelow(10)) for _ in range(8))
        if valid_pin(p): return p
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
    for a in list(S.listdir("accounts")) + list(S.listdir("accounts_revoked")):
        if isinstance(a, dict) and a.get("key") and names_similar(k, a["key"]): return False, "taken"
    return True, ""
def resolve(ident):
    """The account record for a login name, or None. Only the name works as a login identifier."""
    k = norm_name(ident)
    if not k: return None
    idx = S.get(f"names/{_name_key(k)}.json", None)
    return get_account(str(idx.get("no"))) if isinstance(idx, dict) and idx.get("no") else None
def find(ref):
    """Owner commands: an internal account number or a name."""
    ref = str(ref or "").strip()
    a = get_account(ref) if re.fullmatch(r"\d{4}", ref) else None
    return a or resolve(ref)
def create_account(name, tg_id=None):
    """Owner approval creates a merchant under a chosen, unique name. Returns (account_id, pin): the id is internal (ledger key); the PIN is shown once and only its hash is stored."""
    ok, why = check_name(name)
    if not ok: raise Refused("name_" + why)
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
        pin = gen_pin(); salt = secrets.token_hex(16)
        rec = {"no": no, "name": name.strip(), "key": k, "salt": salt, "h": _hash(pin, salt), "tg": tg_id, "status": "active", "fails": 0, "lock_until": 0, "created": time.time()}
        if S.create(f"accounts/{no}.json", rec) is not True:
            try: S.delete(f"names/{_name_key(k)}.json")   # give the name back
            except Exception: pass
            raise StoreError("account create failed")
        _detach_others(tg_id, no)
        return no, pin
def get_account(no):
    a = S.get(f"accounts/{no}.json", None)
    return a if isinstance(a, dict) else None
def _save_account(a):
    if not S.put(f"accounts/{a['no']}.json", a): raise StoreError("account save failed")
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
        ok = bool(re.fullmatch(r"\d{8}", pin or "")) and hmac.compare_digest(_hash(pin, a["salt"]), a["h"])
        if not ok:
            a["fails"] = a.get("fails", 0) + 1
            if a["fails"] >= c["freeze"]: a["status"] = "frozen"
            elif a["fails"] >= c["t2"][0]: a["lock_until"] = now + c["t2"][1]
            elif a["fails"] >= c["t1"][0]: a["lock_until"] = now + c["t1"][1]
            _save_account(a); return ("bad",)
        old = a.get("tg"); a["tg"] = tg_id; a["fails"] = 0; a["lock_until"] = 0; a["last_login"] = now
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
def account_of_tg(tg_id):
    for a in S.listdir("accounts"):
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
