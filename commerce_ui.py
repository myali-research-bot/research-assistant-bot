"""Commercial layer UI (owner-test mode): first screen, price before creation, manual payment with owner approve/reject,
merchant accounts, hold/settle/release around jobs, owner commands and alerts. Logic lives in commerce.py (ledger, accounts).
Only chats for which active_for(cid) is true are touched; everyone else keeps the free flow unchanged."""
import time, json, re, math, traceback, secrets, os, hashlib
import commerce as C
import store

B = None            # the bot module (set by init)
PENDING = {}        # cid -> {fn, spec, label}: a request waiting for the price confirmation
SESS = {}           # cid -> merchant account number (cache; the account record in the store is the truth)
class _ThreadOutcome:
    """cid -> True when the job RUNNING IN THIS THREAD delivered its result. Keyed by (cid, thread) so that the next queued job of the same
    chat, started by another thread the moment this one ends, can never clear or overwrite this job's outcome (that race printed a
    'request did not finish' message after a successful delivery)."""
    def __init__(self): self._d = {}; self._l = __import__("threading").Lock()
    def _k(self, cid): return (cid, __import__("threading").get_ident())
    def __setitem__(self, cid, v):
        with self._l: self._d[self._k(cid)] = v
    def __getitem__(self, cid):
        with self._l: return self._d[self._k(cid)]
    def get(self, cid, default=None):
        with self._l: return self._d.get(self._k(cid), default)
    def pop(self, cid, *default):
        with self._l: return self._d.pop(self._k(cid), *default)
    def __contains__(self, cid):
        with self._l: return self._k(cid) in self._d
OUTCOME = _ThreadOutcome()   # see class doc
LOWSENT = {}        # acct -> True while the low-balance alert was already sent
SERVICE = {"cv_build": "cv", "translate": "translate", "summarize": "summarize", "rewrite": "rewrite", "pptx": "pptx", "format": "format", "cite": "cite", "quiz": "quiz",
           "transcribe": "transcribe", "convert": "convert", "similarity": "similarity", "grammar": "grammar", "cv_en": "cv_en", "tsum": "tsum",
           "defq": "defq", "defdeck": "defdeck"}   # named here so a price row for them actually reaches the gate
NAMES = {"research": "بحث", "cv": "سيرة ذاتية", "translate": "ترجمة", "summarize": "تلخيص", "rewrite": "إعادة صياغة", "pptx": "عرض تقديمي", "format": "تنسيق", "cite": "توثيق مراجع", "quiz": "أسئلة مراجعة",
         "transcribe": "تفريغ صوت أو صورة", "convert": "تحويل ملف", "similarity": "فحص تشابه", "grammar": "تدقيق لغوي", "cv_en": "سيرة ذاتية إنجليزي", "tsum": "تلخيص ملف",
         "defq": "أسئلة المناقشة", "defdeck": "عرض المناقشة"}
LOW_BALANCE = 100


def init(bot):
    global B
    B = bot


import promo as PR
def _pr():
    PR.init(store, C); return PR
def wallet_of(chat):
    """The wallet a chat pays/receives with right now: its merchant account when logged in, its student wallet when student, else None."""
    r = get_role(chat)
    if r == "m": return acct_of(chat)
    if r == "s": return f"s{chat}"
    return None
def promo_paid(cid):
    try:
        for chat, txt in _pr().on_paid(cid, wallet_of): say(chat, txt)
    except Exception: traceback.print_exc()
def redeem_code(cid, text):
    w = wallet_of(cid)
    if get_role(cid) is None: return first_screen(cid)
    if not w: return merchant_entry(cid)
    ok, msg = _pr().redeem(w, text); say(cid, msg)
    if ok: B.state.pop(cid, None)
def invite(cid):
    if get_role(cid) is None: return first_screen(cid)
    me = getattr(B, "BOT_USER", None)
    if not me:
        try: me = ((B.tg("getMe") or {}).get("result") or {}).get("username")
        except Exception: me = None
        B.BOT_USER = me
    c = _pr().cfg()
    link = f"https://t.me/{me}?start=ref_{cid}" if me else None
    if not link:
        return B.ask(cid, "مش قادر أجيب رابط الدعوة دلوقتي. جرّب تاني بعد شوية، ولو محتاج الرابط حالًا كلّم الدعم.",
                     [[("🎧 الدعم الفني", "m:report")], [("🏠 القائمة", "m:menu")]])
    txt = f"🎁 ادعُ صديق\nابعت له الرابط ده:\n{link}\n\nلما صديقك يدخل بالرابط ويدفع أول مرة (واتأكد الدفع)، " + (f"هو ياخد {c['invitee']} رصيد وانت تاخد {c['referrer']} رصيد." if c['invitee'] else f"انت تاخد {c['referrer']} رصيد.")
    say(cid, txt)


OWNER_FREE = os.environ.get("OWNER_FREE", "1").strip() != "0"   # the owner's own account is never charged


def active_for(cid):
    """Charging on/off for this chat. Delegates to active_state so there is one place that reads the config;
    a check that could not run answers False here (the money path uses active_state and refuses instead)."""
    st, v = active_state(cid)
    return bool(v) if st == "ok" else False


def signup_on():
    """Student signup and login are free, so they stay reachable while charging is still owner-only.
    Off when the store is off, or when the owner turns the switch off (config/commerce.json: {"student_signup": false})."""
    try:
        return bool(store.ON) and bool(C.cfg().get("student_signup", True))
    except Exception:
        return False


def layer_on(cid):
    """Whether this chat may see the account/payment entry at all: owner-test mode, or the free signup/login layer."""
    return active_for(cid) or signup_on()


def alert(text):
    """Immediate owner alert; never raises."""
    try: B.send(B.OWNER, "🔔 " + text)
    except Exception: traceback.print_exc()


def say(cid, text): B.send(cid, text)
def _pol(cid, kind, template, must=None): return B._pol(cid, kind, template, "", must)


# ------------------------------------------------------------------ roles
_ROLES = {}
def get_role(cid):
    if cid in _ROLES: return _ROLES[cid]
    r = store.get(f"roles/{cid}.json", None)
    v = r.get("role") if isinstance(r, dict) else None
    if store.ON: _ROLES[cid] = v
    return v


def set_role(cid, role):
    ok = store.put(f"roles/{cid}.json", {"role": role, "ts": time.time()})
    if ok: _ROLES[cid] = role
    else: _ROLES.pop(cid, None)
    return ok


def acct_of(cid, strict=False):
    """The merchant account number logged in on this chat, or None. strict=True: a failed accounts listing raises
    instead of reading as 'no account' - acct_state uses it so a broken read can never become the old wallet."""
    no = SESS.get(cid)
    if no:
        a = C.get_account(no)
        if a and a.get("tg") == cid and a.get("status") == "active": return no
        SESS.pop(cid, None)
    a = C.account_of_tg(cid, strict=strict)
    if a: SESS[cid] = a["no"]; return a["no"]
    return None


def wallet(cid):
    """The ONE balance a chat reads, is charged from and is credited to: its account number.

    The old per-chat wallet ("s<chat>") is only used while the chat has never had an account, or when
    the account was never used and the old wallet still holds the person's balance (nobody loses money).
    """
    st, no = acct_state(cid)
    if st != "ok": return None      # cannot read, or a chat that has had an account: no wallet here at all
    old = f"s{cid}"
    if not no: return old
    try:
        if not C.entries(no) and C.entries(old): return old
    except Exception:
        traceback.print_exc()
    return no


# ------------------------------------------------------------------ pricing
def units_of(fn, spec):
    if fn == "job":
        if spec.get("jobs"):
            try: return max(1, sum(int(j.get("pages") or 1) for j in spec["jobs"]))
            except Exception: return 1
        try: return int((spec.get("job") or {}).get("pages") or 1)
        except Exception: return 1
    if fn in ("translate", "summarize", "rewrite"):
        if spec.get("_units"): return max(1, int(spec["_units"]))
        t = spec.get("text") or ""
        return max(1, math.ceil(len(t) / 1800)) if t else 1
    return 1


def service_of(fn, spec):
    if fn == "job":
        if spec.get("jobs"):
            return "research" if spec["jobs"] and all(j.get("type") == "research" for j in spec["jobs"]) else None
        return "research" if (spec.get("job") or {}).get("type") == "research" else None
    return SERVICE.get(fn)


def tier_text(svc, units):
    """'حتى N صفحات' for the tier a size falls in."""
    for mx, _p in C.cfg()["prices"].get(svc, []):
        if units <= mx: return mx
    return None


def pay_numbers():
    p = C.cfg()["pay"]
    return f"• فودافون كاش: {p['vodafone']}\n• أورنج كاش وإنستا باي: {p['orange']}"


# ------------------------------------------------------------------ gate (before a request is created)
_REFUSE_ALERT = {}   # reason -> last owner alert. One alert per reason per 10 minutes, never a flood.
def _gate_refuse(cid, why):
    """A check that decides money could not run: refuse, never grant. Nothing is charged, no order is created and
    no engine starts. The reason goes to the log with no ids and no numbers; the customer gets one plain line."""
    try: print("GATE_REFUSED", why, flush=True)
    except Exception: pass
    now = time.time()
    if now - _REFUSE_ALERT.get(why, 0) > 600:
        _REFUSE_ALERT[why] = now
        try: alert("شاشة السعر اتوقفت: " + why)
        except Exception: pass
    try: say(cid, "معلش، التحقق من حسابك مش شغال دلوقتي، فمش هستلم الطلب عشان محدش يتحاسب بالغلط. جرّب تاني بعد شوية.")
    except Exception: pass
    return True


def _refuse_unlinked(cid):
    """The chat has an account but it is not linked right now: refuse the money step and say what to do,
    instead of charging a second, empty per-chat wallet."""
    try: print("GATE_REFUSED unlinked_account", flush=True)
    except Exception: pass
    try: say(cid, "الشات ده كان له حساب قبل كده، ومش قادر أوصله دلوقتي. تقدر تسجل حساب جديد من «تسجيل حساب طالب»، ولو كان معاك رصيد قديم كلّمنا وهيرجعلك. قبل أي طلب مدفوع ادخل بحسابك الأول (أو كلّمني) عشان محدش يتحاسب مرتين.")
    except Exception: pass
    return True


def _refuse_no_wallet(cid):
    st, _ = acct_state(cid)
    return _refuse_unlinked(cid) if st == "unlinked" else _gate_refuse(cid, "wallet_unreadable")


def _cfg_or_error():
    """('ok', config) / ('error', None). A config read that failed is an error, never 'the file is missing'."""
    gc = getattr(C, "cfg_checked", None)
    if callable(gc):
        try:
            ok, c = gc()
        except Exception:
            return "error", None
        return ("ok", c) if ok else ("error", None)
    try:
        return "ok", C.cfg()
    except Exception:
        return "error", None


_READ_OK = {}   # path -> (value, ts): a SUCCESSFUL read only. A failure is never remembered.
def _read_ok(path, ttl=60, cache_missing=True):
    """(ok, value) from the store, remembering a success for `ttl` seconds and never a failure.
    A failure is re-read on the next decision, so a broken store cannot hide behind a cached 'looks fine'."""
    now = time.time()
    hit = _READ_OK.get(path)
    if hit is not None and now - hit[1] < ttl: return True, hit[0]
    gc = getattr(store, "get_checked", None)
    if not callable(gc): return True, None
    ok, v = gc(path)
    if not ok: return False, None
    if v or cache_missing: _READ_OK[path] = (v, now)
    return True, v


def acct_state(cid):
    """('ok', account number or None) when the lookup ran; ('error', None) when it could not run.
    'no account' and 'cannot read' are different answers and the money path must not mix them."""
    try:
        if not store.ON: return "error", None
        ok, _ = _read_ok("crm/index.json")      # a small canary: if the store cannot serve one file it cannot serve the lookup
        if not ok: return "error", None
        no = acct_of(cid, strict=True)          # the accounts listing must raise on a failed read, never look empty
        if no: return "ok", no
        # this chat has had an account before: never fall back to the old per-chat wallet.
        # A marker is never removed, so its presence is cached; its absence is always re-read.
        ok, mark = _read_ok(f"links/{cid}.json", cache_missing=False)
        if not ok: return "error", None
        if mark: return "unlinked", None
        return "ok", None
    except Exception:
        return "error", None


def active_state(cid):
    """('ok', True/False) when the check actually ran; ('error', None) when it could not run at all.
    Anything that decides money must treat 'error' as a refusal, never as 'free'."""
    if not store.ON: return "error", None
    st, c = _cfg_or_error()
    if st == "error": return "error", None
    return "ok", ((cid == B.OWNER) if c.get("owner_test_mode", True) else True)


def gate(cid, fn, spec, label):
    """True = this request was taken over (price screen etc.); False = go on as usual (free)."""
    try:
        if spec.get("_paid"): return False     # already paid for: nothing left to decide here
        svc = service_of(fn, spec)
        if fn == "job" and ((spec.get("job") or {}).get("type") in ("master", "phd")
           or any(j.get("type") in ("master", "phd") for j in (spec.get("jobs") or []))):
            # priced by design outside the bot: master/PhD work goes through WhatsApp
            if cid == B.OWNER: return False
            say(cid, "رسائل الماجستير والدكتوراه بتتعمل على واتساب: 01212961683. كلّم الأستاذ هناك وهو يقولك التفاصيل والسعر.")
            return True
        if not svc or not C.cfg()["prices"].get(svc):   # a service with no price entry never runs free
            if cid == B.OWNER: return False
            say(cid, "الخدمة دي لسه سعرها مش متحدد عندنا، فمش هينفع أنفذها دلوقتي عشان محدش يتحاسب بالغلط.\nكلّمني وأنا أقولك السعر وأفعّلها لك.")
            return True
        if OWNER_FREE and cid == B.OWNER: return False   # the owner's own account never reaches a hold or a ledger entry
        # a paid request with no reachable store is a doubt, not a free run: refuse and say so
        if not store.ON: return _gate_refuse(cid, "store_off")
        # a merchant without an account must log in first, even while owner-test mode keeps everyone else free:
        # a merchant pays from a balance, so a free run for one is work given away
        _role = get_role(cid); _ano = None
        if _role == "m":
            _ast, _ano = acct_state(cid)
            if _ast == "error": return _gate_refuse(cid, "acct_unreadable")   # cannot read, not "no account"
            if not _ano:
                PENDING[cid] = {"fn": fn, "spec": spec, "label": label}; merchant_entry(cid); return True
        # a merchant who paid for a balance is charged even while owner-test mode keeps everyone else free
        _st, _act = active_state(cid)
        if _st == "error": return _gate_refuse(cid, "active_check_failed")   # the check itself failed: refuse
        if not _act and not (_role == "m" and _ano): return False
        role = get_role(cid)
        PENDING[cid] = {"fn": fn, "spec": spec, "label": label}
        if role is None: first_screen(cid); return True
        if role == "m":
            no = acct_of(cid)
            if not no: merchant_entry(cid); return True
        price_screen(cid)
        return True
    except Exception:
        traceback.print_exc(); alert("خطأ في نظام الدفع أثناء تجهيز شاشة السعر، الطلب اتوقف ومحدش اتخصم منه.")
        say(cid, "حصلت مشكلة مؤقتة في حساب السعر. جرّب تاني بعد شوية من فضلك.")
        return True


def first_screen(cid):
    if cid in B.KB_LOST:          # the contact keyboard replaced it: bring the persistent one back
        try: B.KB_SET.pop(cid, None); store.delete(f"kb/{cid}.json")
        except Exception: pass
        B.KB_LOST.discard(cid)
    B.ask(cid, _welcome_text(cid), [[("🎓 خدمات الطلاب", "cm:role:s")], [("🏪 خدمات التجار (خصم 40%)", "cm:role:m")], [("💡 بيتحاسب إزاي؟", "cm:how")]], nav=False)


def _welcome_text(cid):
    """Warm AI-written welcome (replystyle.py); never blocks the screen: falls back to a fixed warm line."""
    try:
        import replystyle
        return replystyle.welcome(cid)
    except Exception:
        return "أهلاً بيك في مكتب الأستاذ 🎓\nتحب أخدمك في إيه النهاردة؟"
def merchant_entry(cid):
    B.ask(cid, "حساب التاجر:", [[("🔑 دخول بحسابي", "cm:login"), ("🔁 نسيت الرقم السري", "cm:forgot")], [("🆕 طلب حساب تاجر", "cm:req")]])


def price_screen(cid):
    p = PENDING.get(cid)
    if not p: return B.menu(cid)
    fn, spec = p["fn"], p["spec"]; svc = service_of(fn, spec); u = units_of(fn, spec); role = get_role(cid)
    egp = C.student_price(svc, u)
    if egp is None:
        PENDING.pop(cid, None)
        return say(cid, "حجم الطلب ده أكبر من اللي بنبيعه في طلب واحد. قسّمه لأجزاء أصغر وابعت كل جزء لوحده.")
    mx = tier_text(svc, u)
    size = ""
    if svc in ("research", "translate", "summarize", "rewrite"):
        _u = spec.get("_unit") or "صفحة"
        size = f" (فوق {B._ar(C.cfg()['prices'][svc][-1][0])} {_u})" if mx is None else f" (لحد {B._ar(mx)} {_u})"
    if role == "m":
        _st, no = acct_state(cid)
        if _st == "error": return _gate_refuse(cid, "acct_unreadable")
        if not no: return merchant_entry(cid)
        pts = C.points_for(svc, u, True); bal = C.balance(no)
        txt = f"{NAMES[svc]}{size}\nالتكلفة: {B._ar(pts)} نقطة\nرصيدك: {B._ar(bal)} نقطة"
        rows = [[("✅ موافق وابدأ", "cm:go")]] if bal >= pts else [[("➕ شحن رصيد", "cm:recharge")]]
        if bal < pts: txt += "\nرصيدك مش كفاية للطلب ده."
    else:
        _w = wallet(cid)                  # the same balance the statement and the charge read
        if _w is None: return _refuse_no_wallet(cid)
        credit = C.balance(_w)
        txt = f"{NAMES[svc]}{size}\nالسعر: {B._ar(egp)} جنيه"
        if credit >= egp: txt += f"\nعندك رصيد {B._ar(credit)} جنيه من قبل، هيتخصم منه."
        rows = [[("✅ موافق" + (" وابدأ" if credit >= egp else " وأدفع"), "cm:go")]]
    if spec.get("_units"):
        txt += f"\n(الملف: {spec['_units']} {spec.get('_unit') or 'صفحات'}، السعر محسوب على حجمه الفعلي)"
    elif fn in ("translate", "summarize", "rewrite") and not spec.get("text"):
        _first = C.cfg()["prices"][svc][0][0]      # the real first tier of this service, never a fixed 5
        txt += f"\n(السعر على أول {B._ar(_first)} {spec.get('_unit') or 'صفحة'}، وبيتحدد على حجم الملف)"
    B.ask(cid, txt, rows + [[("❌ إلغاء", "cm:no")]], push=False)


# ------------------------------------------------------------------ start with a paid reference
def _start(cid, p, paid):
    spec = dict(p["spec"])
    if p["fn"] == "job" and spec.get("jobs"):   # feat-multijob: split the total into per-job parts
        pages = [max(1, int(j.get("pages") or 1)) for j in spec["jobs"]]
        tot = sum(pages); pts = paid[2]
        parts = [pts * w // tot for w in pages]; parts[-1] += pts - sum(parts)
        jobs = []
        for i, j in enumerate(spec["jobs"]):
            j = dict(j); j["_paid"] = [paid[0], paid[1], parts[i], f"{paid[3]}-{i}"]; jobs.append(j)
        spec["jobs"] = jobs
        paid = list(paid) + [parts]
    spec["_paid"] = paid
    if p["fn"] == "job" and spec.get("job"):
        j = dict(spec["job"]); j["_paid"] = paid; spec["job"] = j
    B.start_or_queue(cid, p["fn"], spec, p["label"])


_CARD = {}   # cid -> message id of the card whose button is being handled right now (B.EDIT is cleared by any send)
def _close_price(cid, p):
    """The price card was accepted: remove its buttons and show the result + time. Called BEFORE the next message goes out, so that message stays the last one."""
    close_card(cid, _CARD.pop(cid, None), f"{_price_card_text(p)}\n\n✅ تمت الموافقة\n{B._cairo(time.time())}")


def _price_card_text(p):
    try: return f"{NAMES[service_of(p['fn'], p['spec'])]}"
    except Exception: return "الطلب"


def go(cid):
    p = PENDING.get(cid)
    if not p: _CARD.pop(cid, None); return B.menu(cid)
    fn, spec = p["fn"], p["spec"]; svc = service_of(fn, spec); u = units_of(fn, spec); role = get_role(cid)
    hid = f"j{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
    if role == "m":
        _st, no = acct_state(cid)
        if _st == "error": return _gate_refuse(cid, "acct_unreadable")
        if not no: return merchant_entry(cid)
        pts = C.points_for(svc, u, True)
        if C.balance(no) < pts: return price_screen(cid)
        PENDING.pop(cid, None); _close_price(cid, p); return _start(cid, p, ["m", no, pts, hid])
    egp = C.student_price(svc, u); acct = wallet(cid)
    if acct is None: return _refuse_no_wallet(cid)
    if C.balance(acct) >= egp:
        PENDING.pop(cid, None); _close_price(cid, p); return _start(cid, p, ["s", acct, egp, hid])
    P = f"p{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
    rec = {"id": P, "cid": cid, "kind": "job", "fn": fn, "spec": spec, "label": p["label"], "egp": egp, "status": "await_shot", "ts": time.time()}
    if not store.put(f"pay/{P}.json", rec):
        alert("فشل حفظ طلب دفع، الطلب اتوقف.")
        return say(cid, "حصلت مشكلة مؤقتة عندي، جرّب تاني بعد شوية.")
    PENDING.pop(cid, None); _close_price(cid, p)
    B.state[cid] = {"await": f"cm:shot:{P}"}
    say(cid, f"المبلغ المطلوب: {egp} جنيه\nحوّل على أي رقم من دول:\n{pay_numbers()}\n\nبعد التحويل ابعتلي صورة التحويل هنا (سكرين شوت). هنراجعها وأول ما تتأكد الشغل يبدأ.")


# ------------------------------------------------------------------ payment screenshot -> owner review
def _code(P):
    """A short request code that cannot be mistaken for the chat id."""
    return "#" + str(P).lstrip("p").split("-")[0][-6:]


def _what(rec):
    return {"job": f"طلب: {rec.get('label', '')}", "merch": f"حساب تاجر جديد، باقة {rec.get('pack')} باسم {rec.get('name', '')}", "recharge": f"شحن رصيد حساب {rec.get('acct')} باقة {rec.get('pack')}"}.get(rec.get("kind"), "")


def _shot_guard(msg, P, cid):
    """The same transfer image must never be used twice. The fingerprint is the image bytes, so re-sending the same
    screenshot (a new file id) is still the same receipt. Returns ("ok"|"dup"|"unknown", info)."""
    try:
        fid = None
        if msg.get("photo"): fid = (msg.get("photo") or [{}])[-1].get("file_id")
        elif (msg.get("document") or {}).get("file_id"): fid = msg["document"]["file_id"]
        if not fid or not hasattr(B, "download"): return "unknown", {}
        raw = B.download(fid) or b""
        if not raw: return "unknown", {}
        h = hashlib.sha256(raw).hexdigest()
        r = store.create(f"shots/{h}.json", {"h": h, "P": P, "cid": cid, "ts": time.time()})
        if r == "exists":
            return "dup", (store.get(f"shots/{h}.json", {}) or {})
        if r is not True: return "unknown", {}
        return "ok", {"hash": h, "bytes": raw}
    except Exception:
        traceback.print_exc(); return "unknown", {}


def _receipt_amount(raw):
    """The amount printed on the transfer receipt, read by the OCR engine when it is installed. None when it cannot be
    read: the owner still decides, but never sees a number that was guessed."""
    try:
        if not raw: return None
        import ocr_engine
        if not ocr_engine.available(): return None
        r = ocr_engine.read(raw)
        if not r: return None
        nums = [float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", r.get("text") or "")]
        nums = [n for n in nums if 1 <= n <= 1000000]
        # a year on the receipt is not the amount: drop 4-digit years and pick the largest remaining number
        nums = [n for n in nums if not (1900 <= n <= 2100)]
        return int(max(nums)) if nums else None
    except Exception:
        return None


def _claim_started(P, cid):
    """A paid job may be started once, even across a restart: the claim file is created once and never overwritten."""
    try:
        r = store.create(f"started/{P}.json", {"P": P, "cid": cid, "ts": time.time()})
        return r is True
    except Exception:
        traceback.print_exc(); return False
RECENT_SHOT = {}      # cid -> (payment id, when the screenshot was accepted): a second image is answered, not re-processed


def on_shot(msg, cid, P):
    rec = store.get(f"pay/{P}.json", None)
    if isinstance(rec, dict) and rec.get("status") == "review":
        B.state.pop(cid, None)
        return say(cid, "الصورة وصلت قبل كده ✅ وبنراجعها، هبلغك أول ما تتفعل.")
    if not isinstance(rec, dict) or rec.get("status") != "await_shot":
        B.state.pop(cid, None); return say(cid, "الطلب ده خلص أو اتلغى. ابدأ من القائمة.")
    if not (msg.get("photo") or (msg.get("document") or {}).get("mime_type", "").startswith("image/")):
        return say(cid, "لسه مستني صورة التحويل (سكرين شوت) من فضلك. لو حوّلت خلاص، ابعت الصورة هنا على طول.")
    # the same transfer image must never carry two payments
    g, info = _shot_guard(msg, P, cid)
    if g == "dup":
        B.state.pop(cid, None)
        alert(f"إيصال مكرر: نفس الصورة استُخدمت قبل كده في {info.get('P')} من شات {info.get('cid')}.")
        return say(cid, "الصورة دي اتبعتت قبل كده لطلب تاني، فمش هينفع أستخدمها هنا. ابعت صورة التحويل بتاعت الطلب ده.")
    rec["status"] = "review"; rec["shot_msg"] = msg.get("message_id")
    if info.get("hash"): rec["shot_hash"] = info["hash"]
    _amt = _receipt_amount(info.get("bytes"))
    if _amt: rec["shot_amount"] = _amt
    if not store.put(f"pay/{P}.json", rec):
        alert("فشل حفظ حالة دفع، لسه مراجعتها مش مسجلة.")
        return say(cid, "مقدرتش أسجّل الصورة دلوقتي، ابعتها تاني بعد شوية.")
    B.state.pop(cid, None)
    RECENT_SHOT[cid] = (P, time.time())
    sent = False
    try:   # the owner sees the transfer itself, forwarded, then the decision card
        r = B.tg("copyMessage", chat_id=B.OWNER, from_chat_id=cid, message_id=msg["message_id"])
        sent = bool((r or {}).get("ok", True))
    except Exception: traceback.print_exc()
    what = _what(rec)
    head = "💳 صورة التحويل وصلت" if sent else "💳 صورة التحويل وصلت (مقدرتش أحوّلها هنا، شوفها في شات العميل)"
    _amt_line = ""
    if rec.get("shot_amount"):
        _amt_line = f"\nالمبلغ في الإيصال: {rec['shot_amount']} جنيه"
        try:
            if int(rec["shot_amount"]) != int(rec["egp"]): _amt_line += " ⚠️ مش مطابق للمطلوب"
        except Exception: pass
    B.ask(B.OWNER, f"{head} {_code(P)}\nرقم العملية: {P}\n{what}\nالمبلغ المطلوب: {rec['egp']} جنيه{_amt_line}\nمن شات: {cid}", [[("✅ موافقة", f"cmo:ok:{P}"), ("❌ رفض", f"cmo:no:{P}")]], push=False, nav=False)
    say(cid, _pol(cid, "payment_wait", "وصلت الصورة ✅ بنراجعها وهنبلغك فورًا.", must=r"(راجع|هنبلغ|هبلغ|هرد|هنرد)"))


_PLOCKS = {}; _PL_GUARD = __import__("threading").Lock()
def close_card(cid, mid, text):
    """Take the buttons off a decision card and rewrite it with the outcome. mid is the card's message id, read from B.EDIT BEFORE the
    action ran (any send in between clears B.EDIT). Never raises: a failed edit must not undo or repeat the action that was just done."""
    try:
        if not mid: return False
        ok = False
        try:
            r = B.tg("editMessageText", chat_id=cid, message_id=mid, text=text, reply_markup=B.kb([]))
            ok = bool((r or {}).get("ok")) or "not modified" in str((r or {}).get("description", "")).lower()
        except Exception: traceback.print_exc()
        if not ok:   # the text edit failed: at least remove the buttons
            try: B.tg("editMessageReplyMarkup", chat_id=cid, message_id=mid, reply_markup=B.kb([]))
            except Exception: traceback.print_exc()
        
        if B.EDIT.get(cid) == mid: B.EDIT.pop(cid, None)
        return True
    except Exception:
        traceback.print_exc(); return False


def _pay_card_text(P, rec, result):
    return f"💳 طلب دفع {_code(P)}\n{_what(rec)}\nالمبلغ: {rec.get('egp')} جنيه\nمن شات: {rec.get('cid')}\n\n{result}\n{B._cairo(time.time())}"


def owner_decide(cq_cid, act, P):
    """One decision per payment at a time: a double tap or two simultaneous taps are handled one after the other, and the second sees the first one's result.
    After the decision the card loses its buttons and shows the result and the time."""
    if cq_cid != B.OWNER: return
    mid = B.EDIT.get(cq_cid)
    with _PL_GUARD: lk = _PLOCKS.setdefault(str(P), __import__("threading").Lock())
    with lk:
        out = _owner_decide(cq_cid, act, P)
        rec = store.get(f"pay/{P}.json", None)
        if isinstance(rec, dict):
            res = {"approved": "✅ اتوافق عليه", "rejected": "❌ اترفض", "needs_name": "⚠️ اتقبل، مستني اسم حساب جديد من التاجر"}.get(rec.get("status"))
            if res: close_card(cq_cid, mid, _pay_card_text(P, rec, res))
        return out
def _owner_decide(cq_cid, act, P):
    rec = store.get(f"pay/{P}.json", None)
    if not isinstance(rec, dict): return say(B.OWNER, "الدفع ده مش لاقيه.")
    if rec.get("status") not in ("review", "await_shot"): return say(B.OWNER, f"الدفع ده اتعالج قبل كده ({rec.get('status')}).")
    cid = rec["cid"]
    if (B.state.get(cid) or {}).get("await") == f"cm:shot:{P}": B.state.pop(cid, None)   # the user no longer needs to send a screenshot
    if act == "no":
        rec["status"] = "rejected"; store.put(f"pay/{P}.json", rec)
        say(cid, "❌ التحويل مااتأكدش. لو دفعت فعلًا ابعت صورة أوضح أو كلمنا، ومفيش حاجة اتخصمت.")
        return say(B.OWNER, "اترفض وتم إبلاغه.")
    try:
        kind = rec["kind"]
        if kind == "job":
            _w = wallet(cid)
            if _w is None:   # the wallet cannot be read: nothing is written at all, so a retry works
                say(B.OWNER, f"الدفع {_code(P)} لسه مستني: محفظة العميل مش مقروءة. اضغط موافقة تاني بعد شوية.")
                return _refuse_no_wallet(cid)
            try:
                # The credit comes first and the claim after it. append() is keyed by pay-{P}, so a retry reuses
                # the same entry instead of crediting twice. The claim cannot come first: a claim written before
                # a write that can fail would stay behind when the store is down (and the delete that was meant
                # to free it fails with it), so the retry would say "already started" and the customer would
                # never be credited.
                C.append(_w, "topup", rec["egp"], key=f"pay-{P}", pack="S", exp=None, ref=P, egp=rec["egp"])
            except Exception:
                traceback.print_exc()
                say(B.OWNER, f"الدفع {_code(P)} لسه مستني: ماقدرتش أسجّل الرصيد. اضغط موافقة تاني بعد شوية.")
                return
            if not _claim_started(P, cid):
                return say(B.OWNER, "الشغل ده بدأ قبل كده، مابدأتوش تاني.")   # the credit is in once; the job already ran
            rec["status"] = "approved"
            if store.put(f"pay/{P}.json", rec) is not True: alert(f"الدفع {_code(P)} اتسجل في الرصيد بس حالته ماتحفظتش. ماتوافقش عليه تاني.")
            say(cid, "✅ التحويل اتأكد. بدأت شغلك.")
            _start(cid, {"fn": rec["fn"], "spec": rec["spec"], "label": rec["label"]}, ["s", _w, rec["egp"], f"j{P}"]); promo_paid(cid)
        elif kind == "merch":
            try: no, pin = C.create_account(rec.get("name") or "", tg_id=cid, phone=rec.get("phone"), pin_rec=rec.get("pin"))
            except C.Refused as ex:
                if not ex.why.startswith("name_"): raise
                _prev = C.resolve(rec.get("name") or "")   # an earlier approval attempt may already have made this exact account (then only the top-up failed)
                if isinstance(_prev, dict) and (_prev.get("tg") == cid or (rec.get("phone") and _prev.get("phone") == C.norm_phone(rec["phone"]))):
                    no, pin = _prev["no"], None
                else:
                    no = None
            if no is None:
                rec["status"] = "needs_name"; store.put(f"pay/{P}.json", rec)
                B.state[cid] = {"await": f"cm:rename:{P}"}
                say(cid, "تم قبول الدفع بس الاسم اللي اخترته مبقاش متاح. اكتب اسم حساب تاني وهنفعّل حسابك علطول.")
                return say(B.OWNER, "الاسم اتاخد قبل التفعيل، طلبت من التاجر اسم تاني.")
            C.topup(no, rec["pack"], P, note="activated")
            rec["status"] = "approved"; rec["acct"] = no; store.put(f"pay/{P}.json", rec); SESS[cid] = no; set_role(cid, "m")
            say(cid, f"✅ تم تفعيل حسابك كتاجر.\nاسم الحساب: {rec.get('name')}\nادخل بالرقم السري اللي اخترته انت. رصيدك: {C.balance(no)} نقطة.")
            B.menu(cid); promo_paid(cid)
        elif kind == "recharge":
            C.topup(rec["acct"], rec["pack"], P)
            rec["status"] = "approved"; store.put(f"pay/{P}.json", rec)
            say(cid, f"✅ تم الشحن. رصيدك دلوقتي: {C.balance(rec['acct'])} نقطة."); promo_paid(cid)
        say(B.OWNER, "اتوافق عليه ✅")
    except Exception as ex:
        traceback.print_exc(); alert(f"فشل تنفيذ موافقة الدفع {_code(P)} ({type(ex).__name__}). مفيش خصم ولا شغل بدأ، جرّب الموافقة تاني بعد شوية.")


# ------------------------------------------------------------------ merchant login / request / balance
def _del(msg):
    try: B.tg("deleteMessage", chat_id=msg["chat"]["id"], message_id=msg["message_id"])
    except Exception: pass


def _reg_rec(P):
    """The signup record being filled right now: a student signup (reg/) or a merchant request (pay/)."""
    r = store.get(f"reg/{P}.json", None)
    if isinstance(r, dict): return r
    r = store.get(f"pay/{P}.json", None)
    return r if isinstance(r, dict) else None
def _reg_put(P, rec):
    return store.put(f"reg/{P}.json", rec) if rec.get("kind") == "stu" else store.put(f"pay/{P}.json", rec)
def _reg_del(P, kind):
    try: store.delete(f"reg/{P}.json" if kind == "stu" else f"pay/{P}.json")
    except Exception: traceback.print_exc()


def ensure_account(cid):
    """First contact with the bot: open this chat's student account silently - zero balance, no form, no PIN.
    The named registration (name + phone + PIN) later fills this same account instead of making a second one."""
    try:
        if not store.ON or not signup_on() or cid == B.OWNER: return None
        if get_role(cid) is not None: return None          # already placed: one read, no store write per message
        no, _pin = C.create_account(f"طالب {cid}", cid, None, None, role="s", auto=True)
        set_role(cid, "s")
        return no
    except Exception:
        traceback.print_exc(); return None


def student_entry(cid):
    B.ask(cid, "حساب الطالب:", [[("🆕 تسجيل حساب طالب", "cm:sreg")], [("🔑 دخول بحسابي", "cm:login"), ("🔁 نسيت الرقم السري", "cm:forgot")]])


def start_student(cid):
    no = acct_of(cid)
    if no and not (C.get_account(no) or {}).get("auto"): return B.menu(cid)   # already has a named account
    B.state[cid] = {"await": "cm:sname"}
    return say(cid, "تسجيل حساب طالب 🎓\nاكتب اسم المستخدم اللي عايزه: حروف إنجليزي صغيرة وأرقام ونقطة بس، يبدأ بحرف، من 3 لـ 20 حرف.\nهتدخل بيه على حسابك، وممكن تدخل برقم موبايلك كمان.")


def _finish_student(cid, rec, pv):
    try:
        have = acct_of(cid); have_rec = C.get_account(have) if have else None
        if have_rec and have_rec.get("auto"):
            C.attach_identity(have, rec["name"], rec.get("phone"), {"salt": pv["salt"], "h": pv["h"], "auth": pv.get("auth")})
            no = have
        else:
            no, _pin = C.create_account(rec["name"], cid, rec.get("phone"), {"salt": pv["salt"], "h": pv["h"], "auth": pv.get("auth")}, role="s")
    except Exception as ex:
        B.state.pop(cid, None)
        why = str(ex)
        if why.startswith("name_"): return name_error_screen(cid, why[5:])
        if "phone" in why: return say(cid, "الرقم ده متسجل على حساب تاني. لو ده رقمك ومحتاج مساعدة كلم الإدارة.")
        traceback.print_exc(); return say(cid, "مقدرتش أفتح الحساب دلوقتي، جرّب تاني بعد شوية.")
    _reg_del(rec["id"], "stu")
    SESS[cid] = no; set_role(cid, "s"); B.state.pop(cid, None)
    say(cid, f"✅ تم تسجيل حسابك يا {rec['name']}.\nرقم حسابك الداخلي: {no} — بتدخل باسم المستخدم أو رقم الموبايل والباسورد.")
    return resume_pending(cid)


def on_login_no(cid, text):
    name = (text or "").strip()[:40]
    if not C.norm_name(name): return say(cid, "اكتب اسم الحساب (حروف وأرقام).")
    B.state[cid] = {"await": f"cm:pin:{name}"}; say(cid, "اكتب الباسورد أو الرقم السري بتاعك. هامسح رسالتك بعدها.")


def on_login_pin(msg, cid, no):
    # the secret is compared exactly as it was typed: the signup accepts any length and any spaces, so trimming or
    # cutting it here would create an account that can never log in
    pin = msg.get("text") or ""; _del(msg); B.state.pop(cid, None)
    r = C.login(no, pin, cid)
    if r[0] == "ok":
        SESS[cid] = r[1]; set_role(cid, (C.get_account(r[1]) or {}).get("role") or "m")
        if r[2]:
            try: say(r[2], "⚠️ حسابك اتفتح من تليجرام تاني واتسجل خروجك من هنا.")
            except Exception: pass
            alert(f"الحساب {no} اتفتح من تليجرام جديد وتم نقل الجلسة.")
        say(cid, f"✅ تم الدخول. رصيدك: {C.balance(r[1])} نقطة.")
        return resume_pending(cid)
    if r[0] == "locked":
        alert(f"حساب {no} اتقفل مؤقتًا بعد محاولات غلط ({r[1] // 60} دقيقة)."); return say(cid, f"الحساب مقفول مؤقتًا لمدة {max(1, r[1] // 60)} دقيقة بعد محاولات غلط.")
    if r[0] == "frozen":
        alert(f"حساب {no} متجمد ومحاولة دخول اتعملت."); return say(cid, "الحساب متجمد. كلّم المسؤول.")
    if r[0] == "slow": return merchant_entry(cid) or say(cid, "محاولات كتير. استنى شوية وجرّب تاني.")
    a2 = C.resolve(no)
    if a2 and (a2.get("status") == "frozen" or a2.get("lock_until", 0) > time.time()):
        alert(f"حساب {no} اتقفل بعد محاولات دخول غلط" + (" وبقى متجمد." if a2.get("status") == "frozen" else "."))
        return say(cid, "الحساب اتقفل مؤقتًا بعد محاولات غلط.")
    B.state[cid] = {"await": "cm:no"}
    new = ("🆕 تسجيل حساب طالب", "cm:sreg") if get_role(cid) == "s" else ("🆕 طلب حساب تاجر", "cm:req")
    B.ask(cid, "الاسم أو الرقم السري مش مظبوط. اكتب اسم الحساب تاني، أو ابدأ حساب جديد.", [[new]], push=False)


def name_error(why):
    return {"length": "الاسم لازم يكون من 3 لـ 24 حرف. اكتب اسم تاني.", "chars": "الاسم حروف وأرقام ومسافة بس (من غير رموز). اكتب اسم تاني.",
            "letters": "الاسم لازم يكون فيه حروف مش أرقام بس. اكتب اسم تاني.",
            "taken": "الاسم ده أو اسم شبهه جدًا مستخدم. اختار اسم تاني مختلف، أو ادخل بحسابك لو عندك حساب."}.get(why, "اكتب اسم تاني.")


PINPEND = {}        # cid -> {"salt", "h", "P"}: the first PIN entry, hashed at once (the plain PIN is never kept)
def pin_error_text(why):
    """One short line per problem, in his dialect. Arabic input is explained, never silently converted."""
    return {"length": "الرقم السري لازم 8 خانات بالظبط. اكتبه تاني.",
            "ar_digits": "الأرقام العربي مش هتشتغل هنا. حوّل الكيبورد للإنجليزي واكتب 8 حروف أو أرقام إنجليزي.",
            "ar_letters": "الحروف العربي مش هتشتغل هنا. حوّل الكيبورد للإنجليزي واكتب 8 حروف أو أرقام إنجليزي.",
            "space": "من غير مسافات. 8 حروف أو أرقام إنجليزي بس.",
            "symbol": "من غير رموز أو إيموجي. 8 حروف أو أرقام إنجليزي بس.",
            "weak": "الرقم ده سهل جدًا على التخمين. اختار حاجة أصعب شوية.",
            "pin_mismatch": "الرقمين مش متطابقين. نبدأ من الأول: اكتب الرقم السري اللي عايزه.",
            "pin_taken": "الاسم ده أو اسم شبهه جدًا مستخدم. اختار اسم تاني مختلف، أو ادخل بحسابك لو عندك حساب.",
            }.get(why, "الرقم السري مش مقبول. اكتب 8 حروف أو أرقام إنجليزي.")


def username_error_text(why):
    """One short line per username problem, naming the exact cause instead of a generic refusal."""
    return {"empty": "اكتب اسم المستخدم الأول.",
            "space": "اسم المستخدم فيه مسافة. من غير مسافات خالص.",
            "ar_letters": "اسم المستخدم بالعربي. لازم حروف إنجليزي صغيرة (a-z).",
            "ar_digits": "فيه أرقام عربي. اكتب الأرقام إنجليزي (0-9).",
            "upper": "فيه حرف كبير. الحروف كلها صغيرة (a-z).",
            "symbol": "فيه رمز مش مسموح. المسموح: حروف إنجليزي صغيرة، أرقام، ونقطة بس.",
            "start": "اسم المستخدم لازم يبدأ بحرف، مش رقم ولا نقطة.",
            "length": "اسم المستخدم لازم يكون من 3 لـ 20 حرف.",
            }.get(why, "اسم المستخدم مش مقبول. حروف إنجليزي صغيرة وأرقام ونقطة، يبدأ بحرف، من 3 لـ 20 حرف.")


def username_error_screen(cid, why):
    """A refused username: the exact cause in one line, plus the way back to his existing account."""
    msg = username_error_text(why)
    try: return B.ask(cid, msg, [[("🔑 دخول بحسابي", "cm:login")]])
    except Exception: return say(cid, msg)


def password_error_text(why):
    return {"short": "الباسورد أقل من 8 حروف. اكتب 8 على الأقل (مفيش حد أقصى).",
            "pw_mismatch": "الباسوردين مش متطابقين. نبدأ من الأول: اكتب الباسورد اللي عايزه.",
            }.get(why, "الباسورد مش مقبول. اكتب 8 حروف على الأقل.")


def ask_password(cid, P, first=True):
    """Registration step 3 and 4: the password he chooses himself, typed twice. Eight characters or more, no ceiling."""
    B.state[cid] = {"await": f"cm:pw1:{P}" if first else f"cm:pw2:{P}"}
    if first:
        return say(cid, "اختار باسورد لحسابك: 8 حروف على الأقل، ومفيش حد أقصى. اكتبه هنا، ومش هيظهر تاني.")
    return say(cid, "اكتب نفس الباسورد تاني للتأكيد.")


def on_pw1(msg, cid, P, text):
    rec = _reg_rec(P)
    if not isinstance(rec, dict):
        B.state.pop(cid, None); return say(cid, "الطلب ده مش لاقيه. ابدأ من الأول.")
    pw = text or ""
    e = C.password_error(pw)
    _del(msg)                      # never leave the password in the chat
    if e:
        say(cid, password_error_text(e)); return ask_password(cid, P)
    salt = secrets.token_hex(16)
    PINPEND[cid] = {"salt": salt, "h": C._hash(pw, salt), "auth": "password", "P": P}
    return ask_password(cid, P, first=False)


def on_pw2(msg, cid, P, text):
    pv = PINPEND.pop(cid, None)
    _del(msg)
    if not pv or pv.get("P") != P:
        say(cid, "نبدأ من الأول."); return ask_password(cid, P)
    if C._hash(text or "", pv["salt"]) != pv["h"]:
        say(cid, password_error_text("pw_mismatch")); return ask_password(cid, P)
    rec = _reg_rec(P)
    if not isinstance(rec, dict):
        B.state.pop(cid, None); return say(cid, "الطلب ده مش لاقيه. ابدأ من الأول.")
    if rec.get("kind") == "stu": return _finish_student(cid, rec, pv)
    rec["pin"] = {"salt": pv["salt"], "h": pv["h"], "auth": pv.get("auth")}; rec["status"] = "await_shot"
    store.put(f"pay/{P}.json", rec)
    say(cid, "تمام، الباسورد اتسجل ✅")
    return ask_shot(cid, rec)


def _contact_kb():
    return json.dumps({"keyboard": [[{"text": "📱 مشاركة رقمي", "request_contact": True}]], "resize_keyboard": True, "one_time_keyboard": True}, ensure_ascii=False)


def ask_phone(cid, P):
    """Registration step 2: his own verified Telegram contact, which carries his phone number."""
    B.state[cid] = {"await": f"cm:phone:{P}"}
    try: B.KB_LOST.add(cid)
    except Exception: pass
    return B.tg("sendMessage", chat_id=cid, reply_markup=_contact_kb(),
                text="هنحتاج رقمك عشان تقدر تسترجع الرقم السري لو نسيته. اضغط الزرار اللي تحت وابعت رقمك (رقمك انت بس، من نفس الحساب).")


def ask_pin(cid, P, first=True):
    """Registration step 3 and 4: the PIN he chooses himself, typed twice."""
    B.state[cid] = {"await": f"cm:pin1:{P}" if first else f"cm:pin2:{P}"}
    if first:
        return say(cid, "اختار رقم سري للحساب: 8 خانات بالظبط، حروف أو أرقام إنجليزي بس (A-Z 0-9). اكتبه هنا، ومش هيظهر تاني.")
    return say(cid, "اكتب نفس الرقم السري تاني للتأكيد.")


def on_phone(msg, cid, P):
    ct = msg.get("contact") or {}
    rec = _reg_rec(P)
    if not isinstance(rec, dict):
        B.state.pop(cid, None); return say(cid, "الطلب ده مش لاقيه. ابدأ من الأول.")
    if ct.get("user_id") != cid:
        return say(cid, "ابعت رقمك انت نفسه من الزرار، مش رقم حد تاني.")
    ph = ct.get("phone_number") or ""
    if not C.valid_phone(ph):
        return say(cid, "الرقم اللي في حسابك تيليجرام مش رقم موبايل مصري صحيح. عدّله في تيليجرام وابعتلي تاني.")
    if C.phone_taken(ph):
        alert(f"محاولة تسجيل برقم موبايل مستخدم قبل كده (شات {cid}).")
        return say(cid, "الرقم ده متسجل على حساب تاني. لو ده رقمك ومحتاج مساعدة كلم الإدارة.")
    rec["phone"] = C.norm_phone(ph); _reg_put(P, rec)
    _del(msg)                      # the contact message carries his number: remove it after reading
    # the student signup uses a password; the paid merchant request keeps its 8-character PIN exactly as it was
    return ask_password(cid, P) if rec.get("kind") == "stu" else ask_pin(cid, P)


def on_pin1(msg, cid, P, text):
    rec = _reg_rec(P)
    if not isinstance(rec, dict):
        B.state.pop(cid, None); return say(cid, "الطلب ده مش لاقيه. ابدأ من الأول.")
    e = C.pin_error(text or "")
    _del(msg)                      # never leave the PIN in the chat
    if e:
        say(cid, pin_error_text(e)); return ask_pin(cid, P)
    salt = secrets.token_hex(16)
    PINPEND[cid] = {"salt": salt, "h": C._hash(text, salt), "P": P}
    return ask_pin(cid, P, first=False)


def on_pin2(msg, cid, P, text):
    pv = PINPEND.pop(cid, None)
    _del(msg)
    if not pv or pv.get("P") != P:
        say(cid, "نبدأ من الأول."); return ask_pin(cid, P)
    if C._hash(text or "", pv["salt"]) != pv["h"]:
        say(cid, pin_error_text("pin_mismatch")); return ask_pin(cid, P)
    rec = _reg_rec(P)
    if not isinstance(rec, dict):
        B.state.pop(cid, None); return say(cid, "الطلب ده مش لاقيه. ابدأ من الأول.")
    if rec.get("kind") == "stu": return _finish_student(cid, rec, pv)
    rec["pin"] = {"salt": pv["salt"], "h": pv["h"]}; rec["status"] = "await_shot"
    store.put(f"pay/{P}.json", rec)
    say(cid, "تمام، الرقم السري اتسجل ✅")
    return ask_shot(cid, rec)


def forgot_start(cid):
    B.state[cid] = {"await": "cm:fgno"}
    return say(cid, "اكتب اسم حسابك أو رقم الموبايل اللي سجلته، ولو الرقم موثّق على الحساب هبعتلك كود هنا في الشات.")


def forgot_issue(cid, text):
    a = C.resolve((text or "").strip()[:40])
    if not a:
        return say(cid, "مفيش حساب بالبيانات دي. راجع الاسم أو الرقم وجرب تاني.")
    no = a["no"]
    code, st = C.issue_reset_code(no)
    if st == "no_phone":
        alert(f"طلب استرجاع لحساب {no} من غير رقم موثّق (شات {cid}).")
        return say(cid, "الحساب ده مش متسجل عليه رقم موبايل موثّق. كلم الإدارة عشان نساعدك.")
    if st == "rate":
        return say(cid, "طلبت أكواد كتير في وقت قصير. استنى شوية وجرب تاني.")
    if st != "ok":
        return say(cid, "حصلت مشكلة مؤقتة. جرب تاني بعد شوية.")
    chat = a.get("tg") or cid
    r = {}
    try:
        r = B.tg("sendMessage", chat_id=chat, text=f"كود استرجاع الرقم السري: {code}\nصالح 5 دقايق ولمرة واحدة. لو مش انت اللي طلبته، متعملش حاجة.")
    except Exception:
        traceback.print_exc(); r = {}
    if not bool((r or {}).get("ok")):
        C.cancel_reset_code(no)    # the code never reached him: it must not stay live or count
        alert(f"فشل إرسال كود استرجاع للحساب {no}: {str((r or {}).get('description'))[:120]}")
        return say(cid, "مقدرتش أبعت الكود دلوقتي. جرب تاني بعد شوية، أو كلم الإدارة.")
    B.state[cid] = {"await": f"cm:fgcode:{no}"}
    return say(cid, "بعتلك كود على الشات المسجل للحساب. اكتبه هنا (صالح 5 دقايق):")


def on_fgcode(cid, no, text):
    st = C.verify_reset_code(no, (text or "").strip())
    if st == "ok":
        B.state[cid] = {"await": f"cm:npin1:{no}"}
        return say(cid, "تمام ✅ اختار رقم سري جديد: 8 خانات، حروف أو أرقام إنجليزي بس.")
    return say(cid, {"bad": "الكود مش صح. جرب تاني.", "expired": "الكود انتهت مدته (5 دقايق). اطلب كود جديد.",
                     "used": "الكود ده استخدم قبل كده. اطلب كود جديد.", "attempts": "عدد المحاولات خلص. اطلب كود جديد.",
                     "none": "مفيش كود شغال للحساب ده. اطلب كود جديد."}.get(st, "حصلت مشكلة، جرب تاني."))


def on_npin1(msg, cid, no, text):
    e = C.pin_error(text or "")
    _del(msg)
    if e:
        say(cid, pin_error_text(e)); B.state[cid] = {"await": f"cm:npin1:{no}"}; return
    salt = secrets.token_hex(16)
    PINPEND[cid] = {"salt": salt, "h": C._hash(text, salt), "P": "reset:" + str(no)}
    B.state[cid] = {"await": f"cm:npin2:{no}"}
    return say(cid, "اكتب نفس الرقم السري تاني للتأكيد.")


def on_npin2(msg, cid, no, text):
    pv = PINPEND.pop(cid, None)
    _del(msg)
    if not pv or pv.get("P") != "reset:" + str(no):
        B.state[cid] = {"await": f"cm:npin1:{no}"}; return say(cid, "نبدأ من الأول: اكتب الرقم السري الجديد.")
    if C._hash(text or "", pv["salt"]) != pv["h"]:
        say(cid, pin_error_text("pin_mismatch")); B.state[cid] = {"await": f"cm:npin1:{no}"}; return
    try:
        C.set_pin(no, text, text)
    except Exception:
        traceback.print_exc(); B.state.pop(cid, None)
        return say(cid, "حصلت مشكلة مؤقتة. جرب تاني بعد شوية.")
    B.state.pop(cid, None)
    alert(f"الحساب {no} غيّر رقمه السري بكود استرجاع (شات {cid}).")
    say(cid, "تم ✅ الرقم السري اتسجل. تقدر تدخل بيه من «دخول بحسابي» في أي وقت.")
    if acct_of(cid) == str(no): return home(cid)   # he was logged in and only wanted a PIN: no reason to send him to a login screen
    return student_entry(cid) if get_role(cid) == "s" else merchant_entry(cid)


def name_error_screen(cid, why):
    """A refused name: say why in one line, and give him both ways out (another name, or his existing account)."""
    msg = name_error(why)
    try:
        return B.ask(cid, msg, [[("🔑 دخول بحسابي", "cm:login")]])
    except Exception:
        return say(cid, msg)


def resume_pending(cid):
    if PENDING.get(cid): price_screen(cid)
    else: B.menu(cid)


PACK_NAME = {"A": "باقة أ", "B": "باقة ب", "VIP": "باقة VIP"}
def _pack_validity(p):
    d = p.get("days") or 0
    if not d: return "من غير تاريخ انتهاء"
    return "صالحة شهر (الباقي بيتنقل لو جددت في الميعاد)" if d == 30 else f"صالحة {B._ar(d)} يوم"
def packs_screen(cid, prefix):
    pk = C.cfg()["packs"]
    keys = [k for k in pk if k in PACK_NAME]
    lines = [f"• {PACK_NAME[k]}: {B._ar(pk[k]['egp'])} جنيه = {B._ar(pk[k]['points'])} نقطة، {_pack_validity(pk[k])}" for k in keys]
    rows = [[(PACK_NAME[k], f"cm:{prefix}:{k}") for k in keys[i:i + 2]] for i in range(0, len(keys), 2)]
    B.ask(cid, "اختار الباقة:\n" + "\n".join(lines), rows)


def ask_shot(cid, rec):
    P = rec["id"]
    if not store.put(f"pay/{P}.json", rec):
        alert("فشل حفظ طلب دفع."); return say(cid, "حصلت مشكلة مؤقتة، جرّب تاني بعد شوية.")
    B.state[cid] = {"await": f"cm:shot:{P}"}
    say(cid, f"المبلغ: {rec['egp']} جنيه\nحوّل على:\n{pay_numbers()}\n\nوابعت صورة التحويل هنا، والطلب محفوظ لحد ما تبعت الصورة.")
    # The owner is notified exactly once: when the screenshot actually arrives (on_shot). No heads-up before that.


def show_balance(cid):
    no = wallet(cid)
    if no is None: return _refuse_no_wallet(cid)
    ents = C.entries(no); c = C.compute(ents)
    lines = [f"رصيدك المتاح: {B._ar(c['available'])} نقطة", f"محجوز لطلبات شغالة: {B._ar(c['held'])} نقطة"]
    exps = [b for b in c["buckets"] if b.get("exp") and b["rem"] > 0]
    if exps: lines.append("ينتهي: " + B._cairo(min(b["exp"] for b in exps)))
    lines.append("\nآخر العمليات:")
    kinds = {"topup": "شحن", "hold": "حجز", "settle": "تأكيد خصم", "release": "إلغاء حجز", "refund": "استرجاع", "adjust": "تعديل", "expiry": "انتهاء", "charge": "خصم", "grant": "منحة نقاط"}
    for e in ents[-10:][::-1]:
        lines.append(f"• {kinds.get(e['type'], e['type'])} {B._ar(e.get('amt', 0) or 0)} — {B._cairo(e['ts'])}")
    B.ask(cid, "\n".join(lines), [[("📄 كشف حساب", "cm:stmt"), ("➕ شحن رصيد", "cm:recharge")], [("🚪 تسجيل خروج", "cm:logout")]])


def _egy(ts): return B._cairo(ts)
def statement_text(acct, who=""):
    ents = C.entries(acct); c = C.compute(ents)
    byid = {e["id"]: e for e in ents}
    L = [f"📄 كشف حساب {who}".strip(), "", f"الرصيد المتاح: {B._ar(c['available'])} نقطة"]
    if c["held"]: L.append(f"محجوز لطلبات شغالة: {B._ar(c['held'])} نقطة")
    exps = [b for b in c["buckets"] if b.get("exp") and b["rem"] > 0]
    if exps: L.append("ينتهي في: " + B._cairo(min(b["exp"] for b in exps)))
    resolved = {e.get("hold") for e in ents if e["type"] in ("settle", "release")}
    lines = []; tot_in = tot_out = 0
    for e in ents:
        t = e["type"]; amt = e.get("amt", 0) or 0
        if t == "topup": tot_in += amt; lines.append((e["ts"], f"➕ شحن: +{B._ar(amt)} نقطة"))
        elif t == "settle":
            h = byid.get(e.get("hold")) or {}; a = h.get("amt", 0) or 0; tot_out += a; lines.append((e["ts"], f"➖ شغل اتسلّم: -{B._ar(a)} نقطة"))
        elif t == "release":
            h = byid.get(e.get("hold")) or {}; lines.append((e["ts"], f"↩️ حجز اتلغى ورجعلك {B._ar(h.get('amt', 0) or 0)} نقطة"))
        elif t == "hold" and e["id"] not in resolved: lines.append((e["ts"], f"⏳ محجوز لشغل شغال: {B._ar(amt)} نقطة"))
        elif t == "refund": tot_out += amt; lines.append((e["ts"], f"↩️ استرجاع فلوس: -{B._ar(amt)} نقطة"))
        elif t == "adjust": lines.append((e["ts"], f"✏️ تعديل من الإدارة: {B._ar(amt)} نقطة"))
        elif t == "expiry": lines.append((e["ts"], f"⌛ انتهت صلاحية: {B._ar(amt)} نقطة"))
    L += ["", f"إجمالي الشحن: {B._ar(tot_in)} نقطة", f"إجمالي المصروف: {B._ar(tot_out)} نقطة", ""]
    if lines:
        L.append("آخر العمليات (الأحدث أولًا):")
        for ts, tx in sorted(lines, key=lambda x: -x[0])[:15]: L.append(f"{tx}  ·  {_egy(ts)}")
    else: L.append("مفيش عمليات لسه.")
    return "\n".join((B._RLM + l) if l else "" for l in L)
def statement(cid):
    role = get_role(cid)
    if role == "m":
        _st, _no = acct_state(cid)
        if _st == "error": return _gate_refuse(cid, "acct_unreadable")
        if not _no: return merchant_entry(cid)
    acct, who = wallet(cid), ""   # one ledger for the person: the account, never a second empty wallet
    if acct is None: return _refuse_no_wallet(cid)
    try: txt = statement_text(acct, who)
    except Exception:
        traceback.print_exc(); return say(cid, "مقدرتش أجيب الكشف دلوقتي، جرّب تاني بعد شوية.")
    B.ask(cid, txt, [[("➕ شحن رصيد", "cm:recharge")]] if role == "m" else [])
def prices_text(cid):
    """The user-facing price list. Students see EGP, merchants see points (the same tiers, from the live config)."""
    role = get_role(cid); m = role == "m"; unit = "نقطة" if m else "جنيه"
    P = C.cfg()["prices"]
    def pr(svc, u): return C.points_for(svc, u, True) if m else C.student_price(svc, u)
    def tiers(svc, word="صفحات"):
        out = []; prev = 0
        for mx, _p in P.get(svc, []):
            lab = f"حتى {B._ar(mx)} {word}" if prev == 0 else f"من {B._ar(prev + 1)} إلى {B._ar(mx)} {word}"
            out.append(f"   • {lab}: {B._ar(pr(svc, mx))} {unit}"); prev = mx
        if svc in C.TAILED and prev:
            out.append(f"   • أكثر من {B._ar(prev)} {word}: {B._ar(pr(svc, prev))} {unit} + {B._ar(C.TAIL_EGP)} {unit} لكل صفحة زيادة")
        return out
    L = ["💲 الأسعار", ""]
    flat = lambda svc: f"{B._ar(pr(svc, 1))} {unit}"
    if "research" in P: L += ["📄 بحث (على حسب عدد الصفحات)"] + tiers("research") + [""]
    for svc, name in (("translate", "🌐 ترجمة"), ("summarize", "📝 تلخيص"), ("rewrite", "✍️ إعادة صياغة")):
        if svc in P: L += [f"{name} (على حجم الملف: صفحات/شرائح/شيتات)"] + tiers(svc, "صفحات") + [""]
    for svc, name in (("pptx", "📊 عرض تقديمي"), ("cv", "📄 سيرة ذاتية"), ("format", "📐 تنسيق"), ("cite", "📚 توثيق مراجع"), ("quiz", "❓ أسئلة استذكار")):
        if svc in P: L.append(f"{name}: {flat(svc)}")
    L += ["", "السعر بيظهر لك قبل ما الطلب يبدأ، وبتوافق عليه الأول."]
    if m: L.append("الأسعار بالنقاط وبتتخصم من رصيدك.")
    return "\n".join((B._RLM + l) if l else "" for l in L)
def prices(cid):
    if not active_for(cid): return B.ask(cid, "الخدمات كلها مجانية دلوقتي، مفيش أسعار.", [])
    if get_role(cid) is None and cid != B.OWNER: return first_screen(cid)   # owner: real price list, no signup card
    B.ask(cid, prices_text(cid), [])
def how_billing_text():
    L = ["💡 الحساب بيمشي إزاي؟", "",
         "🎓 خدمات الطلاب",
         "• كل طلب ليه سعره، وبيظهرلك قبل ما يبدأ.",
         "• مفيش حاجة بتتخصم غير لما توافق على السعر.",
         "• لو الطلب ماخلصش أو حصلت مشكلة، مفيش خصم، والجزء اللي ماتسلمش مش بتدفع فيه.",
         "• الطلب الكبير اللي فيه كذا ملف أو بحث بيتحاسب على الجزء اللي اتسلم بس.",
         "", "🏪 خدمات التجار",
         "• التاجر بيدخل بحسابه وبيشحن رصيد، والطلبات بتتخصم من الرصيد بسعر أقل من سعر الطلاب.",
         "• فيه باقة ليها مدة وباقات من غير مدة، وبتختار اللي يناسبك.",
         "• نفس القاعدة: السعر بيظهر قبل ما تبدأ، ولو الطلب ماكملش الرصيد بيرجع.",
         "", "ولو ماحبيتش تكمل في أي لحظة، ارجع للقائمة."]
    return "\n".join((B._RLM + l) if l else "" for l in L)
def how_billing(cid):
    B.ask(cid, how_billing_text(), [[("🎓 خدمات الطلاب", "cm:role:s")], [("🏪 خدمات التجار (خصم 40%)", "cm:role:m")]])
def home(cid):
    if not store.ON or _cfg_or_error()[0] == "error":   # the account and the wallet cannot be read: say it, never show an empty account as if it were the truth
        return say(cid, "معلش، قاعدة البيانات مش متاحة دلوقتي فمش قادر أقرأ حسابك. حسابك ورصيدك زي ما هما، جرّب تاني بعد شوية.")
    role = get_role(cid)
    if role is None: return first_screen(cid)
    sw = [("🔄 تغيير النوع (طالب/تاجر)", "cm:switch")]
    if role != "m":
        base = [[("📄 كشف حساب", "cm:stmt"), ("💲 الأسعار", "cm:prices")], [("🎟 عندي كود", "cm:code"), ("🎁 ادعُ صديق", "cm:invite")], sw]
        if acct_of(cid): rows = [[("💰 رصيدي وعملياتي", "cm:bal"), ("➕ شحن رصيد", "cm:recharge")], [("📄 كشف حساب", "cm:stmt"), ("🚪 تسجيل خروج", "cm:logout")], [("💲 الأسعار", "cm:prices"), ("🎟 عندي كود", "cm:code")], [("🎁 ادعُ صديق", "cm:invite")], sw]
        else: rows = [[("🔑 دخول بحسابي", "cm:login"), ("🆕 تسجيل حساب طالب", "cm:sreg")]] + base
    elif acct_of(cid): rows = [[("💰 رصيدي وعملياتي", "cm:bal"), ("➕ شحن رصيد", "cm:recharge")], [("📄 كشف حساب", "cm:stmt"), ("🚪 تسجيل خروج", "cm:logout")], [("💲 الأسعار", "cm:prices"), ("🎟 عندي كود", "cm:code")], [("🎁 ادعُ صديق", "cm:invite")], sw]
    else: rows = [[("🔑 دخول بحسابي", "cm:login"), ("🆕 طلب حساب", "cm:req")], sw]
    B.ask(cid, "حسابي والدفع:", rows)


# ------------------------------------------------------------------ callbacks
def _auto_no_pin(cid):
    """The account this chat is on, when it was opened automatically and has no PIN yet (None otherwise).
    Logging out of one of those leaves a balance nobody can enter: it is the one logout worth stopping."""
    try:
        no = acct_of(cid)
        if not no: return None
        a = C.get_account(no) or {}
        return no if (a.get("auto") and not a.get("h")) else None
    except Exception:
        return None


def _pin_first_screen(cid):
    """Stop a logout that would lock him out of his own money, and offer the one step that makes it safe."""
    return B.ask(cid, "الحساب ده اتفتح تلقائي وملوش رقم سري.\nلو خرجت منه مش هتعرف تدخل تاني، وأي رصيد فيه هيفضل مكانه لحد ما تكلّمنا.\nحدّد رقم سري الأول (٨ خانات: حروف أو أرقام إنجليزي)، وبعدها تقدر تخرج وتدخل براحتك.",
                  [[("🔑 أحدد رقم سري الأول", "cm:setpin")], [("❌ إلغاء", "cm:cancel")]])


def logout_confirm(cid):
    """Ask before any state change: the words only open the decision, the button does the logout."""
    if not get_role(cid) and not acct_of(cid):
        say(cid, "انت مش مسجل دخول بحساب دلوقتي، فمفيش حاجة تتسجل خروجها.")
        return first_screen(cid)
    if _auto_no_pin(cid): return _pin_first_screen(cid)   # no PIN: a logout would lock him out of his own balance
    return B.ask(cid, "متأكد إنك عايز تسجّل الخروج من حسابك؟\nلو خرجت، هتحتاج تدخل تاني بالاسم والرقم السري.",
                  [[("🚪 تسجيل خروج", "cm:logout")], [("❌ إلغاء", "cm:cancel")]])


def about(cid):
    """What this bot is, on one screen, with the way back."""
    return B.ask(cid, "ℹ️ البوت ده مساعد دراسي:\nبحث وتلخيص وترجمة وإعادة صياغة، تفريغ صوت وصور، تحويل ملفات، وعروض تقديمية.\n\nكل خدمة سعرها ظاهر قبل التنفيذ، والدفع من رصيد حسابك، وتقدر تشوف سعر أي خدمة من زر الأسعار.",
                  [[("📋 القائمة", "m:menu")], [("💲 الأسعار", "cm:prices")]])


def switch_confirm(cid):
    """'تغيير الحساب' asks first: the tap opens the decision, only its button leaves the account."""
    if not get_role(cid) and not acct_of(cid):
        return first_screen(cid)
    return B.ask(cid, "متأكد إنك عايز تغيّر الحساب؟\nهنخرج من الحساب الحالي، وتدخل بالحساب التاني بالاسم والرقم السري.",
                  [[("🔄 تغيير الحساب", "cm:accsw")], [("❌ إلغاء", "cm:cancel")]])


def switch_account(cid):
    """The real switch: leave the current account and land on the login screen."""
    if get_role(cid) or acct_of(cid):
        try: C.unlink_tg(cid)
        except Exception:
            traceback.print_exc(); return say(cid, "مقدرتش أخرج من الحساب دلوقتي، جرّب تاني بعد شوية.")
        SESS.pop(cid, None); PENDING.pop(cid, None); B.state.pop(cid, None)
        store.put(f"roles/{cid}.json", {"role": None}); _ROLES[cid] = None
        say(cid, "خرجت من الحساب الحالي.")
    try: B.KB_SET.pop(cid, None)
    except Exception: pass
    return B.ask(cid, "اختار الحساب اللي عايز تدخل بيه:", [[("🔑 دخول بحسابي", "cm:login"), ("🆕 تسجيل حساب طالب", "cm:sreg")]])


def set_pin_first(cid):
    """'حدّد رقم سري الأول' from the logout guard: the same PIN step the reset flow uses, then back to the account."""
    no = _auto_no_pin(cid)
    if not no:   # it already has a PIN, or there is no account on this chat: nothing to set here
        return home(cid) if (get_role(cid) or acct_of(cid)) else first_screen(cid)
    B.state[cid] = {"await": f"cm:npin1:{no}"}
    return say(cid, "اكتب رقم سري جديد: ٨ خانات بالظبط، حروف أو أرقام إنجليزي بس (A-Z 0-9). هامسح رسالتك بعدها.")


def do_logout(cid):
    """The real logout: the chat is unlinked from the account, the role is cleared, the session dropped.

    Words and state can never disagree: this is what both the button and a typed "تسجيل خروج" run.
    """
    if not get_role(cid) and not acct_of(cid):
        say(cid, "انت مش مسجل دخول بحساب دلوقتي، فمفيش حاجة تتسجل خروجها.")
        return first_screen(cid)
    if _auto_no_pin(cid): return _pin_first_screen(cid)   # the same guard as the words: the menu button cannot skip it
    try: C.unlink_tg(cid)
    except Exception:
        traceback.print_exc(); alert("فشل تسجيل خروج تاجر (خطأ تخزين).")
        return say(cid, "مقدرتش أسجّل الخروج دلوقتي، جرّب تاني بعد شوية.")
    SESS.pop(cid, None); PENDING.pop(cid, None); B.state.pop(cid, None)
    store.put(f"roles/{cid}.json", {"role": None}); _ROLES[cid] = None
    say(cid, _pol(cid, "bye", "تم تسجيل الخروج.", must=r"(خروج|خرج)"))
    return first_screen(cid)


def on_cb(cid, v):
    k, _, rest = v.partition(":")
    if k == "role":
        set_role(cid, rest)
        if rest == "m" and not acct_of(cid): return merchant_entry(cid)
        if rest == "s" and not acct_of(cid) and store.ON: return student_entry(cid)
        return resume_pending(cid)
    if k == "sreg": return start_student(cid)
    if k == "home": return home(cid)
    if k == "how": return how_billing(cid)
    if k == "switch": store.put(f"roles/{cid}.json", {"role": None}); _ROLES[cid] = None; return first_screen(cid)
    if k == "go": _CARD[cid] = B.EDIT.get(cid); return go(cid)
    if k == "no": PENDING.pop(cid, None); return B.menu(cid)   # the menu replaces the price card in place, so no buttons are left behind
    if k == "forgot": return forgot_start(cid)
    if k == "login": B.state[cid] = {"await": "cm:no"}; return say(cid, "اكتب اسم حسابك أو رقم الموبايل اللي سجلته.")
    if k == "logout": return do_logout(cid)
    if k == "setpin": return set_pin_first(cid)
    if k == "accsw": return switch_account(cid)
    if k == "cancel": return home(cid)
    if k == "bal": return show_balance(cid)
    if k == "stmt": return statement(cid)
    if k == "prices": return prices(cid)
    if k == "invite": return invite(cid)
    if k == "code":
        if get_role(cid) is None: return first_screen(cid)
        B.state[cid] = {"await": "cm:code"}
        return B.ask(cid, "🎟 عندك كود؟\nلو واحد صاحبك بعتلك كود دعوة، أو معاك كود خصم أو هدية من الإدارة، اكتبه هنا (حروف إنجليزي وأرقام) وهيتضاف على حسابك.\nمعندكش كود؟ اضغط رجوع.", [])
    if k == "req": return packs_screen(cid, "rq")
    if k == "rq":
        B.state[cid] = {"await": f"cm:name:{rest}"}; return say(cid, "اختار اسم لحسابك (حروف وأرقام، عربي أو إنجليزي، من 3 لـ 24 حرف). هتدخل بيه كل مرة.")
    if k == "recharge":
        _st, _no = acct_state(cid)
        if _st == "error": return _gate_refuse(cid, "acct_unreadable")
        if not _no:
            # الطالب مالوش حساب تاجر: الشحن مالوش طريق هنا، فبنقوله الحقيقة بدل ما نوديه على تسجيل تاجر
            return B.ask(cid, "الشحن المتاح من هنا لحسابات التجار بس.\nرصيدك كطالب بيتحسب من الطلبات والكوبونات، ولو محتاج مساعدة في الدفع كلّم الدعم.",
                         [[("🎧 الدعم الفني", "m:report")], [("🏠 القائمة", "m:menu")]])
        return packs_screen(cid, "rc")
    if k == "rc":
        _st, no = acct_state(cid)
        if _st == "error": return _gate_refuse(cid, "acct_unreadable")
        if not no: return merchant_entry(cid)
        P = f"p{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
        return ask_shot(cid, {"id": P, "cid": cid, "kind": "recharge", "acct": no, "pack": rest, "egp": C.cfg()["packs"][rest]["egp"], "status": "await_shot", "ts": time.time()})


# ------------------------------------------------------------------ owner: give points + per-account points stats
GIVE_PAGE = 8
_GIVE = {}          # owner chat -> {key, amt, token, done}: one grant waiting for the owner's confirmation


def _all_accounts():
    """Every account the owner can act on: merchant accounts first, then student wallets (chats that are not merchants).
    Each row carries its ledger key, its role label and the chat that should hear about it."""
    out = []; merch_tg = set()
    try:
        for a in C.reconcile():
            no = a.get("no")
            if not no: continue
            rec = C.get_account(no) or {}
            tg = rec.get("tg")
            if tg:
                try: merch_tg.add(int(tg))
                except Exception: pass
            out.append({"key": str(no), "no": str(no), "role": (rec.get("role") or "m"), "name": a.get("name") or "", "tg": tg, "status": a.get("status") or "active", "reg": rec.get("created")})
    except Exception:
        traceback.print_exc()
    try:
        users = store.get("users.json") or {}
        for cid_s, u in (users or {}).items():
            try: cid_i = int(cid_s)
            except Exception: continue
            if cid_i == B.OWNER or cid_i in merch_tg: continue
            try:
                if C.account_of_tg(cid_i): continue
            except Exception: pass
            u = u or {}
            out.append({"key": f"s{cid_i}", "no": None, "role": "s", "name": u.get("name") or "",
                        "tg": cid_i, "username": u.get("username") or "", "status": "active", "reg": u.get("ts")})
    except Exception:
        traceback.print_exc()
    out.sort(key=lambda x: (x["role"] != "m", str(x.get("no") or ""), str(x.get("name") or "")))
    return out


def _acct_label(a):
    if a["role"] == "m":
        return f"🏪 تاجر · {a['name'] or 'بدون اسم'} (#{a['no']})"
    nm = a["name"] or "بدون اسم"
    return f"🎓 طالب · {nm}"


def _find_acct(key):
    for a in _all_accounts():
        if a["key"] == str(key): return a
    return None


def owner_give(cid, page=0):
    """Owner panel: pick the account that should get points. Paged, each row labelled merchant or student."""
    if cid != B.OWNER: return B.menu(cid)
    try: rows = _all_accounts()
    except Exception:
        traceback.print_exc(); return say(cid, "مقدرتش أجيب قائمة الحسابات دلوقتي، جرّب تاني.")
    if not rows: return say(cid, "مفيش حسابات لسه.")
    per = GIVE_PAGE; pages = max(1, (len(rows) + per - 1) // per); page = max(0, min(int(page or 0), pages - 1))
    chunk = rows[page * per:(page + 1) * per]
    kb = [[(_acct_label(a), f"cmo:gv:{a['key']}")] for a in chunk]
    nav = []
    if page > 0: nav.append(("⬅️ السابق", f"cmo:givep:{page - 1}"))
    if page < pages - 1: nav.append(("التالي ➡️", f"cmo:givep:{page + 1}"))
    if nav: kb.append(nav)
    kb.append([("↩️ رجوع", "st:home")])
    head = f"🎁 إضافة نقاط لحساب\nاختار الحساب (تاجر أو طالب) — صفحة {B._ar(page + 1)} من {B._ar(pages)}"
    return B.ask(cid, head, kb, push=False)


def owner_give_ask(cid, key):
    """Ask for the amount, one question only."""
    if cid != B.OWNER: return B.menu(cid)
    a = _find_acct(key)
    if not a: return say(cid, "الحساب ده مش موجود دلوقتي، اختار من القائمة تاني.")
    B.state[cid] = {"await": "cm:giveamt:" + str(key)}
    return B.ask(cid, f"{_acct_label(a)}\n\nهتضيف كام نقطة؟ اكتب الرقم بس (من ١ لـ ١٠٠٠٠٠).", [[("↩️ إلغاء", "cmo:give")]], push=False)


def _parse_amount(text):
    """A points amount from what the owner typed: Arabic-Indic digits, spaces and commas allowed; anything else is refused."""
    t = (text or "").strip().translate(C._DIG)
    t = t.replace(",", "").replace("٬", "").replace(" ", "").replace("\u200f", "")
    for w in ("نقطة", "نقطه", "نقاط", "points", "point", "pts"):
        t = t.replace(w, "")
    if not t.isdigit(): return None
    n = int(t)
    if n <= 0 or n > C.GRANT_MAX: return None
    return n


def on_give_amount(cid, key, text):
    """The amount he typed: validate, then show the confirmation. A bad number never silently continues."""
    if cid != B.OWNER: return B.menu(cid)
    if (text or "").strip() in ("الغاء", "إلغاء", "cancel", "رجوع"):
        B.state.pop(cid, None); return owner_give(cid, 0)
    amt = _parse_amount(text)
    if amt is None:
        B.state[cid] = {"await": "cm:giveamt:" + str(key)}
        return B.ask(cid, "الرقم مش مقبول. اكتب عدد صحيح من ١ لـ ١٠٠٠٠٠ نقطة، رقم بس.", [[("↩️ إلغاء", "cmo:give")]], push=False)
    B.state.pop(cid, None)
    a = _find_acct(key)
    if not a: return say(cid, "الحساب ده مش موجود دلوقتي، اختار من القائمة تاني.")
    tok = secrets.token_hex(4)
    _GIVE[cid] = {"key": str(key), "amt": amt, "token": tok, "done": False}
    return B.ask(cid, f"هتضيف {B._ar(amt)} نقطة لـ {_acct_label(a)}.\n\nمتأكد؟",
                  [[("✅ أيوه، ضيف", f"cmo:gy:{tok}"), ("❌ إلغاء", "cmo:give")]], push=False)


def owner_give_apply(cid, tok):
    if cid != B.OWNER: return B.menu(cid)
    _CARD[cid] = B.EDIT.get(cid)
    try: return _give_apply(cid, tok)
    finally: _CARD.pop(cid, None)


def _close_give(cid, g, res):
    """Confirmation card: buttons off, result and time on. Runs before the result message so that message stays the last one."""
    try:
        a = _find_acct(g.get("key")) if g else None
        who = _acct_label(a) if a else "الحساب"
        close_card(cid, _CARD.get(cid), f"{who}\nالنقاط: {B._ar(g.get('amt', 0)) if g else ''}\n\n{res}\n{B._cairo(time.time())}")
    except Exception: traceback.print_exc()


def _give_apply(cid, tok):
    """Apply the confirmed grant exactly once: ledger entry marked as an owner grant, then the account is told and the owner sees the new balance."""
    if cid != B.OWNER: return B.menu(cid)
    g = _GIVE.get(cid) or {}
    if not g or g.get("token") != tok or g.get("done"):
        _GIVE.pop(cid, None); _close_give(cid, g, "⚠️ الطلب ده اتنفذ خلاص أو انتهى")
        return say(cid, "الطلب ده اتنفذ خلاص أو انتهى، ابدأ من الأول لو لسه عايز تضيف.")
    g["done"] = True
    key, amt = g["key"], g["amt"]
    a = _find_acct(key)
    try:
        C.grant(key, amt, ref=f"own-{tok}", note="owner grant")
    except C.Refused as ex:
        _GIVE.pop(cid, None); _close_give(cid, g, "❌ ماتمتش الإضافة"); return say(cid, "مرفوض: الرقم مش مناسب." if str(ex) == "amount" else f"مرفوض: {ex}")
    except Exception:
        traceback.print_exc(); _GIVE.pop(cid, None); _close_give(cid, g, "❌ ماتمتش الإضافة")
        return say(cid, "حصلت مشكلة وأنا بضيف النقاط، مفيش حاجة اتسجلت. جرّب تاني.")
    try: s = C.summary(key)
    except Exception:
        traceback.print_exc(); s = {"total": 0, "available": 0, "held": 0, "spent": 0}
    who = _acct_label(a) if a else str(key)
    told = ""
    tgt = (a or {}).get("tg")
    if tgt:
        try:
            say(int(tgt), f"🎁 تمت إضافة {B._ar(amt)} نقطة لحسابك.\nرصيدك الحالي: {B._ar(s['available'])} نقطة.\n{B._cairo(time.time())}")
        except Exception:
            traceback.print_exc(); told = "\n⚠️ النقاط اتضافت، بس مقدرتش أبعت رسالة للحساب."
    elif a and a["role"] == "m":
        told = "\n⚠️ الحساب مش مربوط بحساب تليجرام، فمفيش رسالة اتبعتت له."
    _GIVE.pop(cid, None); _close_give(cid, g, "✅ تمت الإضافة")
    return say(cid, f"تم ✅\n{who}\nالنقاط المضافة: {B._ar(amt)}\nالرصيد الحالي: {B._ar(s['total'])} نقطة (متاح {B._ar(s['available'])})" + told)


def owner_pstats(cid, page=0):
    """Owner stats: per account — role, current balance, points remaining, points consumed. Paged."""
    if cid != B.OWNER: return B.menu(cid)
    try: rows = _all_accounts()
    except Exception:
        traceback.print_exc(); return say(cid, "مقدرتش أجيب الحسابات دلوقتي، جرّب تاني.")
    if not rows: return say(cid, "مفيش حسابات لسه.")
    per = GIVE_PAGE; pages = max(1, (len(rows) + per - 1) // per); page = max(0, min(int(page or 0), pages - 1))
    chunk = rows[page * per:(page + 1) * per]
    L = [f"📊 نقاط الحسابات — صفحة {B._ar(page + 1)} من {B._ar(pages)}", ""]
    tot_bal = tot_rem = tot_sp = 0
    for a in chunk:
        try: s = C.summary(a["key"])
        except Exception:
            traceback.print_exc(); s = {"total": 0, "available": 0, "held": 0, "spent": 0, "last": None}
        tot_bal += s["total"]; tot_rem += s["available"]; tot_sp += s["spent"]
        last = f" · آخر حركة {B._cairo(s['last'])}" if s.get("last") else ""
        L.append(f"{_acct_label(a)}\nالرصيد {B._ar(s['total'])} · متبقي {B._ar(s['available'])} · استهلك {B._ar(s['spent'])}" + last)
    L += ["", f"إجمالي الصفحة: رصيد {B._ar(tot_bal)} · متبقي {B._ar(tot_rem)} · استهلك {B._ar(tot_sp)}"]
    nav = []
    if page > 0: nav.append(("⬅️ السابق", f"cmo:psp:{page - 1}"))
    if page < pages - 1: nav.append(("التالي ➡️", f"cmo:psp:{page + 1}"))
    kb = ([nav] if nav else []) + [[("🔄 تحديث", f"cmo:psp:{page}")], [("↩️ رجوع", "st:home")]]
    return B.ask(cid, "\n".join(L), kb, push=False)


def _cust_stats(key):
    """Per account facts from the ledger only: top-ups (count, EGP), jobs done (settled holds), grants. Pure reads."""
    ents = C.entries(key); tops = [e for e in ents if e.get("type") == "topup"]
    return {"topups": len(tops), "egp": sum((e.get("egp") or 0) for e in tops if isinstance(e.get("egp"), (int, float))),
            "jobs": sum(1 for e in ents if e.get("type") == "settle")}


def _cairo_day_start(now):
    """Unix time of 00:00 today in Cairo."""
    try:
        from zoneinfo import ZoneInfo
        import datetime as _d
        t = _d.datetime.fromtimestamp(now, ZoneInfo("Africa/Cairo")).replace(hour=0, minute=0, second=0, microsecond=0)
        return t.timestamp()
    except Exception:
        return ((now + 7200) // 86400) * 86400 - 7200


def revenue(now=None):
    """Money actually received, from the ledger only: every 'topup' that carries real EGP (a top-up is written only after the owner
    approved the payment) minus the EGP given back on 'refund' entries. Gift codes and invite bonuses (pack G / code- / inv- keys)
    are free points, not money, so they are never counted. Each ledger entry is counted once (by account and entry id, and a
    payment reference never twice). Periods: today (Cairo), last 30 days, all time. A refund counts in the period it happened."""
    now = now or time.time(); t0 = _cairo_day_start(now); t30 = now - 30 * 86400
    out = {k: {"gross": 0, "refunds": 0, "n": 0} for k in ("today", "d30", "all")}
    seen = set(); seen_ref = set()
    for a in _all_accounts():
        for e in C.entries(a["key"]):
            eid = (a["key"], e.get("id"))
            if eid in seen: continue
            seen.add(eid)
            ts = e.get("ts") or 0; typ = e.get("type")
            if typ == "topup":
                eg = e.get("egp")
                if not isinstance(eg, (int, float)) or isinstance(eg, bool) or eg <= 0: continue
                k = str(e.get("id") or "")
                if e.get("pack") == "G" or k.startswith(("e-code-", "e-inv-")): continue
                ref = e.get("ref")
                if ref:
                    if (a["key"], str(ref)) in seen_ref: continue
                    seen_ref.add((a["key"], str(ref)))
                sign = 1; amt = eg; fld = "gross"
            elif typ == "refund":
                eg = e.get("egp_back")
                if not isinstance(eg, (int, float)) or isinstance(eg, bool) or eg <= 0: continue
                amt = eg; fld = "refunds"
            else: continue
            for name, lo in (("today", t0), ("d30", t30), ("all", 0)):
                if ts >= lo:
                    out[name][fld] += amt
                    if fld == "gross": out[name]["n"] += 1
    for v in out.values(): v["net"] = v["gross"] - v["refunds"]
    return out


CUST_PAGE = 5
def owner_customers(cid, page=0):
    """Owner-only customers list (merchants and students): role, name/handle, registration date, top-ups, jobs done, balance, consumed.
    Personal data (name, @handle) is read from the private store, shown only here to the owner, and never printed to logs."""
    if cid != B.OWNER: return B.menu(cid)
    try: rows = _all_accounts()
    except Exception:
        traceback.print_exc(); return say(cid, "مقدرتش أجيب قائمة العملاء دلوقتي، جرّب تاني.")
    if not rows: return say(cid, "مفيش عملاء لسه.")
    data = []
    for a in rows:
        try: s = C.summary(a["key"]); x = _cust_stats(a["key"])
        except Exception:
            traceback.print_exc(); s = {"total": 0, "available": 0, "spent": 0}; x = {"topups": 0, "egp": 0, "jobs": 0}
        data.append((a, s, x))
    used = sum(1 for _a, _s, x in data if x["jobs"] > 0); topped = sum(1 for _a, _s, x in data if x["topups"] > 0)
    per = CUST_PAGE; pages = max(1, (len(data) + per - 1) // per); page = max(0, min(int(page or 0), pages - 1))
    L = [f"👥 العملاء — صفحة {B._ar(page + 1)} من {B._ar(pages)}",
         f"الإجمالي {B._ar(len(data))} · استخدموا الخدمات {B._ar(used)} · شحنوا {B._ar(topped)}",
         "(البيانات دي ليك أنت بس)", ""]
    for a, s, x in data[page * per:(page + 1) * per]:
        who = a["name"] or "بدون اسم"
        if a["role"] == "m": head = f"🏪 تاجر · {who} (#{a['no']})"
        else: head = f"🎓 طالب · {who}" + (f" @{a['username']}" if a.get("username") else "")
        reg = f"تسجيل {B._cairo(a['reg'])}" if a.get("reg") else "تسجيل: غير معروف"
        L.append(f"{head}\n{reg}\nشحن {B._ar(x['topups'])} مرة ({B._ar(int(x['egp']))} جنيه) · شغل منفذ {B._ar(x['jobs'])}\nالرصيد {B._ar(s['total'])} · استهلك {B._ar(s['spent'])}\n")
    nav = []
    if page > 0: nav.append(("⬅️ السابق", f"cmo:cu:{page - 1}"))
    if page < pages - 1: nav.append(("التالي ➡️", f"cmo:cu:{page + 1}"))
    kb = ([nav] if nav else []) + [[("🔄 تحديث", f"cmo:cu:{page}")], [("↩️ رجوع", "st:home")]]
    return B.ask(cid, "\n".join(L).rstrip(), kb, push=False)


def on_owner_cb(cid, v):
    act, _, P = v.partition(":")
    if act in ("ok", "no"): return owner_decide(cid, act, P)
    if act == "give": return owner_give(cid, 0)
    if act == "givep": return owner_give(cid, int(P) if str(P).isdigit() else 0)
    if act == "gv": return owner_give_ask(cid, P)
    if act == "gy": return owner_give_apply(cid, P)
    if act == "cu": return owner_customers(cid, int(P) if str(P).isdigit() else 0)
    if act == "pstats": return owner_pstats(cid, 0)
    if act == "psp": return owner_pstats(cid, int(P) if str(P).isdigit() else 0)


# ------------------------------------------------------------------ messages
_SVC_WORDS = re.compile(r"(بحث|ابحث|تلخيص|لخص|ترجم|ترجمة|صياغ|تنسيق|عرض|تفريغ|تحويل|توثيق|تدقيق|اسئلة|أسئلة|كويز|سيرة|cv|ppt|powerpoint)", re.I)


def _norm_ar(t):
    """Alef/yaa spelling variants collapsed so 'رصيدى' and 'رصيدي' match the same intent."""
    return (t or "").replace("ى", "ي").replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").strip()


def is_balance_q(t):
    """'رصيدي كام' and its variants: a balance question, answered from the ledger."""
    x = _norm_ar(t)
    if not x or len(x) > 60 or _SVC_WORDS.search(x): return False
    if "رصيد" in x: return True
    if re.search(r"(كام|كم)\s*(نقطه|نقطة|نقط)", x): return True
    if re.search(r"(نقطه|نقطة|نقط)\s*(عندي|فاضل|فاضلة|متاح)", x): return True
    return False


def is_statement_q(t):
    """'كشف حساب' asked as text instead of the button."""
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"كشف\s*(ال)?حساب", x))


def is_logout_q(t):
    """'عاوز أسجل خروج': a real logout, not a description of one.

    Asking for the list or the steps of logout is not a logout: that shows the account screen with the button.
    """
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"(تسجيل\s*خروج|اسجل\s*خروج|اعمل\s*خروج|عمل\s*خروج|^خروج$|^اخرج$|logout)", x))


def is_prices_q(t):
    """'عايز أسعار': the price screen, not a description of it."""
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"(اسعار|سعر|بكام|price)", x))


def is_menu_q(t):
    """'فين القايمة' / 'الخدمات': the real menu with its sections."""
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"(قائمه|قائمة|اقسام|خدمات|بتعمل ايه|ايه اللي عندك)", x))


def is_switch_q(t):
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"(تغيير\s*(ال)?حساب|اغير\s*(ال)?حساب|بدل\s*(ال)?حساب|switch)", x))


def is_files_q(t):
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"(ملفاتي|ملفاتى|سجل\s*(اعمالي|اعمالى)|اعمالي|شغلي|الطلبات)", x))


def is_about_q(t):
    x = _norm_ar(t)
    if not x or len(x) > 40 or _SVC_WORDS.search(x): return False
    return bool(re.search(r"(تعريف\s*(ال)?بوت|البوت\s*ده|مين\s*انت|انت\s*مين|about)", x))


def free_screen(cid, t):
    """The real screen a free-text reply was talking about: never an empty promise of steps or a list."""
    x = _norm_ar(t)
    if re.search(r"(قائمه|قائمة|لستة|خطوات|خطوط)", x) and re.search(r"(حساب|رصيد|سعر|اسعار)", x): return home(cid)
    if is_logout_q(x): return logout_confirm(cid)
    if is_statement_q(x): return statement(cid)
    if is_balance_q(x): return show_balance(cid)
    if is_prices_q(x): return prices(cid)
    if is_menu_q(x): return B.menu(cid)
    return False   # nothing real matched: the caller answers in words, never with the bare section menu


def handle_msg(msg, uid, text):
    """True when the message was consumed by the commercial layer."""
    try:
        cid = msg["chat"]["id"]
        if uid == B.OWNER and text.startswith("/") and owner_command(cid, text): return True
        _rs = RECENT_SHOT.get(cid)
        if _rs and (msg.get("photo") or (msg.get("document") or {}).get("mime_type", "").startswith("image/")) and time.time() - _rs[1] < 900:
            _r = store.get(f"pay/{_rs[0]}.json", None)
            if isinstance(_r, dict) and _r.get("status") == "review":
                say(cid, "الصورة وصلت قبل كده ✅ وبنراجعها، هبلغك أول ما تتفعل.")
                return True
            RECENT_SHOT.pop(cid, None)
        st = B.state.get(cid); aw = (st or {}).get("await") or ""
        if aw.startswith("cm:phone:"):
            if msg.get("contact"): on_phone(msg, cid, aw.split(":", 2)[2]); return True
            return False
        if aw.startswith("cm:pin1:"):
            on_pin1(msg, cid, aw.split(":", 2)[2], text); return True
        if aw.startswith("cm:pin2:"):
            on_pin2(msg, cid, aw.split(":", 2)[2], text); return True
        if aw.startswith("cm:pw1:"):
            on_pw1(msg, cid, aw.split(":", 2)[2], text); return True
        if aw.startswith("cm:pw2:"):
            on_pw2(msg, cid, aw.split(":", 2)[2], text); return True
        if aw == "cm:fgno":
            forgot_issue(cid, text); return True
        if aw.startswith("cm:fgcode:"):
            on_fgcode(cid, aw.split(":", 2)[2], text); return True
        if aw.startswith("cm:npin1:"):
            on_npin1(msg, cid, aw.split(":", 2)[2], text); return True
        if aw.startswith("cm:npin2:"):
            on_npin2(msg, cid, aw.split(":", 2)[2], text); return True
        # a plain balance question anywhere outside a flow gets the real numbers, never a guess
        if not aw and text and not (st and st.get("job")) and not text.startswith("/"):
            if is_logout_q(text): logout_confirm(cid); return True
            if is_balance_q(text): show_balance(cid); return True
            if is_statement_q(text): statement(cid); return True
            if is_prices_q(text): prices(cid); return True
            if is_menu_q(text): B.menu(cid); return True
            if is_files_q(text): B.do_history(cid); return True
            if is_about_q(text): about(cid); return True
            if is_switch_q(text): switch_confirm(cid); return True
        if not aw.startswith("cm:") or text.startswith(("/start", "/menu")): return False
        if aw == "cm:code": redeem_code(cid, text); return True
        if aw.startswith("cm:giveamt:"): on_give_amount(cid, aw.split(":", 2)[2], text); return True
        if aw == "cm:no": on_login_no(cid, text); return True
        if aw.startswith("cm:pin:"): on_login_pin(msg, cid, aw.split(":", 2)[2]); return True
        if aw.startswith("cm:shot:"): on_shot(msg, cid, aw.split(":", 2)[2]); return True
        if aw.startswith("cm:rename:"):
            P = aw.split(":", 2)[2]; rec = store.get(f"pay/{P}.json", None); name = (text or "").strip()
            if not isinstance(rec, dict) or rec.get("status") != "needs_name": B.state.pop(cid, None); return True
            okn, why = C.check_name(name)
            if not okn: name_error_screen(cid, why); return True
            rec["name"] = name; rec["status"] = "review"; store.put(f"pay/{P}.json", rec); B.state.pop(cid, None)
            say(cid, _pol(cid, "payment_wait", "تمام، بنفعّل الحساب.", must=r"(فعّل|فعل|تفعيل)")); owner_decide(B.OWNER, "ok", P); return True
        if aw == "cm:sname":
            name = (text or "").strip()
            ue = C.username_error(name)
            if ue: username_error_screen(cid, ue); return True     # consumed: the signup step stays open
            okn, why = C.check_name(name)
            if not okn: name_error_screen(cid, why); return True   # consumed: the signup step stays open
            P = f"r{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
            rec = {"id": P, "cid": cid, "kind": "stu", "name": name, "status": "await_phone", "ts": time.time()}
            if not _reg_put(P, rec):
                alert("فشل حفظ طلب حساب طالب."); say(cid, "حصلت مشكلة مؤقتة، جرّب تاني بعد شوية."); return True
            ask_phone(cid, P); return True
        if aw.startswith("cm:name:"):
            pack = aw.split(":", 2)[2]; name = (text or "").strip()
            okn, why = C.check_name(name)
            if not okn: name_error_screen(cid, why); return True
            P = f"p{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
            rec = {"id": P, "cid": cid, "kind": "merch", "pack": pack, "name": name, "egp": C.cfg()["packs"][pack]["egp"], "status": "await_phone", "ts": time.time()}
            if not store.put(f"pay/{P}.json", rec):
                alert("فشل حفظ طلب حساب تاجر."); return say(cid, "حصلت مشكلة مؤقتة، جرّب تاني بعد شوية.")
            ask_phone(cid, P); return True
    except Exception:
        traceback.print_exc(); alert("خطأ في نظام الدفع أثناء معالجة رسالة."); say(msg["chat"]["id"], "حصلت مشكلة مؤقتة، جرّب تاني بعد شوية.")
        return True
    return False


def owner_command(cid, text):
    p = text.split()
    cmd = p[0].lower().split("@")[0]
    try:
        if cmd == "/newcode":
            try: v = int(p[2]); mx = int(p[3]) if len(p) > 3 else None; dy = int(p[4]) if len(p) > 4 else None
            except Exception: return say(cid, "الصيغة: /newcode الكود القيمة [عدد_الاستخدامات] [أيام_الصلاحية]") or True
            say(cid, _pr().create_code(p[1], v, mx, dy)[1]); return True
        if cmd == "/delcode" and len(p) >= 2: say(cid, _pr().disable_code(p[1])[1]); return True
        if cmd == "/codes": say(cid, _pr().list_codes() + "\n\nدعوة صديق: " + json.dumps(_pr().cfg(), ensure_ascii=False)); return True
        if cmd == "/acct":
            rows = C.reconcile()
            if not rows: return say(cid, "مفيش حسابات تجار لسه.") or True
            say(cid, "\n".join(f"{r['no']} {r['name']} [{r['status']}] متاح {r['available']} محجوز {r['held']} طلبات مفتوحة {r['open_holds']}" + (" ⚠️ قديم" if r["stale"] else "") + (" ⚠️ اختلاف" if r["mismatch"] else "") for r in rows)); return True
        if cmd == "/topup" and len(p) >= 4:
            a = C.find(p[1])
            if not a: return say(cid, "الحساب مش موجود.") or True
            e = C.topup(a["no"], p[2].upper(), p[3]); say(cid, f"تم. رصيد {a['name']}: {C.balance(a['no'])}"); return True
        if cmd == "/refund" and len(p) >= 4:
            a = C.find(p[1])
            if not a: return say(cid, "الحساب مش موجود.") or True
            e = C.refund(a["no"], int(p[2]), p[3]); say(cid, f"تم. ترجّع للعميل {e.get('egp_back')} جنيه (بعد خصم {e.get('fee')}). رصيد {a['name']}: {C.balance(a['no'])}"); return True
        if cmd == "/resetpin" and len(p) >= 2:
            a = C.find(p[1])
            if not a: return say(cid, "الحساب مش موجود.") or True
            no = a["no"]
            with __import__("threading").Lock():
                acc = C.get_account(no)
                if not acc: return say(cid, "الحساب مش موجود.") or True
                acc.update({"h": "", "fails": 0, "lock_until": 0})
                if acc.get("status") == "frozen": acc["status"] = "active"
                C._save_account(acc)
            tgc = acc.get("tg")
            if not tgc:
                return say(cid, f"الحساب {acc.get('name')} مش مربوط بشات تاجر، فمش هينفع يختار رقم سري بنفسه. اربطه من حسابه الأول.") or True
            B.state[tgc] = {"await": f"cm:npin1:{no}"}
            try: B.tg("sendMessage", chat_id=tgc, text="الإدارة طلبت تغيير رقمك السري. اختار رقم سري جديد: 8 خانات، حروف أو أرقام إنجليزي بس، واكتبه مرتين.")
            except Exception: traceback.print_exc()
            alert(f"الإدارة طلبت تغيير الرقم السري للحساب {no}.")
            return say(cid, f"طلبت من {acc.get('name')} يختار رقم سري جديد من الشات بتاعه. مفيش رقم سري هيتعرض هنا.") or True
        if cmd in ("/freeze", "/unfreeze") and len(p) >= 2:
            a = C.find(p[1])
            if not a: return say(cid, "الحساب مش موجود.") or True
            C.owner_set_status(a["no"], "frozen" if cmd == "/freeze" else "active"); say(cid, "تم."); return True
        if cmd == "/pays":
            rows = [r for r in store.listdir("pay") if isinstance(r, dict) and r.get("status") == "review"]
            say(cid, "\n".join(f"#{r['id'][-9:]} {r['kind']} {r['egp']} جنيه" for r in rows) or "مفيش دفعات مستنية."); return True
    except C.Refused as ex:
        say(cid, f"مرفوض: {ex.why}"); return True
    except Exception as ex:
        traceback.print_exc(); say(cid, f"فشل الأمر ({type(ex).__name__})."); return True
    return False


# ------------------------------------------------------------------ job hooks
def before(cid, paid, label=""):
    """Hold the points (one hold per job part when a batch carries parts). Returns True when the job may run. A store failure refuses the job and alerts the owner."""
    kind, acct, pts, hid = paid[:4]
    parts = paid[4] if len(paid) > 4 else None
    held = []
    try:
        if parts:
            for i, p_ in enumerate(parts):
                if not p_: continue
                C.hold(acct, f"{hid}-{i}", p_); held.append(f"{hid}-{i}")
            return True
        C.hold(acct, hid, pts); return True
    except C.Refused:
        for h in held:   # a batch that cannot be held in full keeps nothing
            try: C.release(acct, h, why="batch hold incomplete")
            except Exception: pass
        say(cid, "رصيدك مش كفاية للطلب ده دلوقتي. مفيش حاجة اتخصمت."); return False
    except Exception as ex:
        traceback.print_exc(); alert(f"فشل حجز نقاط ({acct}, {pts}) بسبب خطأ تخزين ({type(ex).__name__}). الطلب اتوقف بدون خصم.")
        say(cid, "حصلت مشكلة مؤقتة في حساب الرصيد، الطلب ماتنفذش ومفيش حاجة اتخصمت. جرّب تاني بعد شوية."); return False


def finish(cid, paid, ok):
    """Settle on delivery, release otherwise. Idempotent, so a restart replay cannot charge twice."""
    if not paid: return
    kind, acct, pts, hid = paid
    try:
        if ok:
            C.settle(acct, hid)
            bal = C.balance(acct)
            if kind == "m":
                say(cid, f"تم خصم {pts} نقطة. رصيدك: {bal} نقطة.")
                if bal <= LOW_BALANCE and not LOWSENT.get(acct):
                    LOWSENT[acct] = True; say(cid, f"⚠️ رصيدك قرب يخلص ({bal} نقطة). اشحن من 💳 حسابي."); alert(f"رصيد التاجر {acct} وصل {bal} نقطة.")
                elif bal > LOW_BALANCE: LOWSENT.pop(acct, None)
            else: say(cid, f"تم احتساب {pts} جنيه.")
        else:
            C.release(acct, hid, why="job failed")
            say(cid, "الطلب ماخلصش، فمفيش حاجة اتخصمت" + (" ورصيدك محفوظ." if kind == "m" else ". لو دفعت، المبلغ محفوظ كرصيد ليك في طلبك الجاي، أو اطلب استرجاع."))
    except C.Refused as ex:
        if getattr(ex, "why", "") != "released": traceback.print_exc()   # settle after a watchdog release is a no-charge, not an error
    except Exception as ex:
        traceback.print_exc(); alert(f"فشل تسجيل {'خصم' if ok else 'إلغاء حجز'} ({acct}, {pts}, {hid}) ({type(ex).__name__}). الحجز لسه مفتوح ومحتاج مراجعة /acct.")


def price_line(cid, fn, spec):
    """Extra line for a confirmation screen: the price (EGP for students, points for logged-in merchants). '' when free/not applicable."""
    try:
        if not active_for(cid): return ""
        if OWNER_FREE and cid == B.OWNER: return "\nحساب المالك: من غير خصم."
        svc = service_of(fn, spec)
        if not svc: return ""
        u = units_of(fn, spec); egp = C.student_price(svc, u)
        if egp is None: return "\nالحجم ده أكبر من اللي بنبيعه في طلب واحد، قسّمه."
        if get_role(cid) == "m":
            return f"\nالتكلفة: {B._ar(C.points_for(svc, u, True))} نقطة (خصم التاجر ٤٠٪)"
        return f"\nالسعر: {B._ar(egp)} جنيه"
    except Exception:
        return ""
