"""Commercial layer UI (owner-test mode): first screen, price before creation, manual payment with owner approve/reject,
merchant accounts, hold/settle/release around jobs, owner commands and alerts. Logic lives in commerce.py (ledger, accounts).
Only chats for which active_for(cid) is true are touched; everyone else keeps the free flow unchanged."""
import time, json, re, math, traceback, secrets
import commerce as C
import store

B = None            # the bot module (set by init)
PENDING = {}        # cid -> {fn, spec, label}: a request waiting for the price confirmation
SESS = {}           # cid -> merchant account number (cache; the account record in the store is the truth)
OUTCOME = {}        # cid -> True when the last job delivered its result
LOWSENT = {}        # acct -> True while the low-balance alert was already sent
SERVICE = {"cv_build": "cv", "translate": "translate", "summarize": "summarize", "rewrite": "rewrite", "pptx": "pptx", "format": "format", "cite": "cite", "quiz": "quiz"}
NAMES = {"research": "بحث", "cv": "سيرة ذاتية", "translate": "ترجمة", "summarize": "تلخيص", "rewrite": "إعادة صياغة", "pptx": "عرض تقديمي", "format": "تنسيق", "cite": "توثيق مراجع", "quiz": "أسئلة مراجعة"}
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
    if not link: return say(cid, "الرابط مش جاهز دلوقتي، جرّب بعد شوية.")
    txt = f"🎁 ادعُ صديق\nابعت له الرابط ده:\n{link}\n\nلما صديقك يدخل بالرابط ويدفع أول مرة (واتأكد الدفع)، " + (f"هو ياخد {c['invitee']} رصيد وانت تاخد {c['referrer']} رصيد." if c['invitee'] else f"انت تاخد {c['referrer']} رصيد.")
    say(cid, txt)


def active_for(cid):
    try:
        if not store.ON: return False
        c = C.cfg()
        return (cid == B.OWNER) if c.get("owner_test_mode", True) else True
    except Exception:
        return False


def alert(text):
    """Immediate owner alert; never raises."""
    try: B.send(B.OWNER, "🔔 " + text)
    except Exception: traceback.print_exc()


def say(cid, text): B.send(cid, text)


# ------------------------------------------------------------------ roles
def get_role(cid):
    r = store.get(f"roles/{cid}.json", None)
    return r.get("role") if isinstance(r, dict) else None


def set_role(cid, role): return store.put(f"roles/{cid}.json", {"role": role, "ts": time.time()})


def acct_of(cid):
    """The merchant account number logged in on this chat, or None."""
    no = SESS.get(cid)
    if no:
        a = C.get_account(no)
        if a and a.get("tg") == cid and a.get("status") == "active": return no
        SESS.pop(cid, None)
    a = C.account_of_tg(cid)
    if a: SESS[cid] = a["no"]; return a["no"]
    return None


# ------------------------------------------------------------------ pricing
def units_of(fn, spec):
    if fn == "job":
        try: return int((spec.get("job") or {}).get("pages") or 1)
        except Exception: return 1
    if fn in ("translate", "summarize", "rewrite"):
        if spec.get("_units"): return max(1, int(spec["_units"]))
        t = spec.get("text") or ""
        return max(1, math.ceil(len(t) / 1800)) if t else 1
    return 1


def service_of(fn, spec):
    if fn == "job":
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
def gate(cid, fn, spec, label):
    """True = this request was taken over (price screen etc.); False = go on as usual (free)."""
    try:
        if not active_for(cid) or spec.get("_paid"): return False
        svc = service_of(fn, spec)
        if get_role(cid) == "m" and not acct_of(cid):
            PENDING[cid] = {"fn": fn, "spec": spec, "label": label}; merchant_entry(cid); return True
        if fn == "job" and (spec.get("job") or {}).get("type") in ("master", "phd") and get_role(cid) == "s":
            say(cid, "رسائل الماجستير والدكتوراه مش متاحة في حساب الطالب."); return True
        if not svc: return False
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
    B.ask(cid, "أهلاً بيك في مكتب الأستاذ 🎓\nإنت مين؟", [[("🎓 طالب / شخصي", "cm:role:s")], [("🏪 تاجر (خصم 40%)", "cm:role:m")]], nav=False)


def merchant_entry(cid):
    B.ask(cid, "حساب التاجر:", [[("🔑 دخول بحسابي", "cm:login")], [("🆕 طلب حساب تاجر", "cm:req")]])


def price_screen(cid):
    p = PENDING.get(cid)
    if not p: return B.menu(cid)
    fn, spec = p["fn"], p["spec"]; svc = service_of(fn, spec); u = units_of(fn, spec); role = get_role(cid)
    egp = C.student_price(svc, u)
    if egp is None:
        PENDING.pop(cid, None)
        return say(cid, "حجم الطلب ده أكبر من اللي بنبيعه في طلب واحد. قسّمه لأجزاء أصغر وابعت كل جزء لوحده.")
    mx = tier_text(svc, u)
    size = f" (لحد {mx} {spec.get('_unit') or 'صفحات'})" if svc in ("research", "translate", "summarize", "rewrite") else ""
    if role == "m":
        no = acct_of(cid)
        if not no: return merchant_entry(cid)
        pts = C.points_for(svc, u, True); bal = C.balance(no)
        txt = f"{NAMES[svc]}{size}\nالتكلفة: {pts} نقطة\nرصيدك: {bal} نقطة"
        rows = [[("✅ موافق وابدأ", "cm:go")]] if bal >= pts else [[("➕ شحن رصيد", "cm:recharge")]]
        if bal < pts: txt += "\nرصيدك مش كفاية للطلب ده."
    else:
        credit = C.balance(f"s{cid}")
        txt = f"{NAMES[svc]}{size}\nالسعر: {egp} جنيه"
        if credit >= egp: txt += f"\nعندك رصيد {credit} جنيه من قبل، هيتخصم منه."
        rows = [[("✅ موافق" + (" وابدأ" if credit >= egp else " وأدفع"), "cm:go")]]
    if spec.get("_units"):
        txt += f"\n(الملف: {spec['_units']} {spec.get('_unit') or 'صفحات'}، السعر محسوب على حجمه الفعلي)"
    elif fn in ("translate", "summarize", "rewrite") and not spec.get("text"):
        txt += "\n(السعر على أول 5 صفحات، وبيتحدد على حجم الملف)"
    B.ask(cid, txt, rows + [[("❌ إلغاء", "cm:no")]], push=False)


# ------------------------------------------------------------------ start with a paid reference
def _start(cid, p, paid):
    spec = dict(p["spec"]); spec["_paid"] = paid
    if p["fn"] == "job":
        j = dict(spec["job"]); j["_paid"] = paid; spec["job"] = j
    B.start_or_queue(cid, p["fn"], spec, p["label"])


def go(cid):
    p = PENDING.get(cid)
    if not p: return B.menu(cid)
    fn, spec = p["fn"], p["spec"]; svc = service_of(fn, spec); u = units_of(fn, spec); role = get_role(cid)
    hid = f"j{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
    if role == "m":
        no = acct_of(cid)
        if not no: return merchant_entry(cid)
        pts = C.points_for(svc, u, True)
        if C.balance(no) < pts: return price_screen(cid)
        PENDING.pop(cid, None); return _start(cid, p, ["m", no, pts, hid])
    egp = C.student_price(svc, u); acct = f"s{cid}"
    if C.balance(acct) >= egp:
        PENDING.pop(cid, None); return _start(cid, p, ["s", acct, egp, hid])
    P = f"p{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
    rec = {"id": P, "cid": cid, "kind": "job", "fn": fn, "spec": spec, "label": p["label"], "egp": egp, "status": "await_shot", "ts": time.time()}
    if not store.put(f"pay/{P}.json", rec):
        alert("فشل حفظ طلب دفع، الطلب اتوقف.")
        return say(cid, "حصلت مشكلة مؤقتة عندي، جرّب تاني بعد شوية.")
    PENDING.pop(cid, None)
    B.state[cid] = {"await": f"cm:shot:{P}"}
    say(cid, f"المبلغ المطلوب: {egp} جنيه\nحوّل على أي رقم من دول:\n{pay_numbers()}\n\nبعد التحويل ابعتلي صورة التحويل هنا (سكرين شوت). هنراجعها وأول ما تتأكد الشغل يبدأ.")


# ------------------------------------------------------------------ payment screenshot -> owner review
def _what(rec):
    return {"job": f"طلب: {rec.get('label', '')}", "merch": f"حساب تاجر جديد، باقة {rec.get('pack')} باسم {rec.get('name', '')}", "recharge": f"شحن رصيد حساب {rec.get('acct')} باقة {rec.get('pack')}"}.get(rec.get("kind"), "")
def on_shot(msg, cid, P):
    rec = store.get(f"pay/{P}.json", None)
    if not isinstance(rec, dict) or rec.get("status") != "await_shot":
        B.state.pop(cid, None); return say(cid, "الطلب ده خلص أو اتلغى. ابدأ من القائمة.")
    if not (msg.get("photo") or (msg.get("document") or {}).get("mime_type", "").startswith("image/")):
        return say(cid, "ابعت صورة التحويل (سكرين شوت) من فضلك.")
    rec["status"] = "review"; rec["shot_msg"] = msg.get("message_id")
    if not store.put(f"pay/{P}.json", rec):
        alert("فشل حفظ حالة دفع، لسه مراجعتها مش مسجلة.")
        return say(cid, "مقدرتش أسجّل الصورة دلوقتي، ابعتها تاني بعد شوية.")
    B.state.pop(cid, None)
    B.tg("copyMessage", chat_id=B.OWNER, from_chat_id=cid, message_id=msg["message_id"])
    what = _what(rec)
    B.ask(B.OWNER, f"💳 صورة التحويل وصلت #{P[-9:]}\n{what}\nالمبلغ: {rec['egp']} جنيه\nمن شات: {cid}", [[("✅ موافقة", f"cmo:ok:{P}"), ("❌ رفض", f"cmo:no:{P}")]], push=False, nav=False)
    say(cid, "وصلت الصورة ✅ بنراجعها وهنبلغك فورًا.")


_PLOCKS = {}; _PL_GUARD = __import__("threading").Lock()
def owner_decide(cq_cid, act, P):
    """One decision per payment at a time: a double tap or two simultaneous taps are handled one after the other, and the second sees the first one's result."""
    if cq_cid != B.OWNER: return
    with _PL_GUARD: lk = _PLOCKS.setdefault(str(P), __import__("threading").Lock())
    with lk: return _owner_decide(cq_cid, act, P)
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
            C.append(f"s{cid}", "topup", rec["egp"], key=f"pay-{P}", pack="S", exp=None, ref=P, egp=rec["egp"])
            rec["status"] = "approved"; store.put(f"pay/{P}.json", rec)
            say(cid, "✅ التحويل اتأكد. بدأت شغلك.")
            _start(cid, {"fn": rec["fn"], "spec": rec["spec"], "label": rec["label"]}, ["s", f"s{cid}", rec["egp"], f"j{P}"]); promo_paid(cid)
        elif kind == "merch":
            try: no, pin = C.create_account(rec.get("name") or "", tg_id=cid)
            except C.Refused as ex:
                if not ex.why.startswith("name_"): raise
                rec["status"] = "needs_name"; store.put(f"pay/{P}.json", rec)
                B.state[cid] = {"await": f"cm:rename:{P}"}
                say(cid, "تم قبول الدفع بس الاسم اللي اخترته مبقاش متاح. اكتب اسم حساب تاني وهنفعّل حسابك علطول.")
                return say(B.OWNER, "الاسم اتاخد قبل التفعيل، طلبت من التاجر اسم تاني.")
            C.topup(no, rec["pack"], P, note="activated")
            rec["status"] = "approved"; rec["acct"] = no; store.put(f"pay/{P}.json", rec); SESS[cid] = no; set_role(cid, "m")
            say(cid, f"✅ تم تفعيل حسابك كتاجر.\nاسم الحساب: {rec.get('name')}\nالرقم السري: {pin}\nاحفظهم دلوقتي، الرقم السري مش هيتعرض تاني. رصيدك: {C.balance(no)} نقطة.")
            B.menu(cid); promo_paid(cid)
        elif kind == "recharge":
            C.topup(rec["acct"], rec["pack"], P)
            rec["status"] = "approved"; store.put(f"pay/{P}.json", rec)
            say(cid, f"✅ تم الشحن. رصيدك دلوقتي: {C.balance(rec['acct'])} نقطة."); promo_paid(cid)
        say(B.OWNER, "اتوافق عليه ✅")
    except Exception as ex:
        traceback.print_exc(); alert(f"فشل تنفيذ موافقة الدفع #{P[-9:]} ({type(ex).__name__}). مفيش خصم ولا شغل بدأ، جرّب الموافقة تاني بعد شوية.")


# ------------------------------------------------------------------ merchant login / request / balance
def _del(msg):
    try: B.tg("deleteMessage", chat_id=msg["chat"]["id"], message_id=msg["message_id"])
    except Exception: pass


def on_login_no(cid, text):
    name = (text or "").strip()[:40]
    if not C.norm_name(name): return say(cid, "اكتب اسم الحساب (حروف وأرقام).")
    B.state[cid] = {"await": f"cm:pin:{name}"}; say(cid, "اكتب الرقم السري (8 أرقام). هامسح رسالتك بعدها.")


def on_login_pin(msg, cid, no):
    pin = re.sub(r"\D", "", msg.get("text") or ""); _del(msg); B.state.pop(cid, None)
    r = C.login(no, pin, cid)
    if r[0] == "ok":
        SESS[cid] = r[1]; set_role(cid, "m")
        if r[2]:
            try: say(r[2], "⚠️ حسابك اتفتح من تليجرام تاني واتسجل خروجك من هنا.")
            except Exception: pass
            alert(f"حساب التاجر {no} اتفتح من تليجرام جديد وتم نقل الجلسة.")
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
    B.ask(cid, "الاسم أو الرقم السري مش مظبوط. اكتب اسم الحساب تاني، أو اطلب حساب جديد.", [[("🆕 طلب حساب تاجر", "cm:req")]], push=False)


def name_error(why):
    return {"length": "الاسم لازم يكون من 3 لـ 24 حرف. اكتب اسم تاني.", "chars": "الاسم حروف وأرقام ومسافة بس (من غير رموز). اكتب اسم تاني.",
            "letters": "الاسم لازم يكون فيه حروف مش أرقام بس. اكتب اسم تاني.",
            "taken": "الاسم ده أو اسم شبهه جدًا مستخدم. اختار اسم تاني مختلف."}.get(why, "اكتب اسم تاني.")


def resume_pending(cid):
    if PENDING.get(cid): price_screen(cid)
    else: B.menu(cid)


def packs_screen(cid, prefix):
    pk = C.cfg()["packs"]
    B.ask(cid, f"اختار الباقة:\n• باقة أ: {pk['A']['egp']} جنيه = {pk['A']['points']} نقطة، صالحة شهر (الباقي بيتنقل لو جددت في الميعاد)\n• باقة ب: {pk['B']['egp']} جنيه = {pk['B']['points']} نقطة، من غير تاريخ انتهاء",
          [[("باقة أ", f"cm:{prefix}:A"), ("باقة ب", f"cm:{prefix}:B")]])


def ask_shot(cid, rec):
    P = rec["id"]
    if not store.put(f"pay/{P}.json", rec):
        alert("فشل حفظ طلب دفع."); return say(cid, "حصلت مشكلة مؤقتة، جرّب تاني بعد شوية.")
    B.state[cid] = {"await": f"cm:shot:{P}"}
    say(cid, f"المبلغ: {rec['egp']} جنيه\nحوّل على:\n{pay_numbers()}\n\nوابعت صورة التحويل هنا.")
    try:   # instant heads-up to the owner with the decision buttons (the screenshot follows as a second message when it arrives)
        B.ask(B.OWNER, f"🔔 طلب دفع جديد #{P[-9:]} (لسه منتظر صورة التحويل)\n{_what(rec)}\nالمبلغ: {rec['egp']} جنيه\nمن شات: {cid}", [[("✅ موافقة", f"cmo:ok:{P}"), ("❌ رفض", f"cmo:no:{P}")]], push=False, nav=False)
    except Exception: traceback.print_exc()


def show_balance(cid):
    no = acct_of(cid)
    if not no: return merchant_entry(cid)
    ents = C.entries(no); c = C.compute(ents)
    lines = [f"رصيدك المتاح: {c['available']} نقطة", f"محجوز لطلبات شغالة: {c['held']} نقطة"]
    exps = [b for b in c["buckets"] if b.get("exp") and b["rem"] > 0]
    if exps: lines.append("ينتهي: " + time.strftime("%Y-%m-%d", time.localtime(min(b["exp"] for b in exps))))
    lines.append("\nآخر العمليات:")
    kinds = {"topup": "شحن", "hold": "حجز", "settle": "تأكيد خصم", "release": "إلغاء حجز", "refund": "استرجاع", "adjust": "تعديل", "expiry": "انتهاء", "charge": "خصم"}
    for e in ents[-10:][::-1]:
        lines.append(f"• {kinds.get(e['type'], e['type'])} {e.get('amt', 0) or ''} — {time.strftime('%m-%d %H:%M', time.localtime(e['ts']))}")
    B.ask(cid, "\n".join(lines), [[("📄 كشف حساب", "cm:stmt"), ("➕ شحن رصيد", "cm:recharge")], [("🚪 تسجيل خروج", "cm:logout")]])


def _egy(ts): return B._ar(time.strftime("%d-%m %H:%M", time.gmtime(ts + 7200)))
def statement_text(acct, who=""):
    ents = C.entries(acct); c = C.compute(ents)
    byid = {e["id"]: e for e in ents}
    L = [f"📄 كشف حساب {who}".strip(), "", f"الرصيد المتاح: {B._ar(c['available'])} نقطة"]
    if c["held"]: L.append(f"محجوز لطلبات شغالة: {B._ar(c['held'])} نقطة")
    exps = [b for b in c["buckets"] if b.get("exp") and b["rem"] > 0]
    if exps: L.append("ينتهي في: " + B._ar(time.strftime("%Y-%m-%d", time.gmtime(min(b["exp"] for b in exps) + 7200))))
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
        no = acct_of(cid)
        if not no: return merchant_entry(cid)
        acct, who = no, ""
    else: acct, who = f"s{cid}", ""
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
    if get_role(cid) is None: return first_screen(cid)
    B.ask(cid, prices_text(cid), [])
def home(cid):
    role = get_role(cid)
    if role is None: return first_screen(cid)
    sw = [("🔄 تغيير النوع (طالب/تاجر)", "cm:switch")]
    if role != "m": rows = [[("📄 كشف حساب", "cm:stmt"), ("💲 الأسعار", "cm:prices")], [("🎟 عندي كود", "cm:code"), ("🎁 ادعُ صديق", "cm:invite")], sw]
    elif acct_of(cid): rows = [[("💰 رصيدي وعملياتي", "cm:bal"), ("➕ شحن رصيد", "cm:recharge")], [("📄 كشف حساب", "cm:stmt"), ("🚪 تسجيل خروج", "cm:logout")], [("💲 الأسعار", "cm:prices"), ("🎟 عندي كود", "cm:code")], [("🎁 ادعُ صديق", "cm:invite")], sw]
    else: rows = [[("🔑 دخول بحسابي", "cm:login"), ("🆕 طلب حساب", "cm:req")], sw]
    B.ask(cid, "حسابي والدفع:", rows)


# ------------------------------------------------------------------ callbacks
def on_cb(cid, v):
    k, _, rest = v.partition(":")
    if k == "role":
        set_role(cid, rest); return (merchant_entry(cid) if rest == "m" and not acct_of(cid) else resume_pending(cid))
    if k == "home": return home(cid)
    if k == "switch": store.put(f"roles/{cid}.json", {"role": None}); return first_screen(cid)
    if k == "go": return go(cid)
    if k == "no": PENDING.pop(cid, None); return B.menu(cid)
    if k == "login": B.state[cid] = {"await": "cm:no"}; return say(cid, "اكتب اسم الحساب.")
    if k == "logout":
        try: C.unlink_tg(cid)
        except Exception:
            traceback.print_exc(); alert("فشل تسجيل خروج تاجر (خطأ تخزين)."); return say(cid, "مقدرتش أسجّل الخروج دلوقتي، جرّب تاني بعد شوية.")
        SESS.pop(cid, None); PENDING.pop(cid, None); B.state.pop(cid, None)
        store.put(f"roles/{cid}.json", {"role": None}); say(cid, "تم تسجيل الخروج."); return first_screen(cid)
    if k == "bal": return show_balance(cid)
    if k == "stmt": return statement(cid)
    if k == "prices": return prices(cid)
    if k == "invite": return invite(cid)
    if k == "code":
        if get_role(cid) is None: return first_screen(cid)
        B.state[cid] = {"await": "cm:code"}; return say(cid, "اكتب الكود (حروف إنجليزي وأرقام).")
    if k == "req": return packs_screen(cid, "rq")
    if k == "rq":
        B.state[cid] = {"await": f"cm:name:{rest}"}; return say(cid, "اختار اسم لحسابك (حروف وأرقام، عربي أو إنجليزي، من 3 لـ 24 حرف). هتدخل بيه كل مرة.")
    if k == "recharge":
        if not acct_of(cid): return merchant_entry(cid)
        return packs_screen(cid, "rc")
    if k == "rc":
        no = acct_of(cid)
        if not no: return merchant_entry(cid)
        P = f"p{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
        return ask_shot(cid, {"id": P, "cid": cid, "kind": "recharge", "acct": no, "pack": rest, "egp": C.cfg()["packs"][rest]["egp"], "status": "await_shot", "ts": time.time()})


def on_owner_cb(cid, v):
    act, _, P = v.partition(":")
    if act in ("ok", "no"): owner_decide(cid, act, P)


# ------------------------------------------------------------------ messages
def handle_msg(msg, uid, text):
    """True when the message was consumed by the commercial layer."""
    try:
        cid = msg["chat"]["id"]
        if uid == B.OWNER and text.startswith("/") and owner_command(cid, text): return True
        st = B.state.get(cid); aw = (st or {}).get("await") or ""
        if not aw.startswith("cm:") or text.startswith(("/start", "/menu")): return False
        if aw == "cm:code": redeem_code(cid, text); return True
        if aw == "cm:no": on_login_no(cid, text); return True
        if aw.startswith("cm:pin:"): on_login_pin(msg, cid, aw.split(":", 2)[2]); return True
        if aw.startswith("cm:shot:"): on_shot(msg, cid, aw.split(":", 2)[2]); return True
        if aw.startswith("cm:rename:"):
            P = aw.split(":", 2)[2]; rec = store.get(f"pay/{P}.json", None); name = (text or "").strip()
            if not isinstance(rec, dict) or rec.get("status") != "needs_name": B.state.pop(cid, None); return True
            okn, why = C.check_name(name)
            if not okn: say(cid, name_error(why)); return True
            rec["name"] = name; rec["status"] = "review"; store.put(f"pay/{P}.json", rec); B.state.pop(cid, None)
            say(cid, "تمام، بنفعّل الحساب."); owner_decide(B.OWNER, "ok", P); return True
        if aw.startswith("cm:name:"):
            pack = aw.split(":", 2)[2]; name = (text or "").strip()
            okn, why = C.check_name(name)
            if not okn: say(cid, name_error(why)); return True
            P = f"p{int(time.time() * 1000)}{secrets.token_hex(2)}-{cid}"
            ask_shot(cid, {"id": P, "cid": cid, "kind": "merch", "pack": pack, "name": name, "egp": C.cfg()["packs"][pack]["egp"], "status": "await_shot", "ts": time.time()}); return True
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
            pin = C.owner_reset_pin(a["no"]); say(cid, f"الرقم السري الجديد لحساب {a['name']}: {pin}"); return True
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
    """Hold the points. Returns True when the job may run. A store failure refuses the job and alerts the owner."""
    kind, acct, pts, hid = paid
    try:
        C.hold(acct, hid, pts); return True
    except C.Refused:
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
    except Exception as ex:
        traceback.print_exc(); alert(f"فشل تسجيل {'خصم' if ok else 'إلغاء حجز'} ({acct}, {pts}, {hid}) ({type(ex).__name__}). الحجز لسه مفتوح ومحتاج مراجعة /acct.")


def price_line(cid, fn, spec):
    """Extra line for a confirmation screen: the price (EGP for students, points for logged-in merchants). '' when free/not applicable."""
    try:
        if not active_for(cid): return ""
        svc = service_of(fn, spec)
        if not svc: return ""
        u = units_of(fn, spec); egp = C.student_price(svc, u)
        if egp is None: return "\nالحجم ده أكبر من اللي بنبيعه في طلب واحد، قسّمه."
        if get_role(cid) == "m":
            return f"\nالتكلفة: {C.points_for(svc, u, True)} نقطة (خصم التاجر 40%)"
        return f"\nالسعر: {egp} جنيه"
    except Exception:
        return ""
