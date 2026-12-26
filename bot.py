import hmac, sys, re, os, time, json, random, threading, traceback, requests, tempfile, hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import llm, router, pipeline, store, tq, backup, watchdog, unitpl, usage, ytstats
from academic import flag as engine_flag
import commerce_ui as CU
import crm as CRM
import ui_theme as UI
TOKEN = os.environ["TELEGRAM_TOKEN"].strip()
# مفيش رقم مدفون هنا: المالك بييجي من السيكرت بس. لو مش متظبط بيبقى 0 (مفيش مالك)،
# والوركفلو بيحذّر بصوت عالي بدل ما البوت يشتغل على رقم قديم متسرب في الريبو العام.
_OWNER_RAW = (os.environ.get("OWNER_ID") or "").strip()
OWNER = int(_OWNER_RAW) if _OWNER_RAW.isdigit() else 0
if not OWNER: print("[warn] OWNER_ID not set: owner-only buttons and reports are off until it is set", flush=True)
BASE = (os.environ.get("TG_BASE") or "https://api.telegram.org").strip().rstrip("/")
LOCAL_API = bool(os.environ.get("TG_LOCAL", "").strip())            # self-hosted Bot API server: no 20 MB download limit
TG_MAX_MB = int(os.environ.get("TG_MAX_MB", "").strip() or (200 if LOCAL_API else 20))
_PATHMAP = [p.split("=", 1) for p in os.environ.get("TG_PATHMAP", "").split(",") if "=" in p]   # "/server/dir=/host/dir"
API = f"{BASE}/bot{TOKEN}"; FILE = f"{BASE}/file/bot{TOKEN}"
state = {}
EDIT = {}
START = time.time()
LAST_MID = {}   # cid -> newest message id in the chat (ours and the user's): a screen is only edited in place while it is still the last message
def _seen_mid(cid, mid):
    try:
        if cid is not None and mid and int(mid) > LAST_MID.get(cid, 0): LAST_MID[cid] = int(mid)
    except Exception: pass
_TR_SALT = os.urandom(6).hex()   # per-process: a trace tag links one chat's lines inside this run only and cannot be turned back into a chat id
def _ct(cid):
    try:
        import hashlib as _h
        return _h.sha1(f"{_TR_SALT}:{cid}".encode()).hexdigest()[:6]
    except Exception: return "?"
def _tr(ev, **kv):
    """Diagnostic trace (logging only, never changes behaviour): event name plus safe fields. No chat id, no message text, no names."""
    try:
        print("[trace] " + ev + "".join(f" {a}={b}" for a, b in kv.items()) + f" thr={threading.get_ident() % 100000}", flush=True)
    except Exception: pass
def _callers(n=4, skip=2):
    try:
        f = sys._getframe(skip); out = []
        while f and len(out) < n:
            out.append(f"{f.f_code.co_name}:{f.f_lineno}"); f = f.f_back
        return "<".join(out)
    except Exception: return "?"
def _tg_inner(m, **k):
    if m.startswith(("send", "edit")): watchdog.note_out(k.get("chat_id"))
    try:
        r = requests.post(f"{API}/{m}", data=k, timeout=(900 if (LOCAL_API and m == "getFile") else 60)).json()
    except Exception: return {}
    try:
        if m.startswith("send") and isinstance(r, dict) and r.get("ok"):
            res = r.get("result"); res = res[-1] if isinstance(res, list) and res else res
            _seen_mid(k.get("chat_id"), (res or {}).get("message_id"))
    except Exception: pass
    return r
def tg(m, **k):
    if not m.startswith(("send", "edit", "delete")): return _tg_inner(m, **k)
    _t0 = time.time(); r = _tg_inner(m, **k)
    try:
        _ok = bool(isinstance(r, dict) and r.get("ok"))
        _tr("tg", m=m, c=_ct(k.get("chat_id")), ok=int(_ok), code=(r.get("error_code") if isinstance(r, dict) and not _ok else "-"),
            ms=int((time.time() - _t0) * 1000), n=len(str(k.get("text") or "")), mk=int(bool(k.get("reply_markup"))), by=_callers(4, 2))
    except Exception: pass
    return r
def _note_bot(cid, text):
    try:
        import intent; intent.note(cid, "bot", text)
    except Exception: pass
KB_ROWS = [["📋 القائمة", "💰 الرصيد"], ["💲 الأسعار", "📁 ملفاتي"], ["🚪 تسجيل خروج", "🔄 تغيير الحساب"], ["ℹ️ تعريف البوت"]]
KB_SET = {}          # cid -> True once the persistent keyboard was attached to that chat
KB_NOTE = "الأزرار اللي تحت دي في إيدك في أي وقت: القائمة، الرصيد، الأسعار، ملفاتي، تسجيل خروج، تغيير الحساب، وتعريف البوت."
KB_LOST = set()      # chats where the contact keyboard replaced it, so the next screen brings it back
OWNER_KB = [["✉️ رسالة", "📊 التحليل", "🎁 تزويد نقاط"], ["👥 العملاء", "🎬 تحميل فيديو"]]   # owner chat only: not in KB_ROWS, so no other chat ever sees or taps it
_KB_V = 5            # keyboard version: 5 = the cookies button is gone, so every owner keyboard is re-sent once


def _kb_rows(cid):
    """The rows one chat may see: the owner row is added for the owner's chat and nowhere else."""
    return KB_ROWS + (OWNER_KB if cid == OWNER else [])


def _kb_ver(cid):
    """Keyboard version this chat should have: the owner's carries one extra row, everyone else stays at 1."""
    return _KB_V if cid == OWNER else 1


def kb_main(cid=None):
    """The persistent reply keyboard: account and menu actions, always at the bottom of the chat."""
    rows = _kb_rows(cid)
    return json.dumps({"keyboard": [[{"text": t} for t in row] for row in rows], "resize_keyboard": True, "is_persistent": True}, ensure_ascii=False)


def _kb_for(cid):
    """Attached on the first plain message of a chat; Telegram keeps it there from then on."""
    if KB_SET.get(cid, 0) >= _kb_ver(cid): return None
    KB_SET[cid] = _kb_ver(cid)
    return kb_main(cid)


def _kb_seen(cid):
    """Whether this chat already got the persistent keyboard at the version it is entitled to (kept across restarts)."""
    v = _kb_ver(cid)
    if KB_SET.get(cid, 0) >= v: return True
    try:
        d = store.get(f"kb/{cid}.json") if store.ON else None
        if isinstance(d, dict) and int(d.get("v", 1) or 1) >= v:
            KB_SET[cid] = v; return True
    except Exception: pass
    return False


def _kb_mark(cid):
    KB_SET[cid] = _kb_ver(cid)
    try:
        if store.ON: store.put(f"kb/{cid}.json", {"v": _kb_ver(cid)})
    except Exception: pass


def _kb_ensure(cid):
    """One message carries one reply_markup, so an inline-button screen can never carry the reply keyboard too.
    The keyboard therefore gets one short message of its own, once per chat, so it can never be missing."""
    if _kb_seen(cid): return False
    _kb_mark(cid)
    tg("sendMessage", chat_id=cid, text=KB_NOTE, reply_markup=kb_main(cid))
    return True


def kb_press(cid, text):
    """A tap on that keyboard opens the real screen it names, even while a flow is open."""
    t = (text or "").strip()
    if t in [x for row in OWNER_KB for x in row]:      # owner-only buttons: nobody else sees them, and a typed copy does nothing
        if cid != OWNER: return False
        try:
            if t == "✉️ رسالة": owner_msg_menu(cid)
            elif t == "📊 التحليل": owner_analytics(cid)
            elif t == "🎁 تزويد نقاط":
                import commerce_ui as _cu; _cu.owner_give(cid)
            elif t == "👥 العملاء": CRM.panel(cid)
            elif t == "🎬 تحميل فيديو": viddl_open(cid)
        except Exception:
            _elog()
        return True
    if t not in [x for row in KB_ROWS for x in row]: return False
    try:
        import commerce_ui as CU
        if t == "📋 القائمة": menu(cid)
        elif t == "💰 الرصيد": CU.show_balance(cid)
        elif t == "💲 الأسعار": CU.prices(cid)
        elif t == "📁 ملفاتي": do_history(cid)
        elif t == "🚪 تسجيل خروج": CU.logout_confirm(cid)
        elif t == "🔄 تغيير الحساب": CU.switch_confirm(cid)
        elif t == "ℹ️ تعريف البوت": CU.about(cid)
        return True
    except Exception:
        _elog()
        return False


def send(cid, text):
    EDIT.pop(cid, None); _note_bot(cid, text)
    _kb_mark(cid)
    tg("sendMessage", chat_id=cid, text=text[:4000], reply_markup=kb_main(cid))
def send_plain(cid, text):
    """A message that takes the reply keyboard off the screen: the suspension notice. A banned account gets no menu,
    because every button on it would be refused. The keyboard is forgotten for this chat too, so the next message
    after an unban puts it back."""
    EDIT.pop(cid, None); _note_bot(cid, text)
    KB_SET.pop(cid, None)
    try:
        if store.ON: store.delete(f"kb/{cid}.json")
    except Exception: pass
    tg("sendMessage", chat_id=cid, text=text[:4000], reply_markup=json.dumps({"remove_keyboard": True}))
def send_html(cid, text):
    """A plain message in the identity's HTML (bold headlines): the welcome screen and the order notices."""
    EDIT.pop(cid, None); _note_bot(cid, text)
    _kb_mark(cid)
    tg("sendMessage", chat_id=cid, text=text[:4000], parse_mode="HTML", reply_markup=kb_main(cid))

_BANNER = {}            # the Telegram file_id once the banner is uploaded (a string from then on, not a file)
_BANNER_DONE = set()    # chats that already got it in this process (the store is the long-lived record)
_BANNER_TRY = [0.0]     # last upload attempt: one try every five minutes, never a retry storm
_BANNER_V = 1

def _banner_id():
    fid = _BANNER.get("id")
    if fid: return fid
    try:
        d = store.get("ui/banner.json") if store.ON else None
        if isinstance(d, dict) and d.get("file_id") and int(d.get("v") or 0) == _BANNER_V:
            _BANNER["id"] = d["file_id"]; return d["file_id"]
    except Exception: pass
    return None

def _banner_upload(cid, caption):
    """Upload the banner once and keep the file_id, so every later send is a string instead of a file."""
    try:
        if not os.path.exists(UI.BANNER): return False
        if time.time() - _BANNER_TRY[0] < 300: return False
        _BANNER_TRY[0] = time.time()
        with open(UI.BANNER, "rb") as fh: data = fh.read()
        r = requests.post(API + "/sendPhoto", data={"chat_id": cid, "caption": caption},
                          files={"photo": ("banner.jpg", data, "image/jpeg")}, timeout=30).json()
        res = (r or {}).get("result") or {}
        fid = (((res.get("photos") or [{}])[-1]) or {}).get("file_id")
        if not fid: return False
        _BANNER["id"] = fid
        try:
            if store.ON: store.put("ui/banner.json", {"file_id": fid, "v": _BANNER_V})
        except Exception: pass
        _seen_mid(cid, res.get("message_id"))
        return True
    except Exception:
        return False

def send_banner(cid, caption=""):
    """The identity banner above a screen: the cached file_id first, one upload if there is none, and silence if it
    cannot be sent. A banner that fails never takes the screen behind it down."""
    fid = _banner_id()
    if fid:
        try:
            if (tg("sendPhoto", chat_id=cid, photo=fid, caption=caption) or {}).get("ok"): return True
        except Exception: pass
        _BANNER.pop("id", None)
    return _banner_upload(cid, caption)

def _banner_seen(cid):
    try:
        d = store.get(f"ui/banner/{cid}.json") if store.ON else None
        return bool(isinstance(d, dict) and int(d.get("v") or 0) >= _BANNER_V)
    except Exception:
        return False

def _banner_ensure(cid):
    """Once per chat: the banner is the top of the identity, not a message on every tap."""
    if cid in _BANNER_DONE or _banner_seen(cid): return False
    if not send_banner(cid, UI.TAGLINE): return False
    _BANNER_DONE.add(cid)
    try:
        if store.ON: store.put(f"ui/banner/{cid}.json", {"v": _BANNER_V})
    except Exception: pass
    return True

class _DeliveryFailed(Exception): pass
class _ThreadHout:
    """Files delivered for the job in progress (Telegram file ids only; nothing is stored by us), keyed by (chat, thread): every job runs in
    its own thread, so two simultaneous jobs of one chat never attach each other's files (same idea as commerce_ui.OUTCOME)."""
    def __init__(self): self._d = {}; self._l = threading.Lock()
    def _k(self, cid): return (cid, threading.get_ident())
    def setdefault(self, cid, default):
        with self._l: return self._d.setdefault(self._k(cid), default)
    def get(self, cid, default=None):
        with self._l: return self._d.get(self._k(cid), default)
    def pop(self, cid, *default):
        with self._l: return self._d.pop(self._k(cid), *default)
    def __contains__(self, cid):
        with self._l: return self._k(cid) in self._d
    def clear(self):
        with self._l: self._d = {k: v for k, v in self._d.items() if k[1] != threading.get_ident()}
_HOUT = _ThreadHout()
def sendfile(cid, path, cap=""):
    """Send a document and CONFIRM Telegram accepted it. Retries transient errors; returns True/False; a permanent refusal tells the user honestly."""
    try: size = os.path.getsize(path)
    except Exception: size = -1
    if size < 0:
        send(cid, "⚠️ الملف اتجهز بس مش لاقيه عندي دلوقتي. ابعت الطلب تاني من القائمة وآسف على التأخير."); return False
    if size > (1900 if LOCAL_API else 49) * 1024 * 1024:
        send(cid, "⚠️ الملف الناتج أكبر من الحد المسموح لتيليجرام" + ("" if LOCAL_API else " (50 ميجا)") + ". جرّب ملف أصغر أو قسّمه."); return False
    if str(path).lower().endswith(".docx"):   # every Word file we deliver is put in the element order Word expects (never blocks delivery)
        try:
            import ooxml_fix; ooxml_fix.fix_docx(path)
        except Exception: pass
    last = ""
    for attempt in range(3):
        try:
            with open(path, "rb") as f:
                r = requests.post(f"{API}/sendDocument", data={"chat_id": cid, "caption": (cap or "")[:1000]}, files={"document": f}, timeout=180)
            try: j = r.json()
            except Exception: j = {}
            if j.get("ok"):
                try:
                    d = (j.get("result") or {}).get("document") or {}
                    if d.get("file_id"): _HOUT.setdefault(cid, []).append({"fid": d["file_id"], "name": d.get("file_name") or os.path.basename(path), "cap": (cap or "")[:200]})
                    if cid != OWNER:
                        try: followup_note(cid, cap or os.path.basename(path))
                        except Exception: pass
                except Exception: pass
                return True
            last = str(j.get("description") or r.status_code)[:120]
            code = j.get("error_code") or r.status_code
            if code == 429: time.sleep(min(int((j.get("parameters") or {}).get("retry_after", 5)), 30) + 1); continue
            if 400 <= int(code) < 500: break          # permanent refusal: retrying will not help
        except Exception as e: last = type(e).__name__
        time.sleep(2 * (attempt + 1))
    print("sendfile failed", path, last, flush=True)
    send(cid, "⚠️ الملف اتجهز بس ماقدرتش أبعتهولك (مشكلة في الإرسال). ابعت الطلب تاني من القائمة وهيتجهز من الأول.")
    return False
def download(fid):
    r = tg("getFile", file_id=fid)
    if not (r or {}).get("ok") or not (r.get("result") or {}).get("file_path"):
        raise RuntimeError("getFile failed: " + str((r or {}).get("description"))[:120])
    p = r["result"]["file_path"]
    if p.startswith("/"):                                   # self-hosted server returns an absolute path on disk
        for a, b in _PATHMAP:
            if p.startswith(a): p = b + p[len(a):]; break
        if _PATHMAP:   # never open a path outside the Bot API data folder, whatever the server returned
            _roots = [os.path.realpath(x) for pair in _PATHMAP for x in pair]; _rp = os.path.realpath(p)
            if not any(_rp == r or _rp.startswith(r + os.sep) for r in _roots): raise RuntimeError("getFile path outside data folder")
        for _try in range(8):                               # the server may still be writing, or fixing permissions on, the file
            try:
                with open(p, "rb") as f: return f.read()
            except (PermissionError, FileNotFoundError):
                if _try == 7: raise
                time.sleep(1)
    return requests.get(f"{FILE}/{p}", timeout=60).content
TYPES = {"research": "📄 بحث", "master": "🎓 رسالة ماجستير", "phd": "📜 رسالة دكتوراه"}
FIELDS = {"sci": "علوم", "med": "طب وصيدلة", "eng": "هندسة", "law": "قانون", "biz": "تجارة وإدارة", "art": "آداب وإنسانيات", "edu": "تربية", "cs": "حاسبات ومعلومات", "agri": "زراعة", "rel": "شريعة ودراسات إسلامية"}
UNIS = {"cu": "جامعة القاهرة", "asu": "جامعة عين شمس", "alx": "جامعة الإسكندرية", "mans": "جامعة المنصورة", "zag": "جامعة الزقازيق", "zagn": "جامعة الزقازيق الأهلية",
        "aun": "جامعة أسيوط", "tanta": "جامعة طنطا", "minia": "جامعة المنيا", "benha": "جامعة بنها", "helwan": "جامعة حلوان", "suez": "جامعة قناة السويس",
        "azhar": "جامعة الأزهر", "sohag": "جامعة سوهاج", "bsu": "جامعة بني سويف", "fayoum": "جامعة الفيوم", "svu": "جامعة جنوب الوادي", "menof": "جامعة المنوفية", "kfs": "جامعة كفر الشيخ", "damietta": "جامعة دمياط"}
FACULTIES = {"sci": "كلية العلوم", "med": "كلية الطب", "pharm": "كلية الصيدلة", "eng": "كلية الهندسة", "law": "كلية الحقوق", "com": "كلية التجارة", "art": "كلية الآداب", "edu": "كلية التربية", "cs": "كلية الحاسبات والمعلومات", "agri": "كلية الزراعة", "nurs": "كلية التمريض", "vet": "كلية الطب البيطري"}
LOGO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logos")
def logo_for(uni):
    for k, v in UNIS.items():
        if v == uni:
            f = os.path.join(LOGO_DIR, k + ".png")
            if os.path.exists(f): return f
            import base64
            data = os.environ.get("LOGO_" + k.upper(), "").strip()
            if data:
                try:
                    f = os.path.join(tempfile.gettempdir(), "logo_" + k + ".png"); open(f, "wb").write(base64.b64decode(data)); return f
                except Exception: return None
            return None
OTHER = {"trans": ("🌐 ترجمة", "ترجمة"), "rewrite": ("✍️ إعادة صياغة", "إعادة صياغة"), "format": ("🧾 تنسيق ملف", "تنسيق"), "transcribe": ("🎙 تفريغ صوت أو صورة", "تفريغ"), "sim": ("🔍 فحص التشابه", "فحص التشابه")}
TL_LANGS = {"en": "English", "ar": "عربي", "fr": "Français", "de": "Deutsch", "es": "Español", "tr": "Türkçe", "it": "Italiano"}
RW_MODES = [("paraphrase", "🔄 صياغة مختلفة"), ("formal", "🎓 رسمي أكاديمي"), ("simplify", "💡 تبسيط"), ("shorten", "✂️ اختصار"), ("expand", "➕ توسيع")]
RW_LABELS = dict(RW_MODES)
PREFS = {}
def prefs_load():
    if PREFS or not store.ON: return
    try:
        t, _s = store._get("prefs.json")
        if t: PREFS.update(json.loads(t))
    except Exception: pass
def pref_get(cid, k, default=None):
    prefs_load(); return PREFS.get(str(cid), {}).get(k, default)
def pref_set(cid, k, v):
    prefs_load(); PREFS.setdefault(str(cid), {})[k] = v
    if store.ON:
        try: store.put("prefs.json", PREFS)
        except Exception: pass
def _split_msg(t, lim=3900):
    out, cur = [], ""
    for p in t.split("\n"):
        if len(cur) + len(p) + 1 > lim:
            if cur: out.append(cur)
            cur = p
            while len(cur) > lim: out.append(cur[:lim]); cur = cur[lim:]
        else: cur = (cur + "\n" + p) if cur else p
    if cur: out.append(cur)
    return out
def _mostly_ar(s):
    import re as _re
    letters = [c for c in s if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if _re.match(r"[\u0600-\u06FF]", c)) / len(letters) >= 0.4
def text_docx(text, path):
    from docx import Document
    d = Document()
    for para in text.split("\n"): d.add_paragraph(para)
    d.save(path); return path
FMT_MARK = "officemaster-formatted-v1"
FMT_INFO = {}
def is_formatted_docx(src):
    """True if the file already carries our academic format (marker or structure)."""
    from docx import Document
    from docx.oxml.ns import qn as _qn
    try:
        d = Document(src)
    except Exception:
        return False
    if "officemaster" in (d.core_properties.keywords or ""):
        return True
    if d.tables:
        return False   # forms / tables are formatted by the cell pass, never skipped
    paras = [p for p in d.paragraphs if p.text.strip()][:30]
    if len(paras) < 5:
        return False
    ok = 0
    for p in paras:
        ls = p.paragraph_format.line_spacing
        good_ls = isinstance(ls, float) and 1.0 <= ls <= 1.6
        runs = [r for r in p.runs if r.text.strip()]
        good_font = bool(runs) and all((r.font.name or "") == "Times New Roman" for r in runs)
        if good_ls and good_font:
            ok += 1
    return ok / len(paras) >= 0.85

def format_docx(src, out):
    """Deterministic academic formatting of a .docx. Returns number of paragraphs adjusted."""
    from docx import Document
    from docx.shared import Pt, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    import re as _re
    d = Document(src)
    def _cs(run, size_pt, bold=None):
        run.font.name = "Times New Roman"
        if bold is not None: run.font.bold = bold
        run.font.size = Pt(size_pt)
        rPr = run._element.get_or_add_rPr()
        rf = rPr.find(qn("w:rFonts"))
        if rf is None:
            rf = rPr.makeelement(qn("w:rFonts"), {}); rPr.append(rf)
        rf.set(qn("w:cs"), "Simplified Arabic")
        szCs = rPr.find(qn("w:szCs"))
        if szCs is None:
            szCs = rPr.makeelement(qn("w:szCs"), {}); rPr.append(szCs)
        szCs.set(qn("w:val"), str(int(size_pt * 2)))
    def _bidi(p):
        pPr = p._p.get_or_add_pPr()
        if pPr.find(qn("w:bidi")) is None: pPr.append(pPr.makeelement(qn("w:bidi"), {}))
    paras = [p for p in d.paragraphs]
    first_done = False; n = 0
    for i, p in enumerate(paras):
        t = p.text.strip()
        if not t: continue
        ar = _mostly_ar(t)
        is_head = (len(t) <= 70 and not t.endswith((".", "\u060c", "\u061b", ":"))
                   and (p.style.name.startswith("Heading") or any(r.font.bold for r in p.runs)))
        is_title = not first_done
        first_done = True
        pf = p.paragraph_format
        pf.line_spacing = 1.5
        if is_title:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            for r in p.runs: _cs(r, 16, bold=True)
        elif is_head:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if ar else WD_ALIGN_PARAGRAPH.LEFT
            pf.space_before = Pt(10); pf.space_after = Pt(6)
            for r in p.runs: _cs(r, 15, bold=True)
        elif len(t) <= 60 and not t.endswith((".", "\u060c", "\u061b")):
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT if ar else WD_ALIGN_PARAGRAPH.LEFT   # short field / label line
            pf.space_after = Pt(6)
            for r in p.runs: _cs(r, 14 if ar else 12)
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            pf.first_line_indent = Cm(0.75); pf.space_after = Pt(6)
            for r in p.runs: _cs(r, 14 if ar else 12)
        if ar: _bidi(p)
        n += 1
    # table cells (forms, OCR rows): same font and size, comfortable spacing, alignment kept, borders untouched (OCR rows are layout tables)
    def _cell_paras(tbl):
        for row in tbl.rows:
            seen = set()
            for cell in row.cells:
                if id(cell._tc) in seen: continue
                seen.add(id(cell._tc))
                for cp in cell.paragraphs: yield cp
                for sub in cell.tables:
                    for x in _cell_paras(sub): yield x
    nt = 0; nc = 0
    for tbl in d.tables:
        nt += 1
        for cp in _cell_paras(tbl):
            t = cp.text.strip()
            if not t: continue
            ar = _mostly_ar(t)
            cp.paragraph_format.line_spacing = 1.15
            for r in cp.runs: _cs(r, 13 if ar else 11)
            if cp.alignment is None: cp.alignment = WD_ALIGN_PARAGRAPH.RIGHT if ar else WD_ALIGN_PARAGRAPH.LEFT
            if ar: _bidi(cp)
            nc += 1
    for sec in d.sections:
        sec.left_margin = sec.right_margin = Cm(2.5); sec.top_margin = sec.bottom_margin = Cm(2.5)
    d.core_properties.keywords = FMT_MARK
    d.save(out)
    FMT_INFO[out] = {"paras": n, "tables": nt, "cells": nc}
    return n + nc
def _btn(x):
    """A button is either a (text, callback_data) pair or a ready dict (a URL or Mini App button)."""
    return x if isinstance(x, dict) else {"text": x[0], "callback_data": x[1]}

def kb(rows): return json.dumps({"inline_keyboard": [[_btn(x) for x in r] for r in rows]}, ensure_ascii=False)

NAV_BACK = ("🔙 رجوع", "m:back"); NAV_MENU = ("🏠 القائمة", "m:menu")
HIST = {}     # cid -> stack of (text, rows) screens, for 🔙 رجوع
CURRENT = {}  # cid -> the screen currently shown

MENU_MID = {}          # cid -> message id of the one live menu message (only button screens drawn by ask())
_MM_DIRTY = [False]
def _menu_track(cid, mid):
    if MENU_MID.get(cid) != mid: MENU_MID[cid] = mid; _MM_DIRTY[0] = True
def _menu_drop(cid, old):
    """Delete the previous menu message. Best effort: already deleted / too old / no rights never raises."""
    if not old: return
    try: tg("deleteMessage", chat_id=cid, message_id=old)
    except Exception: pass
def _menu_flusher():
    """Persist the menu message ids off the hot path (every ~20 s, only when changed) so a restart can still clean up."""
    while True:
        time.sleep(20)
        try:
            if _MM_DIRTY[0] and store.ON:
                _MM_DIRTY[0] = False; store.put("menu_mids.json", {str(k): v for k, v in list(MENU_MID.items())[-3000:]})
        except Exception: _elog()
def _menu_load():
    try:
        d = store.get("menu_mids.json") if store.ON else None
        if isinstance(d, dict):
            for k, v in d.items():
                try: MENU_MID[int(k)] = int(v)
                except Exception: pass
    except Exception: _elog()
def ask(cid, text, rows, push=True, nav=True, fresh=False, html=False):
    """Render a button screen; auto-adds 🔙 رجوع (when there is history) and 🏠 القائمة unless already present.
    html=True sends the text as Telegram HTML (the identity screens); the flag is kept with the screen so «رجوع»
    re-renders the same screen the same way instead of showing its tags."""
    rows = [[_btn(x) for x in r] for r in (rows or [])]
    if push:
        cur = CURRENT.get(cid)
        if cur and cur[0] != text:
            HIST.setdefault(cid, []).append((cur[0], cur[1], cur[2] if len(cur) > 2 else False))
            del HIST[cid][:-15]
    if nav:
        flat = [x.get("callback_data") for r in rows for x in r]
        extra = []
        if "m:back" not in flat and HIST.get(cid): extra.append(NAV_BACK)
        if "m:menu" not in flat: extra.append(NAV_MENU)
        if extra: rows.append(extra)
    _hf = HELP_ONCE.pop(cid, None)
    if _hf: rows.append([("❓ مساعدة", "h:" + _hf)])
    CURRENT[cid] = (text, rows, html); _note_bot(cid, text)
    with _ask_lock(cid): return _ask_send(cid, text, rows, fresh, html)
_ASK_LOCKS = {}; _ASK_L0 = threading.Lock()
def _ask_lock(cid):
    """One screen at a time per chat: two quick taps/messages must not both see the same 'old menu' and leave two menus behind."""
    with _ASK_L0: return _ASK_LOCKS.setdefault(cid, threading.RLock())
def _ask_send(cid, text, rows, fresh=False, html=False):
    _kb_ensure(cid)          # once per chat: the reply keyboard rides on its own short message
    _pm = {"parse_mode": "HTML"} if html else {}
    mid = EDIT.pop(cid, None)
    old = MENU_MID.get(cid)
    _last = LAST_MID.get(cid, 0)
    if mid and _last and int(mid) < _last:
        # the main menu, or a screen that is no longer the newest message: send it as the newest message and remove the old screen(s), so he never scrolls up
        r = tg("sendMessage", chat_id=cid, text=text, reply_markup=kb(rows), **_pm)
        try: new = (r.get("result") or {}).get("message_id")
        except Exception: new = None
        if new:
            _seen_mid(cid, new)
            _menu_drop(cid, mid)
            if old and old != mid: _menu_drop(cid, old)
            _menu_track(cid, new); return
        mid = None   # send failed: fall through to the old behavior
    elif fresh and not mid and old and False: pass
    if mid and (old is None or old == mid):   # tapped the current menu: edit it in place
        r = tg("editMessageText", chat_id=cid, message_id=mid, text=text, reply_markup=kb(rows), **_pm)
        if r.get("ok") or "not modified" in str(r.get("description", "")).lower():
            _menu_track(cid, mid); return
    elif mid:   # tapped an older menu while a newer one exists: edit it, then drop the newer one so only one stays
        r = tg("editMessageText", chat_id=cid, message_id=mid, text=text, reply_markup=kb(rows), **_pm)
        if r.get("ok") or "not modified" in str(r.get("description", "")).lower():
            _menu_drop(cid, old); _menu_track(cid, mid); return
    r = tg("sendMessage", chat_id=cid, text=text, reply_markup=kb(rows), **_pm)
    try: new = (r.get("result") or {}).get("message_id")
    except Exception: new = None
    if new:
        _seen_mid(cid, new); _menu_drop(cid, old); _menu_track(cid, new)
def integrity_note(i):
    i = dict(i or {}); _cv = i.pop("custom_violations", None)
    _n = _integrity_note(i)
    return _n + ("\n⚠️ تنبيه: الملف مش مطابق 100% للطريقة اللي طلبتها (" + ", ".join(str(x) for x in _cv)[:200] + "). راجعه قبل ما تسلّمه." if _cv else "")
def _integrity_note(i):
    """Honest originality/source report for the final message (measured numbers only, with what the measure cannot cover)."""
    if not i: return "مقياس الأصالة ماتحسبش المرة دي."
    L = [f"الأصالة (اتقاست): أعلى تطابق نصي بين أي فقرة وملخصات المصادر اللي جبتها = {i.get('max_overlap_pct', 0)}% (المتوسط {i.get('mean_overlap_pct', 0)}%)، وأطول جزء متطابق {i.get('longest_run', 0)} كلمات. فقرات اتعادت صياغتها: {i.get('rewritten', 0)}."]
    if i.get("paras_over"): L.append(f"تنبيه: {i['paras_over']} فقرة لسه فوق الحد الآمن، راجعها.")
    L.append(f"الاستشهادات: {i.get('cites', 0)} داخل النص، غير المطابق لقائمة المراجع: {i.get('cites_unmatched', 0)}؛ مراجع مش مذكورة في النص: {i.get('refs_uncited', 0)}.")
    L.append(f"مراجع لها ملخص اتقارن بيه: {i.get('abstracts_available', 0)} من {i.get('refs_listed', 0)}." + (f" استشهادات اتشالت لأن ملخص المصدر مايدعمهاش: {i.get('support_removed', 0)}." if i.get("support_removed") else "") + (f" مالقدرتش أتأكد من دعم {i.get('support_unchecked')} استشهاد." if i.get("support_unchecked") else "") + (f" استشهادات مقدرتش أتأكد من دعمها لأن مفيش ملخص للمصدر: {i.get('support_no_abstract')}." if i.get("support_no_abstract") else ""))
    L.append("مهم: ده قياس على ملخصات المصادر اللي جمعتها بس. ماينفعش أضمن نسبة 0% على كواشف الانتحال الخارجية زي Turnitin لأني ماأقدرش أشوف قواعدها. اعمل فحص التشابه من القائمة لو عايز مؤشر إضافي.")
    return "\n".join(L)
HELP_ROWS = [[("📖 شرح الخدمات", "m:hfeat"), ("💡 نصايح لطلب ناجح", "m:htips")], [("📚 التوثيق والتنسيق", "m:hcite"), ("🧪 شكل المخرجات", "m:hout")], [("🏠 القائمة الرئيسية", "m:menu")]]
HELP_TEXT = {
 "hfeat": ("📖 الخدمات المتاحة وأمثلة عليها:\n\n"
  "• بحث / رسالة ماجستير / دكتوراه: اختار النوع، وعدد الصفحات واللغة والتخصص، واكتب الموضوع. مثال: «أثر استخدام وسائل التواصل على التحصيل الدراسي». بيرجعلك ملف Word و PDF فيه غلاف ومقدمة وأقسام وخاتمة وقائمة مراجع.\n"
  "• ترجمة: ابعت نص أو ملف واختار اللغة (إنجليزي، عربي، فرنسي، ألماني، إسباني، تركي).\n"
  "• إعادة صياغة: خمس أنماط: صياغة مختلفة، رسمي أكاديمي، تبسيط، اختصار، توسيع.\n"
  "• تلخيص (قصير أو متوسط أو مفصّل) وتدقيق لغوي: ابعت النص أو الملف.\n"
  "• تحويل ملف: من بي دي إف إلى وورد، أو من وورد إلى بي دي إف. تنسيق ملف: تنسيق أكاديمي لملف Word.\n"
  "• توثيق المراجع: APA 7 و MLA 9 و Harvard و IEEE و Chicago.\n"
  "• فحص التشابه: تقدير تقريبي مقابل مصادر مفتوحة (مش بديل Turnitin).\n"
  "• عرض تقديمي (PowerPoint): من نص أو ملف أو صورة. أسئلة استذكار: اختيار من متعدد وصح وخطأ مع الإجابات.\n"
  "• CV: سيرة ذاتية Word و PDF، مع خطاب تقديم لو حبيت، بالعربي أو الإنجليزي.\n"
  "• تفريغ صوت أو صورة: ابعت تسجيل أو صورة فيها نص.\n"
  "• سجل أعمالي: آخر 15 عمل اتنفذوا.\n"
  "• الإبلاغ عن مشكلة: زر 🐞 في القائمة. اكتب اللي حصل وهيوصلك رد أول ما تتصلح."),
 "htips": ("💡 نصايح لطلب أحسن نتيجة:\n\n"
  "1. حدد الموضوع بوضوح: «أثر النوم على التحصيل لدى طلاب الجامعة» أحسن من «النوم».\n"
  "2. اكتب التخصص صح (علم نفس تربوي، إدارة أعمال...) عشان المراجع تطلع من مجاله.\n"
  "3. اختار عدد صفحات واقعي: كل صفحة حوالي 230 كلمة. البحث الأطول بيحتاج وقت أكتر.\n"
  "4. ابعت ملف واضح (Word أو PDF أو صورة مقروءة) لما الشغل على ملف.\n"
  "5. بعد ما الملف يوصل، راجعه بنفسك: افتح المراجع وتأكد إنها بتخدم فكرتك، وأضف نتائج دراستك الميدانية لو عندك.\n"
  "6. تقدر تضيف أكتر من طلب، وهيتنفذوا بالترتيب."),
 "hcite": ("📚 التوثيق والتنسيق:\n\n"
  "• كل مرجع في البحث بيتأكد من رقم DOI بتاعه ويتطابق عنوانه ومؤلفيه مع قاعدة بيانات Crossref قبل ما يتحط.\n"
  "• كل استشهاد في النص لازم يقابله مرجع في القائمة، والعكس.\n"
  "• قائمة المراجع في البحث مرتبة أبجدياً: العربي أولاً وبعده الإنجليزي.\n"
  "• لتوثيق مراجعك بنمط محدد (APA 7 أو MLA 9 أو Harvard أو IEEE أو Chicago) استخدم زر «توثيق المراجع» واختار النمط.\n"
  "• «تنسيق ملف» بيظبط الخط والمسافات والعناوين في ملف Word موجود عندك.\n"
  "• لو جامعتك بتطلب شكل مخصوص (هوامش أو خط معين)، راجع تعليمات الكلية بعد استلام الملف."),
 "hout": ("🧪 شكل المخرجات:\n\n"
  "البحث بيوصلك ملفين: Word (تعدله بنفسك) و PDF. الترتيب: غلاف بالجامعة والكلية واسمك واسم المشرف، مقدمة، أقسام بعناوين وصفية، خاتمة، قائمة مراجع.\n"
  "في رسالة الخلاصة هتلاقي: عدد الصفحات والمراجع، وقياس الأصالة (نسبة التطابق مع ملخصات المصادر) وعدد الاستشهادات المطابقة للمراجع. الأرقام دي قياس فعلي، مش وعد بنسبة على أي كاشف خارجي.\n"
  "التلخيص والترجمة وإعادة الصياغة بترجع نص أو ملف حسب اللي بعتّه."),
}
def help_menu(cid):
    ask(cid, "ℹ️ المساعدة: اختار اللي محتاج تعرفه، أو اكتب طلبك عادي مثل «اكتب بحث 8 صفحات عن ...».", HELP_ROWS)
SECTIONS = [
    (1, "📄 أبحاث ورسائل", [(TYPES["research"], "t:research"), (TYPES["master"], "t:master"), (TYPES["phd"], "t:phd")]),
    (2, "🌐 اللغة والنصوص", [(OTHER["trans"][0], "o:trans"), (OTHER["rewrite"][0], "o:rewrite"), ("📝 تلخيص", "o:sum"), ("✅ تدقيق لغوي", "o:grammar")]),
    (3, "📁 الملفات والمراجع", [("🔄 تحويل ملف", "o:convert"), (OTHER["format"][0], "o:format"), ("🔖 توثيق المراجع", "o:cite"), ("🔍 فحص التشابه", "o:sim"), ("📖 اسأل في الملف", "o:ask")]),
    (4, "🎓 العروض والدراسة", [("📊 عرض تقديمي", "o:pptx"), ("🧠 أسئلة استذكار", "o:quiz"), ("🗣 أسئلة المناقشة", "o:defq"), ("🎤 عرض المناقشة", "o:defdeck"), ("📄 عمل سيرة ذاتية", "o:cv")]),
    (5, "🛠 أدوات", [(OTHER["transcribe"][0], "o:transcribe"), ("🗂 سجل أعمالي", "o:history")]),
    (6, "👤 حسابي والمساعدة", [("💳 حسابي والدفع", "cm:home"), ("💲 الأسعار", "cm:prices"), ("ℹ️ مساعدة", "m:help"), ("🐞 الإبلاغ عن مشكلة", "m:report"), ("📊 إحصائيات البوت", "m:stats")]),
]
THESIS_WHATSAPP = True      # master's / PhD: shown in the lists, but the customer is sent to WhatsApp (no in-bot order). Set False to restore the old flow.
THESIS_WA_NUMBER = "01212961683"
_THESIS_RX = re.compile(r"ماجستير|ماچستير|دكتوراه|دكتوراة|\bmaster'?s?\b|\bphd\b|\bdissertation\b|\bdoctoral\b", re.I)
def _thesis_decide(text, kind):
    """What to do with a request the classifier called a thesis. 'wa' = explicit master's/PhD, send to WhatsApp;
    'research' = a plain رسالة or بحث, build it as an ordinary research paper; otherwise the kind is unchanged."""
    if kind not in ("master", "phd") or not THESIS_WHATSAPP:
        return kind
    return "wa" if _THESIS_RX.search(text or "") else "research"
def _thesis_wa(cid):
    state.pop(cid, None)
    ask(cid, "رسائل الماجستير والدكتوراه بنتفق عليها معاك مباشرة، لأن كل رسالة ليها تفاصيلها 🎓\n"
             "كلمني على واتساب وابعتلي موضوعك وهرد عليك:\n\n" + THESIS_WA_NUMBER, [])
# The front page: the mockup's two-column shape, mapped onto the services that really exist in this bot. A service the
# bot cannot do is not put on the front page, and every service it can do stays one tap away in «🗂 كل الخدمات».
HOME_SERVICES = [
    ("📚 الأبحاث العلمية", "t:research"),
    ("🎓 الرسائل الجامعية", "m:thesis"),
    ("🌐 الترجمة", "o:trans"),
    ("✍️ التدقيق اللغوي", "o:grammar"),
    ("🎤 تفريغ الصوت", "o:transcribe"),
    ("📄 استخراج النصوص OCR", "m:ocr"),
    ("🔄 تحويل الملفات", "o:convert"),
    ("📝 تلخيص", "o:sum"),
    ("🔍 فحص التشابه", "o:sim"),
    ("🔖 توثيق المراجع", "o:cite"),
]
HOME_ACCOUNT = [
    ("💰 رصيدي ومحفظتي", "cm:bal"),
    ("📦 طلباتي", "o:orders"),
    ("💲 الأسعار", "cm:prices"),
    ("🎁 العروض والكود", "cm:invite"),
    ("👤 حسابي", "cm:home"),
    ("🎧 الدعم الفني", "m:report"),
    ("ℹ️ المساعدة", "m:help"),
]

def _user_name(cid):
    """The name this chat registered, for the welcome line. Read-only, never raises, empty when there is none."""
    try:
        u = (store.get("users.json") or {}).get(str(cid)) or {}
        return str(u.get("name") or "").strip()
    except Exception:
        return ""

def home_text(cid):
    """The main menu's words: the brand, the customer's own name, and one line telling him what to do."""
    nm = _user_name(cid)
    hi = ("مرحبًا " + UI.esc(nm) + " 👋") if nm else "مرحبًا بيك 👋"
    body = hi + "\nاختر الخدمة اللي محتاجها من القائمة 👇"
    if [1 for lab, d in HOME_ACCOUNT if _offer(cid, lab, d)]:
        body += "\n\n▫️ حسابك ومحفظتك"   # عنوان يفصل البلوكين، مش زرار ميت
    return UI.head("%s <b>%s</b>" % (UI.E["brand"], UI.BRAND), body)

def welcome_text(cid):
    """The first screen a new customer gets: who this is, what it does, and the two ways in."""
    nm = _user_name(cid)
    hi = ("أهلاً بيك " + UI.esc(nm) + " 👋") if nm else "أهلاً بيك 👋"
    return "\n\n".join([
        UI.head("%s <b>%s</b>" % (UI.E["brand"], UI.BRAND), hi),
        "مساعدك في الأبحاث والرسائل العلمية والترجمة والتفريغ والتوثيق: تبعت الطلب، وترجعلك ملفات جاهزة.",
        "من القائمة تحت: <b>📚 الأبحاث العلمية</b> لطلب بحث، أو <b>🗂 كل الخدمات</b> لكل حاجة البوت بيعملها.",
        "ولو محتاج تعرف أي خدمة بتعمل إيه بالتفصيل، اضغط <b>ℹ️ المساعدة</b>.",
    ])

def home_rows(cid):
    """The front page's buttons: services, a label separating them from the account block, then the account block."""
    rows = UI.grid([(lab, d) for lab, d in HOME_SERVICES if _offer(cid, lab, d)])
    rows.append([("🗂 كل الخدمات", "m:all")])
    if recent_kinds(cid):
        rows.append([("🕘 آخر الخدمات", "m:recent")])
    acct = [(lab, d) for lab, d in HOME_ACCOUNT if _offer(cid, lab, d)]
    if acct:
        rows += UI.grid(acct)   # the divider that used to sit here was a button that did nothing: the label is in the text now
    return rows

def all_services(cid):
    """Every service, by section: the same destinations as before the redesign, so nothing the bot can do is lost."""
    rows = [[(SECTIONS[0][1], "sec:1"), (SECTIONS[1][1], "sec:2")], [(SECTIONS[2][1], "sec:3"), (SECTIONS[3][1], "sec:4")], [(SECTIONS[4][1], "sec:5"), (SECTIONS[5][1], "sec:6")]]
    ask(cid, UI.head("%s كل الخدمات" % UI.E["more"], "اختار القسم اللي فيه الخدمة اللي محتاجها:"), rows)

def thesis_menu(cid):
    """ماجستير and دكتوراه are separate requests with separate prices: one tap each, not one button hiding the other."""
    ask(cid, UI.head("%s الرسائل الجامعية" % UI.E["brand"], "كل رسالة بتتفق تفاصيلها لوحدها، فاختار النوع:"),
        [[("🎓 رسالة ماجستير", "t:master"), ("📜 رسالة دكتوراه", "t:phd")]])

def ocr_help(cid):
    """OCR is a real service here and its trigger is the file itself. The button says that instead of opening a
    screen that does not exist.

    The screen pins the service: without this await the next file fell through to the general classifier and was
    priced and charged as a research request while the OCR never ran."""
    state[cid] = {"await": "other:ocr", "job": {}}
    ask(cid, UI.info("استخراج النصوص OCR",
                     "ابعت صورة واضحة أو ملف PDF، وأنا بطلّعلك النص اللي جواه وأرجعهولك نص في الشات أو ملف Word.",
                     "سكانر الموبايل وصور الكتب بتشتغل عادي."), [])

def menu(cid):
    try: _tr("menu", c=_ct(cid), had_state=int(bool(state.get(cid))), by=_callers(5, 2))
    except Exception: pass
    _state_save(cid); _MENU_SAVED.add(cid)
    state.pop(cid, None)
    _role = CU.get_role(cid) if CU.active_for(cid) else "-"
    if _role is None: return CU.first_screen(cid)   # owner-test mode: first screen student / merchant
    if _role == "m" and not CU.acct_of(cid): return CU.merchant_entry(cid)   # merchants log in first
    HIST.pop(cid, None); CURRENT.pop(cid, None)
    _banner_ensure(cid)   # once per chat: the identity banner rides above the first menu, not on every tap
    _rows = home_rows(cid)
    if _state_load(cid): _rows.append([("⏪ استكمال آخر خطوة", "m:resume")])
    ask(cid, home_text(cid), _rows, nav=False, fresh=True, html=True)
_CB_SVC = {"o:trans": "translate", "o:rewrite": "rewrite", "o:sum": "summarize", "o:grammar": "grammar",
           "o:convert": "convert", "o:format": "format", "o:cite": "cite", "o:sim": "similarity",
           "o:pptx": "pptx", "o:quiz": "quiz", "o:cv": "cv", "o:transcribe": "transcribe",
           "o:defq": "defq", "o:defdeck": "defdeck"}
def _priced_cb(d):
    """False only when this button is a paid service with no price row: tapping it would end in a refusal, so a
    customer is not shown it. The owner still sees every button so he can test it. A price table that cannot be
    read falls back to the built-in prices, so every service that already works keeps its button."""
    svc = _CB_SVC.get(d)
    if not svc: return True
    try:
        import commerce as C
        return bool(C.cfg()["prices"].get(svc))
    except Exception:
        return True

def _offer(cid, lab, d):
    """Whether this chat may see this destination. The front page and the sections read the same rule, so the menu
    never shows a button on one screen and hides it on the next."""
    if d in ("cm:home", "cm:bal", "cm:invite") and not CU.layer_on(cid): return False
    if d == "m:stats" and cid != OWNER: return False
    if d == "o:ask" and cid != OWNER: return False   # ask-in-file reads a customer file: his call whether it ships and at what price, so it stays with the owner until he says
    if cid != OWNER and not _priced_cb(d): return False   # a paid service with no price row is not offered yet
    return True

def section_rows(cid, n):
    """The buttons of one main-menu section (same callbacks as before the split). Student: no thesis; account section carries payment/help/report/stats."""
    role = CU.get_role(cid) if CU.active_for(cid) else "-"
    rows = []
    for lab, d in SECTIONS[n - 1][2]:
        if not _offer(cid, lab, d): continue
        if role == "s" and d in ("t:master", "t:phd") and not THESIS_WHATSAPP: continue
        rows.append((lab, d))
    return _pair(rows)
def _pair(items):
    """Two buttons per row, except the long thesis/research buttons which go one per row."""
    out, buf = [], []
    for lab, d in items:
        if d.startswith("t:"): out.append([(lab, d)]); continue
        buf.append((lab, d))
        if len(buf) == 2: out.append(buf); buf = []
    if buf: out.append(buf)
    return out
def section_screen(cid, n):
    try: n = int(n)
    except Exception: return menu(cid)
    if not 1 <= n <= len(SECTIONS): return menu(cid)
    if CU.active_for(cid) and CU.get_role(cid) == "m" and not CU.acct_of(cid): return CU.merchant_entry(cid)
    ask(cid, SECTIONS[n - 1][1] + " — اختار الخدمة:", section_rows(cid, n))
active = {}
QUEUE = {}
ORDER_MSG = {}   # (cid, qid) -> the one card message that walks with the order: received, running, done or failed
ORDER_OF = {}    # cid -> (qid, label) of the order running right now, so a delay can be said on its own card
QLOCK = threading.Lock()
QMAX = 10          # the most a chat's own backlog is shown as one block; a request is never refused at it (see start_or_queue)
_QPEND = {}        # cid -> True while a refused queue write is still being retried
_QLOCK2 = threading.Lock()
def _queue_items(cid):
    """A copy of the chat's queue that can be written without racing the queue it came from."""
    try: return json.loads(json.dumps(QUEUE.get(cid) or []))
    except Exception: return []
def _queue_save(cid):
    """Persist the chat's queue so a restart never loses it (durable store, like jobs).
    The queue is the only copy of a request that has not run yet, so a store that refuses the write (rate limit,
    network) is retried in the background until it lands instead of being given up on."""
    items = _queue_items(cid)
    try:
        if items: ok = bool(store.put(f"queue/{cid}.json", {"cid": cid, "items": items}))
        else: store.delete(f"queue/{cid}.json"); ok = True
    except Exception:
        _elog(); ok = False
    if not ok: _queue_retry(cid)
    return ok
def _queue_retry(cid, first_wait=5.0):
    """Keep trying to write this chat's queue until the store takes it. One retry loop per chat, growing wait, never raises."""
    with _QLOCK2:
        if _QPEND.get(cid): return False
        _QPEND[cid] = True
    def _go():
        wait = first_wait
        try:
            while True:
                time.sleep(wait)
                items = _queue_items(cid)
                try:
                    ok = bool(store.put(f"queue/{cid}.json", {"cid": cid, "items": items})) if items else True
                    if not items: store.delete(f"queue/{cid}.json")
                except Exception: ok = False
                if ok: return
                wait = min(wait * 2, 300.0)
        finally:
            with _QLOCK2: _QPEND.pop(cid, None)
    threading.Thread(target=_go, daemon=True).start()
    return True
SNAP_MAX_BYTES = 4000          # one snapshot is a few hundred bytes; anything bigger is shortened, never sent whole
SNAP_KEEP = 10                 # the last ten orders only: the snapshot is a state board, not an archive
SNAP_ROWS = {}                 # cid -> the rows last sent, kept in memory so the store gets no write for this at all
SNAP_LAST = {}                 # (cid, key) -> (state, why, service) as last sent, so nothing repeats

_MINIAPP_CACHE = [0.0, False, None]   # [read ts, was read, (url, secret) or None]: read on every order stage

def _miniapp_cfg(ttl=120):
    """Where the Mini App lives and the secret it shares with us, from the private store (like config/engine.json).
    Returns None when the Mini App is not set up yet, and then nothing is sent anywhere and no button appears.
    Cached for two minutes: it is read on every order stage and on every orders screen, and each miss is a store read
    on a budget the whole bot shares. Rotating the secret costs at most that window, and a snapshot missed in it is
    resent on the next real change, because SNAP_LAST only advances on a push that succeeded."""
    now = time.time()
    if _MINIAPP_CACHE[1] and now - _MINIAPP_CACHE[0] < ttl: return _MINIAPP_CACHE[2]
    def done(v):
        _MINIAPP_CACHE[0], _MINIAPP_CACHE[1], _MINIAPP_CACHE[2] = now, True, v
        return v
    try:
        d = store.get("config/miniapp.json") if store.ON else None
        if not isinstance(d, dict): return done(None)
        url = str(d.get("url") or "").strip().rstrip("/")
        sec = str(d.get("secret") or "").strip()
        if not url.startswith("https://") or len(sec) < 20: return done(None)
        return done((url, sec))
    except Exception:
        traceback.print_exc()   # never cached: a failed read must not switch the screen off for the next two minutes
        return None

def _miniapp_link(cid, cfg=None):
    """The signed link: <user_id>.<exp>.<HMAC-SHA256 of both, with the shared secret>. An hour, then the screen asks
    the customer to open it from the bot again. Nothing else identifies the customer: no id in the path, no id in the
    body, nothing the screen can claim about itself."""
    cfg = cfg or _miniapp_cfg()
    if not cfg: return None
    url, sec = cfg[0], cfg[1]
    exp = int(time.time()) + 3600
    msg = "%d.%d" % (int(cid), exp)
    sig = hmac.new(sec.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return "%s/?t=%s.%s" % (url, msg, sig)

def _miniapp_btn(cid):
    """The one way into the full screen, from the orders screen. None when the Mini App is not set up, so the screen
    looks exactly the same as before on a bot that has no Mini App."""
    link = _miniapp_link(cid)
    if not link: return None
    return {"text": "🖥 افتح الشاشة الكاملة", "web_app": {"url": link}}

def _orders_snapshot(cid, key, label, state, why=None):
    """Send this customer's board to the Mini App, which keeps it for its screen. Only on a real change, only in a
    private chat (the screen opens there, so the chat id is the customer's own id), and a failure here never touches
    the order: the work carries on and the error is logged."""
    try:
        if int(cid) <= 0: return False                    # a group chat: no board of its own, the screen is a private chat
        cfg = _miniapp_cfg()
        if not cfg: return False                          # not set up: nothing sent anywhere
        row = {"id": str(key), "service": str(label)[:80], "state": str(state),
               "updated": _cairo(time.time()), "why": (str(why)[:160] if why else "")}
        if SNAP_LAST.get((cid, str(key))) == (row["state"], row["why"], row["service"]):
            return False                                  # nothing changed: nothing sent
        rows = [r for r in SNAP_ROWS.get(cid, []) if str(r.get("id")) != row["id"]] + [row]
        rows = rows[-SNAP_KEEP:]
        while rows and len(json.dumps({"orders": rows}, ensure_ascii=False).encode("utf-8")) > SNAP_MAX_BYTES:
            rows = rows[1:]                               # shorten from the oldest, never truncate a live state
        url, sec = cfg
        r = requests.post(url + "/v1/snapshot", json={"user_id": int(cid), "orders": rows},
                          headers={"authorization": "Bearer " + sec}, timeout=8)
        if not r.ok:
            print("miniapp snapshot refused: %s" % r.status_code)
            return False
        SNAP_LAST[(cid, str(key))] = (row["state"], row["why"], row["service"])
        SNAP_ROWS[cid] = rows
        return True
    except Exception:
        traceback.print_exc()                            # logged, never raised: a broken board must not break an order
        return False

def _order_note(cid, key, label, state_key=None, reason=None, nxt=None, rows=None, text=None):
    """One card per order, edited in place as the order moves: received, then running, then done or failed. A new
    message per stage would be noise in the chat, and two cards for one order leave the customer guessing which one is
    true. An edit keeps the order's own card as the one place that says where it stands now."""
    body = text or UI.order_card(state_key, label, reason=reason, nxt=nxt)
    if state_key: _orders_snapshot(cid, key, label, state_key, reason)
    mid = ORDER_MSG.get((cid, key))
    if mid:
        r = tg("editMessageText", chat_id=cid, message_id=mid, text=body[:4000], reply_markup=kb(rows or []))
        if r.get("ok"): return mid
        ORDER_MSG.pop((cid, key), None)   # the card is gone (deleted, too old): a fresh one beats losing the notice
    r = tg("sendMessage", chat_id=cid, text=body[:4000], reply_markup=kb(rows or []))
    mid = (r.get("result") or {}).get("message_id")
    if mid: ORDER_MSG[(cid, key)] = mid
    return mid

def _delay_why(cid, why):
    """Say on the order's own card why it is taking longer. Only ever called from a place that saw the condition itself:
    a provider that did not answer, a retry after one, a step that reported waiting. Nothing here invents a reason, and
    an order that never reported one says nothing at all."""
    a = active.get(cid)
    if not isinstance(a, dict) or not why: return False
    if a.get("why") == why: return False
    a["why"] = why
    qid, label = ORDER_OF.get(cid) or (None, None)
    if qid: _order_note(cid, qid, label or "", "running", nxt=why)
    return True

def _review_note(cid, m):
    """The check that runs on the finished file before delivery. «أضبط عدد الصفحات» is a real stage of the build, and
    when it has to try again the order's card says so instead of leaving the customer with a bar that stopped moving."""
    _pm = re.search(r"محاولة (\d+): الحالي (\d+) والمطلوب (\d+)", m)
    if _pm and int(_pm.group(1)) > 1:
        return _order_stage(cid, "review", "براجع الملف قبل التسليم، والفحص أعاد المحاولة (%s): الصفحات %s والمطلوب %s"
                            % (_ar(_pm.group(1)), _ar(_pm.group(2)), _ar(_pm.group(3))))
    return _order_stage(cid, "review", "براجع الملف قبل التسليم (عدد الصفحات).")

def _order_stage(cid, state_key, nxt=None):
    """Move the running order's own card to another of the six states, for a stage the run really entered."""
    qid, label = ORDER_OF.get(cid) or (None, None)
    if not qid: return False
    _order_note(cid, qid, label or "", state_key, nxt=nxt)
    return True

HEAVY_FNS = {"job"}          # research/master/phd builds: the expensive jobs
HEAVY_MAX = 1                # one heavy build at a time, first come first served across users (others queue)
HEAVY_ACT = [0]


_SEEN_USERS = set()
_NEWC = set()      # chats that were brand new on this run, so the customer record knows not to treat them as existing
def register_user(msg):
    """Remember every user; tell the owner once when someone new starts the bot. Never raises. Users already handled this run cost no store reads."""
    try:
        if not store.ON: return
        cid = msg["chat"]["id"]; fr = msg.get("from") or {}
        if cid in _SEEN_USERS: return
        users = store.get("users.json") or {}
        if not store.get("users_fix2.txt"):   # one-time repair: recover users from the work-history file
            try:
                j = store.get("jobs.json") or {}
                for r in j.get("jobs") or []:
                    if isinstance(r, dict) and r.get("cid") and str(r["cid"]) not in users:
                        try: rts = time.mktime(time.strptime(str(r.get("ts", "")), "%Y-%m-%d %H:%M"))
                        except Exception: rts = time.time()
                        users[str(r["cid"])] = {"name": "", "username": "", "ts": rts}
                store.put("users.json", users)
                store.put("users_fix2.txt", "1")
            except Exception: _elog()
        nm = ((fr.get("first_name") or "") + (" " + fr["last_name"] if fr.get("last_name") else "")).strip()
        ent = users.get(str(cid))
        if ent is not None:
            if (nm and not ent.get("name")) or (fr.get("username") and not ent.get("username")):
                if nm: ent["name"] = nm
                if fr.get("username"): ent["username"] = fr["username"]
                store.put("users.json", users)
            _SEEN_USERS.add(cid); return
        users[str(cid)] = {"name": nm, "username": fr.get("username") or "", "ts": time.time()}
        store.put("users.json", users); _SEEN_USERS.add(cid); _NEWC.add(cid)
        _stats_touch(cid, new_user=True)
        if cid != OWNER:
            un = (" @" + users[str(cid)]["username"]) if users[str(cid)]["username"] else ""
            send(OWNER, f"👤 مستخدم جديد بدأ البوت: {nm or 'بدون اسم'}{un}\nإجمالي المستخدمين: {len(users)}")
    except Exception: _elog()


STAT_FEATURES = {
    "job": "🔬 بحث / رسالة",
    "similarity": "🔍 فحص التشابه",
    "translate": "🌐 الترجمة",
    "rewrite": "✏️ إعادة الصياغة",
    "format": "🧾 تنسيق ملف",
    "transcribe": "🎙 تفريغ صوت/صورة",
    "convert": "🔄 تحويل ملف",
    "summarize": "📝 تلخيص",
    "pptx": "📊 عرض تقديمي",
    "quiz": "🧠 أسئلة استذكار",
    "cite": "🔖 توثيق المراجع",
    "grammar": "✅ تدقيق لغوي",
    "cv_build": "📄 عمل CV",
    "cv_en": "🇬🇧 CV بالإنجليزي",
    "report": "🐞 الإبلاغ عن مشكلة",
    "tsum": "🧾 تلخيص التفريغ",
}

RATEPEND = {}      # cid -> feature kind awaiting a star tap
_RATINGS = [None]  # lazy cache of ratings.json: {"stars": {kind: {"1".."5": n}}, "entries": [{"kind","stars","type","text","ts"}]}

def _ratings():
    """Load ratings.json once. Counters and short user-typed texts only, never user documents."""
    if _RATINGS[0] is None:
        d = store.get("ratings.json")
        if not isinstance(d, dict): d = {}
        if not isinstance(d.get("stars"), dict): d["stars"] = {}
        if not isinstance(d.get("entries"), list): d["entries"] = []
        _RATINGS[0] = d
    return _RATINGS[0]

def _rate_save():
    try:
        if store.ON: store.put("ratings.json", _ratings())
    except Exception: _elog()

def _rate_add(kind, stars):
    m = _ratings()["stars"].setdefault(kind or "other", {})
    k = str(stars); m[k] = m.get(k, 0) + 1
    _rate_save()

def _rate_text(kind, stars, typ, text):
    d = _ratings()
    d["entries"].append({"kind": kind or "other", "stars": int(stars), "type": typ, "text": (text or "")[:160], "ts": int(time.time())})
    d["entries"] = d["entries"][-80:]
    _rate_save()

RATED = set()   # (chat, message id) of rating prompts already answered
def rate_ask(cid, kind):
    """Post-result 5-star prompt; the kind travels to the rate callbacks so /stats breaks ratings down per service."""
    if QUEUE.get(cid): return
    RATEPEND[cid] = kind
    ask(cid, "تحب تعمل حاجة تانية؟ ولو عندك ثانية، قيّم النتيجة من 1 لـ 5 ⭐",
        [[(f"{i}⭐", f"rate:{i}") for i in (1, 2, 3)], [(f"{i}⭐", f"rate:{i}") for i in (4, 5)], [("🏠 القائمة الرئيسية", "m:menu")]])

_STATE_KEYS = ("await", "job", "rw_mode", "confirmed", "batch")
_SKIP_AWAIT = ("cv", "cv:confirm", "report", "rate_text")
_SKIP_PREFIX = ("cve:", "rsnote:", "askfile", "other:askfile", "other:viddl")   # sessions that cannot be re-rendered faithfully (the open file lives in memory)

_HAS_STATE = {}
def _state_save(cid):
    """Persist the chat's in-progress work (durable store, like jobs) so it survives restarts and can be resumed."""
    try:
        if not store.ON: return
        st = state.get(cid)
        path = f"state/{cid}.json"
        keep = {}
        if st:
            aw = st.get("await") or ""
            if aw not in _SKIP_AWAIT and not aw.startswith(_SKIP_PREFIX):
                for k in _STATE_KEYS:
                    if k in st: keep[k] = st[k]
        if keep:
            keep["cid"] = cid; keep["ts"] = int(time.time())
            store.put(path, keep); _HAS_STATE[cid] = True
        elif _HAS_STATE.get(cid, True):
            store.delete(path); _HAS_STATE[cid] = False
    except Exception: _elog()

def _state_load(cid):
    try:
        if _HAS_STATE.get(cid) is False: return None   # we deleted it this run and nothing saved since: no store read
        d = store.get(f"state/{cid}.json")
        if isinstance(d, dict) and d.get("ts") and time.time() - d["ts"] < 86400 and (d.get("job") or d.get("await")):
            return d
    except Exception: _elog()
    return None

def _states_preload():
    """Reload in-progress sessions after a restart so deploys don't strand users mid-flow."""
    try:
        for d in store.listdir("state"):
            if isinstance(d, dict) and d.get("cid") and d.get("ts") and time.time() - d["ts"] < 86400:
                cid = d["cid"]
                if cid not in state:
                    state[cid] = {k: d[k] for k in _STATE_KEYS if k in d}
    except Exception: _elog()

_MENU_SAVED = set()
_STATS_LOCK = threading.Lock(); _STATS = None; _STATS_FLUSH = [None]

def _stats_day():
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 7200))   # Egypt local day (UTC+2)

def _stats():
    global _STATS
    if _STATS is None:
        _STATS = {"v": 2, "features": {}, "days": {}}
        if store.ON:
            try:
                s = store.get("stats.json")
                if isinstance(s, dict) and s.get("v") == 2:
                    _STATS["features"] = {k: int(v) for k, v in (s.get("features") or {}).items()}
                    for d, x in (s.get("days") or {}).items():
                        if isinstance(x, dict):
                            _STATS["days"][d] = {"new": set(str(c) for c in (x.get("new") or [])),
                                                 "active": set(str(c) for c in (x.get("active") or [])),
                                                 "uses": int(x.get("uses", 0)),
                                                 "feats": {k: int(v) for k, v in (x.get("feats") or {}).items()}}
                _stats_migrate()
            except Exception: _elog()
    _STATS["days"].setdefault(_stats_day(), {"new": set(), "active": set(), "uses": 0, "feats": {}})
    while len(_STATS["days"]) > 10:
        _STATS["days"].pop(min(_STATS["days"]))
    return _STATS

def _stats_data():
    s = _STATS
    return {"v": 2, "features": dict(s["features"]),
            "days": {d: {"new": sorted(x["new"]), "active": sorted(x["active"]), "uses": x["uses"]}
                     for d, x in s["days"].items()}}

def _stats_migrate():
    """One-time seed of real research history from jobs.json; retried on later boots until the store read succeeds."""
    try:
        if not store.ON or store.get("stats_seed_v2.txt"): return
        j = store.get("jobs.json")
        if not isinstance(j, dict): return   # read failed (e.g. API throttle at boot); retry on a later boot
        recs = [r for r in (j.get("jobs") or []) if isinstance(r, dict)]
        n = sum(1 for r in recs if r.get("kind") in ("research", "master", "phd"))
        if n: _STATS["features"]["job"] = _STATS["features"].get("job", 0) + n
        for r in recs:
            d = str(r.get("ts", ""))[:10]
            if not d or not r.get("cid"): continue
            x = _STATS["days"].setdefault(d, {"new": set(), "active": set(), "uses": 0})
            x["active"].add(str(r["cid"])); x["uses"] += 1
        store.put("stats_seed_v2.txt", "1")
        store.put("stats.json", _stats_data())
    except Exception: _elog()

def _stats_flush():
    time.sleep(5); _STATS_FLUSH[0] = None
    if not store.ON: return
    with _STATS_LOCK:
        data = _stats_data() if _STATS else None
    if data: store.put("stats.json", data)

def _stats_touch(cid=None, feature=None, new_user=False):
    """Counters only: feature uses, active users, new users. No content, never raises."""
    try:
        with _STATS_LOCK:
            s = _stats(); x = s["days"][_stats_day()]
            if feature:
                s["features"][feature] = s["features"].get(feature, 0) + 1
                x["uses"] += 1
                f = x.setdefault("feats", {}); f[feature] = f.get(feature, 0) + 1
            if new_user and cid is not None: x["new"].add(str(cid))
            if cid is not None: x["active"].add(str(cid))
        if store.ON and _STATS_FLUSH[0] is None:
            _STATS_FLUSH[0] = threading.Thread(target=_stats_flush, daemon=True); _STATS_FLUSH[0].start()
    except Exception: _elog()

_WD_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]

_MON_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
_RLM = "\u200f"
STAT_FEATURES.setdefault("other", "أخرى")
_STAT_SECS = [("users", "👥 المستخدمين"), ("svc", "🏆 الخدمات الأكثر استخدامًا"), ("week", "📅 آخر ٧ أيام"),
              ("prob", "⚠️ المشاكل والأخطاء"), ("rate", "⭐ التقييمات والبلاغات"), ("unmet", "🧩 طلبات مش موجودة")]

def _ar(x):
    """Arabic-Indic digits so numbers never flip inside right-to-left lines."""
    return str(x).translate(str.maketrans("0123456789%", "٠١٢٣٤٥٦٧٨٩٪"))

def _rtl(lines):
    """Every line starts with a right-to-left mark; nothing mixes slash pairs with counts."""
    return "\n".join((_RLM + l) if l else "" for l in lines)

def _feat_name(k):
    return STAT_FEATURES.get(k) or ("أخرى" if k in (None, "", "other") else str(k))

def _clean_name(x):
    nm = " ".join(str(x or "").split())
    if len(nm) > 3 and all(len(w) == 1 for w in nm.split()): nm = nm.replace(" ", "")   # "a h m e d" -> "ahmed"
    return nm

def _stats_collect():
    with _STATS_LOCK:
        s = _stats()
        feats = dict(s["features"])
        days = {d: {"new": set(x["new"]), "active": set(x["active"]), "uses": x["uses"], "feats": dict(x.get("feats") or {})} for d, x in s["days"].items()}
    users = (store.get("users.json") if store.ON else None) or {}
    return feats, days, users if isinstance(users, dict) else {}

def _stats_part(sec):
    feats, days, users = _stats_collect()
    base = time.time() + 7200   # Egypt local
    today = _stats_day()
    L = []
    if sec == "users":
        wk_new, wk_act = set(), set()
        for i in range(7):
            x = days.get(time.strftime("%Y-%m-%d", time.gmtime(base - i * 86400)))
            if x: wk_new |= x["new"]; wk_act |= x["active"]
        xt = days.get(today, {"new": set(), "active": set()})
        L += ["👥 المستخدمين", "", f"إجمالي المستخدمين: {_ar(len(users))}", "",
              f"جدد اليوم: {_ar(len(xt['new']))}", f"جدد هذا الأسبوع: {_ar(len(wk_new))}", "",
              f"نشطون اليوم: {_ar(len(xt['active']))}", f"نشطون هذا الأسبوع: {_ar(len(wk_act))}", ""]
        if users:
            L.append("الأسماء:")
            rows = sorted(users.items(), key=lambda kv: -(kv[1].get("ts") or 0) if isinstance(kv[1], dict) else 0)
            for n, (cid, u) in enumerate(rows[:40], 1):
                u = u if isinstance(u, dict) else {}
                nm = _clean_name(u.get("name")) or "بدون اسم"
                un = ("@" + u["username"]) if u.get("username") else "بدون معرّف"
                L.append(f"{_ar(n)}. {nm} ({un})")
            if len(rows) > 40: L.append(f"... و{_ar(len(rows) - 40)} آخرين")
    elif sec == "svc":
        tot = sum(feats.values())
        L += ["🏆 الخدمات الأكثر استخدامًا", ""]
        if tot:
            L += [f"إجمالي العمليات: {_ar(tot)}", ""]
            for i, (k, n) in enumerate(sorted(feats.items(), key=lambda kv: (-kv[1], kv[0])), 1):
                L.append(f"{_ar(i)}. {_feat_name(k)}: {_ar(n)} ({_ar(int(round(100.0 * n / tot)))}٪)")
        else:
            L.append("لم تُسجَّل عمليات بعد.")
    elif sec == "week":
        L += ["📅 آخر ٧ أيام", "", "كل يوم: عدد النشطين ثم عدد العمليات", ""]
        for i in range(6, -1, -1):
            tm = time.gmtime(base - i * 86400)
            x = days.get(time.strftime("%Y-%m-%d", tm), {"active": set(), "uses": 0})
            L.append(f"{_WD_AR[tm.tm_wday]} {_ar(tm.tm_mday)} {_MON_AR[tm.tm_mon - 1]}: {_ar(len(x['active']))} نشطون، {_ar(x['uses'])} عمليات")
    elif sec == "unmet":
        L += ["🧩 طلبات ميزات مش موجودة عندنا (سجّلها الفهم الذكي)", ""]
        u = _unmet_cached()
        if u:
            L.append(f"إجمالي الطلبات المسجلة: {_ar(len(u))}")
            cnt = {}
            for e in u:
                w = " ".join(str(e.get("text") or "").split())[:40]
                if w: cnt[w] = cnt.get(w, 0) + 1
            top = sorted(cnt.items(), key=lambda kv: -kv[1])[:3]
            if top and (len(top) > 1 or top[0][1] > 1):
                L += ["", "الأكثر تكرارًا:"] + [f"• {w} ({_ar(n)})" for w, n in top]
            L += ["", "آخر الطلبات:"]
            for e in u[-5:]:
                ts = e.get("ts") or 0
                day = time.strftime("%d/%m", time.gmtime(ts + 7200)) if ts else ""
                L.append(f"• {str(e.get('text') or '')[:70]}" + (f" ({day})" if day else ""))
        else:
            L.append("لا توجد طلبات مسجلة.")
    elif sec in ("prob", "rate"):
        try: d = _ratings()
        except Exception: d = {"stars": {}, "entries": []}
        entries = [e for e in d["entries"] if isinstance(e, dict)]
        if sec == "prob":
            L += ["⚠️ المشاكل والأخطاء", ""]
            probs = [e for e in entries if e.get("type") == "problem" and e.get("text")]
            if probs:
                cnt = {}
                for e in probs:
                    w = " ".join(str(e["text"]).split())[:40]
                    cnt[w] = cnt.get(w, 0) + 1
                L.append("أكثر ما ضايق الناس:")
                for w, n in sorted(cnt.items(), key=lambda kv: -kv[1])[:3]: L.append(f"• {w} ({_ar(n)})")
                L += ["", "آخر المشاكل المسجلة (تقييم من ١ إلى ٣ نجوم):"]
                for e in probs[-5:]: L.append(f"• {_feat_name(e.get('kind'))}: {str(e['text'])[:70]}")
            else:
                L.append("لا توجد مشاكل مسجلة.")
        else:
            L += ["⭐ التقييمات والبلاغات", ""]
            tot = {str(i): sum(m.get(str(i), 0) for m in d["stars"].values()) for i in range(1, 6)}
            n_all = sum(tot.values())
            if n_all:
                avg = sum(i * tot[str(i)] for i in range(1, 6)) / n_all
                L += [f"المتوسط: {_ar('%.1f' % avg)} من ٥", f"إجمالي التقييمات: {_ar(n_all)}", ""]
                _SN = {5: "خمس نجوم", 4: "أربع نجوم", 3: "ثلاث نجوم", 2: "نجمتان", 1: "نجمة واحدة"}
                for i in range(5, 0, -1): L.append(f"{_SN[i]}: {_ar(tot[str(i)])}")
                L += ["", "حسب الخدمة:"]
                for k in sorted(d["stars"], key=lambda k: -sum(d["stars"][k].values())):
                    m = d["stars"][k]; n = sum(m.get(str(i), 0) for i in range(1, 6))
                    if n: L.append(f"• {_feat_name(k)}: {_ar('%.1f' % (sum(i * m.get(str(i), 0) for i in range(1, 6)) / n))} ({_ar(n)} تقييم)")
                inqs = [e for e in entries if e.get("type") == "inquiry" and e.get("text")]
                if inqs:
                    L += ["", "اقتراحات واستفسارات:"]
                    for e in inqs[-3:]: L.append(f"• {_feat_name(e.get('kind'))}: {str(e['text'])[:70]}")
            else:
                L.append("لا توجد تقييمات بعد.")
            reps = store.get("reports.json") if store.ON else None
            L.append("")
            if isinstance(reps, dict) and reps:
                def _day_of(ts): return time.strftime("%Y-%m-%d", time.gmtime((ts or 0) + 7200)) if ts else ""
                n_today = sum(1 for r in reps.values() if isinstance(r, dict) and _day_of(r.get("ts")) == today)
                def _rid(x):
                    try: return int(x)
                    except Exception: return 0
                L += [f"🐞 البلاغات: اليوم {_ar(n_today)}، الإجمالي {_ar(len(reps))}", "", "آخر البلاغات:"]
                for rid in sorted(reps, key=_rid)[-3:]:
                    r = reps[rid]
                    if not isinstance(r, dict): continue
                    u = users.get(str(r.get("cid"))) or {}
                    L.append(f"• {_clean_name(u.get('name')) or 'مستخدم'}: {str(r.get('text'))[:70]}")
            else:
                L.append("🐞 لا توجد بلاغات.")
    return _rtl(L)

ERRLOG = {}      # (function, error type) -> [count, last time]; only in memory, shown in the owner stats
def _elog(extra=""):
    """Log a caught error as ONE clear line (time, where, what) plus the traceback, and count it. Must never raise.

    extra: النص الحقيقي اللي جاي من برّه (نص المنصة نفسها مثلاً) — بيتطبع في نفس السطر، عشان السبب يتقرا مش يتخمّن.
    """
    try:
        et, ev, _tb = sys.exc_info(); fn = sys._getframe(1).f_code.co_name; k = (fn, getattr(et, "__name__", "?"))
        e = ERRLOG.setdefault(k, [0, 0]); e[0] += 1; e[1] = time.time()
        tail = (" | " + str(extra)[:400].replace("\n", " ")) if extra else ""
        print("[ERR] %s %s %s: %s%s" % (time.strftime("%H:%M:%S", time.gmtime(time.time() + 7200)), fn, k[1], str(ev)[:160].replace("\n", " "), tail), flush=True)
        traceback.print_exc()
    except Exception: pass
def _errs_line():
    tot = sum(v[0] for v in ERRLOG.values())
    if not tot: return "أخطاء اتعالجت تلقائيًا من آخر تشغيل: " + _ar(0)
    top = sorted(ERRLOG.items(), key=lambda kv: -kv[1][0])[:3]
    return "أخطاء اتعالجت تلقائيًا من آخر تشغيل: " + _ar(tot) + " (" + "، ".join(f"{k[0]} {_ar(v[0])}" for k, v in top) + ")"
def _stats_home_text():
    feats, days, users = _stats_collect()
    base = time.time() + 7200
    xt = days.get(_stats_day(), {"new": set(), "active": set(), "uses": 0})
    wk = set()
    for i in range(7):
        x = days.get(time.strftime("%Y-%m-%d", time.gmtime(base - i * 86400)))
        if x: wk |= x["active"]
    return _rtl(["📊 إحصائيات مكتب الأستاذ", "", f"إجمالي المستخدمين: {_ar(len(users))}", f"نشطون اليوم: {_ar(len(xt['active']))}",
                 f"نشطون هذا الأسبوع: {_ar(len(wk))}", f"إجمالي العمليات: {_ar(sum(feats.values()))}", _errs_line(), "", "اختر القسم الذي تريد عرضه:"])

def _stats_rows():
    return ([[(t, "st:" + k)] for k, t in _STAT_SECS]
            + [[("🎁 إضافة نقاط لحساب", "cmo:give")], [("📊 نقاط الحسابات", "cmo:pstats")], [("👥 العملاء", "cmo:cu:0")],
               [("🐞 البلاغات", "rp:list")], [("💾 نسخة احتياطية الآن", "bk:now")]])

def stats_screen(cid, sec=""):
    """Owner stats: a short summary with one button per section; each section is its own screen with back."""
    if cid != OWNER: return menu(cid)
    if sec in dict(_STAT_SECS):
        return ask(cid, _stats_part(sec), [[("↩️ رجوع للإحصائيات", "st:home")]], push=False)
    return ask(cid, _stats_home_text(), _stats_rows(), push=False)

def _stats_report():
    return _stats_home_text()


_HEAVY_LAST = {}   # cid -> when that customer last had a heavy build start
def _next_heavy_head():
    """The heavy request that goes next: the customer whose turn it is, not the oldest job in the system.
    Turns are ordered by who last had a heavy build start, so one customer's backlog interleaves with everyone
    else's instead of running as a block. The same customer twice in a row only when nobody else is waiting.
    A request waiting for capacity is not in the running for the slot, so it never holds it against anyone else."""
    best, best_key = None, None
    now = time.time()
    for c, q in QUEUE.items():
        if not q or q[0]["fn"] not in HEAVY_FNS: continue
        it = q[0]
        if float(it.get("defer_until") or 0) > now: continue
        key = (_HEAVY_LAST.get(c, 0.0), it.get("ts") or 0.0, str(c))
        if best_key is None or key < best_key: best, best_key = it, key
    return best


def _start_item(cid, item):
    threading.Thread(target=_exec_item, args=(cid, item), daemon=True).start()
# A kind of content with no allowed provider at all is a permanent answer, not a wait: saying "not supported now" is
# honest, while a request kept forever promises something that will never come.
NOROUTE_AR = {
    "image": "📷 الصور مش مدعومة دلوقتي، فمش هقدر أشتغل عليها. ابعته PDF أو Word أو نص وأنا أكمّل.",
    "other": "🎙 النوع ده من الملفات مش مدعوم دلوقتي. ابعته PDF أو Word أو نص وأنا أكمّل.",
    "text": "📄 الملف ده مش مدعوم دلوقتي. ابعته PDF أو Word أو نص واضح وأنا أكمّل.",
}
def _noroute_text(kind=""):
    """What the customer is told when no provider is allowed for this kind: never the "kept for you" wording."""
    return NOROUTE_AR.get(str(kind or ""), "⏸️ النوع ده مش مدعوم دلوقتي، فمش هقدر أشتغل عليه. ابعته PDF أو Word أو نص.")
def _exec_item(cid, item):
    paid = (item.get("spec") or {}).get("_paid")
    W = watchdog.begin(cid, item["fn"], paid)
    try:
        if paid and not CU.before(cid, paid):
            active.pop(cid, None); _pump_queue(cid); return
        CU.OUTCOME.pop(cid, None)
        _prev_wait = llm.on_wait[0]
        def _exec_wait(m):   # a provider that keeps the request waiting is a real delay, and it is said as one
            _delay_why(cid, "المزوّد بطيء في الرد، ومستني منه")
            if _prev_wait: _prev_wait(m)
        llm.on_wait[0] = _exec_wait
        try: BUILDERS[item["fn"]](cid, item.get("spec") or {})
        finally: llm.on_wait[0] = _prev_wait
        if W["dead"]: CU.OUTCOME.pop(cid, None)   # the watchdog already failed and released this request: never charge it
        elif paid and item["fn"] != "job": CU.finish(cid, paid, CU.OUTCOME.pop(cid, False))
        if not W["dead"] and item.get("qid"):
            _order_note(cid, item["qid"], item.get("label") or "", "done", nxt="الملفات وصلتك في رسالة لوحدها.")
    except llm.CapacityError as ex:
        # the work is fine, the capacity is not: keep the request and come back to it. Never a failure, never "send it again".
        # Unless no provider is allowed for this kind at all (permanent): then waiting cannot help, so it is said plainly.
        if W["dead"]: return
        active.pop(cid, None)
        if getattr(ex, "permanent", False):
            _why = _noroute_text(getattr(ex, "kind", ""))
            _order_fail(cid, item.get("label"), "no provider is allowed for this kind of content")
            if item.get("qid"): _order_note(cid, item["qid"], item.get("label") or "", "failed", reason=_why)
            if paid and item["fn"] != "job": CU.finish(cid, paid, False)
            send(cid, _why)
            _pump_queue(cid)
            return
        _defer_item(cid, item, str(ex))
    except Exception:
        if W["dead"]: return
        _elog(); active.pop(cid, None)
        _why = "مشكلة مؤقتة عندي في التخزين، مش في ملفك" if type(sys.exc_info()[1]).__name__ == "StoreError" else "خطأ داخلي وأنا بنفّذ الطلب"
        _order_fail(cid, item.get("label"), _why)
        if item.get("qid"): _order_note(cid, item["qid"], item.get("label") or "", "failed", reason=_why)
        if paid and item["fn"] != "job": CU.finish(cid, paid, False)
        if type(sys.exc_info()[1]).__name__ == "StoreError":   # not the user's file: say it is temporary instead of asking for a resend
            send(cid, _err_text(sys.exc_info()[1])); _pump_queue(cid); return
        _e = _rs(cid, "error")
        send(cid, (_e + "\n" if _e else "") + "لو كان فيه ملف مرفوع، ابعته تاني من فضلك.")
        _pump_queue(cid)
    finally:
        ORDER_OF.pop(cid, None)
        watchdog.end(cid, W)
        if item["fn"] in HEAVY_FNS:
            with QLOCK: HEAVY_ACT[0] = max(0, HEAVY_ACT[0] - 1)
            _pump_all()
DEFER_FIRST = 30 * 60      # first wait when a request finds no capacity
DEFER_CAP = 12 * 3600      # longest wait between two tries
DEFER_STOP_TRIES = 6       # tries after which the request is closed with a plain answer: "kept forever" is worse.
                           # One bound only: 30m + 1h + 2h + 4h + 8h is at most ~15.5 hours before the sixth try, so no
                           # second cap can fire first and no number here is dead code.
DEFER_STOP_MSG = ("⏸️ الطلب ده مش هينفع يتنفذ دلوقتي: مفيش سعة كافية، ومحاولاتي خلصت. "
                  "مش هيتخصم منك حاجة. جرّب تبعته تاني بعد شوية.")
def _defer_item(cid, item, why=""):
    """No capacity right now (the daily quota is spent, or no provider is allowed to see this file): keep the request and
    run it later. The request is not a failure and the customer is never asked to send it again; it goes back in front of
    the queue so anything they sent after it does not overtake it."""
    item = dict(item or {})
    tries = int(item.get("tries") or 0) + 1
    wait = min(DEFER_FIRST * (2 ** (tries - 1)), DEFER_CAP)
    item["tries"] = tries
    item["defer_until"] = time.time() + wait
    item["defer_why"] = " ".join(str(why or "").split())[:160]
    _paid = (item.get("spec") or {}).get("_paid")
    if _paid:
        # Nothing is charged for a request that has not run, so the hold goes back now; the retry then takes its own
        # hold under a new key, because a released key never covers new work (commerce.hold refuses it).
        _p = list(_paid)
        if len(_p) >= 4: _p[3] = "%s-d%d" % (_p[3], tries)
        item["spec"] = dict(item.get("spec") or {}); item["spec"]["_paid"] = _p
        try: watchdog.release_holds(CU.C, _paid)      # CU.C: the ledger module, not the UI
        except Exception: _elog()
    if tries >= DEFER_STOP_TRIES:
        # kept forever is worse than said plainly: the request is closed here and the customer is told why. The chat is
        # pumped too, or a request waiting behind this one would sit behind a queue entry that no longer exists.
        _why = "no capacity after %d tries" % tries
        _order_fail(cid, item.get("label"), _why)
        if item.get("qid"):
            _order_note(cid, item["qid"], item.get("label") or "", "failed",
                        reason="مفيش سعة كافية، والمحاولات خلصت")
        send(cid, DEFER_STOP_MSG)
        _pump_queue(cid)
        return True
    with QLOCK:
        QUEUE.setdefault(cid, []).insert(0, item)
    _queue_save(cid)
    if tries == 1:   # said once: repeating it on every retry is noise, and the warning and the close come after it
        if item.get("qid"):
            _order_note(cid, item["qid"], item.get("label") or "", "received",
                        nxt="الطلب محفوظ ومش هيتلغى: مفيش سعة كافية دلوقتي، وهيتنفذ تلقائي بعد شوية.")
        else:
            send(cid, "⏳ طلبك محفوظ ومش هيتلغى: مفيش سعة كافية دلوقتي، وهيتنفذ تلقائي بعد شوية. مش محتاج تبعت حاجة تاني.")
    if tries == DEFER_STOP_TRIES - 1:
        send(cid, "⏳ الطلب لسه محفوظ عندي، بس التنفيذ اتأخر أكتر من المتوقع. محاولة أخيرة وهيبقى عندك رد واضح.")
    _pump_later(cid, wait)
    return True


def _pump_all():
    """Give every queued user a chance to start: light jobs freely, the oldest heavy job when the heavy slot is free."""
    for c in list(QUEUE):
        try: _pump_queue(c)
        except Exception: _elog()
_PUMP_TIMERS = {}   # cid -> the timer that will try this chat again when its waiting request is due
def _pump_later(cid, wait):
    """Come back to this chat when the request it is holding is due. One timer per chat, never raises."""
    wait = max(1.0, min(float(wait), 12 * 3600.0))
    with _QLOCK2:
        if _PUMP_TIMERS.get(cid): return False
        t = threading.Timer(wait, _pump_due, args=(cid,))
        t.daemon = True
        _PUMP_TIMERS[cid] = t
    t.start()
    return True
def _pump_due(cid):
    with _QLOCK2: _PUMP_TIMERS.pop(cid, None)
    try: _pump_queue(cid)
    except Exception: _elog()
def _pump_queue(cid):
    """Start the next queued request when the chat goes idle; each result is sent when done.
    A request that was put back for lack of capacity waits for its own turn in time and is then tried again."""
    with QLOCK:
        if cid in active: return
        q = QUEUE.get(cid) or []
        if not q: return
        head = q[0]
        wait = float(head.get("defer_until") or 0) - time.time()
        if wait > 0:
            _pump_later(cid, wait)
            return
        if head["fn"] in HEAVY_FNS:
            if HEAVY_ACT[0] >= HEAVY_MAX or _next_heavy_head() is not head: return   # wait for the heavy slot and for this customer's turn
            HEAVY_ACT[0] += 1
            _HEAVY_LAST[cid] = time.time()
        item = q.pop(0)
        if q: QUEUE[cid] = q
        else: QUEUE.pop(cid, None)
        active[cid] = {}   # reserve before the thread starts
        if item.get("qid"): ORDER_OF[cid] = (item["qid"], item.get("label") or "")
    _queue_save(cid)
    if item.get("qid"):
        _order_note(cid, item["qid"], item.get("label") or "", "running", nxt="هبعتلك الملفات في رسالة لوحدها أول ما تخلص.")
    else:
        send(cid, UI.run("بدأت التنفيذ", item.get("label")))
    _start_item(cid, item)
def start_or_queue(cid, fn_name, spec, label):
    """Run the request now if the chat is idle; otherwise enqueue it (persisted) with a position notice and a cancel button."""
    if fn_name in FILE_UNIT_FNS and _is_file_translate(spec.get("msg")) and "_units" not in spec and not (spec.get("text") or "").strip():
        if not _prep_translate(cid, spec): return True
    if CU.gate(cid, fn_name, spec, label): return True   # owner-test mode: price screen / payment first
    if usage_check(cid, _req_sig(fn_name, spec, label)): return True   # the cap is reached and the user has been told
    _stats_touch(cid, feature=fn_name)
    try: CRM.requested(cid, fn_name, label)          # the customer file counts what was really requested
    except Exception: _elog()
    with QLOCK:
        heavy_free = fn_name not in HEAVY_FNS or (HEAVY_ACT[0] < HEAVY_MAX and _next_heavy_head() is None)
        # a chat that still has a request waiting keeps its order: the new request goes behind it, even when the waiting
        # one was put back for lack of capacity. Otherwise a later tap would jump ahead of an older request.
        if cid not in active and heavy_free and not QUEUE.get(cid):
            active[cid] = {}   # atomic check+reserve
            if fn_name in HEAVY_FNS:
                HEAVY_ACT[0] += 1
                _HEAVY_LAST[cid] = time.time()   # this customer just had a heavy build: their next one goes behind everyone waiting
            queued = False
        else:
            # no cap here: a request that was sent is never refused and never dropped, however busy the bot is
            q = QUEUE.setdefault(cid, [])
            qid = f"q{int(time.time() * 1000)}"
            q.append({"qid": qid, "fn": fn_name, "spec": spec, "label": label, "ts": time.time()})
            queued = True
            n = len(q)
    if queued:
        _queue_save(cid)      # outside the lock: a slow store write never holds up the next customer
        _order_note(cid, qid, label, "received", nxt="هبدأ فيه أول ما الشغل اللي قبله يخلص، وهبعتلك أول ما يبدأ.",
                    rows=[[("❌ إلغاء الطلب", "qcx:" + qid)], [("📦 طلباتي", "o:orders")]])
        return True
    _start_item(cid, {"fn": fn_name, "spec": spec, "label": label})
    return False
def resume_queues():
    """Reload persisted queues after a restart and pump them (running jobs resume first via resume_jobs)."""
    try:
        for rec in store.listdir("queue"):
            cid = rec.get("cid"); items = rec.get("items") or []
            if cid and items: QUEUE[cid] = items
        for cid in list(QUEUE):
            n = len(QUEUE[cid])
            send(cid, f"♻️ البوت اتعاد تشغيله وعندك {n} طلب محفوظ، هكمّلهم واحد ورا التاني.")
            _pump_queue(cid)
    except Exception: _elog()
def cv_ask(cid, st):
    """Ask the current CV question (with a skip button for optional fields), or polish when done."""
    s = st["cvs"]
    if s.stage == "confirm" or s.next_question() is None: return cv_polish(cid, st)
    q = s.next_question()
    rows = [[("⏭ " + q["buttons"][0]["label"], "cvskip")]] if q["buttons"] else []
    _qs = [x for x in modE_questions(s.lang) if x["key"] != "lang"]
    _n = next((i + 1 for i, x in enumerate(_qs) if x["key"] == q["key"]), 1)
    ask(cid, f"❓ سؤال {_n} من {len(_qs)}\n\n" + q["text"], rows)
def modE_questions(lang):
    import modE_cv as modE
    return modE.questions(lang)
CV_LAST = {}   # cid -> last polished Arabic CV (for the English-version button)
def _cv_files(res):
    """modE returns plain path strings; run_feature needs {path, caption} dicts."""
    res["files"] = [f if isinstance(f, dict) else {"path": f, "caption": os.path.basename(f)} for f in res.get("files") or []]
    return res
def cv_polish(cid, st):
    """Polish the collected answers (model rephrases, facts guarded) then show Confirm/Edit."""
    send(cid, "⏳ لحظة، برتّب البيانات وحسّن الصياغة من غير ما أضيف أي معلومة...")
    def work():
        try:
            res = st["cvs"].summary(progress=lambda m: None)
            if res.get("unpolished"):
                st["await"] = "cv:unpolished"
                return ask(cid, "⚠️ تحسين الصياغة مش متاح دلوقتي، فبياناتك ظاهرة زي ما كتبتها بالظبط من غير تعديل.\nتحب أحاول أحسّن الصياغة تاني ولا أكمّل بالنص زي ما هو؟",
                           [[("🔁 حاول تحسين الصياغة تاني", "cvpolish")], [("✍️ كمّل بالنص زي ما هو", "cvraw")]])
            st["await"] = "cv:confirm"
            ask(cid, res["text"][:3700], [[("✅ تأكيد وإنشاء الملفات", "cvok")], [("✏️ تعديل حقل", "cvedit")]])
        except Exception:
            _elog(); state.pop(cid, None); send(cid, "حصل خطأ أثناء تجهيز البيانات، جرّب تاني من القائمة.")
    threading.Thread(target=work, daemon=True).start()
def status_text(a, t0, est):
    """The one status line for a running job. A percentage appears only when the work itself reports countable parts
    (d of t), and the estimate only from the speed those parts measured: nothing here is moved by the clock, because a
    bar that fills on its own is a promise the bot cannot keep."""
    el = int(time.time() - t0)
    last = a.get("last") or "بدأت"
    parts = a.get("parts") or ()
    d, t = (parts[0], parts[1]) if len(parts) == 2 else (0, 0)
    lines = [f"⏳ {last}"]
    if a.get("why"): lines.append("السبب: " + str(a["why"]))   # only a reason the execution itself reported
    if t and d > 0:
        p = 100 if d >= t else max(1, int(100 * d / t))
        lines.append("▓" * (p // 10) + "░" * (10 - p // 10) + " " + _ar("%d%%  (%d من %d)" % (p, d, t)))
        if d >= t:
            lines.append("المتبقي: لحظات")
        elif a.get("tw0"):
            lines.append(_left_text(int((time.time() - a["tw0"]) / d * (t - d))))
    else:
        lines.append("من غير نسبة مئوية: الخدمة دي مش بتبلّغني بأجزاء قابلة للقياس، فمش هخترعلك رقم.")
    lines.append("مضى " + _ar("%d:%02d" % (el // 60, el % 60)))
    return "\n".join(lines)
def run_job(cid, job, jid=None, cache0=None, resumed=0):
    hist_begin(cid)
    jid = jid or f"{int(time.time())}-{cid}"; cache = None
    try: router.set_job(jid, cid, (job or {}).get("type") or "job")   # every provider row carries the job id, a hashed chat id and the service
    except Exception: pass
    try:
        _gen = WD_GEN.get(cid, 0)
        pages = int(job["pages"]); est = 100 + pages * 18   # rough total seconds, refined as stages finish
        t0 = time.time(); a = active[cid]; a.clear(); a.update(pct=3, stop=False, pages=pages)
        r = tg("sendMessage", chat_id=cid, text=status_text(a, t0, est)); mid = (r.get("result") or {}).get("message_id")
        def beat():
            while not a["stop"]:
                time.sleep(15)
                if a["stop"] or not mid: break
                tg("editMessageText", chat_id=cid, message_id=mid, text=status_text(a, t0, est))
        threading.Thread(target=beat, daemon=True).start()
        def prog(m):
            a["last"] = m; a["waiting"] = False
            if "أضبط عدد الصفحات" in m: _review_note(cid, m)   # the real check before delivery, not a made-up stage
            if "أضبط" in m and not a.get("t88"): a["t88"] = time.time()
            if "أكتب المقدمة" in m and not a.get("tw0"): a["tw0"] = time.time()
            mm = re.match(r"@w (\d+)/(\d+)", m)
            if mm:
                d, t = int(mm.group(1)), int(mm.group(2)); a["parts"] = (d, t); a["last"] = "أكتب الأجزاء: خلّصت %s من %s" % (_ar(d), _ar(t)); a["pct"] = max(a["pct"], 40 + int(45 * d / t)); m = a["last"]
            for key, p in (("الخطة", 10), ("المراجع", 25), ("أكتب المقدمة", 40), ("أضبط", 88)):
                if key in m: a["pct"] = max(a["pct"], p)
            if mid: tg("editMessageText", chat_id=cid, message_id=mid, text=status_text(a, t0, est))
        res = None
        record = {"jid": jid, "cid": cid, "job": job, "status": "running", "resumed": resumed, "started": time.time()}
        cache = store.Cache(jid, record, cache0); cache.flush_now()
        if resumed:
            n = sum(1 for k in cache if k.startswith("sec:") or k in ("intro", "concl"))
            send(cid, f"♻️ البوت اتعاد تشغيله من شوية، ورجعت كملت شغلك من آخر نقطة محفوظة (الخطة والمراجع و{n} جزء جاهزين). مش محتاج تعيد الطلب.")
        _wflag = [False]; _wsum = [0.0]
        def _note_wait(m):
            _wflag[0] = True; a["last"] = m; a["waiting"] = True
            _delay_why(cid, "المزوّد بطيء في الرد، ومستني منه")
        llm.on_wait[0] = _note_wait
        waits = [30, 60, 120, 300, 300, 300, 300, 300]; nw = 0; other = 0; deadline = time.time() + 75 * 60
        while True:
            try:
                _avoid = {"title": str(job.get("_avoid_title") or ""), "heads": [str(h) for h in (job.get("_avoid_heads") or [])][:20]} if job.get("_variant") else None
                # the store decides which writer answers this job, and both return the same shape
                _build = engine_flag.pick(pipeline.build, pipeline.build_with_engine, cid)
                res = _build(job["topic"], job["field"], job["type"], int(job["pages"]), job.get("language") or "ar",
                                     {"university": job.get("university") if job.get("university") != "-" else "", "faculty": job.get("faculty") if job.get("faculty") != "-" else "", "logo": logo_for(job.get("university")), **cover_meta(job)}, tempfile.mkdtemp(), prog, cache, avoid=_avoid, custom=job.get("custom")); break
            except llm.CapacityError: raise   # no capacity: keep the request and come back, never fail it
            except llm.LLMError as ex:
                print("LLMError:", ex, flush=True)
                if nw >= len(waits) or time.time() > deadline: raise
                w = waits[nw]; nw += 1; d, t = a.get("parts", (0, 0))
                a["waiting"] = True; _wflag[0] = True; _wsum[0] += w
                _delay_why(cid, "مفيش رد من المزوّد، بحاول تاني")
                for k in range(w, 0, -5):
                    a["last"] = f"⏳ جاري التجهيز، لسه شوية بسيطة" + (f" (محفوظ لحد دلوقتي: {d} من {t} جزء)" if t else "")
                    time.sleep(5)
            except Exception:
                _elog(); other += 1
                if other >= 3: raise
                a["last"] = "حصلت مشكلة داخلية، هرجع أحاول من آخر نقطة محفوظة"; time.sleep(5)
        a["stop"] = True; a["pct"] = 100; a["last"] = "تم الانتهاء ✅"
        if not _wd_alive(cid, _gen):
            print("[wd] stopped research finished after the watchdog: nothing delivered (chat %s)" % (cid,), flush=True)
            return
        el = int(time.time() - t0)
        try:
            if mid: tg("editMessageText", chat_id=cid, message_id=mid, text=f"✅ تم الانتهاء\n{'▓' * 10} 100%\nالمدة الفعلية: {el // 60}:{el % 60:02d}")
        except Exception: _elog()
        send(cid, f"جاهز. «{res['title']}»\nعدد الصفحات الفعلي بعد الإخراج: {res['pages']} (المطلوب {job['pages']}).\nالمراجع الموثقة: {res['refs']} (عربي {res.get('refs_ar', 0)}، أجنبي {res.get('refs_en', 0)}؛ كل DOI اتفتح وتطابق العنوان والمؤلفين).\n" + integrity_note(res.get("integrity") or {}))
        _ok = sendfile(cid, res["docx"], "Word")
        _ok = sendfile(cid, res["pdf"], "PDF") and _ok
        if not _ok:   # one of the two files did not reach the user: not a delivered job (no work-log entry, no charge, no rating prompt); sendfile already told them
            _HOUT.pop(cid, None); return
        hist_commit(cid, job.get("type", "research"), res.get("title", ""))
        _record_job(cid, job, res["title"], res["pages"], secs=el, wait_s=_wsum[0], waited=_wflag[0], resumed=resumed)
        try:   # remember this delivery so a later plain-text 'one more on the same topic' can build a different version
            with _LR_LOCK:
                _LAST_RESEARCH[cid] = {"job": {k: v for k, v in job.items() if not str(k).startswith("_")}, "title": res.get("title") or "", "heads": list(res.get("heads") or []), "ts": time.time()}
                if len(_LAST_RESEARCH) > 500: _LAST_RESEARCH.pop(next(iter(_LAST_RESEARCH)))
        except Exception: _elog()
        CU.OUTCOME[cid] = True
        rate_ask(cid, "job")
    except llm.CapacityError: raise   # no capacity: keep the request and come back, never fail it
    except llm.LLMError:
        send(cid, "⏸️ التجهيز وقف مؤقتاً لظرف خارجي عنّا ومقدرتش أكمّل الملف ده. ماتخصمش منك حاجة. جرّب تاني بعد شوية من القائمة، وهبدأ الطلب من الأول.")
    except Exception:
        _elog(); _e = _rs(cid, "error"); send(cid, (_e + "\n" if _e else "") + "سجّلت تفاصيل المشكلة عشان تتصلح. ابعت الطلب تاني من القائمة من فضلك.")
    finally:
        if cid in active: active[cid]["stop"] = True
        active.pop(cid, None)
        try:
            if cache is not None: cache.close()
        except Exception: _elog()
        if jid: store.delete(f"jobs/{jid}.json")
        _okj = CU.OUTCOME.pop(cid, False)
        CU.finish(cid, job.get("_paid"), _okj)
        try: CRM.job_end(cid, _okj)
        except Exception: _elog()
        _pump_queue(cid)

_GENERIC_NAMES = {"file", "document", "doc", "photo", "image", "img", "scan", "untitled", "new document", "formatted", "rewritten", "translation", "research"}
_KIND_SUFFIX = {"summarize": "ملخص", "rewrite": "إعادة صياغة", "format": "منسق", "pptx": "عرض تقديمي", "quiz": "أسئلة", "grammar": "تدقيق لغوي",
                "similarity": "تقرير التشابه", "translate": "ترجمة", "convert": "محوّل"}
def _subject_of(text="", path=""):
    """What a job is about, for file names and the work log: the original file name when it means something, else the first meaningful words of the content."""
    try:
        if path:
            base = os.path.splitext(os.path.basename(str(path)))[0].strip()
            low = re.sub(r"[\W_\d]+", " ", base.lower()).strip()
            if low and low not in _GENERIC_NAMES and not re.fullmatch(r"(img|image|photo|doc|file|scan|tmp)?[\s_\-]*[0-9a-f\-]{6,}", base.lower()): return base[:80]
        t = re.sub(r"https?://\S+", " ", str(text or ""))
        for line in t.splitlines():
            words = [w for w in re.split(r"\s+", re.sub(r"[#*_>`\[\]()|~=\-]+", " ", line).strip()) if w]
            if len(words) >= 2 or (words and len(words[0]) >= 4):
                out = []
                for w in words:
                    if sum(len(x) + 1 for x in out) + len(w) > 50: break
                    out.append(w)
                    if len(out) >= 8: break
                return " ".join(out).strip(" :،؛,.-")
    except Exception: pass
    return ""
def _rename_for_subject(files, subject, kind):
    """Give delivered files the subject as their name (plus a short type word so a summary never looks like the original). Failures keep the old names."""
    if not subject or not files: return files
    try:
        suf = _KIND_SUFFIX.get(kind or "", ""); base = pipeline.safe_filename(subject, 50, "")
        if not base: return files
        used = set(); out = []
        for f in files:
            p = f.get("path") or ""; ext = os.path.splitext(p)[1]
            if not p or not os.path.exists(p): out.append(f); continue
            stem = f"{base} - {suf}" if suf else base; n = stem; i = 2
            while (n + ext) in used or (os.path.exists(os.path.join(os.path.dirname(p), n + ext)) and os.path.join(os.path.dirname(p), n + ext) != p):
                n = f"{stem} ({i})"; i += 1
            np_ = os.path.join(os.path.dirname(p), n + ext)
            try:
                if np_ != p: os.replace(p, np_)
                used.add(n + ext); out.append(dict(f, path=np_))
            except Exception: out.append(f)
        return out
    except Exception: return files
def run_feature(cid, title, fn, kind="", subject="", rename=True):
    """Run a module call fn(progress)->dict(files,text,notes) in a thread with an honest status message; never raises to the user."""
    try: router.set_job("f-%d-%s" % (int(time.time()), cid), cid, kind or "feature")   # same tagging for module jobs, with the service named
    except Exception: pass
    hist_begin(cid)
    a = active.setdefault(cid, {}); a.clear(); a.update(pct=3, stop=False, last=title, pages=0, generic=True)
    _gen = WD_GEN.get(cid, 0)
    t0 = time.time(); r = tg("sendMessage", chat_id=cid, text=status_text(a, t0, 60)); mid = (r.get("result") or {}).get("message_id")
    def beat():
        while not a["stop"]:
            time.sleep(10)
            if a["stop"] or not mid: break
            tg("editMessageText", chat_id=cid, message_id=mid, text=status_text(a, t0, 60))
    threading.Thread(target=beat, daemon=True).start()
    def prog(m):
        mm = re.match(r"@w (\d+)/(\d+)", m)
        if mm:
            d, t = int(mm.group(1)), int(mm.group(2)); a["parts"] = (d, t); a.setdefault("tw0", time.time()); a["last"] = f"{title}: خلّصت {d} من {t}"; a["pct"] = max(a["pct"], 5 + int(90 * d / max(t, 1)))
        else: a["last"] = m
    try:
        res = fn(prog)
        a["stop"] = True
        if not _wd_alive(cid, _gen):
            # the watchdog already told this customer the request was stopped and nothing was charged: it stays that way
            print("[wd] stopped request finished after the watchdog: nothing delivered (chat %s, %s)" % (cid, title), flush=True)
            CU.OUTCOME[cid] = False
            return None
        sent_ok = True
        if rename and subject and res.get("files"): res["files"] = _rename_for_subject(res["files"], subject, kind)
        for f in res.get("files") or []:
            if not sendfile(cid, f["path"], f.get("caption", "")): sent_ok = False
        if not sent_ok: raise _DeliveryFailed()
        if mid: tg("editMessageText", chat_id=cid, message_id=mid, text=UI.ok("تم التنفيذ", "الملفات جاهزة فوق 👆"))
        if res.get("text"): send(cid, res["text"][:3900])
        if res.get("notes"): send(cid, "ملاحظات: " + str(res["notes"])[:900])
        res_out = res
        hist_commit(cid, kind or "other", subject or title, res.get("text") or "")
    except llm.NoRouteError as ex:
        # a kind of content with no allowed provider at all: the plain answer, never "it was delayed, try again"
        _elog(); a["stop"] = True
        send(cid, _noroute_text(getattr(ex, "kind", "")))
        res_out = None
    except Exception as ex:
        _elog(); a["stop"] = True
        if not isinstance(ex, _DeliveryFailed):   # a failed delivery was already explained by sendfile
            send(cid, "⏳ " + ("التجهيز اتأخر شوية لظرف خارجي، جرّب تاني بعد دقائق وهيكمّل عادي." if isinstance(ex, llm.LLMError) else "الملف مش مقروء: اتأكد إنه PDF أو Word أو نص واضح، وجرّب تاني."))
        res_out = None
    finally:
        if active.get(cid) is a: active.pop(cid, None)   # never clear a request that replaced this one
    CU.OUTCOME[cid] = res_out is not None
    if res_out is not None: rate_ask(cid, kind)
    elif not QUEUE.get(cid): ask(cid, "تحب تعمل حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
    _pump_queue(cid)
    return res_out
def get_file(msg):
    """Download a document/photo from a Telegram message into a temp dir; returns (path, mime) or (None, None)."""
    d = msg.get("document")
    if d:
        name = os.path.basename(str(d.get("file_name") or "file").replace("\\", "/").replace("\x00", "")).strip().strip(".") or "file"; path = os.path.join(tempfile.mkdtemp(), name); open(path, "wb").write(download(d["file_id"])); return path, d.get("mime_type", "")
    if msg.get("photo"):
        path = os.path.join(tempfile.mkdtemp(), "photo.jpg"); open(path, "wb").write(download(msg["photo"][-1]["file_id"])); return path, "image/jpeg"
    return None, None
def do_similarity(cid, msg, text):
    import modA_similarity
    path, mime = get_file(msg); src = {"path": None, "text": None}
    if path and mime.startswith("image/"):
        src["text"] = llm.ask("استخرج كل النص الموجود في الصورة كما هو بدون أي تعليق.", media=("image/jpeg", open(path, "rb").read()), fc="similarity:ocr")
    elif path: src["path"] = path
    elif text and len(text.split()) >= 30: src["text"] = text
    else: return send(cid, "ابعتلي ملف PDF أو Word أو صورة، أو الصق النص (30 كلمة على الأقل).")
    wd = tempfile.mkdtemp()
    run_feature(cid, "فحص التشابه", lambda prog: modA_similarity.check_similarity(src, wd, prog), "similarity", subject=_subject_of(src.get("text") or "", src.get("path") or ""))
def _transcript_of(msg, text):
    media = media_of(msg)
    if media:
        try:
            j = pipeline.classify("", media)
            return (j.get("text") or j.get("topic") or "").strip()
        except Exception: return ""
    return (text or "").strip()
FT_MAX_BYTES = 15 * 1048576
FILE_UNIT_FNS = ("translate", "summarize", "rewrite")   # every service that reads the whole file and is priced by its size
def _is_file_translate(msg):
    d = (msg or {}).get("document")
    return bool(d) and not str(d.get("mime_type", "")).startswith("audio/") and not (d.get("file_name") or "").lower().endswith(AUDIO_EXT)
def _prep_translate(cid, spec):
    """Download the file once and count its real pages/slides/sheets so the price is true. False = request refused (a message was sent)."""
    msg = spec.get("msg") or {}; d = msg.get("document") or {}
    if (d.get("file_size") or 0) > FT_MAX_BYTES:
        send(cid, "الملف كبير (أكتر من 15 ميجا). ابعته مضغوط أصغر أو على أجزاء."); return False
    try: path, _m = get_file(msg)
    except Exception: path = None
    if not path: send(cid, "مقدرتش أنزّل الملف. ابعته تاني."); return False
    import filetr
    kind, n = filetr.count_units(path)
    why = filetr.unreadable(path, kind)
    if why:
        # nothing to read in this file: say so before any price screen and before any hold, and charge nothing
        send(cid, {"empty": "الملف فاضي ومفيش فيه أي محتوى أقراه، ومش هيتخصم منك حاجة. ابعت الملف الصح.",
                   "locked": "الملف مقفول بكلمة سر ومقدرتش أفتحه، ومش هيتخصم منك حاجة. شيل كلمة السر وابعته تاني.",
                   "broken": "الملف تالف أو مش سليم فمقدرتش أفتحه، ومش هيتخصم منك حاجة. ابعته تاني أو حوّله PDF الأول."}.get(why, "مقدرتش أفتح الملف ده، ومش هيتخصم منك حاجة."))
        return False
    if kind == "pdf":
        import modB_convert
        if n > modB_convert.MAX_SCAN_PAGES and filetr.pdf_is_scan(path):
            send(cid, f"الملف ممسوح ضوئيًا وفيه {n} صفحة، وأقصى عدد بقراه في الملف الواحد {modB_convert.MAX_SCAN_PAGES} صفحة. "
                      "قسّمه لجزئين وابعتهم واحد ورا التاني، ومش هيتخصم منك حاجة على الطلب ده.")
            return False
    if kind == "corrupt": send(cid, "الملف ده تالف أو مش ملف Word سليم، فمقدرتش أفتحه. ابعته تاني أو حوّله PDF الأول، ومش هيتخصم منك حاجة."); return False
    if kind == "other": send(cid, "نوع الملف ده مش مدعوم. المدعوم: Word, PowerPoint, Excel, PDF, نصوص، وصور."); return False
    spec["_units"] = n; spec["_kind"] = kind; spec["_unit"] = {"pptx": "شرائح", "xlsx": "شيتات"}.get(kind, "صفحات")
    return True
def _ft_convert(direction, path, wd, prog=lambda m: None):
    return _convert_hard(direction, path, wd, prog)
def do_translate_file(cid, msg, lang):
    import filetr
    path, mime = get_file(msg)
    if not path: return send(cid, "مقدرتش أنزّل الملف. ابعته تاني.")
    def ask_(prompt, jm=False): return llm.ask(prompt, json_mode=jm, temperature=0.2, fc="translate:file")
    def ocr_(p): return llm.ask("استخرج كل النص الموجود في الصورة كما هو بدون أي تعليق.", media=("image/jpeg" if not p.lower().endswith(".png") else "image/png", open(p, "rb").read()), fc="translate:ocr")
    wd = tempfile.mkdtemp()
    def job(prog):
        r = filetr.translate_file(path, lang, ask_, wd, prog, convert=_ft_convert, ocr=ocr_)
        if not r.get("files"):   # nothing delivered: never counts as a finished (charged) job
            send(cid, (r.get("text") or "مقدرتش أترجم الملف ده.") + "\nمحدش اتخصم منك."); raise _DeliveryFailed()
        return r
    run_feature(cid, f"ترجمة الملف إلى {lang}", job, "translate", subject=_subject_of("", path), rename=False)
def do_translate(cid, msg, text):
    lang = pref_get(cid, "trans_lang", "English")
    if _is_file_translate(msg) and not (text or "").strip(): return do_translate_file(cid, msg, lang)
    src = _transcript_of(msg, text)
    if not src: return send(cid, "ابعتلي النص اللي عايز تترجمه (أو صوت أو صورة).")
    active[cid] = {"last": "بترجم"}
    try:
        out = llm.ask(f"Translate the text inside <text> into {lang}. Reply with the translation only: no explanations, no notes, no introductions, no advice. Names and proper nouns: transliterate them the standard natural way, never explain them. Short phrase in, one line out.\n<text>\n{src}\n</text>", fc=("translate:media" if any(msg.get(k) for k in ("document", "photo", "voice", "audio", "video_note")) else False))
        out = (out or "").strip()
        if not out: raise llm.LLMError("empty translation")
        if len(out) > 3500:
            _sj = _subject_of(src); path = os.path.join(tempfile.mkdtemp(), "translation.docx"); text_docx(out, path)
            path = (_rename_for_subject([{"path": path}], _sj, "translate")[0]["path"]) if _sj else path
            hist_begin(cid); _sent = sendfile(cid, path, _pol(cid, "done", "الترجمة", must=r"ترجم")); hist_commit(cid, "translate", _sj or "الترجمة")
        else:
            for chunk in _split_msg(out): send(cid, chunk)
            _sent = True
            hist_commit(cid, "translate", _subject_of(src) or "الترجمة", out)
        if _sent: CU.OUTCOME[cid] = True   # الترجمة وصلت: الحجز بيتسدد بدل ما يترجع برسالة «ماخلصش»
        rate_ask(cid, "translate")
    except llm.LLMError: send(cid, "⏳ في تأخير بسيط دلوقتي، جرّب تاني بعد دقيقة.")
    except Exception: _elog(); send(cid, "حصل خطأ، جرّب تاني.")
    finally: active.pop(cid, None)
def do_rewrite(cid, msg, text, mode):
    import modA_similarity
    src = _transcript_of(msg, text)
    if not src: return send(cid, "ابعتلي النص اللي عايز إعادة صياغته.")
    def fn(prog):
        out = modA_similarity.rewrite(src, mode, "ar" if _mostly_ar(src) else "en", prog)
        if not (out or "").strip(): raise llm.LLMError("empty rewrite")
        res = {"text": out, "files": [], "notes": "; ".join(getattr(modA_similarity, "LAST_NOTES", []) or [])}
        if len(out) > 3500:
            path = os.path.join(tempfile.mkdtemp(), "rewritten.docx"); text_docx(out, path)
            res["files"] = [{"path": path, "caption": "النص بعد إعادة الصياغة"}]
            res["text"] = "النص طويل فجهزتهولك في ملف Word."
        return res
    run_feature(cid, "إعادة صياغة (" + RW_LABELS.get(mode, mode) + ")", fn, "rewrite", subject=_subject_of(src))
def _format_fn(path, out, prog):
    prog("بنسق الملف…")
    if is_formatted_docx(path):
        prog("@w 1/1")
        return {"files": [{"path": path, "caption": "الملف كما هو"}],
                "text": "✅ الملف متنسق بالفعل بالتنسيق الأكاديمي، فرجعتهولك زي ما هو من غير أي تغيير. لو عايز خط أو حجم مختلف قولي.", "notes": ""}
    n = format_docx(path, out)
    prog("@w 1/1")
    f = dict(FMT_INFO.pop(out, {}))
    parts = [f"{f.get('paras', n)} فقرة"]
    if f.get("tables"): parts.append(f"{f['tables']} جدول ({f.get('cells', 0)} خانة)")
    return {"files": [{"path": out, "caption": "الملف بعد التنسيق"}],
            "text": ("✅ خلص التنسيق: " + " و ".join(parts) + ".\n"
                     "اللي اتغير: الخط (Times New Roman)، الحجم، المسافات بين السطور، المحاذاة والهوامش"
                     + ".\nالنص نفسه ماتغيرش. لو عايز خط أو حجم مختلف قولي."), "notes": ""}
def do_format(cid, msg):
    path, mime = get_file(msg)
    if not path or not (path.lower().endswith(".docx") or "wordprocessingml" in (mime or "")):
        return send(cid, "ابعتلي ملف Word (صيغة docx) عشان أنسقه.")
    out = os.path.join(tempfile.mkdtemp(), "formatted.docx")
    run_feature(cid, "تنسيق ملف", lambda prog: _format_fn(path, out, prog), "format", subject=_subject_of("", path))
TR_MAX_PARTS = 30   # 4 hours per file: beyond this the free tier cannot finish reliably
TR_CHUNK_SECONDS = 480   # 8-minute parts: small, reliable, and each one is sent as soon as it is done
_TR_PROMPT = ("Transcribe this audio exactly as spoken, word for word, with no comments, explanation or summary. "
              "The speaker may mix Arabic and English in the same sentence. Write Arabic speech in Arabic script. "
              "Write every English word, term, name, acronym, brand and number that is spoken in English in Latin letters exactly as spoken "
              "(for example: machine learning, regression, SPSS, p-value). Never transliterate English words into Arabic letters and never translate them. "
              "Keep the speaker's own wording and dialect. Add punctuation and paragraphs. "
              "If a part is not understandable write [غير واضح]. Return the transcript only.")
def _ffmpeg_exe():
    import shutil
    w = shutil.which("ffmpeg")
    if w: return w
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception: return None
def _audio_chunks(raw, mime, wd):
    """Split any audio into small mono mp3 parts. Returns (parts, total_seconds) or None when no ffmpeg is available."""
    import subprocess, re as _re
    ff = _ffmpeg_exe()
    if not ff: return None
    ext = {"audio/mp4": ".m4a", "audio/mpeg": ".mp3", "audio/ogg": ".ogg", "audio/x-m4a": ".m4a", "audio/wav": ".wav"}.get(mime, ".bin")
    src = os.path.join(wd, "in" + ext); open(src, "wb").write(raw)
    out = os.path.join(wd, "p_%03d.mp3")
    r = subprocess.run([ff, "-nostdin", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", "-f", "segment",
                        "-segment_time", str(TR_CHUNK_SECONDS), "-reset_timestamps", "1", out], capture_output=True, timeout=1500)
    parts = sorted(f for f in os.listdir(wd) if f.startswith("p_") and f.endswith(".mp3"))
    if r.returncode != 0 or not parts: return None
    tot = 0
    m = None
    for mm in _re.finditer(rb"time=(\d+):(\d+):(\d+)", r.stderr or b""): m = mm
    if m: tot = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
    return [os.path.join(wd, f) for f in parts], tot
_TRALL = {}   # cid -> transcript parts of the transcription in progress
def _transcribe_audio(cid, raw, mime, prog=None):
    """Transcription with the quality layer (tq): original audio when short, cuts at silence when long, strongest model first,
    the previous part's ending as context, honest per-part warnings. Each part is sent as soon as it is done.
    Returns the number of parts delivered; raises only when nothing could be delivered."""
    wd = tempfile.mkdtemp(); _TRALL.pop(cid, None)
    ch = None
    try: ch = tq.make_parts(raw, mime, wd)
    except Exception: _elog()
    if ch is None:
        if len(raw) > 12 * 1048576:
            send(cid, "مقدرتش أجهّز التسجيل ده للتفريغ لأنه طويل وأداة التقسيم مش متاحة دلوقتي. ابعته على أجزاء أقصر (حوالي 10 دقايق) وهفرّغها."); return 0
        parts, tot = [{"file": None, "bytes": raw, "mime": mime, "start": 0.0, "end": 0.0}], 0
    else:
        parts, tot = ch
        parts, _resume_at, _dropped = tq.cap_parts(parts, TR_MAX_PARTS)
        if _resume_at is not None: send(cid, tq.cap_notice(tot, _resume_at, _dropped))
        if len(parts) > 1:
            cov = _resume_at if _resume_at is not None else tot    # only the part that will really be transcribed
            send(cid, f"🎙 هفرّغ حوالي {max(1, round(cov / 60))} دقيقة من التسجيل ده، مقسومة على {len(parts)} أجزاء، وكل جزء هيوصلك أول ما يخلص. الوقت المتوقع حوالي {len(parts) * 2 + 1} دقيقة، وجارٍ استخراج النص الآن.")
    done, failed, silent, ctx = 0, [], [], ""
    _eng_warned = False
    for i, part in enumerate(parts, 1):
        a = active.get(cid)
        if a is not None: a["last"] = f"تفريغ الجزء {i} من {len(parts)}"
        try: txt, fl, sc, _model = tq.transcribe_part(llm, part, ctx)
        except Exception: _elog(); txt, sc, fl, _model = None, 99, {}, None
        if not txt:
            # no speech in this part is not a broken service: the engine heard nothing, so there is nothing to write
            if fl.get("empty") or fl.get("filler"): silent.append(i)
            else: failed.append(i)
            continue
        if fl.get("filler"):     # the whole part is an engine filler line: never handed over as a transcript
            silent.append(i); continue
        head = f"📝 الجزء {i} من {len(parts)}\n\n" if len(parts) > 1 else ""
        _stt = str(_model or "").startswith("stt:")
        if not _stt and not _eng_warned:
            # honest, once: the dedicated speech model was not available, so a generative model produced this part
            _eng_warned = True
            send(cid, "ℹ️ محرك تحويل الكلام مش متاح دلوقتي، فالجزء ده اتعمل بمحرك بديل. راجع النص مع التسجيل الأصلي.")
        if fl.get("unsure") or fl.get("silent"): note = "\n\n⚠️ فيه مقاطع في الجزء ده مش مسموعة بوضوح، علّمت عليها [غير واضح] ومش خمّنتها. راجعها مع التسجيل الأصلي."
        elif sc > 0 and "translit" in fl: note = "\n\n⚠️ الجزء ده فيه كلمات إنجليزي ممكن تكون مكتوبة بحروف عربي أو مش مضبوطة، راجعها مع التسجيل الأصلي."
        elif sc > 0: note = "\n\n⚠️ فيه مقاطع في الجزء ده صوتها مش واضح أو التفريغ فيها مش مضمون، راجعها مع التسجيل الأصلي."
        elif fl.get("relatinized"): note = "\n\nℹ️ الكلمات الإنجليزي في الجزء ده اتكتبت بحروف لاتينية تلقائيًا من سياق الكلام، راجع المصطلحات المهمة مع التسجيل الأصلي."
        else: note = ""
        for chunk in _split_msg(head + txt + note): send(cid, chunk)
        ctx = txt[-400:]; _TRALL.setdefault(cid, []).append(txt)
        done += 1
    if silent:
        if done: send(cid, "ℹ️ الأجزاء دي مفيهاش كلام مسموع: " + "، ".join(map(str, silent)) + " — مكتبتهاش ومش خمّنتها.")
        else: send(cid, "🎙 مفيش كلام مسموع في التسجيل ده، ومش هخترع نص. ابعت تسجيل فيه كلام واضح، أو اكتب اللي عايزه هنا.")
    if failed:
        send(cid, "⚠️ الأجزاء دي ماتفرّغتش لانشغال الخدمة: " + "، ".join(map(str, failed)) + ". ابعت التسجيل تاني وهكمّل، أو ابعت الأجزاء دي لوحدها." if done else "⚠️ مقدرتش أفرّغ التسجيل دلوقتي بسبب انشغال الخدمة. جرّب تاني بعد دقايق.")
    return done
OCR_OFFER = {}   # cid -> True when the finished feature may also offer the text in chat
OCR_DOCS = {}   # cid -> {"doc": layout doc, "ts": time}; memory only (a restart rebuilds a plain Word file from the saved text)
def _ocr_offer(cid, doc):
    import ocr_layout
    text = ocr_layout.to_text(doc, handwriting_marks=True)
    if not text.strip(): return send(cid, "مقدرتش أطلع نص واضح من الصورة، جرّب صورة أوضح وأقرب.")
    OCR_DOCS[cid] = {"doc": doc, "ts": time.time()}
    for k in [k for k, v in OCR_DOCS.items() if time.time() - v["ts"] > 6 * 3600]: OCR_DOCS.pop(k, None)
    tid = tr_save(cid, text) or "0"
    notes = ocr_layout.reading_notes(doc)
    if int(doc.get("uncertain") or 0) > 0:
        notes.append(f"فيه {_ar(int(doc['uncertain']))} مكان مش واضح علّمت عليه [؟]، راجعهم مع الأصل (خصوصاً الأرقام والأسماء).")
    ask(cid, "✅ قريت الصورة وحافظت على ترتيب السطور والفقرات والجداول.\n" + ("\n".join(notes) + "\n" if notes else "") + "\nتحب النتيجة إزاي؟",
        [[("💬 نص هنا في الشات (تنسخه)", f"ocr:t:{tid}")], [("📝 ملف Word بنفس تنسيق الصورة", f"ocr:w:{tid}")], [("📦 الاتنين", f"ocr:b:{tid}")], [("🏠 القائمة", "m:menu")]], push=False)
def ocr_press(cid, mode, tid):
    import ocr_layout
    hist_begin(cid)
    ent = OCR_DOCS.get(cid); doc = ent["doc"] if ent else None
    if doc is None:
        tr = _tr_get(cid, tid) if tid and tid != "0" else None
        if not tr: return send(cid, "النتيجة دي اتمسحت من الذاكرة، ابعت الصورة تاني وهقراها.")
        doc = ocr_layout.parse_doc(tr["text"])
        if not doc: return send(cid, "مقدرتش أجهّز الملف، ابعت الصورة تاني.")
    try:
        if mode in ("t", "b"):
            for chunk in _split_msg(ocr_layout.to_text(doc, handwriting_marks=True)): send(cid, chunk)
        if mode in ("w", "b"):
            _ttl = re.sub(r'[\\/:*?"<>|]+', " ", _hist_title_of(ocr_layout.to_text(doc, handwriting_marks=False), "قراءة صورة")).strip()[:60] or "مستند"
            path = os.path.join(tempfile.mkdtemp(), _ttl + ".docx")
            ocr_layout.to_docx(doc, path, highlight_uncertain=False)
            if not sendfile(cid, path, "ملف Word بنفس ترتيب وتنسيق الصورة. راجع علامات [؟] لو موجودة."): return
    except Exception:
        _elog(); return send(cid, "حصل خطأ وأنا بجهّز النتيجة، جرّب تضغط تاني.")
    try:
        _t = ocr_layout.to_text(doc, handwriting_marks=False)
        hist_commit(cid, "transcribe", _hist_title_of(_t, "قراءة صورة"), (_t if mode in ("t", "b") else "") or ("ملف Word من قراءة الصورة" if mode == "w" else ""))
    except Exception: _elog()
    if tid and tid != "0": tr_buttons(cid, tid)
    rate_ask(cid, "transcribe")
def do_transcribe(cid, msg):
    media = media_of(msg)
    if not media: return send(cid, "ابعتلي رسالة صوتية أو ملف صوتي (mp3, m4a, wav...) أو صورة فيها نص.")
    active[cid] = {"last": "بفرّغ"}
    try:
        if media[0].startswith("audio/"):
            n = _transcribe_audio(cid, media[1], media[0])
            full = "\n\n".join(_TRALL.pop(cid, []))
            if n:
                try: hist_begin(cid); hist_commit(cid, "transcribe", _hist_title_of(full, "تفريغ صوتي"), full)
                except Exception: _elog()
                CU.OUTCOME[cid] = True   # التفريغ وصل: الحجز بيتسدد
                tr_buttons(cid, tr_save(cid, full)); rate_ask(cid, "transcribe")
            return
        try:   # photo of a document: layout-aware reading, then the user picks text in chat and/or a Word file
            import ocr_layout
            _doc = ocr_layout.extract(media[1], media[0])
            if _doc and _doc.get("blocks"):
                _offer = _ocr_offer(cid, _doc)
                if cid in OCR_DOCS: CU.OUTCOME[cid] = True   # الصورة اتقرت والنتيجة جاهزة في الشاشة
                return _offer
        except Exception: _elog()
        j = pipeline.classify("", media)
        t = (j.get("text") or "").strip()
        if not t: return send(cid, "مقدرتش أطلع نص واضح من الملف، جرّب تسجيل أو صورة أوضح.")
        for chunk in _split_msg(t): send(cid, chunk)
        try: hist_begin(cid); hist_commit(cid, "transcribe", _hist_title_of(t, "قراءة صورة"), t)
        except Exception: _elog()
        CU.OUTCOME[cid] = True   # نص الصورة وصل: الحجز بيتسدد
        tr_buttons(cid, tr_save(cid, t)); rate_ask(cid, "transcribe")
    except Exception: _elog(); send(cid, "حصل خطأ أثناء التفريغ، جرّب تاني.")
    finally: active.pop(cid, None)
def _local_text_of(msg, limit=4000):
    """نص المرفق من غير أي مزوّد: PDF/Word بـpymupdf، وصورة بالـOCR المحلي. بيرجع "" لو مش قادر.

    بيخلي الطلب اللي فيه مرفق يتفهم من غير نداء مزوّد، وبيخليه شغال لما مفيش مزوّد مسموح له ياخد صور.
    """
    try:
        path, mime = get_file(msg)
        if path:
            _t = (_extract_text(path) or "").strip()
            if _t: return _t[:limit]
        if msg.get("photo") or (path and str(mime or "").startswith("image/")):
            import ocr_layout
            _p = path or (media_of(msg) or (None, None))[1]
            if _p:
                _doc = ocr_layout.extract(_p, mime or "image/jpeg")
                _t = (ocr_layout.to_text(_doc, handwriting_marks=False) or "").strip()
                if _t: return _t[:limit]
    except Exception: _elog()
    return ""


def _text_source(msg, text):
    """(text, file_path) from a message: pasted text, or downloaded document to extract from."""
    if (text or "").strip(): return (text.strip(), None)
    path, mime = get_file(msg)
    if path: return (None, path)
    media = media_of(msg)
    if media:
        try:
            j = pipeline.classify("", media); t = (j.get("text") or "").strip()
            if t: return (t, None)
        except Exception: pass
    return (None, None)
def _fix_diacritics(t):
    # PDF extraction can move a space before diacritic+alef ("فضل ًاعن" for "فضلاً عن")
    return re.sub(r" ([\u064B-\u0652\u0670]+)([\u0621-\u064A])", r"\2\1 ", t)
def _fix_visual_line(line):
    r = line[::-1]
    return re.sub(r"[0-9A-Za-z][0-9A-Za-z\-._:/%?=&#+]*", lambda m: m.group(0)[::-1], r)
def _repair_visual_rtl(t):
    # some extractors return Arabic lines in visual (reversed) order; flip those lines back
    out = []
    for line in t.split("\n"):
        if line.count("\u0644\u0627") > line.count("\u0627\u0644"):
            line = _fix_visual_line(line)
        out.append(line)
    return "\n".join(out)
def _extract_text(path):
    low = path.lower()
    try:
        if low.endswith(".pdf"):
            try:
                import pymupdf
                with pymupdf.open(path) as doc:
                    t = "\n".join(pg.get_text() for pg in doc)
                if len(t.strip()) >= 50:
                    return _fix_diacritics(t)
            except Exception: _elog()
            import pdfplumber
            with pdfplumber.open(path) as pdf:
                return _repair_visual_rtl("\n".join((pg.extract_text() or "") for pg in pdf.pages))
        if low.endswith(".docx"):
            import modB_convert
            return modB_convert.docx_text(path)   # one reader for Word: paragraphs and tables, the same one summarise uses
    except Exception: _elog()
    return ""
CONVERT_HARD_SECONDS = 720   # hard wall-clock limit for one conversion (module soft deadline is 540 s)
_CHILD = ("import sys, json, os\n"
          "sys.path.insert(0, sys.argv[1])\n"
          "import modB_convert as m\n"
          "fn = m.pdf_to_word if sys.argv[2] == 'p2w' else m.word_to_pdf\n"
          "def prog(x):\n"
          "    print('P\\t' + str(x).replace('\\n', ' '), flush=True)\n"
          "r = fn(sys.argv[3], sys.argv[4], prog)\n"
          "print('R\\t' + json.dumps(r, ensure_ascii=False), flush=True)\n")
def _convert_hard(direction, path, wd, prog, limit=None):
    """Run one conversion in its own process with a hard time limit. A hang, crash or kill always comes back as an honest result dict, never silence."""
    import subprocess, signal
    limit = limit or CONVERT_HARD_SECONDS
    here = os.path.dirname(os.path.abspath(__file__))
    pr = subprocess.Popen([sys.executable, "-c", _CHILD, here, direction, path, wd], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", errors="replace", start_new_session=True)
    box = {}
    def reader():
        try:
            for line in pr.stdout:
                if line.startswith("P\t"):
                    try: prog(line[2:].strip())
                    except Exception: pass
                elif line.startswith("R\t"):
                    try: box["r"] = json.loads(line[2:])
                    except Exception: pass
        except Exception: pass
    th = threading.Thread(target=reader, daemon=True); th.start()
    try: pr.wait(timeout=limit); timed_out = False
    except subprocess.TimeoutExpired:
        timed_out = True
        try: os.killpg(pr.pid, signal.SIGKILL)
        except Exception:
            try: pr.kill()
            except Exception: pass
        try: pr.wait(timeout=10)
        except Exception: pass
    th.join(timeout=10)
    if "r" in box: return box["r"]
    if timed_out:
        return {"files": [], "text": "⏳ التحويل أخد وقت أطول من المسموح فوقفته عشان مايعطّلش باقي الشغل. الملف على الأغلب كبير أو ممسوح ضوئيًا (صور). جرّب ملف أصغر أو أقل في عدد الصفحات، أو ابعته على أجزاء.",
                "notes": f"توقف التحويل بعد {int(limit // 60)} دقيقة."}
    return {"files": [], "text": "⚠️ التحويل وقف قبل ما يكمل ومعرفتش أطلّع الملف. جرّب تاني، ولو اتكرر ابعت بلاغ من القائمة.", "notes": f"انتهت عملية التحويل بالكود {pr.returncode}."}
def do_convert(cid, msg, direction):
    path, mime = get_file(msg)
    if not path: return send(cid, "ابعتلي الملف كمستند (مش صورة).")
    wd = tempfile.mkdtemp()
    if direction == "p2w":
        if not path.lower().endswith(".pdf"): return send(cid, "ده مش ملف بي دي إف. ابعت ملف بي دي إف أو غيّر الاتجاه من القائمة.")
        def _p2w(prog):
            r = _convert_hard("p2w", path, wd, prog)
            try:
                if isinstance(r, dict) and r.get("layout_doc"):   # scanned PDF read page by page: keep it so the user can also get the text in chat
                    OCR_DOCS[cid] = {"doc": r.pop("layout_doc"), "ts": time.time()}; OCR_OFFER[cid] = True
            except Exception: _elog()
            return r
        run_feature(cid, "تحويل من بي دي إف إلى وورد", _p2w, "convert", subject=_subject_of("", path), rename=False)
        if OCR_OFFER.pop(cid, False) and cid in OCR_DOCS:
            ask(cid, "تحب أبعتلك نص الملف هنا في الشات كمان (تنسخه)؟", [[("💬 نص هنا في الشات", "ocr:t:0")]])
    else:
        if not path.lower().endswith((".docx", ".doc")): return send(cid, "ده مش ملف وورد. ابعت ملف وورد (docx) أو غيّر الاتجاه من القائمة.")
        run_feature(cid, "تحويل من وورد إلى بي دي إف", lambda prog: _convert_hard("w2p", path, wd, prog), "convert", subject=_subject_of("", path), rename=False)
def do_summarize(cid, msg, text, length):
    import modB_convert
    t, path = _text_source(msg, text)
    if not t and not path: return send(cid, "ابعتلي ملف PDF/Word أو الصق النص.")
    src_d = {"path": path} if path else {"text": t}
    lang = "ar" if (t and _mostly_ar(t)) or path else "en"
    wd = tempfile.mkdtemp()
    run_feature(cid, "تلخيص", lambda prog: modB_convert.summarize(src_d, length, lang, wd, prog), "summarize", subject=_subject_of(t or "", path or ""))
# ---------------------------------------------------------------- اسأل في الملف: the answer comes from one page of his own file
ASK = {}              # cid -> {"name","idx","ts"}: the file this chat is asking about. In memory only: after a restart he is asked for the file again, never shown a stale answer.
ASK_MAX_PAGES = 80
ASK_MAX_OPEN = 30     # open sessions kept in the process: the oldest goes first, so one upload per chat cannot fill the memory
ASK_TTL = 6 * 3600    # a session left open longer than this is closed: a file from yesterday is not what he is asking about now

def _fqa_ask(prompt, json_mode=False):
    """The one call that carries pages of his file: tagged as file content, so only a provider router.py allows for file
    content can answer it. When none of them can, llm raises CapacityError and nothing leaves for the old (unpaid) key."""
    return llm.ask(prompt, json_mode=json_mode, temperature=0.0, budget=90, fc="fileqa")

def _fqa_translate(q, lang):
    """The question's words in the document's own language, for the search only. It carries no page of the file, but it
    is tagged anyway: the same providers answer it, and with none of them free the call waits for capacity instead of
    taking the old route."""
    name = "English" if lang == "latin" else "Arabic"
    p = ("Translate the search question inside <q> into %s, so it can be found in a document written in %s. "
         "Reply with the translated question only: one line, no explanation, no quotes, no notes.\n<q>\n%s\n</q>" % (name, name, q))
    try:
        t = llm.ask(p, temperature=0.0, timeout=45, budget=45, fc="fileqa:q")
    except Exception:
        return None
    t = " ".join(str(t or "").split())
    return t[:300] or None

def _fqa_name(msg):
    d = (msg or {}).get("document") or {}
    return str(d.get("file_name") or "ملفك").strip()[:80] or "ملفك"

def viddl_open(cid):
    """خدمة التحميل: لصاحب الحساب بس. مفيش زرار ليها في قايمة العملاء، ومفيش حد غير صاحب الحساب بيوصلها."""
    if cid != OWNER: return menu(cid)
    state[cid] = {"await": "other:viddl", "job": {}}
    return ask(cid, UI.head("🎬 تحميل فيديو",
        "ابعت اللينك وأنا أرجّعلك الفيديو أو الصور أو الصوت بأعلى جودة، من غير علامة مائية ومن غير قص.\n"
        "بيشتغل مع يوتيوب، تيك توك، انستجرام، فيسبوك، إكس، ريديت، ثريدز، سناب، بنترست.\n"
        "ولو منصة محجوبة عن السيرفر، هقولك بصراحة إننا مش قادرين ننزّلها من هنا.\n\n"
        "حد تيليجرام ٥٠ ميجا: لو الملف أكبر من كده هقولك حجمه بالظبط."), [[("🏠 القائمة", "m:menu")]])


def viddl_step(cid, text):
    """خطوة واحدة من الخدمة: اللينك اللي هنزّل منه. بعد كل نتيجة الجلسة بتفضل مفتوحة للينك اللي بعده."""
    if cid != OWNER: state.pop(cid, None); return menu(cid)
    import viddl
    url = viddl.find_url(text)
    if not url: return send(cid, "ابعت اللينك — لازم يبدأ بـhttp (ممكن يكون جوه كلام عادي).")
    send(cid, "⬇️ بنزّل من %s..." % viddl.platform_name(url))
    try:
        items = viddl.fetch(url)
    except viddl.TooBig as error:
        state[cid] = {"await": "other:viddl", "job": {}}
        return send(cid, "⚠️ " + error.user_message)
    except viddl.ViddlError as error:
        _elog(getattr(error, "detail", ""))     # الخطأ الحقيقي من المنصة في اللوج، مش تخمين
        state[cid] = {"await": "other:viddl", "job": {}}
        return send(cid, "⚠️ " + error.user_message)
    except Exception:
        _elog()
        state[cid] = {"await": "other:viddl", "job": {}}
        return send(cid, "⚠️ حصل خطأ غير متوقع وأنا بنزّل اللينك. جرّب تاني.")
    sent = 0
    try:
        for it in items:
            cap = it.caption()
            okk = viddl.send_media(API, cid, it.path, it.kind, cap)
            if not okk:                      # تيليجرام رفض النوع ده: نبعته مستند عادي
                okk = sendfile(cid, it.path, cap)
            if okk: sent += 1
    finally:
        viddl.cleanup(items)
    state[cid] = {"await": "other:viddl", "job": {}}
    if not sent: return send(cid, "⚠️ نزّلت الملف بس مش عارف أبعتهولك. جرّب تاني.")
    return ask(cid, "تحب تنزّل حاجة تانية؟ ابعت اللينك.", [[("🏠 القائمة", "m:menu")]])


def askfile_open(cid):
    """The service screen: one file, then his questions about it."""
    state[cid] = {"await": "other:askfile", "job": {}}
    return _svc_ask(cid, "askfile", UI.head("📖 اسأل في الملف",
        "ابعت ملف PDF أو Word وأنا أقراه، وبعدها اسألني أي حاجة فيه وأجاوبك منها وأقولك رقم الصفحة.\n"
        "ولو الإجابة مش موجودة في الملف هقولك إنها مش موجودة، مش هخترعها.\n\n"
        "ملف Word بحوّله PDF الأول عشان أرقام الصفحات تبقى حقيقية، ولو الملف صور ممسوحة بقراه بـOCR."), [])

_FQA_ERR = {
    "unsupported": "بقرا PDF وWord بس. حوّل الملف لـPDF وابعته تاني.",
    "convert_failed": "مقدرتش أحوّل ملف Word لـPDF عشان أطلع منه أرقام صفحات حقيقية. حوّله إنت لـPDF من وورد وابعته.",
    "too_big": "الملف أطول من %s صفحة، والمرحلة الأولى بتقرا لحد كده. قسّمه جزئين وابعت كل جزء لوحده." % ASK_MAX_PAGES,
    "no_text": "الملف مفيهوش نص أقراه.",
    "no_ocr": "الملف صفحاته صور ممسوحة، ومحرك قراءة الصور (OCR) مش متاح عندي دلوقتي.",
    "unreadable": "الملف مش مقروء، ممكن يكون تالف. جرّب تبعته تاني أو حوّله.",
}

def askfile_step(cid, msg, text):
    """One step of the open session: a file to read, or a question about the file already read."""
    import fileqa
    d = (msg or {}).get("document")
    if d or msg.get("photo"):
        try:
            if d and (d.get("file_size") or 0) > TG_MAX_BYTES:
                return send(cid, "الملف أكبر من اللي تيليجرام بيسمح بيه. ضغّطه وابعته تاني.")
        except Exception: _elog()
        try: path, _mime = get_file(msg)
        except Exception: path = None
        if not path: return send(cid, "مقدرتش أنزّل الملف، ابعته تاني من فضلك.")
        low = str(path).lower()
        if not (low.endswith(".pdf") or low.endswith(fileqa.CONVERT_EXT)):
            state[cid] = {"await": "askfile:q", "job": {}}
            return send(cid, _FQA_ERR["unsupported"])
        send(cid, "📖 بقرا الملف...")
        idx, err = fileqa.build(path)
        if err or not idx:
            state[cid] = {"await": "askfile:q", "job": {}}
            why = _FQA_ERR.get(err)
            if err == "ocr_too_many":
                why = "الملف ممسوح وطويل (أكتر من %s صفحة محتاجة OCR). ابعته على أجزاء." % _ar(fileqa.OCR_MAX_PAGES)
            return send(cid, why or "مقدرتش أقرا الملف.")
        if len(ASK) >= ASK_MAX_OPEN:
            for _old in sorted(ASK, key=lambda x: ASK[x].get("ts") or 0)[:len(ASK) - ASK_MAX_OPEN + 1]:
                ASK.pop(_old, None)
        ASK[cid] = {"name": _fqa_name(msg), "idx": idx, "ts": time.time()}
        state[cid] = {"await": "askfile:q", "job": {}}
        note = ""
        if idx.get("converted"):
            note += "\n📄 ملف Word اتحول لـPDF عشان أرقام الصفحات تبقى حقيقية، فممكن تفرق صفحة عن ترقيم وورد عندك."
        if idx.get("ocr_pages"):
            note += "\n🔍 %s صفحة كانت صور، فقريتها بـOCR. ممكن فيها كلمة مش مضبوطة." % _ar(idx["ocr_pages"])
        return ask(cid, UI.head("📖 الملف اتقرا",
            "«%s» — %s صفحة فيها نص.\nاسألني أي حاجة فيه، وأنا أجاوبك منها وأقولك الصفحة." % (ASK[cid]["name"], _ar(idx["pages"])) + note),
            [[("🔒 اقفل الملف", "fa:close")]])
    s = ASK.get(cid)
    if not s:
        state.pop(cid, None)
        return ask(cid, "ابعت الملف الأول (PDF أو Word)، وبعدها اسألني اللي عايزه.", [[("🏠 القائمة", "m:menu")]])
    q = (text or "").strip()
    if not q: return send(cid, "اكتب سؤالك نص، وأنا أدور عليه في الملف.")
    return askfile_answer(cid, q)

def askfile_answer(cid, q):
    """The answer with its page, or an honest refusal. Never an invented one."""
    import fileqa
    s = ASK.get(cid)
    if s and time.time() - (s.get("ts") or 0) > ASK_TTL:
        ASK.pop(cid, None); s = None          # too old to be the file he means: ask for it again instead of answering from it
    if not s: return ask(cid, "الملف اللي كنا بنتكلم عنه اتقفل. ابعته تاني.", [[("🏠 القائمة", "m:menu")]])
    try: tg("sendChatAction", chat_id=cid, action="typing")
    except Exception: _elog()
    r = fileqa.answer(s["idx"], q, _fqa_ask, translate=_fqa_translate)
    rows = [[("❓ سؤال تاني", "fa:more"), ("🔒 اقفل الملف", "fa:close")]]
    if r.get("ok"):
        return ask(cid, "📄 الإجابة من صفحة %s:\n\n%s\n\n📎 النص اللي جاوبت منه (صفحة %s):\n«%s»"
                   % (_ar(r["page"]), r["answer"], _ar(r["page"]), str(r["quote"])[:600]), rows)
    why = r.get("why")
    if why == "not_in_file":
        return ask(cid, "❌ الإجابة دي مش موجودة في «%s».\nدورت في الملف كله ومفيش حاجة فيه تجاوب على السؤال ده، فمش هخترعلك إجابة من برّه." % s["name"], rows)
    if why == "empty_question":
        return send(cid, "اكتب سؤالك في جملة واضحة، وأنا أدور عليه في الملف.")
    if why == "unavailable":
        return send(cid, "⏸️ مفيش سعة كافية دلوقتي عشان أجاوب من الملف. الملف لسه معايا ومش محتاج تبعته تاني، اسألني بعد شوية.")
    return send(cid, "مش هعرضلك إجابة مش متأكد إنها من الملف. جرّب تسأل بطريقة تانية أو بكلمات موجودة في الملف.")

def _doc_dict(title, body):
    paras = [p.strip() for p in re.split(r"\n\s*\n", body or "") if p.strip()]
    return {"title": title or "عرض تقديمي", "intro": "", "sections": [("النص", "\n\n".join(paras))], "conclusion": "", "refs": [], "meta": {}}
def _deck_title(t):
    """Real research title from cover-page lines: skip institution/role lines, join the title lines."""
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
    skip = re.compile(r"^(جامعة|جامعه|كلية|كليه|معهد|قسم|إدارة|ادارة|عمادة|university|faculty|institute|department|college|school)\b", re.I)
    docword = re.compile(r"^(بحث|رسالة|مذكرة|مذكره|تقرير|مشروع|paper|research|thesis|report|project)$", re.I)
    authorish = re.compile(r"(إعداد|اعداد|إشراف|اشراف|الطالب|الطالبة|الباحث|الباحثة|supervis|prepared|submitted|^\d{4}$)", re.I)
    picked = []
    for ln in lines[:20]:
        if len(re.sub(r"[^0-9A-Za-z\u0621-\u064A]", "", ln)) < 2:
            continue
        if skip.match(ln) or docword.match(ln):
            continue
        if authorish.search(ln):
            break
        picked.append(ln)
        if sum(len(x) for x in picked) > 70:
            break
    return (" ".join(picked).strip().strip(" :،؛") or (lines[0] if lines else ""))[:120]

def do_pptx(cid, msg, text):
    import modC_pptx_quiz
    t, path = _text_source(msg, text)
    if not t and path: t = _extract_text(path)
    if not t or len(t) < 100: return send(cid, "النص قصير جداً لعمل عرض، ابعت نص أطول أو ملف فيه محتوى.")
    title = _deck_title(t)
    wd = tempfile.mkdtemp()
    run_feature(cid, "عرض تقديمي", lambda prog: modC_pptx_quiz.make_pptx(_doc_dict(title, t), wd, prog), "pptx", subject=title)
def do_quiz(cid, msg, text):
    import modC_pptx_quiz
    t, path = _text_source(msg, text)
    if not t and path: t = _extract_text(path)
    if not t or len(t) < 200: return send(cid, "النص قصير جداً لإنشاء أسئلة، ابعت نص أطول من 200 حرف.")
    wd = tempfile.mkdtemp()
    run_feature(cid, "أسئلة استذكار", lambda prog: modC_pptx_quiz.make_quiz(_doc_dict("أسئلة استذكار", t), 10, ["mcq", "tf"], wd, prog), "quiz", subject=_subject_of(t or "", path or ""))
def do_defq(cid, msg, text):
    import defence
    t, path = _text_source(msg, text)
    if not t and path: t = _extract_text(path)
    if not t or len(t) < 400: return send(cid, "النص قصير جداً لأسئلة مناقشة، ابعت نص الرسالة أو البحث كامل أو ملفه.")
    title = _deck_title(t)
    wd = tempfile.mkdtemp()
    run_feature(cid, "أسئلة المناقشة", lambda prog: defence.questions(_doc_dict(title, t), wd, prog), "defq", subject=title)
def do_defdeck(cid, msg, text):
    import defence
    t, path = _text_source(msg, text)
    if not t and path: t = _extract_text(path)
    if not t or len(t) < 400: return send(cid, "النص قصير جداً لعرض المناقشة، ابعت نص الرسالة أو البحث كامل أو ملفه.")
    title = _deck_title(t)
    wd = tempfile.mkdtemp()
    run_feature(cid, "عرض المناقشة", lambda prog: defence.deck(_doc_dict(title, t), wd, prog), "defdeck", subject=title)
def do_cite(cid, msg, text, style):
    import modD_cite_history_grammar as modD
    t, path = _text_source(msg, text)
    if not t and path: t = _extract_text(path)
    refs = [r.strip() for r in re.split(r"\n+", t or "") if len(r.strip()) > 10]
    if not refs: return send(cid, "ابعتلي المراجع، كل مرجع في سطر لوحده.")
    wd = tempfile.mkdtemp()
    run_feature(cid, "توثيق المراجع (" + style.upper() + ")", lambda prog: modD.run_cite(refs, style, wd, prog), "cite", subject=_hist_title_of("\n".join(refs), ""))
def do_grammar(cid, msg, text):
    import modD_cite_history_grammar as modD
    t, path = _text_source(msg, text)
    if not t and path: t = _extract_text(path)
    if not t or len(t.strip()) < 20: return send(cid, "ابعتلي نص أطول شوية عشان أدققه.")
    wd = tempfile.mkdtemp()
    run_feature(cid, "تدقيق لغوي", lambda prog: modD.run_grammar(t.strip(), "auto", wd, prog), "grammar", subject=_subject_of(t or "", path or ""))
JOBS_PATH = os.path.join(tempfile.gettempdir(), "office_master_jobs.json")
HIST_N = 10   # last documents kept per user (Mohamed 51284232)
HIST_VERSIONS = 2   # versions kept of each of them: the current one and the one before it
HIST_TEXT_MAX = 12000   # was 3500: results of 3500-3900+ chars were saved cut while the user got them whole
_VER_SUFFIX = re.compile(r"\s*\((?:إصدار|اصدار|version|v)\s*\d+\)\s*$", re.I)
def _hist_doc_key(kind, title):
    """One document = the same kind of work on the same subject. A re-run or a revision lands on the same key,
    so its earlier file stays reachable instead of looking like a different job."""
    t = " ".join(str(title or "").split()).strip()
    t = _VER_SUFFIX.sub("", t).strip()
    return (str(kind or "") + "|" + t.lower())[:120] if t else ""
def _hist_trim(items, n=None, vers=None):
    """Keep the archive bounded by document, not by entry: the newest n documents, and for each of them the
    newest `vers` versions. A revision of a document stays reachable next to the version it replaced, and
    unrelated work cannot push out the file he already paid for."""
    n = HIST_N if n is None else n
    vers = HIST_VERSIONS if vers is None else vers
    docs = {}
    for x in items:
        docs.setdefault(x.get("doc") or ("id:" + str(x.get("id"))), []).append(x)
    recent = sorted(docs.values(), key=lambda g: max(y.get("ts") or 0 for y in g))[-n:]
    keep = []
    for g in recent:
        g.sort(key=lambda z: (int(z.get("ver") or 1), z.get("ts") or 0))
        keep += g[-vers:]
    keep.sort(key=lambda z: z.get("ts") or 0)
    return keep
_HLOCK = threading.Lock()
_AR_MON = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
_JOBSTORE_SYNCED = [False]
def _jobstore():
    import modD_cite_history_grammar as modD
    if not _JOBSTORE_SYNCED[0] and store.ON:
        try:
            d = store.get("jobs.json")
            if isinstance(d, dict) and isinstance(d.get("jobs"), list):
                with open(JOBS_PATH, "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False)
                _JOBSTORE_SYNCED[0] = True
        except Exception: pass
    return modD.JobStore(JOBS_PATH, str(OWNER))
def _record_job(cid, job, title, pages, secs=0, wait_s=0.0, waited=False, resumed=0):
    """Research work log (jobs.json, kept for the stats seed). Stored as real JSON, not as a quoted string.
    secs/wait_s/waited/resumed make the log answer "how long does a 40-page job take" without reading any document:
    secs is the job's own elapsed time, wait_s the seconds it spent waiting for a provider, waited whether it waited at all,
    resumed how many restarts it survived. A resumed job still writes exactly one entry, so it can never count twice."""
    try:
        jid = _jobstore().add({"cid": str(cid), "kind": job.get("type", "research"), "title": title, "topic": job.get("topic", ""),
                               "pages": pages, "secs": int(round(secs or 0)), "wait_s": int(round(wait_s or 0)),
                               "waited": bool(waited), "resumed": int(resumed or 0),
                               "ts": time.strftime("%Y-%m-%d %H:%M", time.gmtime(time.time() + 7200)), "id": f"{int(time.time())}-{os.getpid():x}"})
        if store.ON:
            store.put("jobs.json", json.load(open(JOBS_PATH, encoding="utf-8")))
        return jid
    except Exception: _elog()

def _hist_kind_label(kind):
    if kind in ("research", "master", "phd"): return {"research": "📄 بحث", "master": "🎓 رسالة ماجستير", "phd": "📜 رسالة دكتوراه"}[kind]
    return STAT_FEATURES.get({"job": "job"}.get(kind, kind)) or "عمل"
def _hist_date(ts):
    """The one user-facing time format: Africa/Cairo (DST included), 12-hour clock with ص/م, Arabic month, Arabic-Indic digits.
    He does not read 24-hour times, so every time he sees goes through here."""
    import datetime as _dt
    try:
        from zoneinfo import ZoneInfo
        tm = _dt.datetime.fromtimestamp(ts, ZoneInfo("Africa/Cairo"))
        day, mon, hour, minute = tm.day, tm.month, tm.hour, tm.minute
    except Exception:
        tm = _dt.datetime.utcfromtimestamp(ts + 7200)
        day, mon, hour, minute = tm.day, tm.month, tm.hour, tm.minute
    h12 = hour % 12 or 12
    suf = "ص" if hour < 12 else "م"
    return _ar(f"{day} ") + _AR_MON[mon - 1] + _ar(f" {h12}:{minute:02d} ") + suf
def _cairo(ts):
    """The one user-facing time format: Africa/Cairo, Arabic month name, Arabic-Indic digits."""
    return _hist_date(ts)
def _hist_title_of(text, fallback):
    """Topic-style name for a transcribed/read text: its first real line (not a marker), shortened."""
    for ln in (text or "").splitlines():
        ln = re.sub(r"^\s*(\[[^\]]*\]\s*)+", "", ln).strip(" -–|")
        if len(ln) >= 4: return ln[:48]
    return fallback
def hist_begin(cid): _HOUT.pop(cid, None)
def hist_commit(cid, kind, title="", text=""):
    """Remember a finished job for this user: type, date, the Telegram file ids that were delivered, and a short text result. Last HIST_N only."""
    try:
        files = _HOUT.pop(cid, [])
        text = (text or "").strip()
        if len(text) > HIST_TEXT_MAX: text = text[:HIST_TEXT_MAX].rstrip() + "\n\n… (النص كبير، اتحفظ أول جزء منه هنا)"
        if not files and not text:
            print("hist_commit: nothing to save", kind, flush=True); return False
        if not title: title = ""
        if not store.ON:
            print("hist_commit: store off", kind, flush=True); return False
        with _HLOCK:
            ok_read, d = store.get_checked(f"hist/{cid}.json")
            if not ok_read:
                print("hist_commit: history unreadable, keeping what is there instead of overwriting it", kind, flush=True); return False
            items = d.get("items") if isinstance(d, dict) and isinstance(d.get("items"), list) else []
            now = time.time()
            doc = _hist_doc_key(kind, title)
            ver = 1
            if doc:
                ver = max([int(x.get("ver") or 1) for x in items if x.get("doc") == doc] or [0]) + 1
            items.append({"id": f"{int(now)}{random.randrange(100, 999)}", "kind": kind, "title": (title or "")[:80], "ts": now,
                          "files": files[:6], "text": text, "doc": doc, "ver": ver})
            items = _hist_trim(items)
            ok = bool(store.put(f"hist/{cid}.json", {"items": items}))
            if not ok: print("hist_commit: store.put failed", kind, flush=True)
            if ok:
                try: CRM.done(cid, kind, title)      # closes the open request in the customer file
                except Exception: _elog()
            return ok
    except Exception: _elog(); return False
def _hist_items(cid):
    d = store.get(f"hist/{cid}.json") if store.ON else None
    its = d.get("items") if isinstance(d, dict) else None
    return [x for x in its if isinstance(x, dict) and x.get("id")] if isinstance(its, list) else []
def _hist_label(x):
    """Button text: type + subject (the topic or file name) + date, shortened to fit Telegram's button limit."""
    kind = _hist_kind_label(x.get("kind")); date = _hist_date(x.get("ts") or 0); title = " ".join(str(x.get("title") or "").split())
    if int(x.get("ver") or 1) > 1: kind += " · إصدار " + _ar(int(x.get("ver") or 1))
    generic = {"", "الترجمة", "الملف", "عمل"}
    if x.get("kind") in ("research", "master", "phd"):
        if not title: return f"{kind} · {date}"
        icon = kind.split(" ", 1)[0]; room = 56 - len(icon) - len(date) - 4
        t = title if len(title) <= room else title[:max(8, room - 1)].rstrip() + "…"
        return f"{icon} {t} • {date}"
    if title in generic or title == kind or kind.endswith(title): return f"{kind} • {date}"
    room = 62 - len(kind) - len(date) - 6
    t = title if len(title) <= room else title[:max(8, room - 1)].rstrip() + "…"
    return f"{kind} • {t} • {date}"
def do_history(cid):
    items = _hist_items(cid)
    if not items:
        return ask(cid, "🗂 سجل أعمالي\n\nلسه مفيش أعمال محفوظة. أي عمل تخلّصه هيظهر هنا، وتقدر ترجع تاخد نتيجته تاني.", [[("🏠 القائمة", "m:menu")]], push=False)
    counts = {}
    for x in items:
        if x.get("doc"): counts[x["doc"]] = counts.get(x["doc"], 0) + 1
    rows = []
    for x in reversed(items):
        row = [(_hist_label(x), "hs:" + str(x["id"]))]
        if x.get("doc") and counts.get(x["doc"], 0) > 1: row.append(("🗂 الإصدارات (" + _ar(counts[x["doc"]]) + ")", "hv:" + x["doc"]))
        rows.append(row)
    rows.append([("🏠 القائمة", "m:menu")])
    ask(cid, f"🗂 سجل أعمالي (آخر {len(items)} من أصل {HIST_N} كحد أقصى)\n\nاضغط على أي عمل وهبعتلك نتيجته تاني.", rows, push=False)
# ------------------------------------------------------------ «📦 طلباتي»: every order this chat has, and its state
ORDERS_DONE_SHOWN = 5      # finished orders on the orders screen; the full list stays in «🗂 سجل أعمالي»
FAIL_KEEP = 5              # failed orders kept per chat, so «متعذر» can still show its reason days later

def _fail_items(cid):
    """Failed orders remembered for this chat, oldest first. Read-only, never raises."""
    d = store.get(f"fail/{cid}.json") if store.ON else None
    its = d.get("items") if isinstance(d, dict) else None
    return [x for x in its if isinstance(x, dict) and x.get("ts")] if isinstance(its, list) else []

def _order_fail(cid, label, why=""):
    """Remember a failed order together with its reason. «متعذر» without a reason leaves the customer exactly where a
    queue number did, so the reason is stored with the order and not only said once in the message that announced it."""
    try:
        if not store.ON: return False
        with _HLOCK:
            ok_read, d = store.get_checked(f"fail/{cid}.json")
            items = (d.get("items") if ok_read and isinstance(d, dict) else None) or []
            items = [x for x in items if isinstance(x, dict)][-(FAIL_KEEP - 1):]
            items.append({"label": " ".join(str(label or "").split())[:80],
                          "why": " ".join(str(why or "").split())[:160], "ts": time.time()})
            return bool(store.put(f"fail/{cid}.json", {"items": items}))
    except Exception:
        _elog(); return False

def _left_text(left):
    """How much time is left, in the one wording the bot uses everywhere. «٠٠ ث» reads as two dots in Arabic, so
    seconds only appear when they carry meaning, and every digit goes through _ar like the rest of the bot."""
    if left < 60: return "المتبقي: لحظات"
    mins, secs = left // 60, left % 60
    span = (_ar(mins) + " د " + _ar(secs) + " ث") if secs else (_ar(mins) + " دقايق")
    return "المتبقي تقريباً %s (محسوب من سرعة التنفيذ الفعلية)" % span

def _eta_measured(a):
    """The remaining time, only from parts the job itself reported (d of t) and the speed those parts measured. No
    parts, no number: a clock that fills a bar by itself is a promise the bot cannot keep."""
    parts = a.get("parts") or ()
    if len(parts) != 2: return None
    d, t = parts
    if not t or not d or d >= t or not a.get("tw0"): return None
    return _left_text(int((time.time() - a["tw0"]) / d * (t - d)))

def orders_screen(cid):
    """«📦 طلباتي»: one place where the customer sees every order and where it stands. Running and waiting first, then
    anything that could not be done (with its reason), then the last finished ones. No queue number and no percentage
    the bot invented: a state, a reason when it failed, and a remaining time only when the job measured one."""
    with QLOCK: q = list(QUEUE.get(cid) or [])
    a = active.get(cid)
    lines, rows = [], []
    for it in q:
        lab = str(it.get("label") or "")
        lines.append(UI.order_card("waiting", lab, nxt="هبدأ فيه أول ما اللي قبله يخلص، وهبعتلك أول ما يبدأ."))
        rows.append([("❌ إلغاء: " + lab[:24], "qcx:" + str(it.get("qid")))])
    if a and not a.get("stop"):
        lab = str(a.get("last") or "طلبك")
        lines.append(UI.order_card("running", lab, nxt=_eta_measured(a) or "مفيش وقت متبقي متقاس: الخدمة دي مش بتبلّغني بأجزاء، فمش هخترعلك رقم."))
    for x in _fail_items(cid):
        lines.append(UI.order_card("failed", x.get("label") or "", reason=x.get("why")))
    for x in list(reversed(_hist_items(cid)))[:ORDERS_DONE_SHOWN]:
        lines.append(UI.order_card("done", _hist_label(x)))
        rows.append([("📂 " + _hist_label(x)[:44], "hs:" + str(x["id"]))])
    _mi = _miniapp_btn(cid)       # only when the Mini App is set up; without it the screen is exactly as it was
    if not lines:
        _r0 = ([[_mi]] if _mi else []) + [[("🏠 القائمة", "m:menu")]]
        return ask(cid, UI.head("%s طلباتي" % UI.E["orders"], "لسه مفيش طلبات. أي حاجة تطلبها هتظهر هنا بحالتها من أول لحظة لآخرها."), _r0, push=False)
    if _mi: rows.append([_mi])
    rows.append([("🗂 سجل أعمالي", "o:history")])
    rows.append([("🏠 القائمة", "m:menu")])
    return ask(cid, UI.head("%s طلباتي" % UI.E["orders"], "\n\n".join(lines)), rows, push=False)

# ---------------------------------------------------------------- the services this chat itself has used
SVC_CB = {"research": "t:research", "master": "t:master", "phd": "t:phd", "translate": "o:trans",
          "transcribe": "o:transcribe", "summarize": "o:sum", "grammar": "o:grammar", "rewrite": "o:rewrite",
          "convert": "o:convert", "format": "o:format", "cite": "o:cite", "similarity": "o:sim",
          "pptx": "o:pptx", "quiz": "o:quiz", "cv": "o:cv", "cv_build": "o:cv", "defq": "o:defq"}
RECENT_MAX = 6

def recent_kinds(cid):
    """The services this chat itself has used, newest first. Read from this chat's own work record and nothing else: the
    record is stored under this chat's id, and no other customer's record is read, joined or counted here."""
    out = []
    for x in reversed(_hist_items(cid)):
        k = x.get("kind")
        if k in SVC_CB and k not in out: out.append(k)
        if len(out) >= RECENT_MAX: break
    return out

def recent_screen(cid):
    """One tap back to the services this customer used before. Empty for a new customer, and it says so."""
    kinds = recent_kinds(cid)
    if not kinds:
        return ask(cid, UI.head("%s آخر الخدمات" % UI.E["more"],
                                "لسه مستخدمتش خدمة. أول ما تطلب حاجة هتلاقيها هنا للوصول السريع."),
                   [[("🏠 القائمة", "m:menu")]], push=False)
    rows = [[(STAT_FEATURES.get(k) or _hist_kind_label(k), SVC_CB[k])] for k in kinds]
    rows.append([("🏠 القائمة", "m:menu")])
    return ask(cid, UI.head("%s آخر الخدمات" % UI.E["more"],
                            "الخدمات اللي استخدمتها قبل كده — دوس على أي واحدة تبدأ من جديد."), rows, push=False)


# ---------------------------------------------------------------- the confirmation before a request starts
PV = {}   # cid -> the request waiting for its confirmation: nothing starts, and nothing is charged, before «ابدأ»

def _pv_file(spec):
    """The file the customer actually attached: its name with its extension and its size. (None, None) when there is no
    file, so the screen never invents one."""
    msg = spec.get("msg") or {}
    for key in ("document", "video", "audio", "voice"):
        d = msg.get(key)
        if isinstance(d, dict) and (d.get("file_name") or d.get("file_size")):
            size = d.get("file_size")
            try: mb = float(size) / 1048576.0 if size else None
            except Exception: mb = None
            return d.get("file_name") or "ملف", mb
    if isinstance(msg.get("photo"), list) and msg["photo"]:
        return "صورة", None
    return None, None

def preview_text(cid, fn, spec, label):
    """What the bot actually knows about this request before it runs: the service, the file and its size, the subject
    when one was given, the page count only for a service that asks for pages, and the real price. Anything unknown
    says «مش محدد» instead of a number nobody measured."""
    name, mb = _pv_file(spec)
    job = spec.get("job") or {}
    lines = ["%s نوع الخدمة: %s" % (UI.E["info"], label)]
    if name:
        if mb:
            whole = abs(mb - round(mb)) < 0.05   # a whole number of megabytes reads as one number, not «٣٫٠»
            size = " — " + (_ar(int(round(mb))) if whole else _ar("%.1f" % mb).replace(".", "٫")) + " ميجا"
        else:
            size = " — الحجم مش محدد"
        lines.append("📎 الملف: %s%s" % (name, size))
    else:
        txt = str(spec.get("text") or "")
        lines.append("📝 النص: %s" % ((_ar(len(txt.split())) + " كلمة") if txt.strip() else "مفيش نص مرفق"))
    topic = str(job.get("topic") or spec.get("topic") or "").strip()
    lines.append("🔖 الموضوع: %s" % (topic or "مش محدد"))
    lines.append("📄 عدد الصفحات: %s" % (_ar(job["pages"]) if job.get("pages") else "مش محدد"))
    price = CU.price_line(cid, fn, spec).strip()
    lines.append("💲 " + (price or "التكلفة: مش محددة"))
    return "\n".join(lines)

def ask_preview(cid, fn, spec, label, aw=""):
    """The one screen between the customer's input and a running (and charged) request."""
    PV[cid] = {"fn": fn, "spec": spec, "label": label, "aw": aw}
    paid = bool(CU.price_line(cid, fn, spec).strip())
    go = "✅ ابدأ (هيتخصم من رصيدك)" if paid else "✅ ابدأ الطلب"
    ask(cid, UI.head("%s تأكيد الطلب" % UI.E["orders"], preview_text(cid, fn, spec, label)),
        [[(go, "pv:go")], [("✏️ تعديل", "pv:edit"), ("❌ إلغاء", "pv:no")]])
    # A delay belongs to the order running now, not to the new one being confirmed: it goes under the card as its own
    # line, never inside the frame where it would read as this request's state. A real reason only, never an invented one.
    why = (active.get(cid) or {}).get("why")
    if why: send(cid, "⏳ طلبك اللي شغال دلوقتي متأخر: " + str(why))


# ---------------------------------------------------------------- short help inside each service
# Two lines per service, in plain words: what the service does, and exactly what it needs from the customer. Nothing
# here promises a speed, a quality or an example the code does not actually produce.
SVC_HELP = {
    "translate": ("بتترجم نص أو ملف للغة تختارها، وبترجعلك ملف لو اللي بعته ملف.",
                  "محتاجة منك: النص أو الملف، واللغة."),
    "rewrite": ("بتعيد صياغة النص بأسلوب تختاره، والمعنى بيفضل زي ما هو.",
                "محتاجة منك: النص، ونوع إعادة الصياغة."),
    "summarize": ("بتلخص النص أو الملف في النقط الأساسية اللي فيه.",
                  "محتاجة منك: النص أو الملف، وطول الملخص."),
    "grammar": ("بتصحح الإملاء والنحو، وبتسيب الأسلوب أسلوبك.",
                "محتاجة منك: النص أو ملف Word/PDF."),
    "convert": ("بتحول الملف بين بي دي إف ووورد.",
                "محتاجة منك: اتجاه التحويل، والملف."),
    "cite": ("بتعمل قائمة مراجع موثقة بالنمط اللي تختاره.",
             "محتاجة منك: النص أو الملف، ونمط التوثيق."),
    "pptx": ("بتعمل عرض PowerPoint بشرائح من المحتوى اللي بتبعته.",
             "محتاجة منك: النص أو الملف أو الصورة."),
    "quiz": ("بتعمل أسئلة على المحتوى اللي بتبعته، ومعاها الإجابات.",
             "محتاجة منك: النص أو الملف اللي عايز أسئلة عليه."),
    "transcribe": ("بتفرّغ الصوت أو الصورة لنص مكتوب.",
                   "محتاجة منك: رسالة صوتية أو ملف صوت، أو صورة فيها نص."),
    "similarity": ("بتقدّر نسبة التشابه بين شغلك والمصادر المفتوحة، تقدير تقريبي مش بديل Turnitin.",
                   "محتاجة منك: ملف PDF/Word أو صورة، أو نص ٣٠ كلمة على الأقل."),
    "format": ("بتنسّق ملف Word تنسيق أكاديمي، والكلام بيفضل زي ما هو.",
               "محتاجة منك: ملف Word (docx)."),
    "cv": ("بتعمل سيرة ذاتية من إجاباتك، وخطاب تقديم لو حبيت.",
           "محتاجة منك: إجابات الأسئلة القصيرة، وتقدر تتخطى أي سؤال."),
    "defq": ("بتجيب الأسئلة المتوقعة في المناقشة من شغلك، ومعاها نقاط إجابة كل سؤال.",
             "محتاجة منك: نص الشغل أو ملفه."),
    "defdeck": ("بتعمل عرض PowerPoint: شريحة لكل سؤال متوقع، ومعاها نقاط إجابته.",
                "محتاجة منك: نص الشغل أو ملفه."),
    "askfile": ("بتقرا ملفك إنت وبتجاوبك من جواه، وبتحط رقم الصفحة اللي الإجابة فيها.",
                "محتاجة منك: ملف PDF، وبعدها سؤالك. ولو الإجابة مش في الملف بتقولك إنها مش موجودة."),
    "job": ("بتعمل بحث بخطة ومراجع ومقدمة ومباحث وخاتمة، وبتفحص عدد الصفحات والتوثيق قبل التسليم.",
            "محتاجة منك: نوع الشغل، والموضوع، والتخصص، وعدد الصفحات."),
}

SVC_CB_BACK = {"translate": "o:trans", "rewrite": "o:rewrite", "summarize": "o:sum", "grammar": "o:grammar",
               "convert": "o:convert", "cite": "o:cite", "pptx": "o:pptx", "quiz": "o:quiz",
               "transcribe": "o:transcribe", "similarity": "o:sim", "format": "o:format", "cv": "o:cv",
               "defq": "o:defq", "defdeck": "o:defdeck", "job": "t:research", "askfile": "o:ask"}

def help_text(cid, fn, label=None):
    """Exactly two short lines: what this service does, and what it needs from the customer."""
    does, needs = SVC_HELP.get(fn, ("الخدمة دي شغالة من غير شرح إضافي.", "محتاجة منك: المطلوب زي ما الشاشة بتقول."))
    return "ℹ️ %s\n📥 %s" % (does, needs)

def help_card(cid, fn, label=None):
    """The help screen for one service: the two lines, one way back into that service, and one way home."""
    # One way back only: the service button replaces the shared «رجوع» row, so the help screen never offers two backs
    # that a customer cannot tell apart. nav=False keeps the shared footer off this one screen.
    rows = ([[("↩️ رجوع للخدمة", "h:b:" + fn)]] if SVC_CB_BACK.get(fn) else []) + [[("🏠 القائمة", "m:menu")]]
    return ask(cid, UI.head("%s مساعدة" % UI.E["help"], help_text(cid, fn, label)), rows, push=False, nav=False)

HELP_ONCE = {}          # a service that opens on a wizard gets the help button on its first screen only

def _svc_ask(cid, fn, text, rows, **kw):
    """A service screen, with its help one tap away: the button rides on the service's own screen, so asking for help
    never adds a step and never loses what the customer already sent."""
    return ask(cid, text, list(rows) + [[("❓ مساعدة", "h:" + fn)]], **kw)

def hist_resend(cid, hid):
    it = next((x for x in _hist_items(cid) if str(x["id"]) == str(hid)), None)
    if not it: return send(cid, "العمل ده مش موجود في سجلك (ممكن يكون اتشال لأن السجل بيحتفظ بآخر ١٠ بس).")
    send(cid, f"📂 {_hist_kind_label(it.get('kind'))} · {_hist_date(it.get('ts') or 0)}" + (f"\n«{it['title']}»" if it.get("title") else ""))
    bad = 0
    for f in it.get("files") or []:
        r = tg("sendDocument", chat_id=cid, document=f["fid"], caption=f.get("cap", ""))
        if not r.get("ok"): bad += 1
    for chunk in _split_msg(it["text"]) if it.get("text") else []: send(cid, chunk)
    if bad: send(cid, "⚠️ بعض الملفات مش متاحة دلوقتي من تيليجرام. اطلب العمل تاني من القائمة.")
    ask(cid, "تحب تعمل حاجة تانية؟", [[("🗂 سجل أعمالي", "o:history")], [("🏠 القائمة", "m:menu")]], push=False)
def hist_versions(cid, doc):
    """Every version of one document, newest first, each one resendable."""
    its = [x for x in _hist_items(cid) if x.get("doc") and x["doc"] == doc]
    if not its:
        return send(cid, "الإصدارات دي مش موجودة في سجلك.")
    its.sort(key=lambda z: int(z.get("ver") or 1), reverse=True)
    title = " ".join(str(its[0].get("title") or "").split())[:40]
    rows = [[("الإصدار " + _ar(int(x.get("ver") or 1)) + " · " + _hist_date(x.get("ts") or 0), "hs:" + str(x["id"]))] for x in its]
    rows.append([("↩️ رجوع لسجل أعمالي", "o:history")])
    return ask(cid, f"🗂 إصدارات «{title}»\n\nاضغط على أي إصدار وهبعتهولك تاني.", rows, push=False)

COVER_FIELDS = [("c_student", "اسم الطالب", "student"), ("c_section", "السكشن", "section"), ("c_dept", "القسم", "department"), ("c_sup", "اسم الدكتور المشرف", "supervisor")]
def cover_meta(job):
    """Cover fields the user provided; skipped ('-') or missing ones are left out."""
    return {m: job[k] for k, _l, m in COVER_FIELDS if job.get(k) and job[k] != "-"}
def cover_lines(job):
    return "".join(f"\n{l}: {job[k]}" for k, l, _m in COVER_FIELDS if job.get(k) and job[k] != "-")
_TOPIC_STOP = re.compile(r"^(?:(?:انا|أنا|عاوز|عايز|عاوزه|عايزه|محتاج|محتاجة|ممكن|ياريت|اريد|أريد|بدي|عايزين|اعمل|اعملي|اكتب|اكتبلي|اكتبي|اعمللي|اعمل لي|اكتب لي|لي|ليا|لو سمحت|من فضلك|بحث|بحثا|رسالة|ماجستير|دكتوراه|ورقة|بحثاً|a|an|write|make|me|research|paper|about|on|i|want|need|to|please)\s+)+", re.I)
_TOPIC_PREP = re.compile(r"^(?:عن|في|حول|بخصوص|عنوانه|بعنوان|موضوعه|موضوع)\s+")
def _topic_guess(text):
    """Fallback when the AI left the topic empty: whatever follows the request verbs/prepositions, if it looks like a real topic."""
    t = " ".join((text or "").split())
    t = re.sub(r"\s*\d+\s*(?:صفحة|صفحات|ورقة|pages?)", " ", t, flags=re.I)
    for _ in range(3): t = _TOPIC_STOP.sub("", t.strip()); t = _TOPIC_PREP.sub("", t.strip())
    t = t.strip(" .،,:-")
    return t if len(t) >= 6 and len(t.split()) >= 2 else ""

# ---------------- free text inside the request flow ----------------
# Typed answers instead of taps, several fields in one message, and "I already told you" must never
# re-ask a question or throw away what the user already gave.
_ALREADY = re.compile(r"(?:^|\s)(?:منا|انا|أنا)\s*(?:كتبت|قولت|قلت|بعته|ارسلت|ذكرت|كلمتك)|كتبتها|قلتها|already\s+(?:told|sent|wrote|said)|i\s+(?:already\s+)?(?:told|wrote|sent)", re.I)
_HELPISH = re.compile(r"(مش\s*فاهم|يعني\s*ايه|مش\s*عارف|مساعدة|مساعده|\bhelp\b|ازاي|ليه\s|كام\s*سؤال)", re.I)
_NEWREQ = re.compile(r"(عاوز|عايز|محتاج|ممكن|اعمل|اعملي|اكتب|اكتبلي|ابعت|جديد|جديدة|جديده|طلب\s*جديد|من\s*الأول|من\s*الاول|ابدأ)", re.I)
_LBL_PAT = [
    ("c_sup", re.compile(r"(?:اسم\s*الدكتور\s*المشرف|الدكتور\s*المشرف|المشرف|\bsupervisor\b)\s*[:：\-]?\s*([^\n]{2,40})", re.I)),
    ("c_student", re.compile(r"(?:اسم\s*الطالب|الاسم|اسمي|اسمى|\bname\b)\s*[:：\-]?\s*([^\n]{2,60})", re.I)),
    ("c_section", re.compile(r"(?:السكشن|سكشن|\bsection\b)\s*[:：\-]?\s*([^\n]{1,20})", re.I)),
    ("c_dept", re.compile(r"(?:القسم|\bdepartment\b|\bdept\b)\s*[:：\-]?\s*([^\n]{2,40})", re.I)),
    ("university", re.compile(r"(?:الجامعة|جامعة|\buniversity\b)\s*[:：\-]?\s*([^\n]{2,40})", re.I)),
    ("faculty", re.compile(r"(?:الكلية|كلية|كليه|\bfaculty\b|\bcollege\b)\s*[:：\-]?\s*([^\n]{2,40})", re.I)),
    ("field", re.compile(r"(?:التخصص|تخصص|\bmajor\b)\s*[:：\-]?\s*([^\n]{2,40})", re.I)),
]
_COVER_LABEL = {"c_student": "الاسم", "c_section": "السكشن", "c_dept": "القسم", "c_sup": "المشرف"}
_JOB_LABEL = {"topic": "الموضوع", "pages": "الصفحات", "language": "اللغة", "university": "الجامعة", "faculty": "الكلية", "field": "التخصص", "custom": "الطريقة المطلوبة"}
_REPEAT = {
    "pages": "عندي من كلامك: {have}.\nناقص عدد الصفحات بس: اكتب الرقم، أو اضغط من الأزرار تحت.",
    "language": "عندي من كلامك: {have}.\nناقص اللغة بس: عربي ولا إنجليزي؟",
    "university": "عندي من كلامك: {have}.\nناقص الجامعة بس (تظهر على الغلاف): اكتبها، أو اضغط «بدون جامعة».",
    "faculty": "عندي من كلامك: {have}.\nناقص الكلية بس: اكتبها، أو اضغط «بدون كلية».",
    "field": "عندي من كلامك: {have}.\nناقص التخصص بس: اكتبه، أو اختار من الأزرار.",
    "topic": "عندي من كلامك: {have}.\nناقص موضوع البحث بس: اكتبه في سطر واحد.",
}
def _num_ar(t): return (t or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
def _lang_of(t):
    n = re.sub(r"[إأآ]", "ا", (t or "").lower())
    n = re.sub(r"(^|[\s،,.])(?:لل|بال|ب)", r"\1", n)
    if re.search(r"(?:^|[\s،,.])(?:عربي|عربى|بالعربي|عربيه|عربية|arabic|ar)(?:$|[\s،,.])", n): return "ar"
    if re.search(r"(?:^|[\s،,.])(?:انجليزي|انجليزى|بالانجليزي|english|en)(?:$|[\s،,.])", n): return "en"
    return ""
def _pages_word(raw):
    """A page count written as an Arabic number word ("عشر صفحات", "خمسين") - digits already handled by the caller."""
    try:
        import chatintake as _ci
        t = _num_ar(raw or "")
        if not t: return ""
        if not re.search(r"(صفح|ورق|page)", t, re.I) and len(t.split()) > 3: return ""
        return _ci._pages_words(t)
    except Exception:
        pass
    return ""
def _parse_fields(raw):
    """Every flow field a free-text message actually states. Nothing invented: only labelled values, a bare page count, a language word, or a first line that is clearly the topic."""
    got = {}
    for key, pat in _LBL_PAT:
        m = pat.search(raw or "")
        if m:
            v = " ".join(m.group(1).split()).strip(" .،,:-")
            if v and v.lower() not in ("null", "none", "-"): got[key] = v[:60]
    n = _num_ar(raw or "")
    m = re.search(r"(\d{1,3})\s*(?:صفحة|صفحات|pages?)", n, re.I)
    if m and 1 <= int(m.group(1)) <= 300: got["pages"] = m.group(1)
    elif re.fullmatch(r"\s*\d{1,3}\s*", n) and 1 <= int(n.strip()) <= 300: got["pages"] = n.strip()
    else:
        _pw = _pages_word(raw or "")
        if _pw: got["pages"] = _pw
    lg = _lang_of(raw if (len((raw or "").strip()) <= 25 or re.search(r"(لغة|بالعربي|بالانجليزي)", raw or "", re.I)) else "")
    if lg: got["language"] = lg
    lines = [x.strip() for x in (raw or "").split("\n") if x.strip()]
    if len(lines) >= 2 and not any(p.search(lines[0]) for _k, p in _LBL_PAT) and len(lines[0]) >= 4:
        got["topic"] = lines[0][:200]
    return got
def _next_missing(job):
    if not job.get("pages"): return "pages"
    if not job.get("language"): return "language"
    if not job.get("university"): return "university"
    if not job.get("faculty") and job.get("university") != "-": return "faculty"
    if not job.get("field"): return "field"
    if not job.get("topic"): return "topic"
    for key, _l, _m in COVER_FIELDS:
        if key not in job: return "cover:" + key
    return ""
def _job_have(job):
    out = []
    for k in ("topic", "pages", "language", "university", "faculty", "field"):
        v = job.get(k)
        if not v: continue
        if k == "language": v = "عربي" if v == "ar" else "English"
        out.append(f"{_JOB_LABEL[k]}: {v}")
    for k, lab in _COVER_LABEL.items():
        if job.get(k): out.append(f"{lab}: {job[k]}")
    return "، ".join(out)
_CUSTOM_RE = re.compile(r"(?:بطريق\S*\s+(?:معين|معينة|مختلف|مختلفة|خاص|خاصة|من\s+اختيار|اللي\s+انا|غير\s+التقليد)|طريق\S*\s+من\s+اختيار|"
                       r"علي\s+مزاجي|على\s+مزاجي|شروط\s+(?:معينة|خاصة)|بشروطي|بالطريقة\s+اللي\s+انا|بأسلوب\s+معين|باسلوب\s+معين|"
                       r"مش\s+بالطريقة\s+التقليدية|غير\s+التقليدية|بطريقتى|بطريقتي|بطريقه\s+معينه)", re.I)


def _clean_got(d):
    """A field value must be a value: never a question, never two messages glued with a bar, never a question mark."""
    import chatintake as _ci
    out = {}
    for k, v in (d or {}).items():
        s = str(v or "").strip()
        if not s: continue
        if "|" in s or "؟" in s or "?" in s: continue
        if _ci.is_question(s): continue
        out[k] = s
    return out


def _answer_question(cid, raw, job):
    """A question inside an unfinished request: answer it in the section he is in, never store it as a field."""
    line = ""
    try:
        import chatintake as _ci
        j = _ci.read(raw, job, RECENT_USER.get(cid, [])[-6:-1], budget=6, where=_where(cid))
        if isinstance(j, dict):
            s = str(j.get("say") or "").strip()
            if s:
                line = _ci._strip_questions(s) or (s if not _ci.is_question(s) else "")
    except Exception:
        _elog()
    if not line:
        line = "أنا معاك خطوة بخطوة، وكل التفاصيل هتوضح قبل ما نبدأ."
    send(cid, line)


def _bad_fields(job):
    """Fields that cannot be what he said (a question, two messages glued): the confirmation card must never be built on them."""
    import chatintake as _ci
    bad = []
    for k in ("topic", "university", "faculty", "field", "c_student", "c_section", "c_dept", "c_sup"):
        v = job.get(k)
        if not v or v == "-": continue
        s = str(v)
        if "|" in s or "؟" in s or "?" in s or _ci.is_question(s): bad.append(k)
    return bad


def _flow_text(cid, st, text):
    """Free text inside an unfinished request: merge every field it carries, then continue. True when it consumed the message."""
    job = st.get("job") or {}
    raw = text or ""
    import chatintake as _ciq
    _isq = _ciq.is_question(raw)
    got = _clean_got(_parse_fields(raw))
    if _CUSTOM_RE.search(raw or "") and not job.get("custom"):
        job["_wants_custom"] = True; st["job"] = job
    if _ALREADY.search(raw):
        for prev in RECENT_USER.get(cid, [])[-4:-1]:
            for k, v in _clean_got(_parse_fields(prev)).items(): got.setdefault(k, v)
    if not got and not _ALREADY.search(raw) and not re.fullmatch(r"\s*\d{1,3}\s*", _num_ar(raw)) and not _isq:
        try:   # AI intake: one message can carry topic, pages, language, name, section, college, department, supervisor in any order
            try: _j = pipeline.classify(raw, None, budget=25)
            except TypeError: _j = pipeline.classify(raw, None)
            if isinstance(_j, dict):
                _map = {"c_student": _j.get("student_name"), "c_section": _j.get("section"), "c_dept": _j.get("department"),
                        "c_sup": _j.get("supervisor"), "university": _j.get("university"),
                        "faculty": _j.get("faculty") or _j.get("college"), "field": _j.get("field"),
                        "topic": _j.get("topic"), "pages": _j.get("pages"), "language": _j.get("language")}
                got = _clean_got({k: str(v).strip()[:200] for k, v in _map.items() if v and str(v).strip().lower() not in ("null", "none")})
                if got.get("pages"):
                    # عدد الصفحات من الـAI بيتقيّد بنفس حد الشات: رقم بره 1..300 بيتشال، والطلب بيسأل تاني
                    _pg = "".join(ch for ch in str(got["pages"]) if ch.isdigit())
                    got["pages"] = _pg if (_pg and 1 <= int(_pg) <= 300) else ""
                got = {k: v for k, v in got.items() if v}
        except Exception: _elog()
    if not got and not _ALREADY.search(raw) and not _isq:
        nxt = _next_missing(job)
        s = raw.strip()
        if nxt == "language" and 0 < len(s) <= 25:
            lg = _lang_of(s)
            if lg: got["language"] = lg
        elif nxt in ("university", "faculty", "field", "topic") and 2 <= len(s) <= 60 and "\n" not in s and not _HELPISH.search(s) and not _NEWREQ.search(s) and not re.match(r"^[/\U0001F3E0]", s):
            got[nxt] = s[:60]
    if _isq:   # a question is answered, never stored as a field; the flow then re-asks its one open question once
        for k, v in got.items(): job[k] = v
        st["job"] = job; st["await"] = None
        _answer_question(cid, raw, job)
        st["_rep_force"] = True
        step(cid); return True
    if not got:
        if _ALREADY.search(raw):
            st["_rep_force"] = True; st["await"] = None; step(cid); return True
        return False
    for k, v in got.items(): job[k] = v
    st["job"] = job; st["await"] = None
    if _ALREADY.search(raw): st["_rep_force"] = True
    step(cid); return True

def _custom_line(job):
    """The method he dictated, shown on the confirmation card so he sees it before he pays."""
    v = job.get("custom")
    return f"\nالطريقة المطلوبة: {v}" if v and v != "-" else ""


def step(cid):
    """Ask the next missing piece with buttons, or start the job.
    Never asks the same question twice in a row: the second time it says what it already has and asks only the missing piece."""
    st = state.get(cid)
    if not st or not isinstance(st.get("job"), dict): return menu(cid)   # a session that is not a research job (the commerce screens keep their own state) has nothing to step
    job = st["job"]
    if not job.get("type"): return menu(cid)
    _pg = "".join(ch for ch in str(job.get("pages") or "") if ch.isdigit())
    if _pg and not (1 <= int(_pg) <= 300):
        job["pages"] = ""   # رقم بره الحد مايتحسبش طلب بفلوس: الطلب بيسأل تاني بدل ما يمشي بكارت سعر
        st["job"] = job
    _bad = _bad_fields(job)          # junk never drives a question or the card: drop it first
    if _bad:
        for _k in _bad: job.pop(_k, None)
        st["job"] = job; st["_rep_force"] = True
        send(cid, "معلش، " + " و".join(_JOB_LABEL.get(_k, _k) for _k in _bad) + " مش واضح من كلامك. خلينا نظبطه الأول.")
    _q = _next_missing(job)
    _same = bool(st.get("_q") == _q and _q)
    _force = bool(st.pop("_rep_force", False))
    _rep = _same or _force
    st["_qn"] = 1 if _force else ((st.get("_qn", 0) + 1) if _same else 0)
    st["_q"] = _q
    def _a(text, rows, **kw):
        if _rep:
            lab = _COVER_LABEL.get(_q.split(":", 1)[-1]) or _JOB_LABEL.get(_q) or "الباقي"
            if st["_qn"] >= 2:
                text = (f"معلش، هسألك بطريقة تانية. {lab}: اكتبه، أو اختار من الأزرار اللي تحت، أو اضغط تخطي." if _q.startswith("cover:") else f"معلش، هسألك بطريقة تانية: {lab}؟")
            else:
                base = _REPEAT.get(_q) or ("عندي من كلامك: {have}.\nناقص {lab} بس (يظهر على الغلاف) — اكتبه أو اضغط تخطي. ولو القسم هو الكلية نفسها اضغط تخطي.")
                text = base.replace("{have}", _job_have(job) or "لسه مفيش").replace("{lab}", lab)
        if text == _LAST_Q.get(cid):
            text = "معلش على التكرار. " + text
        _LAST_Q[cid] = text
        return ask(cid, text, rows, **kw)
    if job.get("_wants_custom") and not job.get("custom"):
        st["await"] = "custom"; st["_q"] = ""
        return ask(cid, "تحب الشغل يبقى بالطريقة اللي في دماغك؟ قوللي بالظبط: المراجع في آخر البحث ولا في كل صفحة، المقدمة قد إيه، والصفحات كام، وأي شرط تاني — اكتبه أو ابعت صوت وأنا أمشي عليه بالحرف.",
                   [[("المراجع في آخر البحث", "cs:refs_end"), ("مراجع في كل صفحة", "cs:refs_page")], [("⏭ تخطي", "cs:skip")]])
    if not job.get("pages"):
        # السؤال نفسه بيثبت الحالة: النص الحر بعد كده يترفض بالمدقق بدل ما يروح للتصنيف ويتحاسب.
        # في الطلب المتعدد (batch) بنسيب الحالة زي ما هي: مساره بيقرا الإلغاء بنفسه.
        if not st.get("batch"): st["await"] = "pages"
        return _a("كام صفحة؟", [[(str(n), f"p:{n}") for n in (3, 5, 8, 10)], [(str(n), f"p:{n}") for n in (15, 20, 30, 50)], [("رقم تاني (اكتبه)", "x:pages")], [("🏠 القائمة", "m:menu")]])
    if not job.get("language"):
        return _a("لغة الكتابة؟", [[("🇪🇬 عربي", "l:ar"), ("🇬🇧 English", "l:en")], [("🏠 القائمة", "m:menu")]])
    if not job.get("university"):
        ks = list(UNIS.items()); rows = [[(v, f"u:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return _a("الجامعة (تظهر على الغلاف)؟", rows + [[("جامعة تانية (اكتبها)", "x:uni"), ("بدون جامعة", "u:none")]])
    if not job.get("faculty") and job.get("university") != "-":
        ks = list(FACULTIES.items()); rows = [[(v, f"c:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return _a("الكلية؟", rows + [[("كلية تانية (اكتبها)", "x:fac"), ("بدون كلية", "c:none")]])
    if not job.get("field") and job.get("faculty") not in (None, "", "-"):
        job["field"] = job["faculty"].replace("كلية ", "", 1)
    if not job.get("field"):
        ks = list(FIELDS.items()); rows = [[(v, f"f:{k}") for k, v in ks[i:i + 2]] for i in range(0, len(ks), 2)]
        return _a("التخصص؟", rows + [[("تخصص تاني (اكتبه)", "x:field")], [("🏠 القائمة", "m:menu")]])
    if not job.get("topic"):
        st["await"] = "topic"; return _a("اكتب موضوع البحث بالتحديد (نص، أو ابعت صوت أو صورة).", [])
    if job.get("type") == "research":   # cover-page details, research only (Mohamed 51297775); every step can be skipped
        for key, label, _meta in COVER_FIELDS:
            if key not in job:
                st["await"] = "cf:" + key
                return _a(f"اكتب {label} (هيظهر على الغلاف تحت العنوان)، أو اضغط تخطي.", [[("⏭ تخطي", "cf:skip")]])
    if not st.get("confirmed"):
        if st.get("batch"):
            import multijob; return multijob.next_step(cid)
        lang = "عربي" if job["language"] == "ar" else "English"
        return ask(cid, f"تأكيد الطلب:\n{TYPES[job['type']]}\nالموضوع: {job['topic']}\nالجامعة: {job.get('university', '-')} | {job.get('faculty', '-')}{cover_lines(job)}\nالصفحات: {job['pages']} | التخصص: {job['field']} | اللغة: {lang}" + _custom_line(job) + CU.price_line(cid, "job", {"job": job}),
                   [[(("✅ ابدأ (هيتخصم من رصيدك)" if CU.price_line(cid, "job", {"job": job}).strip() else "✅ ابدأ الطلب"), "go:1"), ("❌ إلغاء", "m:menu")]])
    state.pop(cid, None)
    label = f"{TYPES[job['type']]}: «{job['topic']}» ({job['pages']} ص)"
    if start_or_queue(cid, "job", {"job": dict(job)}, label): return
    send(cid, _pol(cid, "received", "تمام، بدأت.", must=r"(بدأ|بدا|شغال|ماشي)") + f" التقدير الأولي حوالي {(60 + int(job['pages']) * 4) // 60 + 1} دقيقة وبيتحسب بدقة أكتر مع التقدم، وهتشوف شريط التقدم هنا.")

AUDIO_EXT = (".m4a", ".mp3", ".wav", ".ogg", ".oga", ".opus", ".aac", ".flac", ".amr", ".wma", ".mp4")
TG_MAX_BYTES = TG_MAX_MB * 1024 * 1024   # 20 MB on the public Bot API; larger only with the self-hosted server
def _tg_size(msg):
    for k in ("voice", "audio", "document", "video_note", "video"):
        d = msg.get(k)
        if isinstance(d, dict) and d.get("file_size"): return int(d["file_size"])
    return 0
def media_of(msg):
    if msg.get("voice") or msg.get("audio"):
        v = msg.get("voice") or msg.get("audio"); return (v.get("mime_type", "audio/ogg"), download(v["file_id"]))
    if msg.get("photo"): return ("image/jpeg", download(msg["photo"][-1]["file_id"]))
    d = msg.get("document")
    if d and d.get("mime_type", "").startswith(("image/", "audio/", "application/pdf")): return (d["mime_type"], download(d["file_id"]))
    if d and (d.get("file_name") or "").lower().endswith(AUDIO_EXT): return ("audio/" + (d["file_name"].rsplit(".", 1)[-1].lower().replace("m4a", "mp4")), download(d["file_id"]))
def _rs(cid, kind, facts=None, user_text="", need=(), t=2.5):
    """AI-written human reply (replystyle.compose) that never raises and never hangs the handler."""
    try:
        import replystyle
        return replystyle.compose(cid, kind, facts or {}, user_text, None, timeout=t, need=need) or ""
    except Exception:
        return ""


def _rw(cid, user_text=""):
    """Warm, varied service greeting (replystyle.welcome); instant, never waits on the model."""
    try:
        import replystyle
        return replystyle.welcome(cid, user_text) or ""
    except Exception:
        return ""


def _pol(cid, kind, template, user_text="", must=None):
    """Fixed template by default; the model may reword it only when replystyle.polish guards pass (max 3s)."""
    try:
        import replystyle
        return replystyle.polish(cid, kind, template, None, user_text, must=must) or template
    except Exception:
        return template


_PROMISE = re.compile(r"(دي\s*(ال)?خطوات|الخطوات\s*(كالتالي|هي|كده|:)|دي\s*(ال)?قائمه|دي\s*(ال)?قائمة|القائمه?\s*(كالتالي|هي|كده|:)|كالتالي\s*:|دي\s*(ال)?خدمات|الخدمات\s*(المتاحه|المتاحة|كالتالي|هي|:)|دي\s*(ال)?اقسام|الاقسام\s*(كالتالي|هي|:))")
_BULLET = re.compile(r"(^|\n)\s*([•\-–\*]|\d+[\).]|[✅❌📄➕🚪💰💲🎟🎁🔹🔸▪️👉])")


def _hollow(t):
    """A reply that promises steps or a list but carries none. An empty promise is worse than an honest miss."""
    x = (t or "").strip()
    if not x or not _PROMISE.search(x): return False
    if _BULLET.search(x): return False
    return x.count("\n") < 2


_MENU_ASK = re.compile(r"(قائمه|قائمة|منيو|menu|الاقسام|الأقسام|اقسام|أقسام)", re.I)
_SVC_HINT = re.compile(r"(بحث|ابحث|رساله|رسالة|ماجستير|دكتوراه|تلخيص|لخص|ترجم|ترجمة|تنسيق|عرض|سلايد|تشابه|تفريغ|تحويل|سيره|سيرة|cv|quiz|اسئله|أسئلة)", re.I)
_FILLER_TXT = re.compile(r"^\s*(?:الو+|ألو+|الوو|هاي|هالو|hi|hello|هلا|تمام|ماشي|اوك|أوك|ok|فاهميني|فاهمني|فهمت|رد|يا بوت|بوت|بص|طيب)\s*[؟?!.،,]*\s*$", re.I)


def _front_words(cid, text=""):
    """A conversational message gets words back, never the section menu card."""
    t = (text or "").strip()
    if not t or _FILLER_TXT.match(t):
        return "معاك يا فندم 👋 قولّي محتاج إيه وأنا أظبطه معاك: بحث، تلخيص، ترجمة، تنسيق، عرض تقديمي، أو أي حاجة تانية."
    return "تحت أمرك 👌 قولّي عايز تعمل إيه بالظبط وأنا أبدأ معاك، ولو حابب تشوف الأقسام كلها اكتب «القائمة»."


def _real_screen(cid, user_text, model_text=""):
    """Show the real screen the reply was talking about instead. True when it handled the message."""
    try:
        import commerce_ui as CU
        return bool(CU.free_screen(cid, (user_text or "") + " " + (model_text or "")))
    except Exception:
        _elog(); return False


def _say_guarded(cid, s, user_text=""):
    """Send a model-written reply, unless it is an empty promise: then the real screen goes instead."""
    if not s: return False
    if _hollow(s) and _real_screen(cid, user_text, s): return True
    send(cid, s); return True


def busy(cid):
    """Notify once per job; re-notify only after 5 minutes of silence (repeated taps stay quiet)."""
    now = time.time()
    if now - active[cid].get("busy_ts", 0) < 300: return
    active[cid]["busy_ts"] = now
    send(cid, _pol(cid, "working", "جارٍ تنفيذ طلبك الآن", must=r"(شغال|جاري|جارٍ|بنفذ|بجهز|ثواني|لحظ)") + "، آخر خطوة: " + active[cid].get("last", "بدأت") + ". هبعتلك الملفات أول ما تخلص.")
# Telegram "Menu" button: the bot's command list. Command names must be latin lowercase; the descriptions are Arabic.
CMDS = [("menu", "القائمة الرئيسية", None), ("research", "اكتب بحث", "t:research"), ("master", "رسالة ماجستير", "t:master"), ("phd", "رسالة دكتوراه", "t:phd"),
        ("translate", "ترجمة", "o:trans"), ("rewrite", "إعادة صياغة", "o:rewrite"), ("summary", "تلخيص", "o:sum"), ("grammar", "تدقيق لغوي", "o:grammar"),
        ("convert", "تحويل ملف", "o:convert"), ("format", "تنسيق ملف", "o:format"), ("cite", "توثيق المراجع", "o:cite"), ("similarity", "فحص التشابه", "o:sim"),
        ("slides", "عرض تقديمي", "o:pptx"), ("quiz", "أسئلة استذكار", "o:quiz"), ("cv", "عمل سيرة ذاتية", "o:cv"), ("transcribe", "تفريغ صوت أو صورة", "o:transcribe"),
        ("history", "سجل أعمالي", "o:history"), ("help", "مساعدة", "m:help"), ("report", "الإبلاغ عن مشكلة", "m:report")]
CMD_MAP = {c: d for c, _t, d in CMDS if d}
MENU_BOTS = {"tagropa_2026_bot", "Office_Master_2026_bot"}      # owner approved the menu button for the real bot (51081587)
# بوت الأرقام بس (قرار محمد ٢٣ ديسمبر ٢٠٢٦): البوت ده مالوش غير «أرقام». القصر على مستوى
# البوت نفسه — نفس الكود بيشغّل بوت تنزيل الفيديوهات وباقي الخدمات زي ما هي.
YT_ONLY_BOTS = {"tagropa_2026_bot"}
_ME = {"user": None}
def me_username():
    if _ME["user"] is None:
        try:
            _ME["user"] = str(((tg("getMe") or {}).get("result") or {}).get("username") or "").strip()
        except Exception:
            _ME["user"] = ""
    return _ME["user"]
def yt_only():
    if os.environ.get("YT_ONLY") == "1": return True
    u = me_username()
    return bool(u) and u in YT_ONLY_BOTS
_OWNER_CMDS = {"/template", "/health", "/crm", "/بياناتي", "/mydata", "/followups", "/stats", "/learn",
               "/ban", "/unban", "/banned", "/limits", "/usage", "/عداد", "/الاستهلاك", "/backup",
               "/report", "/restore"}      # أوامر إدارة المالك — بلا /start و/menu والبث
# أزرار بوت الأرقام تحت الشات (reply keyboard) — تفضل ظاهرة، وكل زرار بيرجّع قسمه بس.
YT_KB = {"keyboard": [[{"text": "📊 الإحصائيات"}], [{"text": "🎬 الفيديوهات"}, {"text": "👥 المتابعين"}]],
         "resize_keyboard": True, "is_persistent": True}
YT_KB_JSON = json.dumps(YT_KB, ensure_ascii=False)
YT_BUTTONS = {"📊 الإحصائيات": "stats", "🎬 الفيديوهات": "videos", "👥 المتابعين": "followers"}
def send_yt(cid, text):
    """رسالة بوت الأرقام: HTML + أزرار الأقسام التلاتة، من غير كيبورد الخدمات."""
    EDIT.pop(cid, None); _note_bot(cid, text)
    try:
        tg("sendMessage", chat_id=cid, text=text[:4000], parse_mode="HTML", reply_markup=YT_KB_JSON)
    except Exception: _elog()
def setup_menu():
    """Register the command list and make the Menu button open it. Never raises; safe to repeat."""
    try:
        me = (tg("getMe") or {}).get("result") or {}
        if not (me.get("username") in MENU_BOTS or os.environ.get("MENU_BUTTON") == "1"): return False
        if (me.get("username") or "") in YT_ONLY_BOTS or os.environ.get("YT_ONLY") == "1":
            # بوت الأرقام: مفيش قائمة أوامر خالص — الشغل كله بأزرار تحت الشات
            r1 = tg("setMyCommands", commands="[]")
            r2 = tg("setChatMenuButton", menu_button=json.dumps({"type": "default"}))
            print("menu setup (numbers bot, no commands)", (r1 or {}).get("ok"), (r2 or {}).get("ok"), flush=True)
            return bool((r1 or {}).get("ok") and (r2 or {}).get("ok"))
        r1 = tg("setMyCommands", commands=json.dumps([{"command": c, "description": t} for c, t, _d in CMDS], ensure_ascii=False))
        r2 = tg("setChatMenuButton", menu_button=json.dumps({"type": "commands"}))
        print("menu setup", (r1 or {}).get("ok"), (r2 or {}).get("ok"), flush=True)
        return bool((r1 or {}).get("ok") and (r2 or {}).get("ok"))
    except Exception:
        _elog(); return False
def run_command(cid, text):
    """/translate etc. behave exactly like the matching button. Returns True when handled."""
    m = re.match(r"/([A-Za-z_]+)(?:@\w+)?(?:\s|$)", text or "")
    d = CMD_MAP.get(m.group(1).lower()) if m else None
    if not d: return False
    state.pop(cid, None)
    on_callback({"id": None, "message": {"chat": {"id": cid}, "message_id": 0}, "data": d})
    return True
_DEB = {}; _DEB_L = threading.Lock()
_INFL = set(); _INFL_L = threading.Lock()   # (chat, button) pairs whose handler is running right now
def on_callback(cq):
    if not isinstance(cq, dict) or not isinstance((cq.get("message") or {}).get("chat"), dict): return   # not a button press on one of our messages
    cid = cq["message"]["chat"]["id"]; data = cq.get("data")
    if not isinstance(data, str): data = ""
    if yt_only() and (cq.get("from") or {}).get("id") != OWNER: return   # بوت الأرقام: مفيش أزرار لغير المالك
    if guard(cid, (cq.get("from") or {}).get("id")):
        if cq.get("id"): tg("answerCallbackQuery", callback_query_id=cq["id"])
        return
    _stats_touch(cid)
    if cq.get("id"): tg("answerCallbackQuery", callback_query_id=cq["id"])
    _dk = (cid, data, cq["message"].get("message_id")); _now = time.time()
    with _DEB_L:
        if _now - _DEB.get(_dk, 0) < float(os.environ.get("DEB_WIN", "0.7")): return   # same button on the same message again within 0.7 s: a double tap or a duplicated event, one action only
        _DEB[_dk] = _now
        if len(_DEB) > 2000:
            for _k in [k_ for k_, t_ in _DEB.items() if _now - t_ > 5]: _DEB.pop(_k, None)
    _ik = (cid, data)
    with _INFL_L:
        if _ik in _INFL: return   # the same button of this chat is still being handled (slow handler, second tap after the debounce window): one action only
        _INFL.add(_ik)
    try: return _on_callback_run(cid, data, cq)
    finally:
        with _INFL_L: _INFL.discard(_ik)
OWNER_ONLY_CB = {"o:ask", "m:stats"}   # the destinations _offer() hides from a customer: the tap itself must be refused too
def _on_callback_run(cid, data, cq):
    EDIT[cid] = cq["message"]["message_id"]
    if data in OWNER_ONLY_CB and cid != OWNER: return menu(cid)   # a forwarded message keeps its buttons, a stale screen keeps its data
    k, _, v = data.partition(":")
    if k == "cm": return CU.on_cb(cid, v)
    if k == "sec": return section_screen(cid, v)
    if k == "omsg":
        if cid != OWNER: return menu(cid)
        act, _, arg = v.partition(":")
        if act == "t": return owner_msg_toggle(cid, arg)
        if act == "p": return owner_msg_menu(cid, int(arg) if arg.isdigit() else 0)
        if act == "all": return owner_msg_all(cid)
        if act == "clear": return owner_msg_clear(cid)
        if act == "next": return owner_msg_next(cid)
        if act == "s": return owner_msg_send(cid, arg)
        if act == "resume": return owner_msg_resume(cid, arg)
        if act == "drop": return owner_msg_drop(cid, arg)
        return owner_msg_menu(cid)
    if k == "hs": return hist_resend(cid, v)
    if k == "hv": return hist_versions(cid, v)
    if k == "bk": return backup_cb(cid, v)
    if k == "ts":
        m_, _, t_ = v.partition(":"); return tsum_press(cid, m_, t_)
    if k == "ocr":
        m_, _, t_ = v.partition(":"); return ocr_press(cid, m_, t_)
    if k == "cs":
        st = state.get(cid)
        if not st or not isinstance(st.get("job"), dict) or st.get("await") != "custom": return step(cid) if st else menu(cid)
        _pre = {"refs_end": "المراجع في آخر البحث", "refs_page": "مراجع في كل صفحة (حواشي)", "skip": "-"}
        st["job"]["custom"] = _pre.get(v, "-"); st["await"] = None; return step(cid)
    if k == "cf":
        st = state.get(cid); aw = (st or {}).get("await") or ""
        if v != "skip" or not aw.startswith("cf:") or not isinstance((st or {}).get("job"), dict): return menu(cid) if not st else step(cid)
        st["job"][aw[3:]] = "-"; st["await"] = None; return step(cid)
    if k == "st": return stats_screen(cid, "" if v == "home" else v)
    if k == "crm":
        if v.startswith("me:"): return CRM.on_user_cb(cid, v[3:])
        if v.startswith("mk:"): return CRM.on_user_cb(cid, v)
        return CRM.on_cb(cid, v)
    if k == "cmo": return CU.on_owner_cb(cid, v)
    if k == "rp":
        if cid != OWNER: return menu(cid)
        if v == "list": state.pop(cid, None); return rep_screen(cid)
        act, _, n = v.partition(":")
        if act == "s":
            state[cid] = {"await": "rsnote:" + n, "job": {}}
            return ask(cid, f"✏️ اكتب ملاحظة قصيرة عن حل البلاغ #{n} (هتتبعت للمستخدم)، أو اكتب - لو من غير ملاحظة.", [[("↩️ إلغاء", "rp:list")]], push=False)
        if act == "o": return rep_set(cid, n, False)
        return
    if k == "qcx":
        with QLOCK:
            q = QUEUE.get(cid) or []
            gone = None
            for i, it in enumerate(q):
                if it.get("qid") == v:
                    gone = q.pop(i); break
            if q: QUEUE[cid] = q
            else: QUEUE.pop(cid, None)
            _queue_save(cid)
            left = len(q)
        if gone:
            _msg = UI.ok("اتلغى الطلب", gone.get("label"), ("وعندك %d طلب تاني مستني." % left) if left else None)
            if gone.get("qid"): _order_note(cid, gone["qid"], gone.get("label") or "", text=_msg)
            else: send(cid, _msg)
        else: send(cid, "الطلب ده مش في الطابور (يمكن بدأ بالفعل أو اتلغى قبل كده).")
        return
    if k == "qlist":
        q = QUEUE.get(cid) or []
        if not q: return send(cid, UI.info("مفيش طلبات مستنية", "كل اللي بعتّه اتنفذ. ولو فيه طلب شغال هتلاقيه في «📦 طلباتي»."))
        rows = [[("❌ إلغاء: " + str(it["label"])[:24], "qcx:" + it["qid"])] for it in q]
        return ask(cid, UI.head("%s طلباتك المستنية" % UI.E["orders"],
                                "\n\n".join(UI.state("waiting") + "\n" + str(it["label"]) for it in q)), rows)
    if k == "mj":
        return _batch_drive(cid) if ((state.get(cid) or {}).get("batch") or {}).get("jobs") else menu(cid)
    if k == "mjr":
        import multijob; return multijob.retry(cid, v)
    if k == "rate":
        _rm = EDIT.get(cid)
        if _rm and (cid, _rm) in RATED: EDIT.pop(cid, None); return   # same rating message tapped again: already counted, no second thank-you
        try: stars = int(v)
        except Exception: return menu(cid)
        if stars < 1 or stars > 5: return menu(cid)
        if _rm:
            RATED.add((cid, _rm))
            if len(RATED) > 5000: RATED.clear()
        kind = RATEPEND.pop(cid, "")
        _rate_add(kind, stars)
        if stars <= 3:
            state[cid] = {"await": "rate_text", "job": {}, "rate_kind": kind, "rate_stars": stars, "rate_type": "problem"}
            return ask(cid, "آسفين إن النتيجة ماجاتش على قد المطلوب 😔 احكيلنا إيه المشكلة في سطرين عشان نصلحها:", [])
        if stars == 4:
            state[cid] = {"await": "rate_text", "job": {}, "rate_kind": kind, "rate_stars": stars, "rate_type": "inquiry"}
            return ask(cid, "جميل ⭐ تحب نحسّن إيه أكتر؟ أو لو عندك أي سؤال عن النتيجة اكتبه:", [])
        _thx = "🌟🌟🌟🌟🌟 شكراً جداً على تقييمك! إحنا بنطوّر البوت باستمرار عشان يخدمك أحسن كل يوم."
        _m = EDIT.pop(cid, None)
        if _m:   # the rating message itself becomes the thank-you (stars gone), then the one main menu follows as the last message
            try: tg("editMessageText", chat_id=cid, message_id=_m, text=_thx, reply_markup=kb([]))
            except Exception: _elog()
            if MENU_MID.get(cid) == _m: MENU_MID.pop(cid, None); _MM_DIRTY[0] = True
        else: send(cid, _thx)
        return menu(cid)
    if k == "fa":
        if v == "close":
            ASK.pop(cid, None); state.pop(cid, None)
            return ask(cid, "🔒 قفلت الملف. تحب تعمل حاجة تانية؟", [[("🏠 القائمة الرئيسية", "m:menu")]])
        if v == "more":
            state[cid] = {"await": "askfile:q", "job": {}}
            return ask(cid, "اكتب سؤالك عن «%s»:" % ((ASK.get(cid) or {}).get("name") or "الملف"), [])
        return menu(cid)
    if k == "pv":
        p = PV.get(cid)
        if v == "no":
            PV.pop(cid, None); return menu(cid)
        if not p: return menu(cid)
        if v == "edit":
            PV.pop(cid, None)
            if p.get("aw"): state[cid] = {"await": p["aw"], "job": {}}
            return ask(cid, "تمام. ابعت المحتوى تاني (أو غيّر الإعدادات من القايمة) وأنا هوضّحلك التفاصيل قبل ما يبدأ.", [[("🏠 القائمة", "m:menu")]])
        if v == "go":
            PV.pop(cid, None)
            return start_or_queue(cid, p["fn"], p["spec"], p["label"])
        return menu(cid)
    if k == "m":
        if v == "recent": return recent_screen(cid)
        if v == "resume":
            d = _state_load(cid)
            if not d: return menu(cid)
            st = {k: d[k] for k in _STATE_KEYS if k in d}
            state[cid] = st
            if st.get("job"):
                send(cid, "⏪ رجعناك لآخر خطوة وصلتلها:")
                return step(cid)
            if (st.get("await") or "").startswith("other:"):
                return ask(cid, "⏪ كمّل من حيث وقفت: ابعت المحتوى المطلوب (نص أو ملف أو صوت أو صورة).", [])
            return step(cid)
        if v == "back":
            h = HIST.get(cid) or []
            if not h: return menu(cid)
            item = h.pop()
            text0, rows0 = item[0], item[1]
            _h = bool(item[2]) if len(item) > 2 else False
            rows0 = [[(t, d) for t, d in r if d not in ("m:back", "m:menu")] for r in rows0]
            rows0 = [r for r in rows0 if r]
            return ask(cid, text0, rows0, push=False, html=_h)
        if v == "report":
            _stats_touch(cid, feature="report")
            state[cid] = {"await": "report", "job": {}}
            return ask(cid, "🐞 اكتب المشكلة اللي واجهتك: إيه اللي كنت بتعمله وإيه اللي حصل غلط. هيوصل للمشرف وهبعتلك هنا أول ما تتصلح.", [])
        if v == "stats":
            return stats_screen(cid)
        if v == "all": return all_services(cid)
        if v == "thesis": return thesis_menu(cid)
        if v == "ocr": return ocr_help(cid)
        if v == "noop": return None        # the label that separates the services block from the account block
        if v == "help": return help_menu(cid)
        if v in HELP_TEXT:
            send(cid, HELP_TEXT[v]); return ask(cid, "تحب تشوف حاجة تانية؟", HELP_ROWS)
        return menu(cid)
    if k == "tl":
        if v == "change":
            rows = [[("🇬🇧 English", "tl:en"), ("🇪🇬 عربي", "tl:ar")], [("🇫🇷 Français", "tl:fr"), ("🇩🇪 Deutsch", "tl:de")], [("🇪🇸 Español", "tl:es"), ("🇹🇷 Türkçe", "tl:tr")], [("🇮🇹 Italiano", "tl:it")]]
            return ask(cid, "ترجم إلى أي لغة؟", rows)
        pref_set(cid, "trans_lang", TL_LANGS.get(v, v))
        state[cid] = {"await": "other:trans", "job": {}}
        return ask(cid, f"تمام، هترجم إلى {TL_LANGS.get(v, v)} وده هيفضل اختيارك. ابعت النص (أو صوت أو صورة).", [])
    if k == "rw":
        state[cid] = {"await": "other:rewrite", "job": {}, "rw_mode": v}
        return ask(cid, f"تمام: {RW_LABELS.get(v, v)}. ابعت النص اللي عايز إعادة صياغته.", [])
    if k == "cvl":
        import modE_cv
        st = state.setdefault(cid, {"job": {}})
        st["cvs"] = modE_cv.Session(v); st["await"] = "cv"
        return cv_ask(cid, st)
    if k == "cvskip":
        st = state.get(cid) or {}
        if not st.get("cvs") or st.get("await") != "cv": return menu(cid)
        r = st["cvs"].answer("ما عنديش")
        return cv_polish(cid, st) if r["stage"] == "confirm" else cv_ask(cid, st)
    if k == "cvok":
        st = state.pop(cid, {}) or {}
        s = st.get("cvs")
        if not s: return menu(cid)
        return start_or_queue(cid, "cv_build", {"raw": s.raw_for_build(), "polished": s.polished, "lang": s.lang}, "📄 عمل CV (سيرة ذاتية Word + PDF)")
    if k == "cven":
        last = CV_LAST.get(cid)
        if not last or time.time() - last["ts"] > 6 * 3600: return send(cid, "السيرة الذاتية اتمسحت من الذاكرة، اعملها تاني من القائمة وهطلعلك الإنجليزي معاها.")
        return start_or_queue(cid, "cv_en", {"polished": last["polished"], "lang": "en"}, "🇬🇧 CV بالإنجليزي")
    if k == "cvpolish":
        st2 = state.get(cid)
        if not st2 or not st2.get("cvs"): return menu(cid)
        return cv_polish(cid, st2)
    if k == "cvraw":
        st2 = state.get(cid)
        if not st2 or not st2.get("cvs") or st2["cvs"].polished is None: return menu(cid)
        import modE_cv as modE
        st2["await"] = "cv:confirm"
        return ask(cid, modE.format_summary(st2["cvs"].polished, st2["cvs"].lang)[:3700],
                   [[("✅ تأكيد وإنشاء الملفات", "cvok")], [("✏️ تعديل حقل", "cvedit")]])
    if k == "cvedit":
        if not (state.get(cid) or {}).get("cvs"): return menu(cid)
        labels = [("الاسم", "name"), ("الهاتف", "phone"), ("البريد", "email"), ("الوظيفة المستهدفة", "target"),
                  ("التعليم", "education"), ("المهارات", "skills"), ("اللغات", "languages"), ("الخبرات", "experience"), ("الدورات", "courses")]
        rows = [[(a, "cve:" + b) for a, b in labels[i:i + 3]] for i in range(0, len(labels), 3)]
        return ask(cid, "أي حقل تحب تعدّله؟", rows)
    if k == "cve":
        st = state.get(cid) or {}
        if not st.get("cvs"): return menu(cid)
        st["await"] = "cve:" + v
        return send(cid, "اكتب القيمة الجديدة:")
    st = state.setdefault(cid, {"job": {}})
    if not isinstance(st.get("job"), dict): st["job"] = {}   # a chat whose session is not a research job (the commerce screens keep their own) still gets a job dict instead of a KeyError
    if k == "t" and THESIS_WHATSAPP and v in ("master", "phd"): return _thesis_wa(cid)
    if k == "h":
        fn, _, rest = v.partition(":")
        if fn == "b":
            cbk = SVC_CB_BACK.get(rest)
            if cbk: return _on_callback_run(cid, cbk, {"message": {"chat": {"id": cid}, "message_id": 1}})
            return menu(cid)
        return help_card(cid, fn)
    if k == "t": state[cid] = {"job": {"type": v}}; HELP_ONCE[cid] = "job"
    elif k == "p": st["job"]["pages"] = v
    elif k == "f": st["job"]["field"] = FIELDS.get(v, v)
    elif k == "l": st["job"]["language"] = v
    elif k == "u": st["job"]["university"] = UNIS.get(v, "-"); st["job"]["faculty"] = st["job"].get("faculty") or ("-" if v == "none" else "")
    elif k == "c": st["job"]["faculty"] = FACULTIES.get(v, "-")
    elif k == "x":
        _xm = {"pages": "اكتب عدد الصفحات (رقم):", "field": "اكتب التخصص:", "uni": "اكتب اسم الجامعة:", "fac": "اكتب اسم الكلية:"}
        if v not in _xm: return
        st["await"] = v; return ask(cid, _xm[v], [])
    elif k == "go":
        _gmid = EDIT.get(cid); _gtext = str((cq.get("message") or {}).get("text") or "").strip()
        if v == "batch":
            _bj = ((st.get("batch") or {}).get("jobs") or [])
            if not _bj: state.pop(cid, None); return menu(cid)
            state.pop(cid, None)
            try:
                if _gmid: CU.close_card(cid, _gmid, (_gtext + "\n\n✅ تم التأكيد · " + _cairo(time.time())).strip())
            except Exception: _elog()
            if start_or_queue(cid, "job", {"jobs": _bj}, f"📚 دفعة {len(_bj)} أبحاث"): return
            return send(cid, f"تمام، بدأت الدفعة: {len(_bj)} أبحاث بالتوازي. هيتبعتلك رسالة تقدم واحدة بتوضح حالة كل بحث، وكل بحث يوصلك بملفه لوحده أول ما يخلص.")
        st["confirmed"] = True
        try:   # the card he tapped must not keep its buttons (Mohamed 7:55 PM)
            if _gmid: CU.close_card(cid, _gmid, (_gtext + "\n\n✅ تم التأكيد · " + _cairo(time.time())).strip())
        except Exception: _elog()
    elif k == "cv":
        state[cid] = {"await": "other:convert:" + v, "job": {}}
        want = "بي دي إف" if v == "p2w" else "وورد (docx)"
        got = "وورد" if v == "p2w" else "بي دي إف"
        return ask(cid, f"ابعت ملف {want}.\nوهرجعلك ملف {got}.", [])
    elif k == "sum":
        state[cid] = {"await": "other:sum:" + v, "job": {}}
        return ask(cid, "ابعتلي الملف (PDF أو Word) أو الصق النص اللي عايز تلخيصه.", [])
    elif k == "cite":
        state[cid] = {"await": "other:cite:" + v, "job": {}}
        return ask(cid, "ابعتلي المراجع، كل مرجع في سطر لوحده (نص مباشر أو ملف).", [])
    elif k == "o":
        if v == "trans":
            lang = pref_get(cid, "trans_lang")
            if not lang:
                rows = [[("🇬🇧 English", "tl:en"), ("🇪🇬 عربي", "tl:ar")], [("🇫🇷 Français", "tl:fr"), ("🇩🇪 Deutsch", "tl:de")], [("🇪🇸 Español", "tl:es"), ("🇹🇷 Türkçe", "tl:tr")], [("🇮🇹 Italiano", "tl:it")]]
                return _svc_ask(cid, "translate", "ترجم إلى أي لغة؟ (هتتحفظ ومش هسألك تاني)", rows)
            state[cid] = {"await": "other:trans", "job": {}}
            return _svc_ask(cid, "translate", f"🌐 الترجمة إلى {lang}. ابعت النص أو الصوت أو الصورة.", [[("🔁 تغيير اللغة", "tl:change")]])
        if v == "ask":
            return askfile_open(cid)
        if v == "rewrite":
            rows = [[(RW_MODES[0][1], "rw:paraphrase"), (RW_MODES[1][1], "rw:formal")], [(RW_MODES[2][1], "rw:simplify"), (RW_MODES[3][1], "rw:shorten")], [(RW_MODES[4][1], "rw:expand")]]
            return _svc_ask(cid, "rewrite", "اختار نوع إعادة الصياغة:", rows)
        state[cid] = {"await": "other:" + v, "job": {}}
        if v == "sim": return _svc_ask(cid, "similarity", "🔍 فحص التشابه: ابعتلي ملف PDF أو Word أو صورة، أو الصق النص (30 كلمة على الأقل). الفحص تقدير تقريبي مقابل مصادر مفتوحة ومش بديل Turnitin، وبياخد حوالي دقيقة.", [])
        if v == "format": return _svc_ask(cid, "format", "🧾 تنسيق ملف: ابعتلي ملف Word (docx) وهنسقهولك تنسيق أكاديمي (خط واضح، مسافات مظبوطة، عناوين بارزة) وأرجعهولك جاهز.", [])
        if v == "transcribe": return _svc_ask(cid, "transcribe", f"🎙 تفريغ: ابعتلي رسالة صوتية أو ملف صوتي (حتى {TG_MAX_MB} ميجا) أو صورة فيها نص، وهبعتلك النص مفرّغ من غير أي تعليق. التسجيلات الطويلة بتتفرّغ على أجزاء وكل جزء بيوصلك أول ما يخلص.", [])
        if v == "convert":
            return _svc_ask(cid, "convert", "تحويل أي اتجاه؟", [[("📄 من بي دي إف إلى وورد", "cv:p2w")], [("📑 من وورد إلى بي دي إف", "cv:w2p")]])
        if v == "sum":
            return _svc_ask(cid, "summarize", "طول الملخص؟", [[("قصير", "sum:short"), ("متوسط", "sum:medium"), ("مفصّل", "sum:long")]])
        if v == "cite":
            return _svc_ask(cid, "cite", "اختار نمط التوثيق:", [[("APA 7", "cite:apa"), ("MLA 9", "cite:mla")], [("Harvard", "cite:harvard"), ("IEEE", "cite:ieee")], [("Chicago", "cite:chicago")]])
        if v == "pptx":
            state[cid] = {"await": "other:pptx", "job": {}}
            return _svc_ask(cid, "pptx", "📊 عرض تقديمي: ابعتلي النص أو ملف PDF/Word (أو صورة)، وهطلعلك ملف PowerPoint جاهز بشرائح ونقط.", [])
        if v == "quiz":
            state[cid] = {"await": "other:quiz", "job": {}}
            return _svc_ask(cid, "quiz", "❓ أسئلة استذكار: ابعتلي النص أو الملف اللي عايز أسئلة عليه (اختيار من متعدد + صح وخطأ مع الإجابات).", [])
        if v == "defq":
            state[cid] = {"await": "other:defq", "job": {}}
            return _svc_ask(cid, "defq", "❓ أسئلة المناقشة: ابعتلي نص الرسالة أو البحث (أو ملفه)، وهطلعلك أسئلة يتوقعها الممتحنون مع نقاط إجابة كل سؤال من شغلك.", [])
        if v == "defdeck":
            state[cid] = {"await": "other:defdeck", "job": {}}
            return _svc_ask(cid, "defdeck", "🎤 عرض المناقشة: ابعتلي نص الشغل (أو ملفه)، وهطلعلك عرض PowerPoint: شريحة لكل سؤال متوقع مع نقاط إجابته.", [])
        if v == "grammar":
            state[cid] = {"await": "other:grammar", "job": {}}
            return _svc_ask(cid, "grammar", "✅ تدقيق لغوي: ابعتلي النص أو ملف Word/PDF، وهصحح الأخطاء الإملائية والنحوية وأرجعلك النسخة المصححة.", [])
        if v == "cv":
            return _svc_ask(cid, "cv", "📄 عمل CV (سيرة ذاتية Word + PDF، مع خطاب تقديم لو حبيت). اختر اللغة:", [[("عربي", "cvl:ar"), ("English", "cvl:en")]])
        if v == "history": return do_history(cid)
        if v == "orders": return orders_screen(cid)
        if v not in OTHER: return menu(cid)
        return send(cid, f"{OTHER[v][0]}: ابعتلي النص أو الصوت أو الصورة (ممكن مع تعليمات في الكابشن).")
    if cid in state: step(cid)
# ------------------------------------------------------------------ one follow-up after a delivery (off until he approves the words)
FOLLOWUP_DEFAULT = {"on": False, "hours": 6, "text": "وصل الملف؟ لو محتاج أي تعديل ابعتلي هنا وأنا أظبطه."}
_FU_LAST = [0.0]
FU_INDEX = "followups/index.json"
def _followup_cfg():
    """The switch, the delay and the exact words, all from config/followup.json. Off by default: nothing goes to a
    customer until the wording is his."""
    d = store.get("config/followup.json") if store.ON else None
    c = dict(FOLLOWUP_DEFAULT)
    if isinstance(d, dict):
        if isinstance(d.get("on"), bool): c["on"] = d["on"]
        try: c["hours"] = max(1.0, min(72.0, float(d.get("hours", c["hours"]))))
        except (TypeError, ValueError): pass
        t = d.get("text")
        if isinstance(t, str) and t.strip(): c["text"] = t.strip()[:500]
    return c
def _fu_path(cid): return f"followups/{cid}.json"
def _fu_items(cid):
    d = store.get(_fu_path(cid)) or {}
    return [x for x in (d.get("items") or []) if isinstance(x, dict)]
def followup_note(cid, title):
    """Remember that this customer received a result, so one follow-up can go out later. Sends nothing."""
    try:
        if not store.ON or not _followup_cfg()["on"]: return False
        items = _fu_items(cid)
        items.append({"id": f"{int(time.time())}{random.randrange(100, 999)}", "title": (title or "")[:60],
                      "ts": time.time(), "sent": False})
        store.put(_fu_path(cid), {"items": items[-20:]})
        idx = store.get(FU_INDEX) or []
        idx = [str(x) for x in idx] if isinstance(idx, list) else []
        if str(cid) not in idx: store.put(FU_INDEX, (idx + [str(cid)])[-500:])
        return True
    except Exception: _elog(); return False
def followup_tick():
    """Called from the main loop: send each due follow-up once. One message per customer, however many files are due.
    Does nothing at all while the switch is off."""
    if not store.ON or time.time() - _FU_LAST[0] < 600: return
    _FU_LAST[0] = time.time()
    c = _followup_cfg()
    if not c["on"]: return
    idx = store.get(FU_INDEX) or []
    if not isinstance(idx, list): return
    now = time.time()
    for cid in [str(x) for x in idx][:50]:
        try:
            items = _fu_items(cid)
            due = [x for x in items if not x.get("sent") and now - float(x.get("ts") or 0) >= c["hours"] * 3600]
            if not due: continue
            send(int(cid), c["text"])
            for x in due: x["sent"] = True
            store.put(_fu_path(cid), {"items": items[-20:]})
        except Exception: _elog(); continue
def followups_cmd(cid):
    """Owner: who is waiting on a follow-up and who already got one."""
    if cid != OWNER: return menu(cid)
    idx = store.get(FU_INDEX) or []
    idx = [str(x) for x in idx] if isinstance(idx, list) else []
    pend = sent = 0
    for c in idx:
        for x in _fu_items(c):
            if x.get("sent"): sent += 1
            else: pend += 1
    c = _followup_cfg()
    head = ("المتابعة شغالة، بعد " + _ar(int(c["hours"])) + " ساعة من التسليم." if c["on"] else "المتابعة مقفولة (مفيش رسالة بتتبعت للعملاء).")
    return send(cid, "📮 متابعة العملاء\n" + head + "\nمستنيين: " + _ar(pend) + " · اتبعتلهم: " + _ar(sent))

# ------------------------------------------------------------------ encrypted backup of the money data (owner only)
BK_HOUR = 3            # Egypt hour after which the daily backup is sent
_BK_LAST = [0.0]; _BK_PEND = {}   # restore previews waiting for the owner's choice: id -> (files, ts)
def _egy_day(): return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 7200))
def backup_now(manual=False):
    """Make the encrypted backup and send it to the owner. Returns True only when Telegram accepted the file. Never raises."""
    try:
        if not store.ON: return False
        d = tempfile.mkdtemp(); p, n, src = backup.make(d)
        hist_begin(OWNER)
        cap = f"💾 نسخة احتياطية مشفرة · {n} ملف" + ("" if src == "env" else " · المفتاح محفوظ داخل المخزن (مش مستقل)") + "\nلاسترجاعها ابعتها هنا مع كتابة /restore"
        ok = sendfile(OWNER, p, cap); _HOUT.pop(OWNER, None)
        if ok and not manual:
            try: store.put("backup_state.json", {"last": _egy_day(), "ts": time.time(), "files": n})
            except Exception: pass
        if not ok: CU.alert("النسخة الاحتياطية اتجهزت بس مااتبعتش. هحاول تاني.")
        return bool(ok)
    except Exception:
        _elog(); CU.alert("فشل عمل النسخة الاحتياطية (خطأ تخزين أو قراءة). هحاول تاني."); return False
def backup_tick():
    """Called from the main loop; at most one attempt per 30 minutes, once per Egypt day after BK_HOUR."""
    if yt_only(): return      # بوت الأرقام: مفيش بيانات عملاء تعملها نسخة احتياطية
    if not store.ON or time.time() - _BK_LAST[0] < 1800: return
    if int(time.strftime("%H", time.gmtime(time.time() + 7200))) < BK_HOUR: return
    _BK_LAST[0] = time.time()   # at most one store read per 30 minutes, whether or not a backup is due
    st = store.get("backup_state.json", None)
    if isinstance(st, dict) and st.get("last") == _egy_day(): return
    backup_now()
# ------------------------------------------------------------------ daily report to the owner
REPORT_DEFAULT = {"on": True, "hour": 9}   # Cairo hour after which yesterday's numbers are sent
_RPT_LAST = [0.0]
def _report_cfg():
    d = store.get("config/report.json") if store.ON else None
    c = dict(REPORT_DEFAULT)
    if isinstance(d, dict):
        if isinstance(d.get("on"), bool): c["on"] = d["on"]
        try: c["hour"] = max(0, min(23, int(d.get("hour", c["hour"]))))
        except (TypeError, ValueError): pass
    return c
def _report_day(back=1):
    """The day the report covers (yesterday by default), on the same Egypt clock the stats use."""
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 7200 - back * 86400))
def _day_label(day):
    try:
        _y, m, d = day.split("-")
        return _ar(int(d)) + " " + _AR_MON[int(m) - 1]
    except Exception:
        return day
def _report_text(day=None):
    """Yesterday in numbers: requests, the most asked services, people, errors. Reads only; never raises."""
    day = day or _report_day()
    try:
        feats, days, users = _stats_collect()
        x = days.get(day) or {"new": set(), "active": set(), "uses": 0, "feats": {}}
        by = sorted((x.get("feats") or {}).items(), key=lambda kv: -kv[1])
        top = "، ".join(f"{STAT_FEATURES.get(k, k)} {_ar(v)}" for k, v in by[:4] if v) or "مفيش طلبات"
        L = ["📋 تقرير يوم " + _day_label(day), "",
             "الطلبات: " + _ar(x.get("uses", 0)),
             "عملاء نشطين: " + _ar(len(x.get("active") or [])) + " · جداد: " + _ar(len(x.get("new") or [])),
             "الأكثر طلبًا: " + top,
             "إجمالي المستخدمين: " + _ar(len(users)),
             _errs_line()]
        return _rtl(L)
    except Exception:
        _elog(); return "📋 تقرير اليوم: حصلت مشكلة وأنا بجمّع الأرقام."
def report_tick():
    """Called from the main loop: once per Egypt day, after the configured hour, send the owner yesterday's numbers."""
    if yt_only(): return      # بوت الأرقام: تقرير عملاء — مالوش لازمة هنا
    if not store.ON or time.time() - _RPT_LAST[0] < 1800: return
    c = _report_cfg()
    if not c["on"]: return
    if int(time.strftime("%H", time.gmtime(time.time() + 7200))) < c["hour"]: return
    _RPT_LAST[0] = time.time()   # at most one store read per 30 minutes, whether or not a report is due
    day = _report_day()
    st = store.get("report_state.json", None)
    if isinstance(st, dict) and st.get("last") == day: return
    try: send(OWNER, _report_text(day))
    except Exception: _elog(); return
    try: store.put("report_state.json", {"last": day, "ts": time.time()})
    except Exception: _elog()
def report_preview(cid):
    """Owner: /report shows the same numbers now, without waiting for the hour and without moving the daily state."""
    if cid != OWNER: return menu(cid)
    return send(cid, _report_text(_report_day(0)))

def restore_preview(cid, msg):
    if cid != OWNER: return menu(cid)
    d = msg.get("document") or {}
    if not d.get("file_id") or not str(d.get("file_name", "")).endswith(".omb"): return send(cid, "ابعت ملف النسخة الاحتياطية (امتداد .omb) مع كتابة /restore.")
    if (d.get("file_size") or 0) > 40 * 1024 * 1024: return send(cid, "الملف كبير بشكل غير معتاد، مش هفتحه.")
    try: blob = download(d["file_id"])
    except Exception: return send(cid, "مقدرتش أنزّل الملف، ابعته تاني.")
    files = backup.read(blob)
    if files is None: return send(cid, "❌ الملف ده مش سليم أو المفتاح مش متطابق (ممكن يكون اتعدّل أو من نسخة تانية). مفيش حاجة اتغيرت.")
    m, df, sm = backup.diff(files)
    rid = f"{int(time.time())}{random.randrange(100, 999)}"; _BK_PEND[rid] = (files, time.time())
    for k in [k for k, v in _BK_PEND.items() if time.time() - v[1] > 900]: _BK_PEND.pop(k, None)
    lines = ["📦 معاينة الاسترجاع (لسه مفيش حاجة اتغيرت)", "", f"ملفات في النسخة: {_ar(len(files))}", f"ناقصة من المخزن حاليًا: {_ar(len(m))}", f"مختلفة عن الحالية: {_ar(len(df))}", f"متطابقة: {_ar(len(sm))}"]
    if df: lines += ["", "أمثلة للمختلف:"] + [f"• {x}" for x in df[:8]]
    rows = [[(f"♻️ استرجع الناقص فقط ({_ar(len(m))})", f"bk:m:{rid}")]]
    if df: rows.append([(f"⚠️ استرجع الناقص + استبدل المختلف (ماعدا الدفتر والأسماء)", f"bk:a:{rid}")])
    rows.append([("❌ إلغاء", f"bk:x:{rid}")])
    ask(cid, "\n".join(lines), rows, push=False, nav=False)
def backup_cb(cid, v):
    if cid != OWNER: return menu(cid)
    act, _, rid = v.partition(":")
    if act == "now":
        send(cid, "⏳ بجهّز النسخة الاحتياطية..."); ok = backup_now(manual=True)
        return None if ok else send(cid, "النسخة ماتبعتتش، شوف التنبيه اللي فوق.")
    ent = _BK_PEND.pop(rid, None)
    if act == "x": return send(cid, "اتلغى. مفيش حاجة اتغيرت.")
    if not ent or time.time() - ent[1] > 900: return send(cid, "المعاينة انتهت، ابعت الملف تاني مع /restore.")
    r = backup.restore(ent[0], overwrite=(act == "a"))
    try: C_ = CU.C; C_.ENT.clear(); CU.SESS.clear(); CU._ROLES.clear(); _SEEN_USERS.clear(); _HAS_STATE.clear()
    except Exception: pass
    send(cid, f"✅ تم الاسترجاع\nاتعمل: {_ar(r['created'])} · اتبدّل: {_ar(r['overwritten'])} · فشل: {_ar(r['failed'])} · سايبه مختلف: {_ar(r['left_different'])}" + ("\n⚠️ في ملفات فشلت، شغّل الاسترجاع تاني." if r["failed"] else ""))

# ------------------------------------------------------------------ transcript summary buttons (تلخيص / فهمني المطلوب / المهم بس)
TR_KEEP_DAYS = 7; TR_MAX_KEEP = 3; TR_MAX_CHARS = 200000; TR_CHUNK = 28000
TSUM_MODES = {"s": ("تلخيص", "اكتب ملخصًا قصيرًا بالعربية الفصحى المبسطة في 5 إلى 6 أسطر فقط، يعطي الفكرة العامة للمحاضرة."),
              "t": ("فهمني المطلوب", "استخرج ما يُطلب من المستمع فقط: المهام والواجبات والتسليمات والمواعيد والامتحانات وأي شيء عليه أن يفعله، كقائمة نقطية بالعربية، وبجانب كل بند موعده إن ذُكر. إذا لم يذكر النص أي مطلوب فقل بوضوح: لا يوجد مطلوب منك في هذا التسجيل."),
              "k": ("المهم بس", "اكتب النقاط المهمة فقط كقائمة نقطية قصيرة بالعربية، بلا مقدمات ولا حشو ولا تكرار.")}
_TSUM_RUN = {}; _TRSW = [0.0]
def tr_save(cid, text):
    """Keep a transcript for TR_KEEP_DAYS so its summary buttons keep working. Returns the transcript id or None. Never raises."""
    try:
        text = (text or "").strip()
        if not store.ON or len(text) < 200: return None
        with _HLOCK:
            d = store.get(f"tr/{cid}.json"); now = time.time()
            items = [x for x in (d.get("items") if isinstance(d, dict) else []) or [] if isinstance(x, dict) and now - x.get("ts", 0) < TR_KEEP_DAYS * 86400]
            tid = f"{int(now)}{random.randrange(100, 999)}"
            items.append({"id": tid, "ts": now, "text": text[:TR_MAX_CHARS], "sums": {}}); items = items[-TR_MAX_KEEP:]
            return tid if store.put(f"tr/{cid}.json", {"items": items}) else None
    except Exception: _elog(); return None
def _tr_get(cid, tid):
    d = store.get(f"tr/{cid}.json") if store.ON else None
    for x in (d.get("items") if isinstance(d, dict) else []) or []:
        if isinstance(x, dict) and str(x.get("id")) == str(tid) and time.time() - x.get("ts", 0) < TR_KEEP_DAYS * 86400: return x
    return None
def tr_buttons(cid, tid):
    if tid: ask(cid, "تحب أطلعلك حاجة من التفريغ ده؟ (التفريغ الأصلي مش بيتغير)", [[("📝 تلخيص", f"ts:s:{tid}")], [("📌 فهمني المطلوب", f"ts:t:{tid}")], [("⭐ المهم بس", f"ts:k:{tid}")], [("🏠 القائمة", "m:menu")]], push=False)
def tr_sweep():
    """Delete expired transcripts (called daily). Returns the number of files touched."""
    n = 0
    try:
        for pth in [x for x in store.walk() if x.startswith("tr/")]:
            d = store.get(pth); now = time.time()
            items = [x for x in (d.get("items") if isinstance(d, dict) else []) or [] if isinstance(x, dict) and now - x.get("ts", 0) < TR_KEEP_DAYS * 86400]
            if not items: store.delete(pth); n += 1
            elif len(items) != len(d.get("items") or []): store.put(pth, {"items": items}); n += 1
    except Exception: _elog()
    return n
def _tsum_run(text, mode):
    title, inst = TSUM_MODES[mode]
    if len(text) <= TR_CHUNK * 1.2:
        return (llm.ask(f"{inst}\nاعتمد على النص فقط ولا تضف أي معلومة من عندك. لا تغيّر أسماء أو أرقام أو تواريخ.\n<text>\n{text}\n</text>", fc="tsum") or "").strip()
    parts = [text[i:i + TR_CHUNK] for i in range(0, len(text), TR_CHUNK)]
    notes = [(llm.ask(f"هذا جزء {i} من {len(parts)} من تفريغ محاضرة. استخرج منه بإيجاز كل ما يخص هذا الطلب: {inst}\nاعتمد على النص فقط.\n<text>\n{pt}\n</text>", fc="tsum") or "").strip() for i, pt in enumerate(parts, 1)]
    return (llm.ask(f"هذه ملاحظات مستخرجة من أجزاء محاضرة واحدة. ادمجها دون تكرار في ناتج واحد نهائي. {inst}\nاعتمد على الملاحظات فقط.\n<notes>\n" + "\n\n".join(notes) + "\n</notes>", fc="tsum") or "").strip()
def tsum_press(cid, mode, tid):
    if mode not in TSUM_MODES: return menu(cid)
    ent = _tr_get(cid, tid)
    if not ent: return send(cid, f"التفريغ ده اتمسح (بنحتفظ بالتفريغ {_ar(TR_KEEP_DAYS)} أيام بس). ابعت التسجيل تاني وهفرّغه.")
    cached = (ent.get("sums") or {}).get(mode)
    if cached:
        return send(cid, f"{TSUM_MODES[mode][0]} (محفوظ):\n\n{cached}"[:4000])
    key = (cid, tid, mode)
    if time.time() - _TSUM_RUN.get(key, 0) < 900: return send(cid, _pol(cid, "waiting", "⏳ جارٍ التلخيص دلوقتي، هيوصلك أول ما يخلص.", must=r"(تلخيص|لخص|ملخص)"))
    _TSUM_RUN[key] = time.time()
    if not start_or_queue(cid, "tsum", {"tid": tid, "mode": mode}, f"{TSUM_MODES[mode][0]} من التفريغ"): pass
def do_tsum(cid, tid, mode):
    key = (cid, tid, mode)
    try:
        def fn(prog):
            ent = _tr_get(cid, tid)
            if not ent: return {"text": "التفريغ ده اتمسح، ابعت التسجيل تاني."}
            cached = (ent.get("sums") or {}).get(mode)
            if cached: return {"text": f"{TSUM_MODES[mode][0]}:\n\n{cached}"}
            prog("بلخّص التفريغ"); out = _tsum_run(ent["text"], mode)
            if not out: raise llm.LLMError("empty summary")
            with _HLOCK:
                d = store.get(f"tr/{cid}.json") or {}
                for x in d.get("items") or []:
                    if str(x.get("id")) == str(tid): x.setdefault("sums", {})[mode] = out
                store.put(f"tr/{cid}.json", d)
            return {"text": f"{TSUM_MODES[mode][0]}:\n\n{out}"[:3900]}
        _e = _tr_get(cid, tid) or {}
        run_feature(cid, TSUM_MODES[mode][0], fn, "tsum", subject=_hist_title_of(_e.get("text", ""), ""), rename=False)
    finally: _TSUM_RUN.pop(key, None)

# ------------------------------------------------------------------ per-user usage limit (hourly and daily)
LIMITS_DEFAULT = {"per_hour": 5, "per_day": 0}   # 0 = no cap; Mohamed said 5 requests an hour
_ULL = threading.Lock(); _UL_NOTE = {}
def _limits_cfg():
    """The caps, from config/limits.json, so he can change them without touching code."""
    d = store.get("config/limits.json") if store.ON else None
    c = dict(LIMITS_DEFAULT)
    if isinstance(d, dict):
        for k in c:
            try:
                v = int(d.get(k, c[k]))
                if v >= 0: c[k] = v
            except (TypeError, ValueError): pass
    return c
def _usage_path(cid): return f"usage/{cid}.json"
def _req_sig(fn_name, spec, label):
    """What makes two requests the same request: the same kind of work on the same subject. A re-run keeps its
    signature, so asking again for the same thing is not a second new request."""
    job = (spec or {}).get("job") or {}
    subj = " ".join(str(job.get("topic") or (spec or {}).get("subject") or label or "").split()).lower()
    return (str(job.get("type") or fn_name) + "|" + subj)[:120] if subj else ""
def _usage_hits(d):
    """Accepted requests, newest last, as {ts, sig}. Tolerates the older shape (bare timestamps)."""
    out = []
    for x in ((d or {}).get("hits") or []):
        if isinstance(x, dict) and isinstance(x.get("ts"), (int, float)): out.append({"ts": float(x["ts"]), "sig": str(x.get("sig") or "")})
        elif isinstance(x, (int, float)): out.append({"ts": float(x), "sig": ""})
    return out
def usage_left(cid):
    """(left this hour, left today, config) for the owner screen and the refusal message. None left = 0."""
    c = _limits_cfg(); now = time.time()
    d = store.get(_usage_path(cid)) if store.ON else None
    hits = [h for h in _usage_hits(d) if now - h["ts"] < 86400]
    hour = len([h for h in hits if now - h["ts"] < 3600])
    return (max(0, c["per_hour"] - hour) if c["per_hour"] else None,
            max(0, c["per_day"] - len(hits)) if c["per_day"] else None, c)
def usage_check(cid, sig=""):
    """None = this request may start. 'hour' / 'day' = the cap is reached; the user is told once, not on every try.
    A re-run of a request already counted in the last 24 hours is neither counted nor refused: only new requests
    count against the cap. The owner is never limited, and with no store there is nothing to count against."""
    if cid == OWNER or not store.ON: return None
    c = _limits_cfg(); now = time.time()
    with _ULL:
        d = store.get(_usage_path(cid)) or {}
        hits = [h for h in _usage_hits(d) if now - h["ts"] < 86400]
        if sig and any(h["sig"] == sig for h in hits):
            return None                     # the same request again: allowed, and it does not use up the cap
        hour = [h for h in hits if now - h["ts"] < 3600]
        why = "hour" if (c["per_hour"] and len(hour) >= c["per_hour"]) else ("day" if (c["per_day"] and len(hits) >= c["per_day"]) else None)
        if why:
            if now - _UL_NOTE.get(cid, 0) > 600:   # say it once per ten minutes, not on every tap
                _UL_NOTE[cid] = now
                if why == "hour":
                    send(cid, "⏳ وصلت لحد " + _ar(c["per_hour"]) + " طلبات في الساعة. استنى شوية وكمل، وطلباتك اللي فوق الحد مش هتتحسب.")
                else:
                    send(cid, "⏳ وصلت لحد " + _ar(c["per_day"]) + " طلب في اليوم. الحد بيتجدد بكرة، ولو محتاج أكتر كلمني.")
            return why
        hits.append({"ts": now, "sig": sig})
        store.put(_usage_path(cid), {"hits": hits[-300:]})
    return None
def limits_cmd(cid, text):
    """Owner: /limits shows the caps and where each user stands; /limits 5 20 sets them (0 = off)."""
    if cid != OWNER: return menu(cid)
    parts = [p for p in text.split()[1:]]
    if parts:
        try:
            vals = {"per_hour": int(parts[0]), "per_day": int(parts[1]) if len(parts) > 1 else _limits_cfg()["per_day"]}
            if min(vals.values()) < 0: raise ValueError
        except ValueError:
            return send(cid, "اكتب: /limits 5 20 (في الساعة ثم في اليوم، و0 يعني مفيش حد).")
        store.put("config/limits.json", vals)
        return send(cid, "✅ الحد بقى: " + _ar(vals["per_hour"]) + " في الساعة، " + _ar(vals["per_day"]) + " في اليوم (0 يعني مفيش حد).")
    c = _limits_cfg()
    return send(cid, "⏱ الحد الحالي: " + (_ar(c["per_hour"]) + " في الساعة" if c["per_hour"] else "مفيش حد في الساعة")
                + " · " + (_ar(c["per_day"]) + " في اليوم" if c["per_day"] else "مفيش حد في اليوم")
                + "\nغيّره بـ: /limits 5 20")


def _usage_name(cid):
    """The customer's name for the counter screen; empty when there is no record (the screen then shows the id tail)."""
    try:
        r = CRM.get_cid(cid) or {}
        return str(r.get("name") or "")
    except Exception:
        return ""


def usage_cmd(cid, text):
    """Owner: /usage (or /عداد) - what the bot actually spent today: per provider, per service and per client."""
    if cid != OWNER: return menu(cid)          # owner-only: it names clients
    try: usage.flush()                          # show what is counted now, not what was written last time
    except Exception: _elog()
    try: active = llm.active_providers()
    except Exception: active = []
    return send(cid, usage.report_ar(active=active, name_of=_usage_name))

# ------------------------------------------------------------------ owner ban/unban + per-user rate limit
RL_MAX = 20; RL_WINDOW = 60.0; RL_NOTICE_GAP = 30.0
_RL = {}; _RL_NOTE = {}; _BAN = [None]; _BLOCK = threading.Lock()
def _ban_load():
    if _BAN[0] is None:
        d = store.get("config/banned.json") if store.ON else None
        _BAN[0] = d if isinstance(d, dict) and isinstance(d.get("ids"), dict) else {"ids": {}}
    return _BAN[0]
def is_banned(cid): return str(cid) in _ban_load()["ids"]
def guard(cid, uid=None):
    """None = go on. 'banned' / 'slow' = the request was answered here and must stop. The owner is never limited."""
    if cid == OWNER or uid == OWNER: return None
    if is_banned(cid):
        if time.time() - _RL_NOTE.get(("b", cid), 0) > 600:
            _RL_NOTE[("b", cid)] = time.time(); send_plain(cid, "حسابك موقوف حاليًا. لو شايف إن ده غلط تواصل مع صاحب البوت.")
        return "banned"
    now = time.time()
    with _BLOCK:
        q = _RL.setdefault(cid, []); q[:] = [t for t in q if now - t < RL_WINDOW]; q.append(now); n = len(q)
    if n > RL_MAX:
        if now - _RL_NOTE.get(("r", cid), 0) > RL_NOTICE_GAP:
            _RL_NOTE[("r", cid)] = now; send(cid, "⏳ بتبعت بسرعة كبيرة. استنى دقيقة وكمّل، ورسائلك الزيادة اتتجاهلت.")
        return "slow"
    return None
def _find_user(arg):
    """chat id, or @username / exact name from the users list. Returns (cid or None, error text or None)."""
    arg = (arg or "").strip()
    if not arg: return None, "اكتب رقم المستخدم أو @username. مثال: /ban 123456789"
    if re.fullmatch(r"-?\d{3,15}", arg): return int(arg), None
    d = store.get("users.json") if store.ON else None
    d = d if isinstance(d, dict) else {}
    key = arg.lstrip("@").lower()
    hits = [k for k, v in d.items() if isinstance(v, dict) and (str(v.get("username", "")).lower() == key or str(v.get("name", "")).strip().lower() == arg.lower())]
    if len(hits) == 1: return int(hits[0]), None
    if not hits: return None, "ملقيتش المستخدم ده. استخدم رقم المستخدم."
    return None, "فيه أكتر من مستخدم بنفس الاسم. استخدم الرقم بدل الاسم."
_OM = {}                      # token -> {"cid": target chat, "text": message, "ts": when it was prepared}; memory only, gone on restart
_OM_LOCK = threading.Lock()
_OM_TTL = 600                 # a prepared message is only good for 10 minutes, then he must write it again

_OMSEL = {}          # owner chat -> {"sel": set of chats, "page": int}: what he ticked in the picker
_PICK_PER = 6        # users per picker page


def _user_short(c):
    """One user in a few words: the name, then @username or the last six digits of the id so two equal names can be told apart."""
    try:
        d = store.get("users.json") if store.ON else None
        v = (d or {}).get(str(c)) if isinstance(d, dict) else None
    except Exception:
        v = None
    v = v if isinstance(v, dict) else {}
    nm = (v.get("name") or "").strip() or "بدون اسم"
    un = ("@" + v["username"].strip()) if (v.get("username") or "").strip() else str(c)[-6:]
    return nm + " · " + un


def _pick_label(c, sel):
    return ("✅ " if sel else "▫️ ") + _user_short(c)


def _pick_state(cid):
    d = _OMSEL.get(cid)
    if not isinstance(d, dict): d = _OMSEL[cid] = {"sel": set(), "page": 0}
    d["sel"] = set(int(c) for c in (d.get("sel") or []))
    return d


def owner_msg_menu(cid, page=None):
    """Owner only: pick who gets the message. Names only, nothing typed, nothing sent from here."""
    if cid != OWNER: return menu(cid)
    if not _OB_BUSY[0]:
        _act = _jactive()
        if _act and _act != "unreadable" and ob_recover(True) in ("interrupted",): return
    st = _pick_state(cid)
    if page is not None: st["page"] = int(page)
    rows = _ob_targets()
    if not rows: return send(cid, "مفيش مستخدمين أبعتلهم دلوقتي.")
    pages = max(1, (len(rows) + _PICK_PER - 1) // _PICK_PER)
    st["page"] = max(0, min(int(st.get("page") or 0), pages - 1))
    chunk = rows[st["page"] * _PICK_PER:(st["page"] + 1) * _PICK_PER]
    kb = [[(_pick_label(c, c in st["sel"]), "omsg:t:%d" % c)] for c in chunk]
    kb.append([("👥 كل المستخدمين", "omsg:all"), ("🧹 مسح الاختيار", "omsg:clear")])
    nav = []
    if st["page"] > 0: nav.append(("⬅️", "omsg:p:%d" % (st["page"] - 1)))
    if st["page"] < pages - 1: nav.append(("➡️", "omsg:p:%d" % (st["page"] + 1)))
    if nav: kb.append(nav)
    kb.append([("التالي ➡️ (المختار %d)" % len(st["sel"]), "omsg:next")])
    return ask(cid, "✉️ رسالة\n\nاضغط على الاسم عشان تختاره أو تشيله.", kb, push=False)


def owner_msg_toggle(cid, c):
    """Owner only: tick or untick one user and show the same screen again."""
    if cid != OWNER: return menu(cid)
    st = _pick_state(cid)
    try: c = int(c)
    except Exception: return owner_msg_menu(cid)
    if c in st["sel"]: st["sel"].discard(c)
    else: st["sel"].add(c)
    return owner_msg_menu(cid)


def owner_msg_all(cid):
    """Owner only: tick every user the bot knows (the owner and banned chats are never in that list)."""
    if cid != OWNER: return menu(cid)
    _pick_state(cid)["sel"] = set(_ob_targets())
    return owner_msg_menu(cid)


def owner_msg_clear(cid):
    """Owner only: untick everything and start again."""
    if cid != OWNER: return menu(cid)
    _pick_state(cid)["sel"] = set()
    return owner_msg_menu(cid)


def owner_msg_next(cid):
    """Owner only: move on to the text once at least one user is ticked."""
    if cid != OWNER: return menu(cid)
    st = _pick_state(cid)
    if not st["sel"]: return send(cid, "اختار مستخدم واحد على الأقل الأول.")
    state[cid] = {"await": "omtext"}
    return ask(cid, "اكتب نص الرسالة اللي هتتبعت لـ %d." % len(st["sel"]), [[("❌ إلغاء", "m:menu")]], push=False)


def owner_analytics(cid):
    """Owner only: one summary screen built from what the bot already records. Counts only: no names, no message content."""
    if cid != OWNER: return menu(cid)
    try: feats, days, users = _stats_collect()
    except Exception: _elog(); feats, days, users = {}, {}, {}
    xt = days.get(_stats_day(), {"new": set(), "active": set(), "uses": 0})
    tot = sum(feats.values())
    L = ["📊 التحليل", "",
         "👥 المستخدمين: " + _ar(len(users)),
         "🆕 جدد اليوم: " + _ar(len(xt["new"])) + " · 🟢 نشطون اليوم: " + _ar(len(xt["active"])),
         "🧾 العمليات: " + _ar(tot)]
    if feats:
        top = sorted(feats.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        L.append("🏆 أكثر الخدمات: " + " · ".join(_feat_name(k) + " " + _ar(n) for k, n in top))
    try:
        jobs = 0
        for _a in CU._all_accounts():
            _x = CU._cust_stats(_a["key"]) or {}
            jobs += _x.get("jobs", 0) or 0
        _rv = CU.revenue()
        L.append("💵 الإيرادات (دفعات مؤكدة بس، بعد خصم المرتجع، من غير الهدايا):")
        L.append("   النهارده " + _ar(int(_rv["today"]["net"])) + " · آخر ٣٠ يوم " + _ar(int(_rv["d30"]["net"])) + " · الكل " + _ar(int(_rv["all"]["net"])) + " جنيه")
        L.append("💼 شغل منفذ: " + _ar(int(jobs)))
    except Exception:
        _elog(); L.append("💵 الإيرادات: مش قادر أقراها دلوقتي")
    try:
        tags = router.tag_summary()
        if tags:
            sv = sum(v.get("served", 0) for v in tags.values()); fl = sum(v.get("failed", 0) for v in tags.values()); lg = sum(v.get("legacy", 0) for v in tags.values())
            L += ["", "🧠 الراوتر: خدم " + _ar(sv) + " · فشل " + _ar(fl) + " · قديم " + _ar(lg)]
        else:
            L += ["", "🧠 الراوتر: مفيش عدّ لسه"]
    except Exception: pass
    return ask(cid, "\n".join(L),
               [[("👥 المستخدمين", "st:users"), ("🏆 الخدمات", "st:svc")],
                [("📅 آخر ٧ أيام", "st:week")],
                [("👥 العملاء", "cmo:cu:0"), ("📊 نقاط الحسابات", "cmo:pstats")]], push=False)


_OB_BUSY = [False]
_OB_LOCK = threading.Lock()
_OB_PACE = float(os.environ.get("OB_PACE", "0.06"))   # ~16 messages a second, under Telegram's 30/s limit
_OB_TEXT_DAYS = 7                  # the message text is kept only while a broadcast is unfinished; after 7 days it is dropped for good
_OB_BLOCK_DAYS = 30                # a chat that blocked the bot is left out of the list for 30 days, then tried again once
_OB_MAX_ID = 10 ** 13              # Telegram user ids are positive and far below this
_OB_SAVE_FAILS = 3                 # this many saves in a row failing pauses the broadcast: nothing is ever sent without its "sending" mark saved first
_OB_WHY = {"owner": "حسابك أنت", "group_id": "معرّف جروب", "invalid_id": "معرّف غير صالح", "banned": "موقوف", "blocked": "حاظر البوت",
           "no_record": "مفيش له سجل", "expired": "المدة خلصت"}
_OB_ST = {"sent": "وصلت", "blocked": "حاظر البوت", "invalid": "غير صالح", "failed": "فشل", "unknown": "غير مؤكد", "skipped": "متخطّى", "cancelled": "اتلغت"}


def _sget(path):
    """(ok, value): ok False means the read failed, which is never the same as 'no file'."""
    if hasattr(store, "get_checked"): return store.get_checked(path)
    return True, store.get(path)


def _ob_ctx():
    """What the skip rules need, read once per broadcast: users, banned chats, chats that recently blocked the bot."""
    d = store.get("users.json") if store.ON else None
    users = d if isinstance(d, dict) else {}
    try: banned = set(str(k) for k in _ban_load()["ids"])
    except Exception: banned = set()
    ok, b = _sget("config/blocked_users.json") if store.ON else (True, None)
    blocked = b if (ok and isinstance(b, dict)) else {}
    return {"users": users, "banned": banned, "blocked": blocked}


def _ob_reason(c, ctx):
    """Why this chat must not get a broadcast, or '' when it is fine. Group ids are negative; user ids are positive."""
    try: c = int(c)
    except Exception: return "invalid_id"
    if c == OWNER: return "owner"
    if c < 0: return "group_id"
    if c == 0 or c > _OB_MAX_ID: return "invalid_id"
    if not isinstance(ctx["users"].get(str(c)), dict): return "no_record"
    if str(c) in ctx["banned"]: return "banned"
    bl = ctx["blocked"].get(str(c))
    if isinstance(bl, dict) and time.time() - float(bl.get("ts") or 0) < _OB_BLOCK_DAYS * 86400: return "blocked"
    return ""


def _ob_targets():
    """Every known customer the owner may write to: no owner, group ids, invalid ids, banned or recently blocked chats."""
    ctx = _ob_ctx(); out = []
    for k in ctx["users"]:
        try: c = int(k)
        except Exception: continue
        if not _ob_reason(c, ctx): out.append(c)
    return sorted(out)


def _ob_mark_blocked(c, why):
    """Remember a chat that refused the bot so the next broadcast leaves it out. Never overwrites on a failed read."""
    try:
        ok, b = _sget("config/blocked_users.json")
        if not ok: return
        b = b if isinstance(b, dict) else {}
        b[str(c)] = {"ts": int(time.time()), "why": why}
        store.put("config/blocked_users.json", b)
    except Exception: _elog()


def owner_msg_preview(cid, words):
    """Owner only: the exact text and who will get it, then the confirm button. Nothing is sent here."""
    if cid != OWNER: return menu(cid)
    words = (words or "").strip()
    if not words: return send(cid, "اكتب نص الرسالة الأول.")
    if len(words) > 3000: return send(cid, "الرسالة طويلة (أكتر من 3000 حرف). قصّرها شوية.")
    sel = sorted(_pick_state(cid)["sel"])
    if not sel: return send(cid, "مفيش حد مختار. ابدأ من زر «✉️ رسالة».")
    ctx = _ob_ctx()
    targets = [c for c in sel if not _ob_reason(c, ctx)]
    skipped = len(sel) - len(targets)
    if not targets: return send(cid, "كل اللي اخترتهم مش ممكن يستقبلوا رسالة (موقوفين أو حاظرين البوت أو معرّف غير صالح). اختار غيرهم.")
    tok = hmac.new(TOKEN.encode(), ("%s|%s|%s" % (len(targets), words, time.time())).encode(), "sha256").hexdigest()[:16]
    with _OM_LOCK:
        _OM[tok] = {"cids": targets, "text": words, "ts": time.time()}
        for _k in [_k for _k, _v in _OM.items() if time.time() - _v.get("ts", 0) > _OM_TTL]: _OM.pop(_k, None)
    L = ["📨 الرسالة هتتبعت لـ %d:" % len(targets)]
    L += ["• " + _user_short(c) for c in targets[:5]]
    if len(targets) > 5: L.append("و%d غيرهم" % (len(targets) - 5))
    if skipped: L.append("(%d اتشالوا من الاختيار: موقوفين أو حاظرين البوت أو غير صالحين)" % skipped)
    L += ["", "النص:", words, "", "لو تمام اضغط «ابعت»."]
    return ask(cid, "\n".join(L), [[("✅ ابعت", "omsg:s:" + tok)], [("❌ إلغاء", "m:menu")]], push=False)


# ---- the broadcast record: one file per broadcast (bcast/<id>.json), written whole and atomically by the store.
# Every recipient has its own state. "sending" is saved BEFORE the Telegram call; "sent" only after Telegram said ok.
# After a crash a "sending" recipient is "unknown" (Telegram may or may not have delivered) and is never sent again by the bot.
_JW_LOCK = threading.Lock()


def _jw(job, backup=False):
    """Save the broadcast record; True only when the store confirmed the write. Backup copy goes to bcast_bak/."""
    with _JW_LOCK:
        try: ok = store.put("bcast/%s.json" % job["id"], job) is True
        except Exception: _elog(); ok = False
        if backup:
            try: store.put("bcast_bak/%s.json" % job["id"], job)
            except Exception: _elog()
        return ok


def _jactive(set_id=None, clear=False):
    """The one pointer to the unfinished broadcast (bcast/active.json). Returns the id, or None. A failed read returns 'unreadable'."""
    if set_id or clear:
        try: return store.put("bcast/active.json", {"id": set_id if set_id else None, "ts": int(time.time())}) is True
        except Exception: _elog(); return False
    ok, d = _sget("bcast/active.json")
    if not ok: return "unreadable"
    return (d or {}).get("id") if isinstance(d, dict) else None


def _jload(jid):
    ok, d = _sget("bcast/%s.json" % jid)
    return d if (ok and isinstance(d, dict) and d.get("id") == jid) else None


def _ob_counts(job):
    n = {}
    for r in job["rec"].values(): n[r["s"]] = n.get(r["s"], 0) + 1
    return n


def _ob_summary(job):
    n = _ob_counts(job)
    L = ["✅ خلص الإرسال." if job.get("state") == "done" else "⏸ الإرسال وقف."]
    L.append("وصلت: %d" % n.get("sent", 0))
    for k in ("blocked", "invalid", "failed", "unknown", "skipped", "cancelled", "pending", "sending"):
        if n.get(k): L.append("%s: %d" % (_OB_ST.get(k, "لسه"), n[k]))
    if n.get("unknown"): L.append("«غير مؤكد» معناها مش عارف وصلت ولا لأ. البوت مش هيبعتها تاني لوحده.")
    return "\n".join(L)


def _ob_classify(r):
    """(status, why) from what Telegram answered. Only a clear ok counts as sent; an answer with no error code is unknown."""
    if not isinstance(r, dict) or not r: return "unknown", "no_answer"
    if r.get("ok") is True: return "sent", ""
    code = r.get("error_code"); desc = str(r.get("description") or "")[:80]
    low = desc.lower()
    if not isinstance(code, int): return "unknown", "no_error_code"
    if code == 403: return "blocked", desc or "forbidden"
    if code == 400 and ("chat not found" in low or "user not found" in low or "peer_id_invalid" in low or "chat_id is empty" in low): return "invalid", desc
    if code >= 500: return "unknown", desc or "server_error"
    return "failed", desc or ("error %s" % code)


def _ob_finish(job, cid, note=None):
    """Close the record: text dropped for good (hash and length stay), pointer cleared, backup written, owner told."""
    if job["state"] == "done":
        job["text"] = None; job["text_dropped_ts"] = int(time.time())
    job["end"] = int(time.time())
    saved = _jw(job, backup=True)
    if job["state"] == "done": _jactive(clear=True)
    _OMSEL.pop(cid, None)
    try:
        txt = _ob_summary(job) + ("" if saved else "\n⚠️ السجل ماتحفظش بالكامل.")
        if job["state"] == "interrupted":
            left = sum(1 for r in job["rec"].values() if r["s"] == "pending")
            ask(cid, txt + "\nلسه ما اتبعتلهمش: %d" % left, [[("▶️ كمّل الباقي (%d)" % left, "omsg:resume:" + job["id"])], [("🗑 الغي الباقي", "omsg:drop:" + job["id"])]], push=False)
        else: send(cid, txt)
    except Exception: _elog()


def _ob_run(cid, job):
    """Send to every 'pending' recipient, paced. One bad recipient or error never stops the rest; a state that cannot be saved is never sent."""
    fails_in_row = 0; since_bak = 0
    try:
        ctx = _ob_ctx()
        for c in list(job["order"]):
            r = job["rec"].get(str(c))
            if not r or r["s"] != "pending": continue
            try:
                why = _ob_reason(c, ctx)
                if why: r.update(s="skipped", why=why, ts=int(time.time())); continue
                r.update(s="sending", ts=int(time.time()))
                if not _jw(job):                     # the mark could not be saved: do NOT send, leave it pending for a resume
                    r.update(s="pending"); fails_in_row += 1
                    if fails_in_row >= _OB_SAVE_FAILS: job["state"] = "interrupted"; job["why"] = "store_unavailable"; break
                    continue
                fails_in_row = 0
                st = why = ""
                for attempt in (0, 1):
                    try: res = tg("sendMessage", chat_id=c, text=job["text"])
                    except Exception: res = {}
                    st, why = _ob_classify(res)
                    ra = (res.get("parameters") or {}).get("retry_after") if isinstance(res, dict) else None
                    if attempt == 0 and isinstance(res, dict) and res.get("error_code") == 429 and ra:
                        time.sleep(min(float(ra), 30)); continue
                    if isinstance(res, dict) and res.get("error_code") == 429: st, why = "failed", "rate_limited"
                    break
                r.update(s=st, ts=int(time.time()))
                if why: r["why"] = why
                else: r.pop("why", None)
                if st == "blocked": _ob_mark_blocked(c, why)
                since_bak += 1
                _jw(job, backup=(since_bak % 20 == 0))
            except Exception:
                _elog()
                if r.get("s") == "sending": r.update(s="unknown", why="internal_error")
                try: _jw(job)
                except Exception: pass
            time.sleep(_OB_PACE)
        if job.get("state") == "running":
            job["state"] = "interrupted" if any(r["s"] == "pending" for r in job["rec"].values()) else "done"
            if job["state"] == "interrupted": job["why"] = "store_unavailable"
    except Exception:
        _elog()
    finally:
        try: _ob_finish(job, cid)
        finally:
            with _OB_LOCK: _OB_BUSY[0] = False


def _ob_acquire():
    """Atomic test-and-set: only one broadcast runs at a time."""
    with _OB_LOCK:
        if _OB_BUSY[0]: return False
        _OB_BUSY[0] = True
        return True


def _ob_release():
    with _OB_LOCK: _OB_BUSY[0] = False


def owner_msg_send(cid, tok):
    """Owner only: start the confirmed broadcast. The token is one-time and expires; the record is saved before anything is sent."""
    if cid != OWNER: return menu(cid)
    if not _ob_acquire(): return send(cid, "فيه إرسال شغال دلوقتي. استنى يخلص.")
    started = False
    try:
        act = _jactive()
        if act == "unreadable": return send(cid, "مقدرتش أقرا حالة الإرسال المحفوظة. مبعتش حاجة. جرّب كمان شوية.")
        if act: return send(cid, "فيه إرسال متوقف لسه ما خلصش. كمّله أو الغيه الأول من زر «✉️ رسالة».")
        with _OM_LOCK:
            d = _OM.pop(tok or "", None)
        if not d: return send(cid, "الرسالة دي اتلغت أو انتهت مدتها. اكتبها من جديد.")
        if time.time() - d.get("ts", 0) > _OM_TTL: return send(cid, "الرسالة دي انتهت مدتها. اكتبها من جديد.")
        ctx = _ob_ctx(); _t = time.time(); jid = "b-%s%03d-%s" % (time.strftime("%Y%m%d%H%M%S", time.gmtime(_t + 7200)), int((_t % 1) * 1000), secrets_hex(3))
        rec = {}
        for c in d["cids"]:
            w = _ob_reason(c, ctx)
            rec[str(c)] = {"s": "skipped", "why": w, "ts": int(time.time())} if w else {"s": "pending"}
        job = {"id": jid, "owner": OWNER, "started_by": cid, "ts": int(time.time()), "state": "running",
               "text": d["text"], "text_sha256": hashlib.sha256(d["text"].encode()).hexdigest(), "text_len": len(d["text"]),
               "order": [int(c) for c in d["cids"]], "rec": rec}
        if not _jw(job, backup=True) or not _jactive(set_id=jid):
            return send(cid, "مقدرتش أحفظ سجل الإرسال، فمبعتش حاجة لحد. جرّب تاني بعد شوية.")
        send(cid, "⏳ بدأت الإرسال لـ %d مستخدم. هقولك لما يخلص." % sum(1 for r in rec.values() if r["s"] == "pending"))
        started = True
        threading.Thread(target=_ob_run, args=(cid, job), daemon=True).start()
    finally:
        if not started: _ob_release()


def secrets_hex(n):
    import secrets
    return secrets.token_hex(n)


def ob_recover(notify=True):
    """At start: a broadcast that was running is 'interrupted'. Anyone marked 'sending' becomes 'unknown' and is never sent again.
    Nothing is sent here: the owner is asked whether to continue with the ones that were never tried."""
    try:
        act = _jactive()
        if act in (None, "unreadable"): return act
        job = _jload(act)
        if not job: return "missing"
        if job.get("state") == "done": _jactive(clear=True); return "done"
        n_sending = 0
        for r in job["rec"].values():
            if r["s"] == "sending": r.update(s="unknown", why="restart_mid_send"); n_sending += 1
        job["state"] = "interrupted"
        if time.time() - float(job.get("ts") or 0) > _OB_TEXT_DAYS * 86400:
            for r in job["rec"].values():
                if r["s"] == "pending": r.update(s="cancelled", why="expired")
            job["state"] = "done"; job["text"] = None; job["text_dropped_ts"] = int(time.time())
            _jw(job, backup=True); _jactive(clear=True); return "expired"
        _jw(job, backup=True)
        n = _ob_counts(job); left = n.get("pending", 0)
        if notify:
            L = ["⚠️ البوت اتقفل وقت إرسال رسالة.", "وصلت: %d" % n.get("sent", 0)]
            if n.get("unknown"): L.append("غير مؤكد: %d (مش عارف وصلت ولا لأ، مش هتتبعت تاني لوحدها)" % n["unknown"])
            if left: L.append("لسه ما اتبعتلهمش: %d" % left)
            kb = [[("▶️ كمّل الباقي (%d)" % left, "omsg:resume:" + job["id"])], [("🗑 الغي الباقي", "omsg:drop:" + job["id"])]] if left else [[("🗑 قفل السجل", "omsg:drop:" + job["id"])]]
            ask(OWNER, "\n".join(L), kb, push=False)
        return "interrupted"
    except Exception:
        _elog(); return "error"


def owner_msg_resume(cid, jid):
    """Owner only: send to the recipients who were never tried. 'unknown' and 'sent' ones are not touched."""
    if cid != OWNER: return menu(cid)
    if not _ob_acquire(): return send(cid, "فيه إرسال شغال دلوقتي. استنى يخلص.")
    started = False
    try:
        if _jactive() != jid: return send(cid, "الإرسال ده خلص أو اتلغى.")
        job = _jload(jid)
        if not job or job.get("state") != "interrupted": return send(cid, "الإرسال ده مش متوقف.")
        if not job.get("text"): return send(cid, "نص الرسالة مبقاش محفوظ. اكتبها من جديد.")
        left = sum(1 for r in job["rec"].values() if r["s"] == "pending")
        if not left: return _ob_close_dropped(cid, job)
        job["state"] = "running"; job.pop("why", None)
        if not _jw(job): return send(cid, "مقدرتش أحفظ الحالة، فمبعتش حاجة. جرّب تاني.")
        send(cid, "⏳ كملت الإرسال لـ %d لسه ما اتبعتلهمش." % left)
        started = True
        threading.Thread(target=_ob_run, args=(cid, job), daemon=True).start()
    finally:
        if not started: _ob_release()


def _ob_close_dropped(cid, job):
    for r in job["rec"].values():
        if r["s"] == "pending": r.update(s="cancelled", why="owner_dropped")
    job["state"] = "done"; job["text"] = None; job["text_dropped_ts"] = int(time.time()); job["end"] = int(time.time())
    _jw(job, backup=True); _jactive(clear=True)
    return send(cid, _ob_summary(job))


def owner_msg_drop(cid, jid):
    """Owner only: cancel what was never sent and close the record (text removed)."""
    if cid != OWNER: return menu(cid)
    if _OB_BUSY[0]: return send(cid, "فيه إرسال شغال دلوقتي. استنى يخلص.")
    if _jactive() != jid: return send(cid, "الإرسال ده خلص أو اتلغى.")
    job = _jload(jid)
    if not job: return send(cid, "مقدرتش أقرا السجل. مغيّرتش حاجة.")
    return _ob_close_dropped(cid, job)

def owner_ban(cid, text):
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    if cmd == "/banned":
        ids = _ban_load()["ids"]
        return send(cid, "المحظورين:\n" + "\n".join(f"• {k}" + (f" ({v.get('note')})" if v.get("note") else "") for k, v in ids.items()) if ids else "مفيش مستخدمين موقوفين.")
    arg = arg.strip(); first = arg.split(" ", 1)[0]
    if re.fullmatch(r"-?\d{3,15}", first): who, note = first, arg[len(first):].strip()[:60]   # id, then an optional note
    else: who, note = arg, ""                                                                 # @username or a full name
    target, err = _find_user(who)
    if err: return send(cid, err)
    if target == OWNER: return send(cid, "مينفعش توقف حسابك أنت.")
    with _BLOCK:
        d = _ban_load()
        if cmd == "/ban":
            if str(target) in d["ids"]: return send(cid, f"المستخدم {target} موقوف بالفعل.")
            d["ids"][str(target)] = {"ts": int(time.time()), "note": note}
        else:
            if str(target) not in d["ids"]: return send(cid, f"المستخدم {target} مش موقوف.")
            d["ids"].pop(str(target))
        ok = store.put("config/banned.json", d) if store.ON else False
    if not ok:
        _BAN[0] = None; return send(cid, "معرفتش أحفظ التغيير دلوقتي، جرّب تاني. مفيش حاجة اتغيّرت.")
    if cmd == "/ban":
        n = len(QUEUE.pop(target, []) or []); _queue_save(target) if n else None
        send(cid, f"✅ المستخدم {target} اتوقف." + (f" واتلغى {n} طلب من طابوره." if n else "") + (" ملحوظة: الشغل اللي شغال دلوقتي هيخلص عادي." if target in active else ""))
    else: send(cid, f"✅ المستخدم {target} اتفك الإيقاف عنه.")

_UNMET_CACHE = [0.0, []]      # [read ts, entries]: unmet.json read is cached 2 minutes so /stats never waits on the store more than once per open
_LAST_RESEARCH = {}           # cid -> last delivered research {job (no _ keys), title, heads, ts}; memory only, gone on restart
_LR_LOCK = threading.Lock()
def _unmet_cached(ttl=120):
    """unmet.json for the owner stats, cached; a failed read keeps the last good value. Never raises."""
    now = time.time()
    if now - _UNMET_CACHE[0] < ttl: return _UNMET_CACHE[1]
    try:
        u = store.get("unmet.json") if store.ON else None
        _UNMET_CACHE[1] = [e for e in u if isinstance(e, dict)] if isinstance(u, list) else []
    except Exception: pass
    _UNMET_CACHE[0] = now
    return _UNMET_CACHE[1]
def _unmet_log(cid, text):
    """Remember what people asked for that the bot does not offer (owner can read it in /stats later). Never raises."""
    try:
        if not store.ON: return
        u = store.get("unmet.json") or []
        if not isinstance(u, list): u = []
        u.append({"ts": int(time.time()), "cid": cid, "text": (text or "")[:200]}); store.put("unmet.json", u[-300:])
        _UNMET_CACHE[0] = 0.0   # a new entry invalidates the stats cache
    except Exception: _elog()
def _variant_start(cid, text):
    """Plain-text request for another, clearly different version of the user's last delivered research (same topic).
    Rebuilds the job from the stored one, marks it as a variant (pipeline plans a different title/structure/wording),
    applies any cover values named in the text, and asks the remaining cover fields through the normal step() flow."""
    try:
        with _LR_LOCK: last = _LAST_RESEARCH.get(cid)
        if not last or not isinstance(last.get("job"), dict): return False
        job = dict(last["job"])
        if job.get("type") not in ("research", "master", "phd") or not job.get("topic"): return False
        for k, _l, _m in COVER_FIELDS: job.pop(k, None)   # asked again so the new version carries its own cover name/fields
        job["_variant"] = True
        job["_avoid_title"] = str(last.get("title") or "")
        job["_avoid_heads"] = [str(h) for h in (last.get("heads") or [])][:20]
        try:   # cover values already named in the text (e.g. a new student name) are applied, not re-asked
            j = pipeline.classify(text)
            for k, m in (("c_student", "student_name"), ("c_section", "section"), ("c_dept", "department"), ("c_sup", "supervisor")):
                v = str((j or {}).get(m) or "").strip()
                if v and v.lower() not in ("null", "none"): job[k] = v[:60]
        except Exception: _elog()
        state[cid] = {"job": job}
        send(cid, "تمام، هعملك نسخة تانية مختلفة من نفس الموضوع: عنوان وهيكل وصياغة جديدة ونفس دقة المراجع. كمّل بيانات الغلاف للنسخة الجديدة (أو تخطّى):")
        step(cid)
        return True
    except Exception:
        _elog(); return False
def _intent_catalog(cid):
    """Every button the user could reach from the menu, minus what their role cannot use."""
    role = CU.get_role(cid) if CU.active_for(cid) else "-"
    out = []
    for _n, _t, items in SECTIONS:
        for lab, d in items:
            if d == "cm:home" and not CU.layer_on(cid): continue
            if d == "m:stats" and cid != OWNER: continue
            if role == "s" and d in ("t:master", "t:phd") and not THESIS_WHATSAPP: continue
            out.append((lab, d))
    return out
def _where(cid):
    """Which section he is standing in, so the chat answer stays inside it (student / merchant / main menu)."""
    try:
        role = CU.get_role(cid)
    except Exception:
        role = None
    if role == "s": return "قسم خدمات الطلاب"
    if role == "m": return "قسم خدمات التجار"
    return "القائمة الرئيسية"


_GO_ANY = {"رتب", "ارتب", "رتبهم", "رتبلي", "يلا", "بينا", "كمل", "كمّل", "كملي", "ماشي", "تمام", "اه", "أه", "ايوه", "أيوه", "ايوة", "ابدأ", "ابدا", "ابدء", "ok", "okay", "go", "yes"}
_GO_CORE = {"رتب", "ارتب", "رتبهم", "رتبلي", "يلا", "بينا", "كمل", "كمّل", "كملي", "ماشي", "ابدأ", "ابدا", "ابدء"}
def _is_goahead(text, strict=False):
    """A short go-ahead ("رتب يلا", "كمل", "ماشي") said while a batch is open. strict: only the clear action words, for when a typed answer is also expected."""
    try:
        words = re.sub(r"[^\w\s]", " ", (text or "").replace("ـ", "").lower()).split()
        return 0 < len(words) <= 4 and all(w in (_GO_CORE if strict else _GO_ANY) for w in words) and any(w in _GO_CORE or not strict for w in words)
    except Exception: return False
def _batch_log(what, **kw):
    """One counts-only line in the run log (never a chat id, a topic or a message text)."""
    try: print("[batch] " + what + "".join(" %s=%s" % (k, v) for k, v in kw.items()), flush=True)
    except Exception: pass
def _batch_open(cid): return bool(((state.get(cid) or {}).get("batch") or {}).get("jobs"))
def _batch_restore(cid):
    """The batch is gone from memory but was saved: bring it back, so a go-ahead continues it instead of dropping to the menu."""
    try:
        if _batch_open(cid): return True
        d = _state_load(cid)
        if isinstance(d, dict) and ((d.get("batch") or {}).get("jobs")):
            state[cid] = {k: d[k] for k in _STATE_KEYS if k in d}
            _batch_log("restored from the saved state", jobs=len(d["batch"]["jobs"]))
            return True
    except Exception: _elog()
    return False
def _batch_drive(cid, announce=None):
    """Drive the open batch to its next question, or to the one-button review.
    A batch that was already parsed must NEVER fall through to the section menu: on any failure the batch stays
    in state and he gets one honest line with a resume button instead."""
    import multijob
    _before = CURRENT.get(cid)
    try:
        try: _tr("batch.drive", c=_ct(cid), announce=int(bool(announce)), jobs=len(((state.get(cid) or {}).get("batch") or {}).get("jobs") or []))
        except Exception: pass
        if announce: multijob.announce(cid, announce)
        try: _tr("batch.announced", c=_ct(cid))
        except Exception: pass
        _r = multijob.next_step(cid)
        try: _tr("batch.next_step_done", c=_ct(cid), screen_changed=int(CURRENT.get(cid) is not _before), batch_open=int(_batch_open(cid)))
        except Exception: pass
        if CURRENT.get(cid) is _before and _batch_open(cid):   # nothing was asked: never leave him with an announcement and silence
            _batch_log("next_step showed nothing; sent the resume line")
            _state_save(cid)
            ask(cid, "الطلبات محفوظة عندي. اضغط «كمّل» وأسألك على الناقص في كل بحث.", [[("▶️ كمّل", "mj:go")], [("❌ إلغاء", "m:menu")]])
        return _r
    except Exception:
        _elog()
        try:   # only a batch with nothing left to ask may jump to the one-button review; never build the card on gaps
            _jobs = ((state.get(cid) or {}).get("batch") or {}).get("jobs") or []
            if _jobs and not any(multijob.missing(j) for j in _jobs): return multijob.review(cid)
        except Exception: _elog()
        return ask(cid, "معلش، حصلت مشكلة وأنا برتّب الأبحاث دي. الطلب محفوظ عندي — اضغط «كمّل» وأكمل من مكانه.",
                   [[("▶️ كمّل", "mj:go")], [("❌ إلغاء", "m:menu")]])


def tmpl_cmd(cid, text):
    """Owner: /template university | margin cm | body size | line spacing | extra cover lines separated by ;
    No values lists the saved templates; only a name shows that one. Nothing is guessed here: the numbers are his."""
    body = text.split(" ", 1)[1].strip() if " " in text else ""
    if not body:
        names = unitpl.list_saved()
        if not names: return send(cid, "لا توجد قوالب محفوظة بعد.\nأرسل: /template اسم الجامعة | 2.5 | 14 | 1.5 | سطر إضافي في الغلاف")
        return send(cid, "القوالب المحفوظة:\n" + "\n".join("• " + n for n in names))
    parts = [p.strip() for p in body.split("|")]
    name = parts[0]
    if len(parts) < 2:
        return send(cid, "قالب %s:\n%s" % (name, unitpl.describe(name)))
    cur = unitpl.get(name)
    data = {"margin_cm": parts[1] or cur["margin_cm"],
            "size": (parts[2] if len(parts) > 2 and parts[2] else cur["size"]),
            "spacing": (parts[3] if len(parts) > 3 and parts[3] else cur["spacing"]),
            "cover_lines": ([x for x in parts[4].split(";") if x.strip()] if len(parts) > 4 else cur["cover_lines"])}
    try: unitpl.save(name, data)
    except Exception as e: return send(cid, "لم أستطع حفظ القالب: " + str(e))
    return send(cid, "تم حفظ قالب %s.\n%s" % (name, unitpl.describe(name)))

def handle(msg):
    cid = msg["chat"]["id"]; uid = msg["from"]["id"]
    if guard(cid, uid): return
    try:   # he must see that something is happening at once, before any model call
        tg("sendChatAction", chat_id=cid, action="typing")
    except Exception: pass
    _t0 = (msg.get("text") or "").strip()
    if _t0.startswith("/start ref_"):
        try:
            import promo; promo.init(CU.store, CU.C)
            _u = CU.store.get("users.json") if CU.store.ON else None
            promo.capture_ref(cid, _t0.split(" ", 1)[1], isinstance(_u, dict) and str(cid) not in _u)   # only a brand-new user can be invited
        except Exception: _elog()
    _seen_mid(cid, msg.get("message_id"))
    register_user(msg)
    if yt_only():
        _t = (msg.get("text") or "").strip()
        _own = uid == OWNER and _t.split("@")[0].split(" ")[0].lower() in _OWNER_CMDS
        if not _own:
            sec = YT_BUTTONS.get(_t.strip())
            if sec:
                return ytstats.handle_section(cid, sec, send_yt, store)
            if _t.startswith("/start"):
                return send_yt(cid, ytstats.WELCOME)      # الأزرار تظهر أول ما يفتح البوت
            if ytstats.gate(_t) == "numbers":
                return ytstats.handle(cid, _t, send_yt, store)
            return send_yt(cid, ytstats.REFUSE)
    try:   # customer registration input (name, contact share) and the owner's CRM typing come before any other flow
        if CRM.on_text(cid, msg, uid): return
    except Exception: _elog()
    try:
        if CRM.maybe_onboard(cid, msg): return
        CRM.touch(cid)
    except Exception: _elog()
    _t_kb = (msg.get("text") or "").strip()
    if _t_kb and kb_press(cid, _t_kb): return   # a tap on the persistent keyboard is a command, even inside a flow
    try: CU.ensure_account(cid)          # first contact: the student account exists from message one
    except Exception: _elog()
    _stats_touch(cid)
    text = (msg.get("text") or msg.get("caption") or "").strip()
    try:
        if text and len(text) <= 500:
            RECENT_USER.setdefault(cid, []).append(text)
            if len(RECENT_USER[cid]) > 6: RECENT_USER[cid] = RECENT_USER[cid][-6:]
    except Exception: pass
    if text.startswith("/template"):
        if uid != OWNER: return menu(cid)
        return tmpl_cmd(cid, text)
    if text.startswith("/health"):
        if uid != OWNER: return menu(cid)   # admin-only
        send(cid, "⏳ فحص الخدمات...")
        h = llm.health(); lines = [f"{m}: {'✅' if c == 200 else '❌'} {c} ({t}s)" for m, (c, t) in h.items()]
        for name, url in (("OpenAlex", "https://api.openalex.org/works?per-page=1"), ("Crossref", "https://api.crossref.org/works?rows=1")):
            try: c = requests.get(url, timeout=15).status_code
            except Exception: c = "timeout"
            lines.append(f"{name}: {'✅' if c == 200 else '❌'} {c}")
        up = int((time.time() - START) / 60)
        return send(cid, "فحص الصحة:\n" + "\n".join(lines) + f"\nمدة تشغيل النسخة الحالية: {up} دقيقة")
    if text.split(" ")[0].split("@")[0].lower() == "/crm":
        if uid != OWNER: return menu(cid)   # owner-only: customer data never reaches anyone else
        return CRM.panel(cid)
    if text.split(" ")[0].split("@")[0].lower() in ("/بياناتي", "/mydata"):
        return CRM.mydata(cid)
    if text.startswith("/followups"):
        if uid != OWNER: return menu(cid)   # owner-only
        return followups_cmd(cid)
    if text.startswith("/stats"):
        if uid != OWNER: return menu(cid)   # owner-only
        return stats_screen(cid)
    if text.startswith("/learn"):
        if uid != OWNER: return menu(cid)   # owner-only
        import learn
        rest = text.split(" ", 1)[1].strip() if " " in text else ""
        if not rest: return send(cid, learn.list_text())
        if rest.lower().startswith("del "):
            i = rest.split(" ", 1)[1].strip()
            return send(cid, "✅ اتشالت." if learn.remove(i) else "مفيش ملاحظة بالرقم ده.")
        if rest.lower() in ("clear", "مسح"):
            learn.clear(); return send(cid, "✅ اتمسحت كل الملاحظات.")
        learn.add(rest)
        return send(cid, "✅ حفظتها وهتتطبق على الطلبات الجاية.\n\n" + learn.list_text())
    if text.split(" ")[0].split("@")[0].lower() in ("/ban", "/unban", "/banned"):
        if uid != OWNER: return menu(cid)   # owner-only
        return owner_ban(cid, text)
    if text.startswith("/limits"):
        if uid != OWNER: return menu(cid)   # owner-only
        return limits_cmd(cid, text)
    if text.split(" ")[0].split("@")[0].lower() in ("/usage", "/عداد", "/الاستهلاك"):
        if uid != OWNER: return menu(cid)   # owner-only: it names clients
        return usage_cmd(cid, text)
    if text.split(" ")[0].split("@")[0].lower() == "/msgall":
        if uid != OWNER: return menu(cid)   # owner-only
        return owner_msg_all(cid)
    if text.split(" ")[0].split("@")[0].lower() == "/msg":
        if uid != OWNER: return menu(cid)   # owner-only: the picker, never a broadcast
        return owner_msg_menu(cid)
    if text.startswith("/backup"):
        if uid != OWNER: return menu(cid)   # owner-only
        return backup_cb(cid, "now")
    if text.startswith("/report"):
        if uid != OWNER: return menu(cid)   # owner-only
        return report_preview(cid)
    if text.startswith("/restore"):
        if uid != OWNER: return menu(cid)   # owner-only
        return restore_preview(cid, msg)
    if text and not text.startswith(("/start", "/menu")):
        try:   # أرقام القناة: قراءة من صفحة القناة العامة بس، مجانًا، وقبل أي تصنيف مدفوع. مش وسط طلب شغال
            if yt_only() and ytstats.claims(text) and not (state.get(cid) or {}).get("await") and cid not in active:
                if ytstats.handle(cid, text, send_html, store): return
        except Exception: _elog()
    if CU.handle_msg(msg, uid, text): return
    if text.startswith("/") and not text.startswith(("/start", "/menu", "/stats", "/health")):
        if run_command(cid, text): return
        # أمر مش معروف: مايتحولش لطلب بفلوس. من غير السطرين دول "/users" كان بيوصل للتصنيف ويطلعلوه كارت بحث بفلوس
        send(cid, "الأمر ده مش موجود. دي القائمة 👇")
        return menu(cid)
    if text.startswith("/start") or text.startswith("/menu"):
        if text.startswith("/start"):
            _banner_ensure(cid)          # banner first, then the welcome words, then the menu
            send_html(cid, welcome_text(cid))
        menu(cid)
        if cid in active: busy(cid)
        qn = len(QUEUE.get(cid) or [])
        if qn: send(cid, f"📋 وعندك {qn} طلب مستني في الطابور، هيتعملوا بالترتيب.")
        return
    _sz = _tg_size(msg)
    if _sz > TG_MAX_BYTES:
        return send(cid, f"الملف حجمه {_sz / 1048576:.0f} ميجا، وتيليجرام ما بيسمحش للبوت يستقبل ملف أكبر من {TG_MAX_MB} ميجا. ضغّط الملف أو قسّمه لأجزاء أصغر وابعته تاني (التسجيل الصوتي الطويل ابعته على أجزاء، كل جزء حوالي 20 دقيقة أو أقل).")
    if text and not text.startswith("/") and _is_goahead(text) and not _batch_open(cid): _batch_restore(cid)
    st = state.get(cid)
    try:
        aw = st.get("await") if st else None
        media = media_of(msg)
        if st and _batch_open(cid) and text and not media and aw != "omtext" and _is_goahead(text, strict=bool(aw)):
            _batch_log("go-ahead continues the open batch", had_await=bool(aw))
            st["await"] = None
            return _batch_drive(cid)   # a go-ahead word is never taken as a topic, a page count or a cover field
        if (not st or not (st.get("job") or {}).get("type")) and text and not media and not text.startswith("/"):
            try:
                _pf = {k: v for k, v in _parse_fields(text).items() if k in ("language", "c_student", "c_section", "c_dept", "c_sup", "faculty", "university")}
                if _pf and not _NEWREQ.search(text):
                    PENDING[cid] = {"ts": time.time(), "f": {**((PENDING.get(cid) or {}).get("f") or {}), **_pf}}
            except Exception: _elog()
        if aw == "omtext" and uid == OWNER:
            state.pop(cid, None)
            if not text: return send(cid, "اكتب نص الرسالة الأول.")
            return owner_msg_preview(cid, text)
        if aw and aw.startswith("rsnote:") and uid == OWNER:
            n = aw.split(":", 1)[1]
            if not text: return send(cid, "اكتب الملاحظة نص، أو - لو من غير ملاحظة.")
            state.pop(cid, None); return rep_set(cid, n, True, "" if text.strip() == "-" else text.strip())
        if aw == "report":
            state.pop(cid, None)
            if not text: return send(cid, "اكتب المشكلة نص من فضلك (مثال: ضغطت زر كذا وطلعلي خطأ).")
            n = report_open(cid, text)
            if n: return send(cid, f"✅ وصل بلاغك (رقم {n}). هبعتلك هنا أول ما المشكلة تتصلح.")
            return send(cid, "مقدرتش أسجل البلاغ دلوقتي، جرّب تاني بعد شوية من فضلك.")
        if aw == "rate_text":
            state.pop(cid, None)
            t = (text or "").strip()
            if t:
                typ = st.get("rate_type", "problem")
                _rate_text(st.get("rate_kind", ""), st.get("rate_stars", 0), typ, t)
                if typ == "problem": return send(cid, "وصلتنا الملاحظة وسجّلناها كمشكلة هنشتغل على حلها 🙏 شكراً إنك قولتنا.")
                return send(cid, "وصلنا اقتراحك وسؤالك، وسجّلناه عشان نطوّر البوت على أساسه 🙏 شكراً.")
            return send(cid, "ماشي، وصل تقييمك. شكراً 🙏")
        if aw == "other:viddl":
            return viddl_step(cid, text)
        if aw and (aw == "other:askfile" or aw.startswith("askfile")):
            return askfile_step(cid, msg, text)
        if aw == "other:sim":
            state.pop(cid, None); return ask_preview(cid, "similarity", {"msg": msg, "text": text}, "🔍 فحص التشابه", aw)
        if aw == "other:trans":
            state.pop(cid, None); return ask_preview(cid, "translate", {"msg": msg, "text": text}, "🌐 الترجمة", aw)
        if aw == "other:rewrite":
            st2 = state.pop(cid, {}); return ask_preview(cid, "rewrite", {"msg": msg, "text": text, "mode": st2.get("rw_mode", "paraphrase")}, "✏️ إعادة الصياغة", aw)
        if aw == "other:format":
            state.pop(cid, None); return ask_preview(cid, "format", {"msg": msg}, "🧾 تنسيق ملف", aw)
        if aw == "other:ocr": return do_transcribe(cid, msg)   # same reader as a transcription photo: text in chat or a Word file
        if aw == "other:transcribe":
            state.pop(cid, None); return ask_preview(cid, "transcribe", {"msg": msg}, "🎙 تفريغ صوت/صورة", aw)
        if aw == "other:convert":   # file sent before choosing a direction: never ignore it silently
            return ask(cid, "الأول اختار اتجاه التحويل من الأزرار، وبعدها ابعت الملف:", [[("📄 من بي دي إف إلى وورد", "cv:p2w")], [("📑 من وورد إلى بي دي إف", "cv:w2p")]])
        if aw and aw.startswith("other:convert:"):
            state.pop(cid, None); return ask_preview(cid, "convert", {"msg": msg, "direction": aw.rsplit(":", 1)[1]}, "🔄 تحويل ملف", aw)
        if aw and aw.startswith("other:sum:"):
            state.pop(cid, None); return ask_preview(cid, "summarize", {"msg": msg, "text": text, "length": aw.rsplit(":", 1)[1]}, "📝 تلخيص", aw)
        if aw == "other:pptx":
            state.pop(cid, None); return ask_preview(cid, "pptx", {"msg": msg, "text": text}, "📊 عرض تقديمي", aw)
        if aw == "other:quiz":
            state.pop(cid, None); return ask_preview(cid, "quiz", {"msg": msg, "text": text}, "🧠 أسئلة استذكار", aw)
        if aw == "other:defq":
            state.pop(cid, None); return ask_preview(cid, "defq", {"msg": msg, "text": text}, "🗣 أسئلة المناقشة", aw)
        if aw == "other:defdeck":
            state.pop(cid, None); return ask_preview(cid, "defdeck", {"msg": msg, "text": text}, "🎤 عرض المناقشة", aw)
        if aw and aw.startswith("other:cite:"):
            state.pop(cid, None); return ask_preview(cid, "cite", {"msg": msg, "text": text, "style": aw.rsplit(":", 1)[1]}, "🔖 توثيق المراجع", aw)
        if aw == "other:grammar":
            state.pop(cid, None); return ask_preview(cid, "grammar", {"msg": msg, "text": text}, "✅ تدقيق لغوي", aw)
        if aw == "cv":
            s = st.get("cvs")
            if not s: state.pop(cid, None); return menu(cid)
            if not text: return cv_ask(cid, st)
            r = s.answer(text)
            if not r["ok"]:
                _k = (r.get("next") or {}).get("key")
                if _k and (getattr(s, "fails", {}) or {}).get(_k, 0) >= 3:
                    # تلات محاولات غلط في نفس الحقل: بنقفل الطلب برسالة وزرار، بدل "مرة أخيرة" تتكرر للأبد
                    state.pop(cid, None)
                    return ask(cid, "مش قادر أكمّل السيرة بالبيانات دي بعد تلات محاولات.\nتقدر تبدأ من الأول وقت ما تحب.",
                               [[("🏠 القائمة", "m:menu")]])
                send(cid, r["message"]); return cv_ask(cid, st)
            return cv_polish(cid, st) if r["stage"] == "confirm" else cv_ask(cid, st)
        if aw == "cv:confirm":
            return ask(cid, "اختار من الأزرار:", [[("✅ تأكيد وإنشاء الملفات", "cvok")], [("✏️ تعديل حقل", "cvedit")]])
        if aw and aw.startswith("cve:"):
            s = st.get("cvs")
            if not s: state.pop(cid, None); return menu(cid)
            import modE_cv
            key = aw.split(":", 1)[1]
            ok, res = modE_cv.validate(key, text, s.lang)
            if not ok: return send(cid, res)
            s.edit(key, text)
            return cv_polish(cid, st)
        if aw and aw.startswith("other:"):
            state.pop(cid, None); return menu(cid)
        if st and aw and aw.startswith("cf:") and not text:
            return send(cid, "اكتبه كنص، أو اضغط تخطي.")
        if st and aw and aw.startswith("cf:") and text:
            t = " ".join(text.split())
            if len(t) > 60 or len(t) < 2: return send(cid, "اكتبه في سطر واحد قصير (من ٢ لحد ٦٠ حرف)، أو اضغط تخطي.")
            st["job"][aw[3:]] = t; st["await"] = None; return step(cid)
        if st and aw == "custom" and text:
            t = " ".join((text or "").split())
            if len(t) < 3: return send(cid, "اكتب الطريقة اللي في دماغك في سطر أو اتنين، أو اضغط تخطي.")
            st["job"]["custom"] = t[:400]; st["await"] = None
            if cid == OWNER:
                try:
                    import learn; learn.add(t[:400], (st.get("job") or {}).get("type") or "")
                except Exception: _elog()
                except Exception: _elog()
            return step(cid)
        if st and aw == "custom" and not text:
            return send(cid, "اكتب الطريقة كنص، أو اضغط تخطي.")
        if st and aw in ("uni", "fac") and text:
            st["job"]["university" if aw == "uni" else "faculty"] = text; st["await"] = None; return step(cid)
        if st and aw in ("pages", "field", "topic") and (text or media):
            if aw == "pages":
                digits = "".join(ch for ch in _num_ar(text) if ch.isdigit()) or _pages_word(text)
                if not digits: return send(cid, "اكتب عدد صفحات من 1 لحد 300، أو اختار من الأزرار.")
                st["job"]["pages"] = digits
            elif aw == "field": st["job"]["field"] = text
            else:
                if media and not text:
                    try: j = pipeline.classify("", media, light=True)   # topic only: page one of a PDF answers it
                    except TypeError: j = pipeline.classify("", media)
                    text = j.get("topic") or j.get("text") or ""
                    if not text: return send(cid, "مقدرتش أفهم الموضوع من الملف، اكتبه نص من فضلك.")
                st["job"]["topic"] = text
            st["await"] = None; return step(cid)
        # free text inside an unfinished request: fill whatever it carries (typed answers, several fields in one message), never re-ask what he already gave
        if st and (st.get("job") or {}).get("type") and not st.get("batch") and not media and text:
            try:
                if _flow_text(cid, st, text): return
            except Exception: _elog()
        # a request is already being filled in with buttons (type set, next piece missing): a typed number answers the page question, never falls out to the main menu
        _inflow = bool(st and st.get("job") and st["job"].get("type") and not aw)
        if _inflow and text and not media and not st["job"].get("pages"):
            _pt = _num_ar(text).strip()
            _pw = _pages_word(text)
            if _pw: st["job"]["pages"] = _pw; return step(cid)
            if _pt.isdigit():
                _n = int(_pt)
                if 1 <= _n <= 300: st["job"]["pages"] = str(_n); return step(cid)
                return send(cid, "اكتب عدد صفحات من 1 لحد 300، أو اختار من الأزرار.")
            # مش رقم خالص ("abc"): يتقاله نفس الرفض ويستنى، ومايخرجش للتصنيف ويسأله جامعة/كلية ويطلعلوه كارت بفلوس.
            # كلمات الإلغاء ("بلاش") مستثناة: ليها مسارها تحت، ومايصحش الرفض يبلعها.
            if not re.search(r"(الغاء|إلغاء|بلاش|مش عايز|قف|ايقاف|إيقاف|كنسل|cancel)", text or "", re.I):
                return send(cid, "اكتب عدد صفحات من 1 لحد 300، أو اختار من الأزرار.")
        # multi-job: several research jobs in ONE message -> batch intake (the single-job path below is untouched)
        if not aw and text and not media:
            try:
                import multijob
                _bopen = bool(((state.get(cid) or {}).get("batch") or {}).get("jobs"))
                if _bopen and re.search(r"(الغاء|إلغاء|بلاش|مش عايز|قف|ايقاف|إيقاف|كنسل|cancel)", text or "", re.I):
                    state.pop(cid, None); return menu(cid)      # a typed cancel always wins over an open batch
                if _bopen:
                    return _batch_drive(cid)                    # a batch is open: continue it (a redelivered message must not re-parse or drop to the menu)
                if multijob.gate(text):
                    _jobs = multijob.parse(text)
                    if _jobs and len(_jobs) >= 2:
                        state[cid] = {"job": {}, "batch": {"jobs": _jobs}}
                        _state_save(cid)   # saved before the first word goes out: a restart between the announcement and his next message cannot lose it
                        _batch_log("parsed", jobs=len(_jobs))
                        return _batch_drive(cid, announce=_jobs)
            except Exception:
                _elog()
                if ((state.get(cid) or {}).get("batch") or {}).get("jobs"): return _batch_drive(cid)
        # several researches in one sentence ("50 بحث"): the batch feature is not available yet, say so warmly and keep the single-request path open
        _mb = re.search(r"(\d+)\s*(بحث|ابحاث|أبحاث|researches|papers)", text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")), re.I) if (text and not media and not aw) else None
        if _mb and int(_mb.group(1)) >= 2 and not MULTIJOB_ON:
            _unmet_log(cid, text)
            return send(cid, _pol(cid, "unsupported", "فاهمك إنك عايز أكتر من بحث مرة واحدة 👌 لسه الطلب المتعدد مش شغال عندي.", text or "", must=r"(لسه|مش (متاح|شغال|موجود)|لسه مش|مش مفعّل)") + " فخلّينا نعمل بحث واحد واحد: ابعتلي موضوع أول بحث (والصفحات لو حابب) وأبدأ فوراً، وبعدها اللي بعده.")
        # conversational front: one AI call turns free text (typed or transcribed voice) into a service + slots + one short question.
        # The existing handlers still do the work; money, codes, balances and payments never come from the model.
        if not aw and text and not media and not st and not text.startswith("/"):
            try:
                import chatintake
                _ci = chatintake.read(text, None, RECENT_USER.get(cid, [])[-6:-1], budget=6, where=_where(cid))
                _dec = _thesis_decide(text, (_ci or {}).get("service"))
                if _dec == "wa": return _thesis_wa(cid)
                if _ci and _ci.get("service") in chatintake.MULTI:
                    _job = {"type": _dec if _dec in ("research", "master", "phd") else _ci["service"]}
                    for _k, _v in (_ci["slots"] or {}).items(): _job[_k] = _v
                    if not _job.get("topic"): _job["topic"] = _topic_guess(text)
                    _pend = PENDING.pop(cid, None)
                    if _pend and time.time() - _pend.get("ts", 0) < 900:
                        for _k, _v in (_pend.get("f") or {}).items():
                            if _v: _job.setdefault(_k, _v)
                    _cov = {"c_student": _job.get("student_name"), "c_section": _job.get("section"), "c_dept": _job.get("department"), "c_sup": _job.get("supervisor")}
                    _job = {k: v for k, v in _job.items() if k in ("type", "pages", "language", "topic", "field", "university", "faculty") and v}
                    for _k, _v in _cov.items():
                        if _v and str(_v).strip() not in ("", "null", "None"): _job[_k] = str(_v).strip()[:60]
                    _say_guarded(cid, _ci.get("say"), text)   # a warm lead-in, never instead of the screen
                    state[cid] = {"job": _job}
                    try: LASTREQ[cid] = {"ts": time.time(), "job": {k: v for k, v in _job.items() if k in ("type", "pages", "field", "language", "topic")}}
                    except Exception: pass
                    return step(cid)
                if _ci and _ci.get("service") in chatintake.SERVICES:
                    _say_guarded(cid, _ci.get("say"), text)   # same: the service screen opens right after it
                    return _tap_button(cid, chatintake.SERVICES[_ci["service"]])
                if _ci and _ci.get("service") == "menu" and (_ci.get("ask") or _ci.get("say")):
                    _say_guarded(cid, "\n".join(x for x in (_ci.get("say"), _ci.get("ask")) if x), text)
                    if _ci.get("show_menu"):
                        return _tap_button(cid, "m:menu")
                    return True
                if _ci and (_ci.get("say") or _ci.get("ask") or _ci.get("explain")):
                    _out = "\n".join(x for x in (_ci.get("say"), _ci.get("explain"), _ci.get("ask")) if x)
                    if _out:
                        if _say_guarded(cid, _out, text): return True
            except Exception: _elog()
        # smart intent: free text outside any step -> match the real menu buttons (one fast AI call; any failure keeps the old behavior)
        if not aw and text and not media:
            try:
                import intent
                if intent.gate(text):
                    _cat = _intent_catalog(cid)
                    with _LR_LOCK: _has_va = cid in _LAST_RESEARCH
                    if _has_va: _cat = _cat + [("🔁 نسخة تانية مختلفة من آخر بحث اتسلّم (نفس الموضوع)", "va:again")]
                    _r = intent.route(cid, text, _cat) or intent.local_guess(text, _cat)
                    intent.note(cid, "user", text)
                    if _r.get("intent") == "clarify":   # "what does that mean": explain the previous bot message in simple words, same dialect
                        _lb = intent.last_bot(cid)
                        _t = _r.get("text") or ("طبعاً، هوضحهالك بالبساطة: " + _lb[:300] if _lb else "قولّي إنت محتاج إيه وأنا أساعدك خطوة بخطوة.")
                        if _say_guarded(cid, _t, text): return True
                    if _r.get("intent") == "answer" and _lastreq_ok(cid) and any(b[1] == "t:research" for b in _r["buttons"]):
                        _jb = dict(LASTREQ[cid]["job"])
                        _u = re.sub(r"^\s*(جامعة|جامعه|كلية|كليه)\s*", "", text).strip()
                        if re.match(r"^\s*(جامعة|جامعه)", text) and _u: _jb["university"] = _u[:60]
                        state[cid] = {"job": _jb}; return step(cid)
                    if _r.get("intent") == "unavailable": _unmet_log(cid, text)
                    if any(b == "va:again" for _lab, b in (_r.get("buttons") or [])) and _variant_start(cid, text): return
                    _rb = [bt for bt in (_r["buttons"] or []) if not bt[1].startswith("va:")]
                    if _rb and not _rb[0][1].startswith("t:"):
                        # a conversation is answered in words: the bare section menu only when he actually asked for the menu
                        if all(bt[1] == "m:menu" for bt in _rb) and not _MENU_ASK.search(text or "") and not _SVC_HINT.search(text or ""):
                            return send(cid, _front_words(cid, text))
                        _t2 = _r["text"] or "تقصد إيه من دول؟"
                        if _hollow(_t2) and _real_screen(cid, text, _t2): return True
                        return ask(cid, _t2, [[bt] for bt in _rb])
                    if _r.get("intent") == "unavailable":
                        if _hollow(_r["text"]) and _real_screen(cid, text, _r["text"]): return True
                        return send(cid, _r["text"])
            except Exception: _elog()
        # free-form request: classify, then fill the rest with buttons.
        # The attachment is read locally first (pymupdf for a document, the local OCR for a photo): the request is then
        # understood with no provider call at all, and it still works when no provider may take images.
        _cls_text, _cls_media = text, media
        if media:
            _local = _local_text_of(msg)
            if _local: _cls_text, _cls_media = ((text + "\n\n" + _local).strip() if text else _local), None
        try: job = pipeline.classify(_cls_text, _cls_media, budget=30, light=True)   # routing only: a PDF is read from page one here
        except TypeError: job = pipeline.classify(_cls_text, _cls_media)   # older/stubbed classifiers without the budget argument
        job = {k: v for k, v in job.items() if v not in (None, "", [])}
        try:
            if job.get("type") in TYPES and text: LASTREQ[cid] = {"ts": time.time(), "job": {k: v for k, v in job.items() if v and k in ("type", "pages", "field", "language", "topic")}}
        except Exception: pass
        _dec = _thesis_decide(text, job.get("type"))
        if _dec == "wa": return _thesis_wa(cid)
        if _dec != job.get("type"): job["type"] = _dec   # a plain "رسالة" is an ordinary research paper, not a thesis
        if job.get("type") in TYPES:
            for kk in ("pages", "field", "language", "topic", "type"):
                if kk == "pages" and job.get(kk): job[kk] = "".join(ch for ch in str(job[kk]) if ch.isdigit()) or None
            _cov = {"c_student": job.get("student_name"), "c_section": job.get("section"), "c_dept": job.get("department"), "c_sup": job.get("supervisor")}
            _uni = job.get("university"); _fac = job.get("faculty") or job.get("college")
            if job.get("type") in ("research", "master", "phd") and not job.get("topic"): job["topic"] = _topic_guess(text)
            job = {k: v for k, v in job.items() if v and k in ("type", "pages", "field", "language", "topic")}
            if _uni and str(_uni).strip().lower() not in ("null", "none", ""): job["university"] = str(_uni).strip()[:60]
            if _fac and str(_fac).strip().lower() not in ("null", "none", ""): job["faculty"] = str(_fac).strip()[:60]
            if job.get("type") == "research": job.update({k: str(v).strip()[:60] for k, v in _cov.items() if v and str(v).strip() not in ("", "null", "None")})
            _prev = (st or {}).get("job") or {}
            if _prev.get("type") == job.get("type") and not (st or {}).get("batch"):
                _merged = dict(_prev)
                for _k, _v in job.items():
                    if _v: _merged[_k] = _v
                job = _merged
            _pend = PENDING.pop(cid, None)
            if _pend and time.time() - _pend.get("ts", 0) < 900:
                for _k, _v in (_pend.get("f") or {}).items():
                    if _v: job.setdefault(_k, _v)
            state[cid] = {"job": job}; return step(cid)
        if _inflow and not media:   # unrecognized text in the middle of a request: show the same question again, keep what he already answered
            send(cid, _pol(cid, "menu", "اختار من الأزرار اللي تحت، أو اضغط 🏠 القائمة لو عايز تبدأ حاجة تانية.", text or "", must=r"(الأزرار|القائمة|زرار)"))
            return step(cid)
        menu(cid)
    except llm.NoRouteError as _nr:   # no provider may take this kind at all: waiting cannot help, so say it plainly
        send(cid, _noroute_text(getattr(_nr, "kind", "")))
    except llm.LLMError: send(cid, "⏳ في تأخير بسيط دلوقتي، جرّب تاني بعد دقيقة.")
    except Exception as _ex: _elog(); send(cid, _err_text(_ex))
MULTIJOB_ON = False   # flipped when the batch feature is merged
LASTREQ = {}   # cid -> the last request we understood from free text (10 min), so a short follow-up like a university name continues it
RECENT_USER = {}   # cid -> the last few user messages, so "I already told you" can be answered from what he actually wrote
PENDING = {}   # cid -> fields typed before the request itself (a language or a name first, the request after it)
_LAST_Q = {}   # cid -> the last question text, so the same wording never lands twice in a row
def _lastreq_ok(cid):
    r = LASTREQ.get(cid); return bool(r and time.time() - r["ts"] < 600)
_GEN_ERR = "حصل عطل غير متوقع وماقدرتش أكمل الطلب ده. مفيش حاجة ضاعت منك: جرّب تاني من القائمة /menu، ولو اتكرر ابعت بلاغ من زر 🐞 وهنصلحه."
def _err_text(ex):
    """User-facing wording for an unexpected failure: name the cause when we know it, never a bare 'error'."""
    t = str(ex)
    if type(ex).__name__ == "StoreError" or "read failed:" in t:   # a store read failed: say it is temporary, never a number we are not sure of
        return ("في مشكلة مؤقتة في قراءة بياناتك دلوقتي، ومفيش حاجة اتخصمت من رصيدك. "
                "جرّب تاني بعد لحظة، ولو اتكررت ابعت بلاغ من زر 🐞.")
    if "getFile failed" in t:
        return f"ماقدرتش أنزّل الملف من تيليجرام (ممكن يكون أكبر من {TG_MAX_MB} ميجا أو الاتصال ضعيف). ابعته تاني، أو ابعت ملف أصغر أو مقسّم لأجزاء."
    return _GEN_ERR
import hashlib
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:32]
seen = set()
def _tap_button(cid, data):
    """Run a menu button exactly as if the user tapped it: same handlers, same state, no new code path."""
    q = {"id": "ci", "from": {"id": cid}, "message": {"chat": {"id": cid}, "message_id": MENU_MID.get(cid, 0)}, "data": data}
    return on_callback(q)

_CB_LOCKS = {}
_CB_L0 = threading.Lock()
_CB_BUSY = {}   # cid -> how many threads are between the lookup and the acquire right now: never trimmed
def _cb_lock_acquire(cid):
    """Look the chat's lock up under the registry lock, then take it OUTSIDE that lock: holding the registry lock
    across a blocking acquire stalls every chat behind one slow handler. A chat is never trimmed between the lookup
    and the acquire: every thread in that window counts itself, so two taps waiting on one chat keep it registered
    until the last of them has the lock (and a held lock is never trimmed either).
    Returns the held lock, so the caller only has to release it in a finally."""
    with _CB_L0:
        if len(_CB_LOCKS) > 2048:
            for k in [k for k, v in _CB_LOCKS.items() if not _CB_BUSY.get(k) and not v.locked()][:1024]: _CB_LOCKS.pop(k, None)
        lk = _CB_LOCKS.setdefault(cid, threading.Lock())
        _CB_BUSY[cid] = _CB_BUSY.get(cid, 0) + 1
    try:
        lk.acquire()
    finally:
        with _CB_L0:
            n = _CB_BUSY.get(cid, 1) - 1
            if n > 0: _CB_BUSY[cid] = n
            else: _CB_BUSY.pop(cid, None)
    return lk
def _run_then_save(fn, arg, cid):
    """Run the handler, then persist the session snapshot (unless menu() already saved it)."""
    _lk = None
    _ack_done = watchdog.ack(tg, cid, arg.get("id") if fn is on_callback and isinstance(arg, dict) else None, send=send)
    _t0 = time.time()
    try:
        # inside the try: an exception anywhere below must still release the chat's lock
        if fn is on_callback: _lk = _cb_lock_acquire(cid)
        _st = state.get(cid) or {}
        _tr("h.start", h=fn.__name__, c=_ct(cid), upd_kind=("cb:" + str(arg.get("data") or "").split(":")[0][:6] if fn is on_callback and isinstance(arg, dict) else "msg"),
            has_text=int(bool(isinstance(arg, dict) and (arg.get("text") or arg.get("caption")))), has_state=int(bool(_st)), aw=str(_st.get("await") or "-").split(":")[0][:14],
            batch=len(((_st.get("batch") or {}).get("jobs")) or []), q=len(_CHATQ.get(cid, [])) if "_CHATQ" in globals() else 0)
    except Exception: pass
    try: fn(arg)
    except Exception:
        _elog()
        try: _tr("h.exc", c=_ct(cid), e=type(sys.exc_info()[1]).__name__)
        except Exception: pass
        try: send(cid, _err_text(sys.exc_info()[1]))
        except Exception: pass
    finally:
        _ack_done()
        try:
            _st = state.get(cid) or {}
            _tr("h.end", h=fn.__name__, c=_ct(cid), ms=int((time.time() - _t0) * 1000), has_state=int(bool(_st)), aw=str(_st.get("await") or "-").split(":")[0][:14],
                batch=len(((_st.get("batch") or {}).get("jobs")) or []))
        except Exception: pass
        if cid in _MENU_SAVED: _MENU_SAVED.discard(cid)
        else: _state_save(cid)
        if _lk is not None: _lk.release()

def dispatch(u):
    LAST_ACT[0] = time.time()
    if u.get("update_id") in seen: return
    seen.add(u.get("update_id"))
    if "message" in u:
        m = u["message"]
        threading.Thread(target=_run_then_save, args=(handle, m, m["chat"]["id"]), daemon=True).start()
    elif "callback_query" in u:
        q = u["callback_query"]
        threading.Thread(target=_run_then_save, args=(on_callback, q, q["message"]["chat"]["id"]), daemon=True).start()
class H(BaseHTTPRequestHandler):
    def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        n = min(int(self.headers.get("Content-Length", 0) or 0), 1 << 20); body = self.rfile.read(n)
        if self.path == f"/hook/{SECRET}" and hmac.compare_digest(self.headers.get("X-Telegram-Bot-Api-Secret-Token") or "", SECRET):
            try: dispatch(json.loads(body))
            except Exception: pass
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
def _git(*a):
    import subprocess
    try: return subprocess.run(["git", *a], capture_output=True, text=True, timeout=30, cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    except Exception: return ""
LAST_CHK = [0.0]; LAST_ACT = [time.time()]
HEAD0 = _git("rev-parse", "HEAD")

# ---------------------------------------------------------------- update notices: quick restart + full runner handover (every active user hears it)
def _notice_targets():
    """Everyone with work in flight, plus the owner: they are the ones a restart touches."""
    return sorted({OWNER} | set(active) | set(QUEUE))


def _notice_cids(set_=None, clear=False):
    """Persist who was told about an update so the boot message reaches the same people after the restart."""
    try:
        if not store.ON: return [OWNER] if set_ is None else None
        if clear:
            store.delete("handover_cids.json"); return None
        if set_ is not None:
            store.put("handover_cids.json", [int(c) for c in set_]); return None
        cids = store.get("handover_cids.json")
        return [int(c) for c in cids] if isinstance(cids, list) and cids else [OWNER]
    except Exception: return [OWNER]


def _broadcast(cids, text):
    for c in cids:
        try: send(c, text)
        except Exception: pass


# ---------------------------------------------------------------- user problem reports -> GitHub issues -> fixed notice
def _gh_h():
    return {"Authorization": "Bearer " + os.environ.get("GH_TOKEN", ""), "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


def report_open(cid, text):
    """Keep a user problem report in the private store and tell the owner. Nothing leaves for GitHub. Returns the report number or None."""
    if not store.ON: return None
    try:
        st = state.get(cid) or {}
        ctx = st.get("await") or (active.get(cid) or {}).get("last") or "القائمة"
        recs = store.get("reports.json")
        if not isinstance(recs, dict): recs = {}
        def _rn(x):
            try: return int(x)
            except Exception: return 0
        num = max([_rn(k) for k in recs] + [0]) + 1
        recs[str(num)] = {"cid": cid, "text": text[:120], "ctx": str(ctx)[:80],
                          "told": False, "ts": int(time.time()), "status": "open"}
        if not store.put("reports.json", recs): return None
        back = store.get("reports.json")
        if not (isinstance(back, dict) and str(num) in back): return None
        try:
            send(OWNER, "🐞 بلاغ جديد #%d\nمن: %s\nالشاشة: %s\n\n%s" % (num, cid, str(ctx)[:80], text[:1500]))
        except Exception: pass
        return num
    except Exception:
        _elog(); return None


def _rep_status(rec):
    s = rec.get("status")
    return s if s in ("open", "solved") else ("solved" if rec.get("told") else "open")
def _rep_day(ts):
    return time.strftime("%Y-%m-%d", time.gmtime(ts + 7200)) if ts else "-"
def _gh_issue_state(num, st):
    """Reports are private now: there is no GitHub issue to keep in step. Kept so callers stay unchanged."""
    return False
def rep_screen(cid):
    """Owner view: every report with its true status (open / solved with date and fix note) and a button to flip it."""
    if cid != OWNER: return menu(cid)
    recs = store.get("reports.json") if store.ON else None
    if not isinstance(recs, dict) or not recs:
        return ask(cid, "🐞 البلاغات: مفيش بلاغات مسجلة.", [])
    def _n(x):
        try: return int(x)
        except Exception: return 0
    recs = {k: v for k, v in recs.items() if str(k).isdigit()}   # keys like 'a1' are owner-queued bot messages, not user reports
    nums = sorted(recs, key=_n, reverse=True)[:8]
    lines = [f"🐞 البلاغات ({len(recs)} إجمالي، آخر {len(nums)}):", ""]
    rows = []
    for n in nums:
        r = recs[n]
        if not isinstance(r, dict): continue
        if _rep_status(r) == "solved":
            lines.append(f"#{n} ✅ اتحل · بلّغ {_rep_day(r.get('ts'))} · اتحل {_rep_day(r.get('solved_ts'))}")
            if r.get("fix"): lines.append("   الحل: " + str(r["fix"])[:100])
            rows.append([(f"🔁 إعادة فتح #{n}", f"rp:o:{n}")])
        else:
            lines.append(f"#{n} 🔴 مفتوح · بلّغ {_rep_day(r.get('ts'))}")
            rows.append([(f"✅ تم الحل #{n}", f"rp:s:{n}")])
        lines.append("   " + str(r.get("text") or "")[:70]); lines.append("")
    rows.append([("🔄 تحديث", "rp:list")])
    return ask(cid, "\n".join(lines).strip(), rows, push=False)
def rep_set(cid, n, solved, note=""):
    """Flip one report. Owner only. Tells the reporter on solve and reports honestly whether it was delivered."""
    if cid != OWNER: return
    recs = store.get("reports.json") if store.ON else None
    if not isinstance(recs, dict) or n not in recs:
        send(cid, "مش لاقي البلاغ ده أو مقدرتش أقرأ السجل. جرّب تاني."); return
    r = recs[n]
    if solved:
        r["status"] = "solved"; r["solved_ts"] = int(time.time()); r["fix"] = note[:200]; r["manual"] = False; r["told"] = False
    else:
        r["status"] = "open"; r["manual"] = True; r["told"] = False; r.pop("solved_ts", None)
        if r.get("fix"): r["prev_fix"] = r.pop("fix")
    try:
        store.put("reports.json", recs)
        back = store.get("reports.json")
        ok = isinstance(back, dict) and _rep_status(back.get(n, {})) == ("solved" if solved else "open")
    except Exception: ok = False
    if not ok:
        send(cid, "⚠️ مقدرتش أحفظ الحالة دلوقتي، ماحصلش تغيير. جرّب تاني بعد شوية."); return
    gh = _gh_issue_state(n, "closed" if solved else "open")
    msg = ""
    if solved:
        txt = "✅ المشكلة اللي بلغت عنها اتصلحت: " + (r.get("text") or "")[:80] + ("\n" + note if note else "") + "\nجرّب تاني، ولو لسه فيه حاجة ابعت بلاغ جديد من القائمة."
        try: resp = tg("sendMessage", chat_id=r["cid"], text=txt[:4000])
        except Exception: resp = {}
        if (resp or {}).get("ok"):
            r["told"] = True; r["notified_id"] = ((resp.get("result") or {}).get("message_id")); store.put("reports.json", recs); msg = "وتم إبلاغ المستخدم."
        else: msg = "⚠️ لكن رسالة المستخدم ماوصلتش، هحاول تاني من «إعادة فتح» أو ابعتله بنفسك."
    send(cid, f"تم: البلاغ #{n} " + ("اتحل. " if solved else "رجع مفتوح. ") + msg + ("" if gh else " (GitHub ماتحدّثش، الحالة هنا هي المعتمدة)"))
    rep_screen(cid)

def report_watch():
    """Tell a reporter once their report's issue got closed. Called from the main loop. Never raises."""
    try:
        repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        if not repo or not os.environ.get("GH_TOKEN", "").strip() or not store.ON: return
        recs = store.get("reports.json")
        if not isinstance(recs, dict): return
        _pending = False
        for _n, _rec in recs.items():
            if _rec.get("msg") and not _rec.get("msg_sent"):
                try: _r = tg("sendMessage", chat_id=_rec["cid"], text=_rec["msg"][:4000])
                except Exception: continue
                _res = (_r or {}).get("result") or {}
                _rec["msg_resp"] = {"ok": bool((_r or {}).get("ok")), "message_id": _res.get("message_id"), "chat_id": (_res.get("chat") or {}).get("id"), "date": _res.get("date"), "err": None if (_r or {}).get("ok") else str((_r or {}).get("description"))[:120]}
                if (_r or {}).get("ok"): _rec["msg_sent"] = True
                _pending = True
        if _pending: store.put("reports.json", recs)
        # reports are private now: the owner's button is the only thing that closes one (rep_set)
    except Exception: _elog()

def _remote_file(name):
    _git("fetch", "-q", "origin", "main"); return _git("show", "FETCH_HEAD:" + name)
def _local_file(name):
    try: return open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), encoding="utf-8").read().strip()
    except Exception: return ""
def _flag():
    try: return (store._get("handover.txt")[0] or "").strip() if store.ON else ""
    except Exception: return ""
def _flag_set(v):
    try:
        if store.ON: store.put("handover.txt", v)
    except Exception: pass
def _flag_clear():
    try:
        if store.ON: store.delete("handover.txt")
    except Exception: pass
def handover_check():
    """A new RESTART_RUN version on main means the workflow environment itself must restart (new secrets / runner setup).
    Announce it once with the measured time, then hand over to a fresh run (needs GH_TOKEN; without it the run is swapped externally)."""
    if yt_only(): return      # بوت الأرقام: مفيش إعلان تحديث ولا إيقاف رن — البوت الحي هو اللي بيعمل كده
    need, have = _local_file("RESTART_RUN"), os.environ.get("RUN_VER", "").strip()
    if not need or need == have or not store.ON or _flag() == "full": return
    eta = _local_file("RESTART_ETA") or "8"
    cids = _notice_targets(); _notice_cids(set_=cids)
    _broadcast(cids, f"⚙️ فيه تحديث كامل للنظام هيتركّب دلوقتي. هياخد حوالي {eta} دقايق والبوت هيكون واقف فيهم، وهبعتلك رسالة أول ما أرجع.")
    _flag_set("full"); print("HANDOVER_ANNOUNCED", flush=True)
    tok, rid, repo = os.environ.get("GH_TOKEN", ""), os.environ.get("GITHUB_RUN_ID", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if tok and rid and repo:
        h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
        try:
            r1 = requests.post(f"https://api.github.com/repos/{repo}/actions/workflows/bot.yml/dispatches", headers=h, json={"ref": "main"}, timeout=30)
            print("handover dispatch", r1.status_code, flush=True)
            if r1.status_code in (200, 204):
                time.sleep(3); r2 = requests.post(f"https://api.github.com/repos/{repo}/actions/runs/{rid}/cancel", headers=h, timeout=30)
                print("handover cancel", r2.status_code, flush=True); time.sleep(120)
        except Exception: _elog()
YT_BOOT_GAP = 600      # ثانية: أقل من كده يبقى restart عادي، مش وقفة تستاهل رسالة


def yt_boot_gap_ok(last_ts, now=None):
    """True يعني فيه وقفة حقيقية (أكتر من ١٠ دقايق) — ساعتها بس تستاهل رسالة «رجعت أشتغل»."""
    now = time.time() if now is None else now
    try: last = float(last_ts)
    except (TypeError, ValueError): return True
    return (now - last) > YT_BOOT_GAP


def boot_notify():
    """رسالة الإقلاع للبوت الحي. بوت الأرقام مابيبعتهاش بنفسه: الـworkflow هو اللي شايف
    النبضة الأخيرة في الستور، فبيبعت بعد وقفة حقيقية بس — مش مع كل restart عادي
    (البوت بيعيد تشغيل نفسه كل ~٥ ساعات، والرن بيسلّم النوبة كل ~٦ ساعات)."""
    try:
        if yt_only(): return False
        _noted = back_notice()
        _bt, _ = store._get("boot.txt") if store.ON else (None, None)
        if not _noted and time.time() - float(_bt or 0) > 1800:
            send(OWNER, "✅ البوت رجع يشتغل بعد تحديث. لو كان عندك طلب وقف، ابعته تاني من الأول.")
            if store.ON: store.put("boot.txt", str(time.time()))
            return True
    except Exception: _elog()
    return False


def back_notice():
    """Runs at boot: tell the owner the update finished (only when an update notice was announced before)."""
    f = _flag()
    if not f: return False
    if f == "full" and _local_file("RESTART_RUN") != os.environ.get("RUN_VER", "").strip(): return True   # still the old run, swap not done yet
    cids = _notice_cids()
    _broadcast(cids, "✅ التحديث خلص والبوت رجع يشتغل. تقدر تكمل عادي، وأي طلب كان واقف ابعته تاني من الأول.")
    _flag_clear(); _notice_cids(clear=True); return True
def _b_job(cid, spec):
    if spec.get("jobs"):
        import multijob; return multijob.run_batch(cid, spec)
    return run_job(cid, spec["job"])
def _b_cv_build(cid, spec):
    import modE_cv
    s = modE_cv.Session(spec.get("lang", "ar"))
    s.load_raw(spec.get("raw") or {})
    s.polished = spec.get("polished")
    wd = tempfile.mkdtemp()
    got = {}
    def _go(prog):
        res = _cv_files(s.accept(wd, progress=prog))
        got["ok"] = bool(res.get("files")) and not str(res.get("text", "")).startswith("error")
        return res
    run_feature(cid, "عمل CV", _go, "cv_build", subject=str((spec.get("raw") or {}).get("name") or (spec.get("raw") or {}).get("target") or "")[:60], rename=False)
    if got.get("ok") and s.lang == "ar" and s.polished:
        CV_LAST[cid] = {"polished": s.polished, "ts": time.time()}
        ask(cid, "تحب نفس السيرة الذاتية بالإنجليزي كمان؟ هترجمها زي ما هي بنفس الترتيب ومن غير ما أضيف أي معلومة.",
            [[("🇬🇧 نعم، نسخة إنجليزية", "cven")]])
def _b_cv_en(cid, spec):
    import modE_cv
    pol = spec.get("polished") or {}
    def _go(prog):
        prog("بترجم السيرة الذاتية…")
        tr = modE_cv.translate_cv(pol, "en")
        if tr is None:
            return {"files": [], "text": "ماقدرتش أترجمها بدقة دلوقتي من غير ما أغيّر في المعلومات، فمعملتش حاجة ومحدش اتخصم منك. جرّب تاني بعد شوية."}
        return _cv_files(modE_cv.make_all(tr, tempfile.mkdtemp(), "en", progress=prog))
    run_feature(cid, "CV بالإنجليزي", _go, "cv_en", subject=str(pol.get("name") or "")[:60], rename=False)
BUILDERS = {
    "job": _b_job,
    "similarity": lambda cid, spec: do_similarity(cid, spec["msg"], spec.get("text") or ""),
    "translate": lambda cid, spec: do_translate(cid, spec["msg"], spec.get("text") or ""),
    "rewrite": lambda cid, spec: do_rewrite(cid, spec["msg"], spec.get("text") or "", spec.get("mode", "paraphrase")),
    "format": lambda cid, spec: do_format(cid, spec["msg"]),
    "transcribe": lambda cid, spec: do_transcribe(cid, spec["msg"]),
    "convert": lambda cid, spec: do_convert(cid, spec["msg"], spec.get("direction", "p2w")),
    "summarize": lambda cid, spec: do_summarize(cid, spec["msg"], spec.get("text") or "", spec.get("length", "medium")),
    "pptx": lambda cid, spec: do_pptx(cid, spec["msg"], spec.get("text") or ""),
    "quiz": lambda cid, spec: do_quiz(cid, spec["msg"], spec.get("text") or ""),
    "defq": lambda cid, spec: do_defq(cid, spec["msg"], spec.get("text") or ""),
    "defdeck": lambda cid, spec: do_defdeck(cid, spec["msg"], spec.get("text") or ""),
    "cite": lambda cid, spec: do_cite(cid, spec["msg"], spec.get("text") or "", spec.get("style", "apa")),
    "grammar": lambda cid, spec: do_grammar(cid, spec["msg"], spec.get("text") or ""),
    "cv_build": _b_cv_build,
    "cv_en": _b_cv_en,
    "tsum": lambda cid, spec: do_tsum(cid, spec["tid"], spec["mode"]),
}
def resume_jobs():
    try:   # give back points held by jobs that no longer exist (a crash left them open); never acts on a failed read
        _rel = CU.C.release_orphan_holds()
        if _rel: print("released orphan holds:", _rel, flush=True)
    except Exception: _elog()
    for rec in store.list_jobs():
        try:
            if rec.get("status") != "running": continue
            cid = rec["cid"]; n = rec.get("resumed", 0)
            if n >= 3: store.delete(f"jobs/{rec['jid']}.json"); send(cid, "حاولت أكمل شغلك المتوقف 3 مرات وماقدرتش. ابعت الطلب تاني من القائمة وآسف على التعطيل."); continue
            active[cid] = {"last": "رجعت أكمل من آخر نقطة"}
            threading.Thread(target=run_job, args=(cid, rec["job"], rec["jid"], rec.get("cache") or {}, n + 1), daemon=True).start()
        except Exception: _elog()
    resume_queues()
ASTART = {}
WD_GEN = {}     # cid -> a counter bumped every time the watchdog stops a request in that chat
def _wd_alive(cid, gen):
    """True while the request that started at generation `gen` is still the chat's live request. A request the watchdog
    stopped is not alive: it must deliver nothing and charge nothing, and it must not touch the request that replaced it."""
    return WD_GEN.get(cid, 0) == gen
def _wd_release_chat(cid):
    """Watchdog failure path: stop the hung job's status, free the chat and start the next queued request."""
    WD_GEN[cid] = WD_GEN.get(cid, 0) + 1
    try: active[cid]["stop"] = True
    except Exception: pass
    active.pop(cid, None); ASTART.pop(cid, None)
    try: _pump_queue(cid)
    except Exception: _elog()
STUCK_SECS = 7200   # a job busy for 120 min is treated as hung (longest legit job is far shorter)
def _reap_stuck():
    """Free a chat whose job thread hung, so the queue moves and idle-restart is not blocked forever."""
    now = time.time()
    for cid in list(ASTART):
        if cid not in active: ASTART.pop(cid, None)
    for cid in list(active):
        t0 = ASTART.setdefault(cid, now)
        if now - t0 > STUCK_SECS:
            ASTART.pop(cid, None)
            try: active[cid]["stop"] = True
            except Exception: pass
            active.pop(cid, None)
            try: send(cid, "⏳ الطلب ده اتأخر أكتر من اللازم فوقفته. ابعته تاني من القائمة وهيشتغل عادي.")
            except Exception: pass
            try: _pump_queue(cid)
            except Exception: _elog()
CU.init(sys.modules[__name__])
CRM.init(sys.modules[__name__])
def main():
    print("[boot] fallback providers with a key: " + (", ".join(llm.providers_with_keys()) or "none")
          + " | content filter skips: " + ", ".join(sorted(router.NEVER_CONTENT)), flush=True)
    base = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_URL")
    port = int(os.environ.get("PORT", 7860))
    if base:   # webhook mode: host may sleep when idle; Telegram wakes it
        tg("setWebhook", url=f"{base}/hook/{SECRET}", secret_token=SECRET, drop_pending_updates="false")
        HTTPServer(("0.0.0.0", port), H).serve_forever(); return
    threading.Thread(target=lambda: HTTPServer(("0.0.0.0", port), H).serve_forever(), daemon=True).start()
    tg("deleteWebhook"); off = 0; LAST_RW = [0]
    try:   # build marker so a deploy can be verified from the store instead of guessed
        if store.ON: store.put("build.json", {"head": (HEAD0 or "")[:12], "ts": int(time.time())})
    except Exception: _elog()
    setup_menu()
    boot_notify()
    _states_preload()
    try: ob_recover(True)   # a broadcast cut off by a restart: nothing is sent, the owner is asked
    except Exception: _elog()
    _menu_load(); threading.Thread(target=_menu_flusher, daemon=True).start()
    try: usage.start()   # the consumption counter writes itself to the private store every 45 s
    except Exception: _elog()
    threading.Thread(target=resume_jobs, daemon=True).start()
    threading.Thread(target=watchdog.loop, args=(send, CU.C, _wd_release_chat), daemon=True).start()
    while True:
        if HEAD0 and time.time() - LAST_CHK[0] > 90:
            LAST_CHK[0] = time.time(); rem = _git("ls-remote", "origin", "refs/heads/main").split("\t")[0]
            if not active and not QUEUE and time.time() - LAST_ACT[0] > 120:
                watchdog.bg("handover", handover_check)
            if rem and rem != HEAD0 and not os.environ.get("NO_SELF_UPDATE") and not active and not QUEUE and time.time() - LAST_ACT[0] > 120:
                try:   # heads-up only for a deliberate release (NOTICE file = "on" on main), never for every dev commit
                    if store.ON and _remote_file("NOTICE").strip() == "on" and _remote_file("RESTART_RUN").strip() == os.environ.get("RUN_VER", "").strip():
                        cids = _notice_targets(); _notice_cids(set_=cids)
                        _broadcast(cids, "🔄 فيه تحديث جديد هيتركّب دلوقتي. هياخد أقل من دقيقة وأرجعلك."); _flag_set("quick")
                except Exception: pass
                print("new version on main, restarting idle bot", flush=True); os._exit(0)
        try: _reap_stuck()
        except Exception: _elog()
        watchdog.bg("backup", backup_tick)
        watchdog.bg("daily_report", report_tick)
        try:
            if store.ON and time.time() - _TRSW[0] > 86400: _TRSW[0] = time.time(); tr_sweep()
        except Exception: _elog()
        watchdog.bg("followups", followup_tick)
        if time.time() - LAST_RW[0] > 300:
            LAST_RW[0] = time.time()
            watchdog.bg("report_watch", report_watch)
        if time.time() - START > 19200 and not active and not QUEUE: os._exit(0)   # ~5h20m: restart cleanly when idle, never mid-job
        if time.time() - START > 20700: os._exit(0)
        try:
            r = requests.get(f"{API}/getUpdates", params={"offset": off, "timeout": 30, "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=40).json()
            for u in r.get("result", []): off = u["update_id"] + 1; dispatch(u)
        except Exception: time.sleep(3)
if __name__ == "__main__": main()
