# -*- coding: utf-8 -*-
"""usage.py - the consumption counter: what every client and every service actually spends.

One place, one shape: per day, per provider and model, per service and per client, written into the same private
store the rest of the bot already uses (usage/ai/<day>.json). router.rec() calls bump() on every model call; nothing
here holds a key, calls the network or keeps a prompt or an answer - only counts, tokens and the provider's own
quota signals.

Why it exists: the free tiers are the whole capacity story (Groq 1,000 requests a day, Cloudflare 10,000 neurons a
day, Gemini's free cap that Google no longer publishes), so the bot has to know what it has already spent before it
promises a customer anything. /usage (owner only) renders the whole thing in Arabic.

A failed store write never loses the count: what has not been written stays in memory and the next flush writes it.
"""
import json, time, threading
import store

CLIENT_CAP = 200        # one day never keeps more clients than this: a counter, not an archive
KEEP_DAYS = 45          # older day files are deleted by name, no listing needed

PROV_AR = {"gemini": "جيميني", "groq": "جروق", "openrouter": "أوبن راوتر", "nvidia": "إنفيديا",
           "cloudflare": "كلاودفلير", "mistral": "ميسترال"}
SERVICE_AR = {"general": "عام", "files": "ملفات", "audio": "صوت", "text": "نص", "translate": "الترجمة",
              "integrity": "فحص الأصالة والاقتباس", "intake": "فهم الطلب", "multijob": "طلب متعدد",
              "engine": "المحرك العلمي", "transcribe": "تفريغ صوت", "intent": "فهم النية",
              "similarity": "فحص التشابه", "tsum": "تلخيص التفريغ", "pptx_quiz": "أسئلة استذكار",
              "ocr_layout": "تفريغ صفحة", "grammar": "تدقيق لغوي", "cv": "سيرة ذاتية", "convert": "تحويل ملف",
              "defence": "أسئلة المناقشة", "classify": "تصنيف", "stt": "تفريغ صوت", "cite": "توثيق المراجع",
              "job": "بحث / رسالة", "research": "بحث / رسالة", "ocr": "تفريغ صوت/صورة", "rewrite": "إعادة الصياغة"}

_lock = threading.Lock()
_PEND = {}              # day -> aggregate counted but not yet written to the store
_CAPS = {}              # provider -> {model, quota_id, value, ts}: the cap the provider itself stated
_CAPS_DIRTY = [False]
_TH = [None]
_PRUNED = [None]


def _today(ts=None):
    try:
        return time.strftime("%Y-%m-%d", time.localtime(float(ts if ts is not None else time.time())))
    except Exception:
        return "1970-01-01"


def _path(day):
    return "usage/ai/%s.json" % day


def _blank():
    return {"calls": 0, "ok": 0, "fail": 0, "tin": 0, "tout": 0, "usd": 0.0,
            "providers": {}, "services": {}, "clients": {}, "quota": {}}


def _slim():
    return {"calls": 0, "tin": 0, "tout": 0}


def _svc_key(tag):
    """The service a call belongs to: the tag's first part, with the "files:" prefix (a call carrying file content) dropped."""
    t = str(tag or "").strip().lower()
    if t.startswith("files:"):
        t = t[6:]
    return (t.split(":")[0] or "general")[:24]


def _add(dst, src):
    """Add src into dst in place: numbers add, dicts merge. Anything malformed is ignored, never raised."""
    for k, v in (src or {}).items():
        if isinstance(v, dict):
            cur = dst.get(k)
            if not isinstance(cur, dict):
                cur = dst[k] = {}
            _add(cur, v)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            cur = dst.get(k)
            dst[k] = (cur if isinstance(cur, (int, float)) else 0) + v
        else:
            dst[k] = v      # text and flags (a quota value, a timestamp): the newest statement wins


def _num(v):
    try:
        return int(v or 0)
    except Exception:
        return 0


def _note_cap(provider, model, quota_id, value):
    """The provider just told us its own cap (a 429 body carries it). Remember the newest statement per provider."""
    try:
        _CAPS[str(provider)[:24]] = {"model": str(model or "-")[:60], "quota_id": str(quota_id or "")[:80],
                                     "value": str(value)[:40], "ts": round(time.time())}
        _CAPS_DIRTY[0] = True
    except Exception:
        pass


def bump(provider, model, service, cid=None, tin=None, tout=None, ok=True, kind=None, extra=None, usd=None):
    """One model call, counted. Never raises and never waits on the network: the store write happens in flush()."""
    try:
        if not provider or provider == "LEGACY":
            return
        p = str(provider)[:24]
        m = str(model or "-")[:60]
        sv = _svc_key(service)
        d = _today()
        tin = _num(tin)
        tout = _num(tout)
        try:
            usd = float(usd or 0)
        except Exception:
            usd = 0.0
        with _lock:
            day = _PEND.setdefault(d, _blank())
            day["calls"] += 1
            day["ok"] += 1 if ok else 0
            day["fail"] += 0 if ok else 1
            day["tin"] += tin
            day["tout"] += tout
            day["usd"] += usd
            pr = day["providers"].setdefault(p, {"calls": 0, "ok": 0, "fail": 0, "tin": 0, "tout": 0, "usd": 0.0, "models": {}})
            pr["calls"] += 1
            pr["ok"] += 1 if ok else 0
            pr["fail"] += 0 if ok else 1
            pr["tin"] += tin
            pr["tout"] += tout
            pr["usd"] += usd
            mm = pr["models"].setdefault(m, _slim())
            mm["calls"] += 1
            mm["tin"] += tin
            mm["tout"] += tout
            s = day["services"].setdefault(sv, _slim())
            s["calls"] += 1
            s["tin"] += tin
            s["tout"] += tout
            if cid:
                cl = day["clients"]
                c = cl.get(str(cid))
                if c is None and len(cl) < CLIENT_CAP:
                    c = cl[str(cid)] = _slim()
                if c is not None:
                    c["calls"] += 1
                    c["tin"] += tin
                    c["tout"] += tout
            if isinstance(extra, dict):
                rem = {k: extra.get(k) for k in ("remaining_requests", "remaining_tokens", "limit_requests")
                       if extra.get(k) is not None}
                if rem:
                    day["quota"][p] = dict(rem, ts=round(time.time()))
                if extra.get("quota_value"):
                    _note_cap(p, m, extra.get("quota_id"), extra.get("quota_value"))
    except Exception:
        pass


def _take(day):
    """Remove and return one day's unwritten aggregate, so a write in progress never loses a call counted meanwhile."""
    with _lock:
        part = _PEND.get(day)
        if not part or not part.get("calls"):
            return None
        _PEND[day] = _blank()
        return part


def _give_back(day, part):
    with _lock:
        _add(_PEND.setdefault(day, _blank()), part)


def _flush_caps():
    try:
        if not getattr(store, "ON", False):
            return
        cur = store.get("usage/caps.json")
        if not isinstance(cur, dict):
            cur = {}
        cur.update(_CAPS)
        if len(cur) > 40:                      # a counter, not a history
            keep = sorted(cur.items(), key=lambda kv: _num((kv[1] or {}).get("ts")), reverse=True)[:40]
            cur = dict(keep)
        if store.put("usage/caps.json", cur):
            _CAPS_DIRTY[0] = False
    except Exception:
        pass


def flush():
    """Write everything counted since the last call into the private store. True = nothing left unwritten."""
    try:
        if not getattr(store, "ON", False):
            return False
        days = sorted({d for d in list(_PEND)})
        for d in days:
            part = _take(d)
            if part is None:
                continue
            cur = store.get(_path(d))
            if not isinstance(cur, dict) or cur.get("day") != d:
                cur = _blank()
                cur["day"] = d
            _add(cur, part)
            cur["updated"] = round(time.time(), 2)
            if not store.put(_path(d), cur):
                _give_back(d, part)            # the write failed: keep the count and try again next time
                return False
        if days:
            _prune(days[-1])
        if _CAPS_DIRTY[0]:
            _flush_caps()
        return True
    except Exception:
        return False


def _prune(day):
    """Delete the day files older than KEEP_DAYS, once per day. By name: no listing of the folder, no extra reads."""
    try:
        if _PRUNED[0] == day:
            return
        _PRUNED[0] = day
        t = time.mktime(time.strptime(day, "%Y-%m-%d"))
        for back in (KEEP_DAYS, KEEP_DAYS + 1):
            store.delete(_path(_today(t - back * 86400)))
    except Exception:
        pass


def read_day(day=None):
    """The stored totals for one day, with anything still unwritten added on top."""
    day = day or _today()
    cur = store.get(_path(day)) if getattr(store, "ON", False) else None
    if not isinstance(cur, dict) or cur.get("day") != day:
        cur = _blank()
        cur["day"] = day
    with _lock:
        pend = _PEND.get(day)
        if pend and pend.get("calls"):
            cur = json.loads(json.dumps(cur, default=str))
            _add(cur, pend)
    return cur


def caps():
    """Every cap a provider itself stated, newest first: [{provider, model, quota_id, value, ts}]."""
    out = {}
    try:
        if getattr(store, "ON", False):
            cur = store.get("usage/caps.json")
            if isinstance(cur, dict):
                out.update(cur)
    except Exception:
        pass
    out.update(_CAPS)
    return [dict(v, provider=k) for k, v in out.items() if isinstance(v, dict)]


# ---------------------------------------------------------------- Arabic rendering
def _ar(x):
    return str(x).translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))


def _n(v):
    try:
        return _ar("{:,}".format(int(round(float(v or 0)))).replace(",", "٬"))
    except Exception:
        return _ar(0)


def _money(v):
    try:
        return _ar(("%.4f" % float(v or 0)).replace(".", "٫"))
    except Exception:
        return _ar(0)


_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def _date_ar(day):
    try:
        y, m, d = day.split("-")
        return "%s %s %s" % (_ar(int(d)), _MONTHS[int(m) - 1], _ar(y))
    except Exception:
        return day


def _pname(p):
    return PROV_AR.get(p, p)


def _sname(s):
    return SERVICE_AR.get(s, "خدمة أخرى")


def report_ar(active=None, name_of=None):
    """The whole counter as Arabic lines. Never raises: a read that fails says so instead of showing a false zero."""
    L = []
    try:
        today = read_day()
        L.append("📊 عدّاد الاستهلاك — " + _date_ar(_today()))
        if not today.get("calls"):
            L.append("مفيش نداءات نماذج النهاردة لحد دلوقتي.")
        else:
            L.append("نداءات النماذج: %s (نجح %s · فشل %s)" % (_n(today.get("calls")), _n(today.get("ok")), _n(today.get("fail"))))
            L.append("التوكنز: دخل %s · خرج %s" % (_n(today.get("tin")), _n(today.get("tout"))))
            L.append("التكلفة التقديرية بقائمة الأسعار: %s دولار (الطبقات المجانية بتتحسب صفر)" % _money(today.get("usd")))

        provs = sorted((today.get("providers") or {}).items(), key=lambda kv: -_num((kv[1] or {}).get("calls")))
        if provs:
            L.append("")
            L.append("بالمزود:")
            for p, v in provs:
                v = v or {}
                L.append("• %s: %s نداء · فشل %s · دخل %s · خرج %s توكن" % (
                    _pname(p), _n(v.get("calls")), _n(v.get("fail")), _n(v.get("tin")), _n(v.get("tout"))))

        svcs = sorted((today.get("services") or {}).items(), key=lambda kv: -_num((kv[1] or {}).get("calls")))
        if svcs:
            L.append("")
            L.append("بالخدمة:")
            for s, v in svcs[:6]:
                L.append("• %s: %s نداء" % (_sname(s), _n((v or {}).get("calls"))))

        cls = sorted((today.get("clients") or {}).items(), key=lambda kv: -_num((kv[1] or {}).get("calls")))
        if cls:
            L.append("")
            L.append("بالعميل (أعلى %s):" % _ar(min(5, len(cls))))
            for cid, v in cls[:5]:
                nm = ""
                try:
                    nm = (name_of(cid) if name_of else "") or ""
                except Exception:
                    nm = ""
                label = nm.strip() or ("عميل …" + str(cid)[-4:])
                L.append("• %s: %s نداء · %s توكن" % (label, _n((v or {}).get("calls")), _n((v or {}).get("tin"))))

        q = (today.get("quota") or {})
        if q:
            L.append("")
            L.append("آخر إشارة حصة من المزود نفسه:")
            for p, v in q.items():
                bits = []
                if (v or {}).get("remaining_requests") is not None:
                    bits.append("%s طلب باقي" % _n(v.get("remaining_requests")))
                if (v or {}).get("remaining_tokens") is not None:
                    bits.append("%s توكن في الدقيقة" % _n(v.get("remaining_tokens")))
                if bits:
                    L.append("• %s: %s" % (_pname(p), " · ".join(bits)))

        cp = caps()
        if cp:
            L.append("")
            L.append("الحد اللي المزود نفسه قاله:")
            for c in cp[:6]:
                L.append("• %s (%s): %s" % (_pname(c.get("provider")), c.get("model") or "-", _n(c.get("value"))))

        if active is not None:
            L.append("")
            L.append("المفاتيح المتاحة دلوقتي: " + ("، ".join(_pname(a) for a in active) if active else "مفيش ولا مزود مفعّل"))

        y = read_day(_today(time.time() - 86400))
        if y.get("calls"):
            L.append("")
            L.append("أمس: %s نداء · دخل %s · خرج %s توكن" % (_n(y.get("calls")), _n(y.get("tin")), _n(y.get("tout"))))
    except Exception:
        L.append("تعذر قراءة العدّاد دلوقتي. جرّب تاني بعد شوية.")
    return "\n".join(L)[:3900]


# ---------------------------------------------------------------- background writer
def _loop(every=45):
    while True:
        try:
            time.sleep(every)
            if getattr(store, "ON", False):
                flush()
        except Exception:
            time.sleep(30)


def start(every=45):
    """Start the writer thread once. Without a store nothing is written and nothing runs."""
    try:
        if _TH[0] is not None and _TH[0].is_alive():
            return False
        if not getattr(store, "ON", False):
            return False
        t = threading.Thread(target=_loop, args=(every,), daemon=True, name="usage-flush")
        _TH[0] = t
        t.start()
        return True
    except Exception:
        return False
