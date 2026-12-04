"""Gift codes and invite-a-friend. Both pay in wallet credit through the append-only ledger with idempotent keys, so a repeat, a double tap or a
race can never credit twice. A code is worth `value` in the account's own unit (EGP credit for students, points for merchants).
Defaults (test bot, owner may change in config/promo.json): invitee bonus 10, referrer reward 20, both paid when the invitee's FIRST payment is approved."""
import re, time, json, threading
S = None; C = None
LOCK = threading.Lock()
DEFAULTS = {"invitee": 10, "referrer": 20, "code_days": 30, "code_max": 1}
def init(store, commerce):
    global S, C; S, C = store, commerce
def cfg():
    c = dict(DEFAULTS)
    try:
        o = S.get("config/promo.json", None)
        if isinstance(o, dict): c.update({k: v for k, v in o.items() if k in c and isinstance(v, int) and v >= 0})
    except Exception: pass
    return c
TRIES = 5; TRIES_WIN = 3600
def _fail_key(acct): return f"codefail/{C._safe(acct)}.json"
def _fails(acct):
    """(wrong codes in the current hour, window start). A read failure counts as zero: it can never lock a real user out."""
    try: d = S.get(_fail_key(acct), None)
    except Exception: return 0, time.time()
    if not isinstance(d, dict): return 0, time.time()
    try: n = int(d.get("n") or 0); ts = float(d.get("ts") or 0)
    except Exception: return 0, time.time()
    if time.time() - ts > TRIES_WIN: return 0, time.time()
    return n, ts
def _fail_add(acct):
    n, ts = _fails(acct)
    try: S.put(_fail_key(acct), {"n": n + 1, "ts": ts})
    except Exception: pass
def _fail_clear(acct):
    try: S.delete(_fail_key(acct))
    except Exception: pass
def norm(code): return re.sub(r"[^A-Z0-9_-]", "", (code or "").upper())[:20]
def _used(code):
    """Uses recorded for a code. A failed read raises (never a confident zero); an older store without `strict` still works."""
    try: return len(S.listdir(f"codes_used/{code}", strict=True))
    except TypeError: return len(S.listdir(f"codes_used/{code}"))
def _codes():
    d = S.get("config/codes.json", None); return d if isinstance(d, dict) else {}

# ------------------------------------------------------------------ owner side
def create_code(code, value, max_uses=None, days=None):
    code = norm(code); c = cfg()
    if len(code) < 6: return False, "الكود لازم يكون 6 حروف أو أرقام على الأقل (إنجليزي)."
    if not (1 <= value <= 1000): return False, "قيمة الكود لازم تكون بين 1 و1000."
    max_uses = c["code_max"] if max_uses is None else max_uses; days = c["code_days"] if days is None else days
    if not (1 <= max_uses <= 10000) or not (0 <= days <= 365): return False, "عدد الاستخدامات أو الأيام برا الحدود."
    with LOCK:
        d = _codes()
        if code in d: return False, "الكود ده موجود قبل كده."
        d[code] = {"value": int(value), "max": int(max_uses), "exp": int(time.time() + days * 86400) if days else 0, "active": True, "ts": int(time.time())}
        if not S.put("config/codes.json", d): return False, "معرفتش أحفظ الكود دلوقتي، جرّب تاني."
    return True, f"✅ الكود {code}: {value} رصيد، لحد {max_uses} استخدام" + (f"، صالح {days} يوم" if days else "، بدون انتهاء") + "."
def disable_code(code):
    code = norm(code)
    with LOCK:
        d = _codes()
        if code not in d: return False, "الكود مش موجود."
        d[code]["active"] = False
        return (True, f"الكود {code} اتوقف.") if S.put("config/codes.json", d) else (False, "معرفتش أحفظ التغيير، جرّب تاني.")
def list_codes():
    d = _codes()
    if not d: return "مفيش أكواد."
    out = []
    for k, v in d.items():
        try: used = _used(k) if S.ON else 0
        except Exception: used = "?"   # a failed read must not print a confident zero
        out.append(f"• {k}: {v['value']} رصيد، استخدم {used}/{v['max']}" + ("" if v.get("active") else " (موقوف)") + (" (منتهي)" if v.get("exp") and v["exp"] < time.time() else ""))
    return "\n".join(out)

# ------------------------------------------------------------------ user side
def redeem(acct, code):
    """(ok, user text). One use per account, global max, expiry, active flag. A ledger failure leaves nothing behind."""
    code = norm(code)
    if not code: return False, "اكتب الكود صح (حروف إنجليزي وأرقام)."
    if _fails(acct)[0] >= TRIES: return False, "استنى شوية وجرّب تاني."   # too many wrong codes from this account in the last hour
    d = _codes(); c = d.get(code)
    if not c or not c.get("active"):   # same answer for wrong and disabled: no guessing hints
        _fail_add(acct); return False, "الكود ده مش صحيح أو مش شغال."
    if c.get("exp") and c["exp"] < time.time():
        _fail_add(acct); return False, "الكود ده انتهت صلاحيته."
    path = f"codes_used/{code}/{C._safe(acct)}.json"
    with LOCK:   # create and count are one step: two people redeeming at the same moment must not both pass the limit
        r = S.create(path, {"acct": acct, "ts": int(time.time())})
        if r == "exists": _fail_add(acct); return False, "انت استخدمت الكود ده قبل كده."
        if r is not True: return False, "معرفتش أسجّل الكود دلوقتي، جرّب تاني بعد شوية."
        try: used = _used(code)
        except Exception:
            try: S.delete(path)
            except Exception: pass
            return False, "معرفتش أتأكد من عدد استخدامات الكود دلوقتي، جرّب تاني بعد شوية. مفيش حاجة اتخصمت."
        if used > c["max"]:
            S.delete(path); _fail_add(acct); return False, "الكود ده خلص عدد استخداماته."
    try:
        C.append(acct, "topup", c["value"], key=f"code-{code}-{acct}", pack="G", exp=None, ref=code, egp=c["value"], note="gift code")
    except Exception:
        try: S.delete(path)
        except Exception: pass
        return False, "معرفتش أضيف الرصيد دلوقتي، جرّب تاني. مفيش حاجة اتسجلت."
    _fail_clear(acct)
    return True, f"🎉 اتضاف {c['value']} لرصيدك.\nرصيدك دلوقتي: {C.balance(acct)}"

def capture_ref(cid, payload, is_new):
    """Remember who invited this chat. Only for a brand-new user, never self, never overwritten."""
    m = re.fullmatch(r"ref_(\d{3,15})", (payload or "").strip())
    if not m or not is_new: return False
    ref = int(m.group(1))
    if ref == cid: return False
    return S.create(f"refs/{cid}.json", {"ref": ref, "ts": int(time.time()), "status": "pending"}) is True
def on_paid(cid, wallet_of):
    """Call after an owner-approved payment of `cid`. Pays the invite reward once, only on the first approved payment. wallet_of(chat_id)->account or None.
    Returns a list of (chat_id, text) notices. Never raises."""
    notes = []
    try:
        rec = S.get(f"refs/{cid}.json", None)
        if not isinstance(rec, dict) or rec.get("status") != "pending": return notes
        ref = rec["ref"]; c = cfg(); mine = wallet_of(cid); theirs = wallet_of(ref)
        if not mine or not theirs: return notes   # a wallet is missing: stays pending, retried at the next approved payment
        if c["invitee"]: C.append(mine, "topup", c["invitee"], key=f"inv-in-{cid}", pack="G", exp=None, ref="invited", egp=c["invitee"], note="invite bonus"); notes.append((cid, f"🎁 هدية الدعوة: اتضاف {c['invitee']} لرصيدك."))
        if c["referrer"]: C.append(theirs, "topup", c["referrer"], key=f"inv-out-{cid}", pack="G", exp=None, ref=f"invite:{cid}", egp=c["referrer"], note="invite reward"); notes.append((ref, f"🎁 صديقك اللي دعيته دفع أول مرة. اتضاف {c['referrer']} لرصيدك."))
        rec["status"] = "paid"; S.put(f"refs/{cid}.json", rec)   # keys are idempotent: if this write fails the next call cannot pay twice
    except Exception:
        pass
    return notes
