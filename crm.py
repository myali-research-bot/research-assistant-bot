# -*- coding: utf-8 -*-
"""Customer management (CRM) inside the bot: registration data, a customer file built from real history, admin search,
notes, reminders, individual messages, segment notifications, CSV export and an audit log.

Nothing here changes balances, prices or the ledger format: the ledger is only read (commerce.summary / commerce.spent),
and every customer action that matters is written to an audit file with who did it and when.
No model is used to guess anything about a customer: classifications come from counts and dates that are actually stored.
"""
import time, json, re, hashlib, threading, tempfile, os, traceback
import store
import commerce as C

B = None                      # the bot module (set by init)
PEND = {}                     # chat -> {"step": ..., "cid": ...}: what this chat is typing right now
OPEND = {}                    # owner chat -> {"step": ..., "cid": ...}
_REC = {}                     # cid -> record (small cache, invalidated on write)
_LOCKS = {}                   # cid -> lock for the read-modify-write files
_LLOCK = threading.Lock()
_LAST_TOUCH = {}              # tg -> ts of the last index touch (throttles writes)
REC = "crm/rec/"; TG = "crm/tg/"; PH = "crm/ph/"; NOTE = "crm/notes/"; REM = "crm/rem/"; AUD = "crm/audit/"; ACT = "crm/act/"; MSG = "crm/msg/"
INDEX = "crm/index.json"
CAP = {"notes": 200, "rem": 100, "audit": 300, "act": 300, "msg": 50}
PHONE_MASK = "•"

SVC = {"job": "بحث / رسالة", "similarity": "فحص التشابه", "translate": "الترجمة", "rewrite": "إعادة الصياغة",
       "format": "تنسيق ملف", "transcribe": "تفريغ صوت/صورة", "convert": "تحويل ملف", "summarize": "تلخيص",
       "pptx": "عرض تقديمي", "quiz": "أسئلة استذكار", "cite": "توثيق المراجع", "grammar": "تدقيق لغوي",
       "cv_build": "عمل CV", "cv_en": "CV بالإنجليزي", "tsum": "تلخيص التفريغ", "report": "بلاغ عن مشكلة",
       "defq": "أسئلة المناقشة", "defdeck": "عرض المناقشة", "cv": "سيرة ذاتية"}


def init(bot):
    global B
    B = bot


# ------------------------------------------------------------------ small helpers
def _now():
    return time.time()


def _lock(cid):
    with _LLOCK:
        if cid not in _LOCKS: _LOCKS[cid] = threading.Lock()
        return _LOCKS[cid]


def _svc(kind):
    try:
        return (B.STAT_FEATURES or {}).get(kind) or SVC.get(kind) or str(kind or "خدمة")
    except Exception:
        return SVC.get(kind) or str(kind or "خدمة")


def _date(ts):
    try:
        return time.strftime("%Y-%m-%d", time.localtime(float(ts or 0)))
    except Exception:
        return "-"


def _dt(ts):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(float(ts or 0)))
    except Exception:
        return "-"


def _days(ts):
    try:
        return max(0, int((_now() - float(ts or 0)) // 86400))
    except Exception:
        return 0


def _mask(ph):
    d = re.sub(r"\D", "", str(ph or ""))
    if len(d) < 7: return "—"
    return d[:4] + PHONE_MASK * 4 + d[-3:]


def _hash_phone(ph):
    return hashlib.sha256(C.norm_phone(ph).encode()).hexdigest()[:40]


def _is_request_text(text):
    """The bot's own marker for a new request (bot._NEWREQ, the same one that keeps a request from being taken as a
    field answer or a topic). A request is the customer's actual job: the signup questions must neither swallow it nor
    store it as a name."""
    t = str(text or "").strip()
    if not t or t.startswith("/"): return False
    try: return bool(B._NEWREQ.search(t))
    except Exception: return False


def _batch_command(cid, text):
    """A go-ahead word ("رتب يلا", "كمل") said while the customer's own batch is open is a command to that batch, not a
    name - the same rule bot.handle already applies to a topic, a page count and a cover field."""
    try:
        if not B._is_goahead(str(text or "")): return False
        if B._batch_open(cid): return True
        return bool((((B._state_load(cid) or {}).get("batch")) or {}).get("jobs"))   # the batch is only in the store (a restart)
    except Exception: return False


def _clean_name(x):
    nm = " ".join(str(x or "").split())
    return nm[:60]


def _good_name(nm):
    if not (3 <= len(nm) <= 60): return "الاسم لازم يكون من 3 لـ 60 حرف. اكتبه تاني بالكامل."
    if re.search(r"[<>{}\\]", nm): return "من غير رموز غريبة. اكتب الاسم بالحروف."
    if len(re.findall(r"[A-Za-z\u0621-\u064A]", nm)) < 3: return "اكتب الاسم حروف، مش أرقام أو رموز."
    return ""


def _ok(res):
    return isinstance(res, dict) and bool(res.get("ok"))


# ------------------------------------------------------------------ ids and records
def _next_no():
    """A number that is used once, ever: the marker file is created, never overwritten, so two workers cannot share it."""
    with _LLOCK:
        d = store.get("crm/counter.json") or {}
        n = int((d or {}).get("next") or 1)
        for _ in range(200):
            r = store.create("crm/ids/%06d.json" % n, {"n": n, "ts": _now()})
            if r is True:
                store.put("crm/counter.json", {"next": n + 1})
                return n
            if r != "exists":
                raise RuntimeError("id allocation failed")
            n += 1
    raise RuntimeError("id allocation exhausted")


def _cid(no):
    return "C%06d" % int(no)


def _index():
    d = store.get(INDEX)
    return d if isinstance(d, dict) else {}


def _index_set(cid, row):
    try:
        with _lock("__index__"):
            d = _index()
            d[str(cid)] = row
            store.put(INDEX, d)
    except Exception:
        traceback.print_exc()


def get(tg):
    """The customer record of this Telegram chat, or None. Never creates."""
    try:
        tg = int(tg)
    except Exception:
        return None
    ix = store.get(TG + "%d.json" % tg)
    cid = (ix or {}).get("cid") if isinstance(ix, dict) else None
    if not cid: return None
    if cid in _REC: return _REC[cid]
    r = store.get(REC + "%s.json" % cid)
    if isinstance(r, dict):
        _REC[cid] = r
        return r
    return None


def get_cid(cid):
    if cid in _REC: return _REC[cid]
    r = store.get(REC + "%s.json" % str(cid))
    if isinstance(r, dict): _REC[cid] = r
    return r if isinstance(r, dict) else None


def _save(rec):
    rec["ts_upd"] = _now()
    ok = store.put(REC + "%s.json" % rec["cid"], rec)
    _REC[rec["cid"]] = rec
    _index_set(rec["cid"], {"tg": rec.get("tg"), "name": rec.get("name") or "", "phone": C.norm_phone(rec.get("phone") or ""),
                            "un": rec.get("username") or "", "ts_reg": rec.get("ts_reg"), "last": rec.get("last") or rec.get("ts_reg"),
                            "st": rec.get("status") or "active"})
    return bool(ok)


def ensure(tg, msg=None, migrated=False):
    """Make sure this chat has a customer record. Existing users get one with no phone assumed and no interruption."""
    rec = get(tg)
    if rec: return rec
    try:
        tg = int(tg)
    except Exception:
        return None
    fr = (msg or {}).get("from") or {}
    users = store.get("users.json") or {}
    u = users.get(str(tg)) or {}
    try: new_now = int(tg) in getattr(B, "_NEWC", ())
    except Exception: new_now = False
    nm = _clean_name(fr.get("first_name") or "") or _clean_name(u.get("name") or "")
    un = (fr.get("username") or u.get("username") or "")
    reg_ts = float(u.get("ts") or _now())
    try:
        no = _next_no()
        cid = _cid(no)
        rec = {"cid": cid, "tg": tg, "name": nm, "username": un, "phone": "", "phone_verified": False,
               "ts_reg": reg_ts, "ts_upd": _now(), "last": _now(), "consent_mkt": False, "consent_ts": None,
               "status": "active", "src": ("migrated" if migrated else ("new" if (new_now or not u) else "existing")),
               "onboarded": bool(migrated or (u and not new_now))}
        if store.create(REC + cid + ".json", rec) != True:
            return None
        _REC[cid] = rec
        store.create(TG + "%d.json" % tg, {"cid": cid})
        _index_set(cid, {"tg": tg, "name": nm, "phone": "", "un": un, "ts_reg": reg_ts, "last": _now(), "st": "active"})
        audit(cid, "system", "created", "source=%s" % rec["src"])
        return rec
    except Exception:
        traceback.print_exc(); return None


def touch(tg):
    """Last activity, written at most once per 10 minutes per customer so a chatty user costs no extra store writes."""
    try:
        tg = int(tg); t = _now()
        if t - _LAST_TOUCH.get(tg, 0) < 600: return
        rec = get(tg)
        if not rec: return
        _LAST_TOUCH[tg] = t
        rec["last"] = t
        store.put(REC + rec["cid"] + ".json", rec)
        row = _index().get(rec["cid"]) or {}
        row.update({"last": t})
        _index_set(rec["cid"], row)
    except Exception:
        pass


# ------------------------------------------------------------------ append-only files
def _items(path, cap):
    d = store.get(path)
    its = d.get("items") if isinstance(d, dict) else None
    return list(its or [])


def _push(path, cap, item):
    with _lock(path):
        its = _items(path, cap)
        its.append(item)
        store.put(path, {"items": its[-cap:]})


def audit(cid, by, action, detail=""):
    """Who changed or messaged a customer, and when. Written for every admin action, never edited later."""
    try:
        _push(AUD + str(cid) + ".json", CAP["audit"], {"ts": _now(), "by": str(by), "action": action, "detail": str(detail)[:300]})
    except Exception:
        traceback.print_exc()


def note_add(cid, by, text):
    _push(NOTE + str(cid) + ".json", CAP["notes"], {"ts": _now(), "by": str(by), "text": _clean_name(text)[:500]})
    audit(cid, by, "note", text[:80])


def notes(cid):
    return list(reversed(_items(NOTE + str(cid) + ".json", CAP["notes"])))


def rem_add(cid, by, due, text):
    rid = "%d" % int(_now() * 1000)
    _push(REM + str(cid) + ".json", CAP["rem"], {"id": rid, "ts": _now(), "due": due, "by": str(by), "text": _clean_name(text)[:200], "done": False})
    audit(cid, by, "reminder", "%s %s" % (due, text[:60]))
    return rid


def rems(cid, only_open=True):
    its = _items(REM + str(cid) + ".json", CAP["rem"])
    return [x for x in its if not only_open or not x.get("done")]


def rem_done(cid, rid, by):
    path = REM + str(cid) + ".json"
    with _lock(path):
        its = _items(path, CAP["rem"])
        for x in its:
            if str(x.get("id")) == str(rid): x["done"] = True; x["done_ts"] = _now(); x["done_by"] = str(by)
        store.put(path, {"items": its})
    audit(cid, by, "reminder_done", rid)


def msglog(cid, to, ok, err=""):
    _push(MSG + str(cid) + ".json", CAP["msg"], {"ts": _now(), "to": to, "ok": bool(ok), "err": str(err)[:120]})


# ------------------------------------------------------------------ activity from real work
JOB_KINDS = ("research", "master", "phd")


def _kinds_match(open_kind, close_kind):
    """A request is opened with the name of the function that ran ("job") and closed with the kind the
    history stores ("research", "master", "phd"). Comparing those two strings directly is why a delivered
    research job used to leave its request open forever and push the customer into needs-follow-up."""
    a, b = str(open_kind or "other"), str(close_kind or "other")
    if a == b:
        return True
    if a == "job" and b in JOB_KINDS:
        return True
    if b == "job" and a in JOB_KINDS:
        return True
    return False


def requested(tg, kind, label=""):
    """A service was actually requested and started. One line, no content of the request itself."""
    try:
        rec = get(tg) or ensure(tg)
        if not rec: return
        _push(ACT + rec["cid"] + ".json", CAP["act"], {"ts": _now(), "kind": kind or "other", "label": _clean_name(label)[:60], "state": "requested"})
    except Exception:
        pass


def done(tg, kind, title=""):
    """A service delivered its result. Closes the oldest open request of the same kind."""
    try:
        rec = get(tg) or ensure(tg)
        if not rec: return
        path = ACT + rec["cid"] + ".json"
        with _lock(path):
            its = _items(path, CAP["act"])
            for x in its:
                if x.get("state") == "requested" and _kinds_match(x.get("kind"), kind):
                    x["state"] = "done"; x["end"] = _now(); break
            else:
                # nothing open: record the delivery once, but never twice for the same job (the caller may
                # close it from two places: the history commit and the job end)
                now = _now()
                if any(x.get("state") == "done" and _kinds_match(x.get("kind"), kind)
                       and abs(now - float(x.get("end") or 0)) < 120 for x in its):
                    return
                its.append({"ts": now, "kind": kind or "other", "label": _clean_name(title)[:60], "state": "done", "end": now})
            store.put(path, {"items": its[-CAP["act"]:]})
    except Exception:
        pass


def failed(tg, kind, why=""):
    try:
        rec = get(tg)
        if not rec: return
        path = ACT + rec["cid"] + ".json"
        with _lock(path):
            its = _items(path, CAP["act"])
            for x in its:
                if x.get("state") == "requested" and _kinds_match(x.get("kind"), kind):
                    x["state"] = "failed"; x["end"] = _now(); x["why"] = str(why)[:80]; break
            store.put(path, {"items": its[-CAP["act"]:]})
    except Exception:
        pass


def job_end(tg, ok):
    """The research builder finished. A success closes its open request, a failure closes it as failed.

    This used to return early on success and leave the request open for ever, so every delivered research
    job pushed its customer into the needs-follow-up segment after 24 hours.
    """
    try:
        if ok:
            done(tg, "job")
        else:
            failed(tg, "job", "job did not deliver")
    except Exception:
        pass


def _acts(cid):
    return _items(ACT + str(cid) + ".json", CAP["act"])


def stats(tg):
    """Everything the customer file shows, all of it read from what is actually stored: no estimate, no model guess."""
    rec = get(tg) or {}
    cid = rec.get("cid")
    kinds, seen = {}, set()
    last = float(rec.get("last") or rec.get("ts_reg") or 0)
    hist = store.get("hist/%d.json" % int(tg)) or {}
    items = hist.get("items") if isinstance(hist, dict) else []
    for it in items or []:
        if not isinstance(it, dict): continue
        k = it.get("kind") or "other"; ts = float(it.get("ts") or 0)
        kinds[k] = kinds.get(k, 0) + 1
        seen.add((k, int(ts // 60)))
        last = max(last, ts)
    open_reqs = []
    for a in _acts(cid) if cid else []:
        ts = float(a.get("ts") or 0)
        last = max(last, ts, float(a.get("end") or 0))
        if a.get("state") == "done":
            k = a.get("kind") or "other"
            if (k, int(ts // 60)) not in seen:
                kinds[k] = kinds.get(k, 0) + 1
                seen.add((k, int(ts // 60)))
        elif a.get("state") == "requested":
            open_reqs.append(a)
    top = sorted(kinds.items(), key=lambda kv: (-kv[1], kv[0]))
    total = sum(kinds.values())
    purch = {"count": 0, "amount": 0, "balance": None}
    try:
        import commerce_ui as CU
        acct = None
        try: acct = CU.wallet_of(tg)
        except Exception: acct = None
        if acct:
            s = C.summary(acct)
            ents = C.entries(acct)
            buys = 0
            for e in ents:
                if e.get("type") == "settle": buys += 1
                elif e.get("type") == "charge": buys += 1
            purch = {"count": buys, "amount": s.get("spent") or 0, "balance": s.get("available")}
    except Exception:
        pass
    return {"kinds": kinds, "top": top, "total": total, "open": open_reqs, "last": last,
            "purchases": purch, "notes": len(notes(cid)) if cid else 0,
            "rems": [r for r in (rems(cid) if cid else [])]}


def classify(rec, st=None):
    """A tag built from stored data only: age, completed work, last activity, open requests, reminders, deletion requests."""
    st = st or stats(rec.get("tg"))
    last = float(st.get("last") or 0)
    d_idle = _days(last)
    done_n = int(st.get("total") or 0)
    due_open = [r for r in (st.get("rems") or []) if str(r.get("due") or "") <= _date(_now())]
    if rec.get("status") == "deletion_requested": return ("يحتاج متابعة", "طلب حذف بيانات")
    if due_open: return ("يحتاج متابعة", "تذكير مستحق")
    old_open = [o for o in (st.get("open") or []) if _now() - float(o.get("ts") or 0) > 86400]
    if old_open: return ("يحتاج متابعة", "طلب ماكملش من أكتر من يوم")
    if d_idle > 30: return ("غير نشط", "آخر تفاعل من %d يوم" % d_idle)
    if done_n >= 3: return ("عميل متكرر", "%d خدمة خلصت" % done_n)
    if done_n >= 1: return ("عميل نشط", "%d خدمة خلصت" % done_n)
    if _days(rec.get("ts_reg")) <= 7: return ("عميل جديد", "مسجل من %d يوم" % _days(rec.get("ts_reg")))
    return ("عميل جديد", "مسجل وما استخدمش خدمة لسه")


# ------------------------------------------------------------------ search / list / csv
def find(q):
    q = str(q or "").strip()
    if not q: return []
    ix = _index()
    out = []
    up = q.upper()
    if re.fullmatch(r"C\d{6}", up):
        return [up] if str(up) in ix else []
    if q.isdigit() and len(q) >= 7:                      # a phone: normalized hash lookup, no scan of plaintext
        h = store.get(PH + _hash_phone(q) + ".json")
        if isinstance(h, dict) and h.get("cid") in ix: return [h["cid"]]
    if q.isdigit():                                      # a telegram id
        r = store.get(TG + "%d.json" % int(q))
        if isinstance(r, dict) and r.get("cid") in ix: return [r["cid"]]
    nq = q.lstrip("@").lower()
    for cid, row in ix.items():
        nm = str(row.get("name") or "").lower(); un = str(row.get("un") or "").lower()
        if nq and (nq in nm or nq == un): out.append(cid)
    return sorted(out)[:30]


def list_page(page=0, size=8):
    ix = _index()
    rows = sorted(ix.items(), key=lambda kv: -(float(kv[1].get("ts_reg") or 0)))
    return rows[page * size:(page + 1) * size], len(rows)


def export_csv(cid_owner):
    """CSV for the authorized admin only. The export itself is written to the audit log of every customer it contains."""
    ix = _index()
    lines = ["customer_id,telegram_id,name,username,phone,phone_verified,registered,last_activity,status,marketing_consent,services_done,open_requests,purchases,spent"]
    for cid, row in sorted(ix.items()):
        rec = get_cid(cid) or {}
        st = stats(rec.get("tg")) if rec else {}
        lines.append(",".join(_csv(x) for x in (cid, row.get("tg"), rec.get("name") or row.get("name") or "",
                                                rec.get("username") or "", C.norm_phone(rec.get("phone") or ""),
                                                "yes" if rec.get("phone_verified") else "no", _date(rec.get("ts_reg")),
                                                _date(st.get("last")), rec.get("status") or "active",
                                                "yes" if rec.get("consent_mkt") else "no", st.get("total") or 0,
                                                len(st.get("open") or []), (st.get("purchases") or {}).get("count") or 0,
                                                (st.get("purchases") or {}).get("amount") or 0)))
        audit(cid, cid_owner, "csv_export", "row included")
    return "\n".join(lines) + "\n"


def _csv(x):
    s = str(x if x is not None else "")
    if any(ch in s for ch in ',"\n'):
        s = '"' + s.replace('"', '""') + '"'
    return s


# ------------------------------------------------------------------ registration flow
NOTICE = ("بياناتك (الاسم، رقم الموبايل، اسم المستخدم) بتُستخدم لإدارة حسابك والتواصل معاك بخصوص الخدمات اللي طلبتها.\n"
          "الاسم اللي بتكتبه أو الرقم اللي بتبعته مش إثبات رسمي للهوية، ومش بنطلب صور بطاقة أو مستندات.\n"
          "تقدر تعدّل بياناتك أو تطلب حذفها في أي وقت من /بياناتي.")


def maybe_onboard(cid, msg):
    """A brand-new chat: ask for the full name once, then the phone button, then the marketing choice. Never cuts into a flow."""
    try:
        if cid == getattr(B, "OWNER", None): return False
        rec = get(cid)
        if not rec:
            rec = ensure(cid, msg)
            if not rec: return False
        if rec.get("onboarded"): return False
        if getattr(B, "state", {}).get(cid): return False      # in the middle of something else
        PEND[cid] = {"step": "name", "cid": rec["cid"]}
        B.ask(cid, "أهلاً بيك في مكتب الأستاذ 👋\nقبل ما نبدأ: اكتب اسمك بالكامل (الاسم اللي نتعامل بيه في حسابك).", [], nav=False, push=False)
        return not _is_request_text((msg or {}).get("text"))   # a request is the customer's job: it runs now, the name waits for its answer
    except Exception:
        traceback.print_exc(); return False


def _ask_phone(cid, cid_):
    PEND[cid] = {"step": "phone", "cid": cid_}
    try: B.KB_LOST.add(cid)
    except Exception: pass
    kb = json.dumps({"keyboard": [[{"text": "📱 مشاركة رقمي", "request_contact": True}], [{"text": "تخطي دلوقتي"}]],
                     "resize_keyboard": True, "one_time_keyboard": True}, ensure_ascii=False)
    return B.tg("sendMessage", chat_id=cid, reply_markup=kb,
                text="اضغط الزرار وابعت رقمك (رقمك انت بس، من نفس الحساب). الرقم بيساعدنا نرجّعلك حسابك لو احتجت، وتقدر تتخطاه دلوقتي وتكمله بعدين.")


def _ask_consent(cid, cid_):
    PEND.pop(cid, None)
    return B.ask(cid, "تحب نبعتهلك عروض ورسائل تسويقية؟ ده اختياري ومالوش علاقة برسائل الخدمة الضرورية، وتقدر تغيّره في أي وقت.",
                 [[("✅ موافق", "crm:mk:y"), ("❌ مش دلوقتي", "crm:mk:n")]], nav=False, push=False)


def _finish_onboard(cid, rec):
    rec["onboarded"] = True
    _save(rec)
    PEND.pop(cid, None)
    try: B.KB_LOST.discard(cid)
    except Exception: pass
    B.send(cid, "تم ✅ رقم عميلك: %s\n\n%s" % (rec["cid"], NOTICE))
    try: B.menu(cid)
    except Exception: pass


def _on_contact(cid, msg):
    """The contact share carries his phone. It is read, stored normalized, and the message itself is removed."""
    aw = str(((getattr(B, "state", {}) or {}).get(cid) or {}).get("await") or "")
    if aw.startswith("cm:phone:"):
        return False       # the account signup is on its own phone step: that step reads the share, the customer file stays out
    p = PEND.get(cid) or {}
    ct = msg.get("contact") or {}
    if ct.get("user_id") != cid:
        B.send(cid, "ابعت رقمك انت نفسه من الزرار، مش رقم حد تاني.")
        return True
    rec = get_cid(p.get("cid")) or get(cid)
    if not rec:
        B.send(cid, "مش لاقي ملفك دلوقتي. ابعت /start تاني.")
        return True
    ph = ct.get("phone_number") or ""
    try: B.tg("deleteMessage", chat_id=cid, message_id=msg.get("message_id"))
    except Exception: pass
    if not C.valid_phone(ph):
        B.send(cid, "الرقم اللي في حسابك تيليجرام مش رقم موبايل مصري صحيح. عدّله في تيليجرام وابعته تاني، أو تخطاه.")
        return True
    other = store.get(PH + _hash_phone(ph) + ".json")
    if isinstance(other, dict) and other.get("cid") and other["cid"] != rec["cid"]:
        audit(rec["cid"], "system", "phone_conflict", "same number on %s" % other["cid"])
        B.send(cid, "الرقم ده مسجل على عميل تاني. مش هدمج الحسابين تلقائيًا عشان مافيش بيانات تضيع — الإدارة هتراجع الطلب.")
        _notify_owner("⚠️ رقم موبايل مكرر: العميل %s حاول يسجل رقم مسجل قبل كده على %s (شات %s)." % (rec["cid"], other["cid"], cid))
        return True
    rec["phone"] = C.norm_phone(ph); rec["phone_verified"] = True; rec["phone_via"] = "telegram_contact"
    _save(rec)
    store.create(PH + _hash_phone(ph) + ".json", {"cid": rec["cid"]})
    audit(rec["cid"], "self", "phone_verified", "telegram contact share")
    if p.get("step") == "phone" and not rec.get("onboarded"):
        _ask_consent(cid, rec["cid"]); return True   # ask() returns nothing: returning it lets the gate run again on this same update
    B.send(cid, "تم تسجيل رقمك كموثّق من تيليجرام ✅")
    return True


def on_text(cid, msg, uid):
    """Consume this message when the chat is mid-CRM flow (registration, /بياناتي, or an owner action)."""
    try:
        text = (msg.get("text") or "").strip()
        if msg.get("contact"): return _on_contact(cid, msg)
        if text.startswith("/"):                 # a command cancels whatever this chat was typing
            PEND.pop(cid, None); OPEND.pop(cid, None); return False
        p = PEND.get(cid)
        if p:
            st = p.get("step")
            if st == "name":
                rec = get_cid(p.get("cid"))
                if not rec: PEND.pop(cid, None); return False
                aw = str(((getattr(B, "state", {}) or {}).get(cid) or {}).get("await") or "")
                if aw: return False          # a request is waiting for this customer's answer: that answer is not the name
                if _is_request_text(text): return False   # a repeated request is not a name; it runs, the name is asked again
                if _batch_command(cid, text): return False   # a go-ahead to an open batch is not a name either
                e = _good_name(_clean_name(text))
                if e: B.send(cid, e); return True
                rec["name"] = _clean_name(text); _save(rec)
                audit(rec["cid"], "self", "name_set", rec["name"])
                _ask_phone(cid, rec["cid"]); return True
            if st == "phone":
                aw = str(((getattr(B, "state", {}) or {}).get(cid) or {}).get("await") or "")
                if aw: return False          # a request is waiting for this customer's answer: that answer is not the phone step's reply
                if text in ("تخطي دلوقتي", "تخطي", "-", "skip"):
                    PEND.pop(cid, None)
                    rec = get_cid(p.get("cid"))
                    if rec and not rec.get("onboarded"):
                        _ask_consent(cid, rec["cid"]); return True   # the question is asked once; the message is consumed here
                    B.send(cid, "تمام، تقدر تضيف رقمك بعدين من /بياناتي.")
                    return True
                B.send(cid, "اضغط الزرار اللي تحت الرسالة وابعت رقمك، أو اكتب \"تخطي دلوقتي\".")
                return True
        q = OPEND.get(cid)
        if q and cid == getattr(B, "OWNER", None):
            _owner_text(cid, q, text)     # a screen returns nothing: the message is still consumed here
            return True
        return False
    except Exception:
        traceback.print_exc(); return False


# ------------------------------------------------------------------ the customer file (owner)
def _hdr(rec):
    return "👤 %s — %s\nرقم العميل: %s\nتيليجرام: %s%s" % (
        rec.get("name") or "(بدون اسم)", rec.get("cid"), rec.get("cid"), rec.get("tg"),
        ("\nالمعرّف: @" + rec["username"]) if rec.get("username") else "")


def file_screen(cid, cid_, reveal=False):
    rec = get_cid(cid_)
    if not rec: return B.send(cid, "العميل ده مش موجود.")
    st = stats(rec.get("tg"))
    tag, why = classify(rec, st)
    ph = rec.get("phone") or ""
    phline = ("—" if not ph else (C.norm_phone(ph) if reveal else _mask(ph)) + (" ✅ موثّق من تيليجرام" if rec.get("phone_verified") else ""))
    top = st.get("top") or []
    tops = "، ".join("%s ×%d" % (_svc(k), n) for k, n in top[:3]) or "—"
    op = st.get("open") or []
    ops = "، ".join("%s (%s)" % (_svc(o.get("kind")), _date(o.get("ts"))) for o in op[:3]) or "—"
    p = st.get("purchases") or {}
    rl = st.get("rems") or []
    lines = [_hdr(rec),
             "الهاتف: " + phline,
             "مسجل: %s · آخر تفاعل: %s (من %d يوم)" % (_date(rec.get("ts_reg")), _date(st.get("last")), _days(st.get("last"))),
             "التصنيف: %s — %s" % (tag, why),
             "خدمات خلصت: %d · أكترها: %s" % (st.get("total") or 0, tops),
             "طلبات ماكملتش: %s" % ops,
             "مشتريات ناجحة: %d · إجمالي %s نقطة · الرصيد %s" % (p.get("count") or 0, p.get("amount") or 0,
                                                                  "—" if p.get("balance") is None else p.get("balance")),
             "ملاحظات: %d · تذكيرات مفتوحة: %d" % (st.get("notes") or 0, len(rl)),
             "رسائل تسويقية: %s" % ("موافق" if rec.get("consent_mkt") else "مش موافق"),
             "الحالة: %s" % (rec.get("status") or "active")]
    if rl:
        lines.append("تذكيرات: " + "، ".join("%s %s" % (r.get("due"), r.get("text")) for r in rl[:3]))
    rows = [[("✉️ رسالة", "crm:msg:" + cid_), ("📝 ملاحظة", "crm:note:" + cid_)],
            [("✏️ تعديل الاسم", "crm:ename:" + cid_), ("⏰ تذكير", "crm:rem:" + cid_)],
            [("🔓 إظهار الرقم", "crm:reveal:" + cid_), ("🧾 سجل التعديلات", "crm:aud:" + cid_)],
            [("⬅️ العملاء", "crm:list:0")]]
    if rec.get("status") == "deletion_requested":
        rows.insert(0, [("🗑 حذف بياناته الشخصية", "crm:purge:" + cid_)])
    return B.ask(cid, "\n".join(lines), rows)


def audit_screen(cid, cid_):
    its = list(reversed(_items(AUD + str(cid_) + ".json", CAP["audit"])))[:15]
    if not its: return B.ask(cid, "مفيش سجل لسه للعميل %s." % cid_, [[("⬅️ رجوع", "crm:f:" + cid_)]])
    txt = "\n".join("%s — %s — %s%s" % (_dt(x.get("ts")), x.get("by"), x.get("action"),
                                        (" · " + str(x.get("detail"))[:60]) if x.get("detail") else "") for x in its)
    return B.ask(cid, "🧾 سجل العميل %s (آخر 15):\n%s" % (cid_, txt), [[("⬅️ رجوع", "crm:f:" + cid_)]])


def panel(cid):
    if cid != getattr(B, "OWNER", None): return B.menu(cid)
    ix = _index()
    due = 0
    for cid_, row in ix.items():
        rec = get_cid(cid_) or {}
        if rec.get("status") == "deletion_requested": due += 1
    rows = [[("👥 كل العملاء (%d)" % len(ix), "crm:list:0"), ("🔎 بحث", "crm:find")],
            [("📤 تصدير CSV", "crm:csv"), ("⏰ تذكيرات النهاردة", "crm:remtoday")],
            [("✉️ رسالة لمجموعة", "crm:seg"), ("🔁 ترحيل المستخدمين الحاليين", "crm:migrate")]]
    if due: rows.insert(0, [("⚠️ طلبات حذف (%d)" % due, "crm:deletions")])
    return B.ask(cid, "👥 إدارة العملاء\n%d عميل مسجل. كل رقم تحت بيروح لملف العميل." % len(ix), rows)


def _owner_text(cid, q, text):
    st = q.get("step")
    cid_ = q.get("cid")
    if st == "find":
        OPEND.pop(cid, None)
        hits = find(text)
        if not hits: return B.ask(cid, "مفيش عميل بالبيانات دي. جرّب اسم تاني أو رقم عميل أو رقم موبايل.", [[("🔎 بحث تاني", "crm:find"), ("👥 العملاء", "crm:list:0")]])
        if len(hits) == 1: return file_screen(cid, hits[0])
        ix = _index()
        rows = [[(("%s — %s" % ((get_cid(h) or {}).get("name") or "بدون اسم", h))[:60], "crm:f:" + h)] for h in hits[:8]]
        return B.ask(cid, "لقيت %d عميل:" % len(hits), rows)
    if st == "msg":
        OPEND.pop(cid, None)
        OPEND[cid] = {"step": "msgok", "cid": cid_, "text": text}
        rec = get_cid(cid_) or {}
        return B.ask(cid, "هتتبعت للعميل %s (%s) الرسالة دي:\n\n%s" % (rec.get("name") or "", cid_, text[:800]),
                     [[("✅ ابعت", "crm:send:" + cid_), ("✏️ اكتب تاني", "crm:msg:" + cid_), ("❌ إلغاء", "crm:f:" + cid_)]])
    if st == "note":
        OPEND.pop(cid, None)
        note_add(cid_, cid, text)
        return B.ask(cid, "اتحفظت الملاحظة على %s ✅" % cid_, [[("⬅️ ملف العميل", "crm:f:" + cid_)]])
    if st == "ename":
        OPEND.pop(cid, None)
        rec = get_cid(cid_)
        e = _good_name(_clean_name(text))
        if e: B.send(cid, e); OPEND[cid] = {"step": "ename", "cid": cid_}; return True
        old = rec.get("name") or ""
        rec["name"] = _clean_name(text); _save(rec)
        audit(cid_, cid, "name_edit", "%s -> %s" % (old, rec["name"]))
        return B.ask(cid, "اتعدّل الاسم: %s ← %s ✅" % (old, rec["name"]), [[("⬅️ ملف العميل", "crm:f:" + cid_)]])
    if st == "rem":
        OPEND.pop(cid, None)
        d = re.search(r"(\d{4})-(\d{2})-(\d{2})", text or "")
        due = "%s-%s-%s" % d.groups() if d else _date(_now() + 86400)
        rem_add(cid_, cid, due, text)
        return B.ask(cid, "اتحفظ التذكير يوم %s ✅" % due, [[("⬅️ ملف العميل", "crm:f:" + cid_)]])
    if st == "seg":
        OPEND.pop(cid, None)
        tag = q.get("tag") or ""
        who = _segment(tag)
        if not who: return B.ask(cid, "مفيش عملاء في المجموعة دي.", [[("⬅️ العملاء", "crm:list:0")]])
        OPEND[cid] = {"step": "segok", "tag": tag, "text": text}
        return B.ask(cid, "هتتبعت لـ %d عميل في مجموعة \"%s\" (اللي موافقين على التسويق بس):\n\n%s" % (len(who), tag or "الكل", text[:800]),
                     [[("✅ ابعت", "crm:sendseg:" + (tag or "all")), ("❌ إلغاء", "crm:list:0")]])
    return False


def _segment(tag):
    """Who gets a marketing message: consenting customers only, optionally narrowed to one classification."""
    out = []
    for cid_, row in _index().items():
        rec = get_cid(cid_) or {}
        if not rec.get("consent_mkt") or rec.get("status") != "active": continue
        if tag and tag != "all":
            t, _ = classify(rec)
            if t != tag: continue
        out.append(rec.get("tg"))
    return [t for t in out if t]


def _notify_owner(text):
    try: B.send(B.OWNER, text)
    except Exception: pass


# ------------------------------------------------------------------ owner callbacks
def on_cb(cid, v, uid=None):
    if cid != getattr(B, "OWNER", None): return B.menu(cid)
    act, _, arg = v.partition(":")
    if act == "list":
        page = int(arg) if arg.isdigit() else 0
        rows, total = list_page(page)
        if not rows: return B.ask(cid, "مفيش عملاء مسجلين لسه.", [[("🔁 ترحيل المستخدمين", "crm:migrate")]])
        btns = []
        for cid_, row in rows:
            rec = get_cid(cid_) or {}
            tag, _w = classify(rec)
            btns.append([(("%s · %s · %s" % (rec.get("name") or "بدون اسم", cid_, tag))[:60], "crm:f:" + cid_)])
        nav = []
        if page > 0: nav.append(("⬅️ السابق", "crm:list:%d" % (page - 1)))
        if (page + 1) * 8 < total: nav.append(("التالي ➡️", "crm:list:%d" % (page + 1)))
        if nav: btns.append(nav)
        return B.ask(cid, "👥 العملاء (%d) — صفحة %d" % (total, page + 1), btns)
    if act == "f": return file_screen(cid, arg)
    if act == "reveal":
        rec = get_cid(arg) or {}
        audit(arg, cid, "phone_revealed", "")
        return file_screen(cid, arg, reveal=True)
    if act == "aud": return audit_screen(cid, arg)
    if act == "find":
        OPEND[cid] = {"step": "find"}
        return B.ask(cid, "اكتب اسم العميل أو رقمه أو رقم العميل (C000123) أو رقم الموبايل.", [[("❌ إلغاء", "crm:list:0")]])
    if act == "note":
        OPEND[cid] = {"step": "note", "cid": arg}
        return B.ask(cid, "اكتب الملاحظة الإدارية (مش هتتبعت للعميل).", [[("❌ إلغاء", "crm:f:" + arg)]])
    if act == "ename":
        OPEND[cid] = {"step": "ename", "cid": arg}
        return B.ask(cid, "اكتب الاسم الصحيح للعميل.", [[("❌ إلغاء", "crm:f:" + arg)]])
    if act == "rem":
        OPEND[cid] = {"step": "rem", "cid": arg}
        return B.ask(cid, "اكتب التذكير بالتاريخ كده: 2026-12-20 اتصل بيه بخصوص التجديد", [[("❌ إلغاء", "crm:f:" + arg)]])
    if act == "msg":
        OPEND[cid] = {"step": "msg", "cid": arg}
        return B.ask(cid, "اكتب الرسالة اللي تتبعت للعميل ده لوحده. هتشوفها قبل الإرسال.", [[("❌ إلغاء", "crm:f:" + arg)]])
    if act == "send":
        q = OPEND.pop(cid, None) or {}
        if q.get("step") != "msgok" or q.get("cid") != arg: return file_screen(cid, arg)
        rec = get_cid(arg) or {}
        r = B.tg("sendMessage", chat_id=rec.get("tg"), text=q.get("text") or "")
        ok = _ok(r)
        err = "" if ok else str((r or {}).get("description") or "")[:100]
        msglog(arg, rec.get("tg"), ok, err)
        audit(arg, cid, "msg_single", "ok" if ok else ("failed: " + err))
        return B.ask(cid, ("اتبعتت ✅" if ok else "ماوصلتش ❌ " + err) + "\n%s — %s" % (rec.get("name") or "", arg),
                     [[("⬅️ ملف العميل", "crm:f:" + arg)]])
    if act == "seg":
        OPEND[cid] = {"step": "seg", "tag": arg if arg and arg != "all" else ""}
        rows = [[("كل الموافقين", "crm:seg:all")], [("عملاء نشطين", "crm:seg:عميل نشط")],
                [("عملاء متكررين", "crm:seg:عميل متكرر")], [("غير نشطين", "crm:seg:غير نشط")],
                [("يحتاجون متابعة", "crm:seg:يحتاج متابعة")]]
        return B.ask(cid, "تتبعت لمين؟ الرسائل التسويقية بتروح للعملاء اللي وافقوا بس.", rows)
    if act == "sendseg":
        q = OPEND.pop(cid, None) or {}
        if q.get("step") != "segok": return panel(cid)
        who = _segment("" if arg == "all" else arg)
        good = bad = 0
        for tg in who:
            r = B.tg("sendMessage", chat_id=tg, text=q.get("text") or "")
            rec = get(tg) or {}
            if _ok(r): good += 1
            else: bad += 1
            msglog(rec.get("cid") or tg, tg, _ok(r), "" if _ok(r) else str((r or {}).get("description") or "")[:100])
            if rec.get("cid"): audit(rec["cid"], cid, "msg_group", "ok" if _ok(r) else "failed")
        return B.ask(cid, "خلصت: وصلت %d، فشلت %d." % (good, bad), [[("⬅️ العملاء", "crm:list:0")]])
    if act == "csv":
        try:
            txt = export_csv(cid)
            p = os.path.join(tempfile.gettempdir(), "customers_%s.csv" % time.strftime("%Y%m%d_%H%M"))
            with open(p, "w", encoding="utf-8-sig") as f: f.write(txt)
            okf = B.sendfile(cid, p, "بيانات العملاء (CSV) — للاستخدام الإداري فقط")
            try: os.remove(p)
            except Exception: pass
            if not okf: return B.send(cid, "مقدرتش أبعت الملف دلوقتي. جرّب تاني.")
        except Exception:
            traceback.print_exc(); return B.send(cid, "التصدير فشل. جرّب تاني.")
        return B.ask(cid, "الملف اتبعت ✅ (التصدير مسجل في سجل كل عميل ظهر فيه)", [[("⬅️ العملاء", "crm:list:0")]])
    if act == "remtoday":
        due = []
        for cid_, _row in _index().items():
            for r in rems(cid_):
                if str(r.get("due") or "") <= _date(_now()): due.append((cid_, r))
        if not due: return B.ask(cid, "مفيش تذكيرات مستحقة النهاردة.", [[("⬅️ العملاء", "crm:list:0")]])
        rows = [[("%s · %s" % (cid_, (r.get("text") or "")[:40]), "crm:f:" + cid_)] for cid_, r in due[:10]]
        return B.ask(cid, "⏰ تذكيرات مستحقة (%d):" % len(due), rows)
    if act == "deletions":
        rows = []
        for cid_, _row in _index().items():
            rec = get_cid(cid_) or {}
            if rec.get("status") == "deletion_requested": rows.append([("%s · %s" % (rec.get("name") or "", cid_), "crm:f:" + cid_)])
        return B.ask(cid, "طلبات حذف بيانات (%d):" % len(rows), rows or [[("⬅️ العملاء", "crm:list:0")]])
    if act == "purge":
        rec = get_cid(arg)
        if not rec: return B.send(cid, "العميل مش موجود.")
        old = {"name": rec.get("name"), "phone": rec.get("phone"), "username": rec.get("username")}
        rec.update({"name": "", "phone": "", "username": "", "phone_verified": False, "status": "deleted",
                    "consent_mkt": False, "onboarded": True})
        _save(rec)
        audit(arg, cid, "data_purged", "name/phone/username removed; history and balance kept")
        _notify_owner("تم حذف البيانات الشخصية للعميل %s. السجل والرصيد زي ما هما (مفيش تغيير في الأرصدة)." % arg)
        return B.ask(cid, "اتحذفت البيانات الشخصية للعميل %s. الطلبات والرصيد ما اتغيروش." % arg, [[("⬅️ العملاء", "crm:list:0")]])
    if act == "migrate":
        n = migrate_page(25)
        left = migrate_left()
        return B.ask(cid, "اترحّل %d عميل دلوقتي. فاضل %d." % (n, left),
                     ([[("🔁 كمّل الترحيل", "crm:migrate")]] if left else []) + [[("⬅️ العملاء", "crm:list:0")]])
    if act == "mk":
        return B.send(cid, "التسويق بيتظبط من حساب العميل نفسه.")
    return panel(cid)


def migrate_left():
    try:
        users = store.get("users.json") or {}
        ix = _index()
        tgs = {str((get_cid(c) or {}).get("tg")) for c in ix}
        return len([k for k in users if str(k) not in tgs])
    except Exception:
        return 0


def migrate_page(limit=25):
    """Existing users keep everything: a record is created from what the store already knows, with no phone assumed."""
    n = 0
    try:
        users = store.get("users.json") or {}
        ix = _index()
        have = {str((get_cid(c) or {}).get("tg")) for c in ix}
        for tg in users:
            if n >= limit: break
            if str(tg) in have: continue
            if ensure(int(tg), None, migrated=True): n += 1
    except Exception:
        traceback.print_exc()
    return n


# ------------------------------------------------------------------ the customer's own screen
def mydata(cid):
    rec = get(cid) or ensure(cid)
    if not rec: return B.send(cid, "مش لاقي بياناتك دلوقتي. ابعت /start تاني.")
    st = stats(cid)
    ph = rec.get("phone") or ""
    txt = ("📇 بياناتي\nرقم العميل: %s\nالاسم: %s\nالهاتف: %s\nمسجل من: %s\n"
           "رسائل تسويقية: %s\n\n%s") % (rec["cid"], rec.get("name") or "—",
                                          (_mask(ph) + (" ✅ موثّق" if rec.get("phone_verified") else "")) if ph else "مش مسجل",
                                          _date(rec.get("ts_reg")), "موافق" if rec.get("consent_mkt") else "مش موافق", NOTICE)
    rows = [[("✏️ تعديل الاسم", "crm:me:name"), ("📱 تحديث الرقم", "crm:me:phone")],
            [("🔔 رسائل تسويقية", "crm:me:mk"), ("🗑 طلب حذف بياناتي", "crm:me:del")]]
    return B.ask(cid, txt, rows, nav=True)


def on_user_cb(cid, v):
    """Buttons a customer can press in their own /بياناتي screen. Never exposes anyone else's data."""
    act, _, arg = v.partition(":")
    rec = get(cid) or ensure(cid)
    if not rec: return B.send(cid, "ابعت /start تاني.")
    if act == "name":
        PEND[cid] = {"step": "name", "cid": rec["cid"]}
        return B.ask(cid, "اكتب اسمك بالكامل من جديد.", [[("❌ إلغاء", "crm:me:cancel")]], nav=False)
    if act == "phone":
        return _ask_phone(cid, rec["cid"])
    if act == "mk":
        if arg in ("y", "n"):
            rec["consent_mkt"] = (arg == "y")
            rec["consent_ts"] = _now(); _save(rec)
            audit(rec["cid"], "self", "consent", "on" if rec["consent_mkt"] else "off")
            if not rec.get("onboarded"): return _finish_onboard(cid, rec)
            return mydata(cid)
        rec["consent_mkt"] = not bool(rec.get("consent_mkt")); rec["consent_ts"] = _now(); _save(rec)
        audit(rec["cid"], "self", "consent", "on" if rec["consent_mkt"] else "off")
        return mydata(cid)
    if act == "del":
        return B.ask(cid, "طلب حذف بياناتك الشخصية (الاسم والرقم والمعرّف). الطلبات والرصيد بيفضلوا زي ما هما عشان مايضيعش حقك. تحب تكمّل؟",
                     [[("✅ أيوه اطلب الحذف", "crm:me:delyes"), ("❌ رجوع", "crm:me:cancel")]], nav=False)
    if act == "delyes":
        rec["status"] = "deletion_requested"; _save(rec)
        audit(rec["cid"], "self", "deletion_requested", "")
        _notify_owner("🗑 العميل %s (%s) طلب حذف بياناته الشخصية. راجعه من /crm." % (rec.get("name") or "", rec["cid"]))
        return B.send(cid, "وصلني طلبك ✅ هيراجعه الإدارة وهنبلغك.")
    if act == "cancel":
        return mydata(cid)
    return mydata(cid)
