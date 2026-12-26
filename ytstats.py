# -*- coding: utf-8 -*-
"""أرقام قناة محمد على يوتيوب — قراءة من الصفحات العامة بس، من غير أي حساب.

قاعدة محمد (٢٣ ديسمبر ٢٠٢٦): ممنوع تمامًا تسجيل دخول بحساباته، أو تخزين باسورد أو
كوكيز أو توكن من حساباته. البوت يقرا اللي أي حد يقدر يشوفه من غير تسجيل دخول.
لو الصفحة ماوصلتش أو اتغيّرت، الرد «مش متاح دلوقتي» — مش صفر ومش تخمين.

قاعدة تانية (٢٣ ديسمبر ٢٠٢٦): مفيش كاش. كل طلب بيقرا من يوتيوب في نفس اللحظة.
فيه بس نافذة ٨ ثواني بترجّع نفس النتيجة لو داس مرتين ورا بعض — دي حماية من التكرار، مش كاش.

المصادر (كلها اتجربت فعليًا ٢٣ ديسمبر ٢٠٢٦، من غير أي حساب):
  • أرقام القناة: صفحة /about العامة فيها subscriberCountText و viewCountText
    و videoCountText. يوتيوب بيعرض المشتركين مقرّبين (3.69K) وباقي الأرقام كاملة.
  • أرقام فيديو: خلاصة القناة العامة (feeds/videos.xml?channel_id=...) فيها آخر ١٥
    فيديو بأرقام مشاهدات دقيقة وتاريخ النشر. الفيديو اللي مش في الخلاصة: صفحة
    المشاهدة لو فتحت، وإلا عنوان الفيديو بس من oEmbed مع «المشاهدات مش متاحة».
  • الإعجابات: نفس خلاصة القناة فيها media:starRating count لكل فيديو — إعجابات حقيقية
    من غير أي طلب زيادة.
  • الأرباح: مش في الرد خالص — مفيش قراءة لحساب أدسنس من غير تسجيل دخول، وممنوع.
  • اللي مش بينفع من السيرفرات: صفحة المشاهدة نفسها بترجع 429 من شبكات السيرفرات
    أحيانًا، والـAPI الداخلي بيرجع LOGIN_REQUIRED لفيديوهاته — عشان كده الخلاصة هي
    المصدر الأساسي للفيديوهات، والصفحة محاولة تانية مش أساس.
"""
import html
import json
import re
import threading
import time

import requests

# قناته: https://www.youtube.com/@mohamed_1eg — «محمد» (كانت «رُمّان»). اتأكدت ٢٣ ديسمبر ٢٠٢٦.
CHANNEL = "@mohamed_1eg"
CHANNEL_ID = "UCihJQbstt4094FR2kcEpSGg"   # بديل لو الصفحة ماوصلتش؛ الرقم ده بييجي من صفحة القناة نفسها
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
HEAD = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
TIMEOUT = 25
DEDUPE = 8                                 # ثواني بس: نفس الطلب مرتين ورا بعض مايضربش الصفحة مرتين. مش كاش
SEP = "──────────────"

NA = "مش متاح دلوقتي"

_recent = {}                               # (نوع, هدف) -> (وقت, نتيجة): نافذة منع التكرار بس
_recent_l = threading.Lock()


# ------------------------------------------------------------------ helpers
def _get(url):
    return requests.get(url, headers=HEAD, timeout=TIMEOUT, allow_redirects=True)


def _fresh(key, fn):
    """Live read every time, except a request repeated within DEDUPE seconds (a double tap)."""
    with _recent_l:
        hit = _recent.get(key)
        if hit and time.time() - hit[0] < DEDUPE:
            return dict(hit[1])
    out = fn()
    with _recent_l:
        if out.get("ok"):
            _recent[key] = (time.time(), dict(out))
        # نضّف أي مدخل قديم عشان الذاكرة ما تكبرش
        for k in [k for k, v in _recent.items() if time.time() - v[0] > 60]:
            _recent.pop(k, None)
    return out


def _num(n):
    try:
        return f"{int(n):,}"
    except Exception:
        return str(n)


def _ascii_digits(text):
    """أرقام الصفحة ممكن تيجي عربية (٣٠٣) أو فارسية — بنحوّلها لأرقام عادية قبل الحساب."""
    out = []
    for ch in str(text or ""):
        o = ord(ch)
        if 0x0660 <= o <= 0x0669:
            out.append(chr(o - 0x0660 + 48))
        elif 0x06F0 <= o <= 0x06F9:
            out.append(chr(o - 0x06F0 + 48))
        elif ch in ("\u066c", "\u066b", "\u060c"):
            out.append(",")
        else:
            out.append(ch)
    txt = "".join(out)
    txt = re.sub(r"(?i)\b(?:thousand|ألف|الف|آلاف)\b", "K", txt)
    txt = re.sub(r"(?i)\b(?:million|مليون)\b", "M", txt)
    txt = re.sub(r"(?i)\b(?:billion|مليار)\b", "B", txt)
    return txt


def _count(text):
    """'3.69K subscribers' -> {'full': '3,690', 'shown': '3.69K', 'abbr': True}.

    الرقم اللي بيتعرض هو اللي يوتيوب بيقوله. لو يوتيوب قرّبه (K/M/B) بنحسب الرقم الكامل
    وبنفضل نقول الرقم المقرّب جنبه، عشان يبقى واضح إنه تقدير مش رقم رسمي.
    """
    m = re.match(r"\s*([\d.,]+)\s*([KMB])?", (text or ""), re.I)
    if not m:
        return None
    raw, suf = m.group(1), (m.group(2) or "").upper()
    try:
        v = float(raw.replace(",", ""))
    except Exception:
        return None
    mult = {"": 1, "K": 1000, "M": 1000000, "B": 1000000000}[suf]
    n = int(round(v * mult))
    return {"full": _num(n), "num": n, "shown": raw + suf, "abbr": bool(suf)}


def _dt(ts=None):
    when = ts if ts is not None else time.time()
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(when, ZoneInfo("Africa/Cairo"))
    except Exception:
        from datetime import datetime, timedelta, timezone
        return datetime.fromtimestamp(when, timezone(timedelta(hours=2)))


_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو",
           "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def _time_hm(ts=None):
    d = _dt(ts)
    h = d.hour % 12 or 12
    ap = "ص" if d.hour < 12 else "م"
    return f"{h}:{d.minute:02d} {ap}"


def _date_dm(ts=None):
    d = _dt(ts)
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def _short_date(iso):
    """'2026-12-23T10:19:07+00:00' -> '23 ديسمبر 2026، 12:19 م' (Cairo)."""
    try:
        from datetime import datetime, timezone
        d = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        ts = d.timestamp()
        return f"{_date_dm(ts)}، {_time_hm(ts)}"
    except Exception:
        return None


# ------------------------------------------------------------------ the channel
def _channel_path(target=None):
    s = (target or CHANNEL).strip()
    if "://" in s:
        m = re.search(r"youtube\.com/(@[^/?#\s]+|channel/[^/?#\s]+|c/[^/?#\s]+|user/[^/?#\s]+)", s, re.I)
        if not m:
            return None
        s = m.group(1)
    s = s.strip().strip("/")
    if s.startswith(("channel/", "c/", "user/")):
        return "/" + s
    return "/" + (s if s.startswith("@") else "@" + s)


def channel(target=None):
    """Subscribers, total views and video count, as the public /about page shows them."""
    path = _channel_path(target)
    if not path:
        return {"ok": False, "why": "مش عارف ده لينك قناة يوتيوب"}

    def fetch():
        url = "https://www.youtube.com" + path.rstrip("/") + "/about"
        try:
            r = _get(url)
        except Exception:
            return {"ok": False, "why": "الصفحة مفتحتش (شبكة)"}
        if r.status_code == 404:
            return {"ok": False, "why": "القناة مش موجودة باللينك ده"}
        if r.status_code >= 400 or any(k in (r.url or "").lower() for k in ("/login", "consent.", "checkpoint")):
            return {"ok": False, "why": f"الصفحة رجّعت {r.status_code}"}
        page = r.text or ""
        subs = re.search(r'"subscriberCountText":"([^"]*)"', page)
        views = re.search(r'"viewCountText":"([^"]*)"', page)
        vids = re.search(r'"videoCountText":"([^"]*)"', page)
        if not (subs or views or vids):
            return {"ok": False, "why": "الصفحة رجّعت نسخة من غير الأرقام"}
        name = re.search(r'<meta property="og:title" content="([^"]*)"', page)
        cid = re.search(r'"channelId":"(UC[\w-]{22})"', page)
        handle = re.search(r'"canonicalBaseUrl":"(/@[^"]*)"', page)
        # الرقم الدقيق للمشتركين في البيانات المهيكلة: FollowAction -> userInteractionCount
        # (النص العادي بيقول 3.95K، لكن هنا 3950 بالظبط). لو مش موجود نرجع للمقرّب.
        subs_info = _count(subs.group(1)) if subs else None
        exact = re.search(r'FollowAction.{0,160}?"userInteractionCount":"?(\d+)"?', page, re.S)
        if exact:
            n = int(exact.group(1))
            subs_info = {"full": _num(n), "num": n, "shown": None, "abbr": False, "exact": True}
        return {"ok": True,
                "name": name.group(1) if name else None,
                "handle": (handle.group(1).lstrip("/") if handle else path.lstrip("/")),
                "channel_id": cid.group(1) if cid else CHANNEL_ID,
                "subs": subs_info,
                "views": _count(views.group(1)) if views else None,
                "videos": _count(vids.group(1)) if vids else None,
                "url": url, "read_ts": time.time()}

    return _fresh(("channel", path.lower()), fetch)


# ------------------------------------------------------------------ the feed (last 15 videos, exact views)
def _page_items(cid=None):
    """آخر ١٥ فيديو من صفحة القناة نفسها (ytInitialData) — بديل الخلاصة.

    خلاصة feeds/videos.xml بترجع 503 من شبكات السيرفرات أحيانًا (زي رنر GitHub)،
    وصفحة القناة العادية بتفتح من نفس الشبكة (زي صفحة /about اللي بنقرا منها الأرقام).
    فبدل ما زرار الفيديوهات يقع، بنقرا الفيديوهات من الصفحة.
    """
    if cid and str(cid).startswith("UC"):
        path = "/channel/" + str(cid)
    else:
        path = _channel_path(None) or ("/channel/" + CHANNEL_ID)
    if not path:
        return []
    url = "https://www.youtube.com" + path.rstrip("/") + "/videos"
    try:
        r = _get(url)
    except Exception:
        return []
    if r.status_code >= 400:
        return []
    page = r.text or ""
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", page, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []

    found = []
    lockups = []

    def walk(node, depth=0):
        if depth > 14:
            return
        if isinstance(node, dict):
            v = node.get("videoRenderer")
            if isinstance(v, dict):
                found.append(v)
            lv = node.get("lockupViewModel")
            if isinstance(lv, dict):
                lockups.append(lv)
            for x in node.values():
                walk(x, depth + 1)
        elif isinstance(node, list):
            for x in node:
                walk(x, depth + 1)

    walk(data)
    items = []
    for v in found[:15]:
        vid = v.get("videoId") or ""
        if not vid:
            continue
        title = ""
        t = v.get("title") or {}
        runs = t.get("runs") if isinstance(t, dict) else None
        if isinstance(runs, list) and runs:
            title = (runs[0] or {}).get("text") or ""
        elif isinstance(t, dict):
            title = t.get("simpleText") or ""
        vt = ((v.get("viewCountText") or {}).get("simpleText") or "") if isinstance(v.get("viewCountText"), dict) else ""
        pub = ((v.get("publishedTimeText") or {}).get("simpleText") or "") if isinstance(v.get("publishedTimeText"), dict) else ""
        c = _count(vt) if vt else None
        items.append({"id": vid, "title": title,
                      "views": (c or {}).get("num") if isinstance(c, dict) else None,
                      "likes": None, "published": pub or None})

    if items:
        return items

    # يوتيوب بقى بيبني القايمة بـlockupViewModel (مش videoRenderer) — نفس الفيديو، شكل تاني.
    for lv in lockups[:15]:
        if (lv.get("contentType") or "").endswith("VIDEO") is False:
            continue
        vid = lv.get("contentId") or ""
        if not re.fullmatch(r"[\w-]{11}", vid):
            continue
        md = ((lv.get("metadata") or {}).get("lockupMetadataViewModel") or {})
        title = ((md.get("title") or {}).get("content") or "") if isinstance(md.get("title"), dict) else ""
        vt, pub = "", ""
        rows = (((md.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or [])
        for row in rows if isinstance(rows, list) else []:
            for part in (row.get("metadataParts") or []) if isinstance(row, dict) else []:
                if not isinstance(part, dict):
                    continue
                txt = ((part.get("text") or {}).get("content") or "").strip()
                icon = ((part.get("leadingIcon") or {}).get("name") or "")
                if icon == "PLAY_ARROW_OUTLINED" or (not vt and re.fullmatch(r"[\d.,\u0660-\u0669\u06f0-\u06f9]+", txt)):
                    vt = (part.get("accessibilityLabel") or txt).strip()
                elif not pub and txt:
                    pub = txt
        c = _count(_ascii_digits(vt)) if vt else None
        items.append({"id": vid, "title": title,
                      "views": (c or {}).get("num") if isinstance(c, dict) else None,
                      "abbr": bool(isinstance(c, dict) and c.get("abbr")),
                      "shown": (c.get("shown") if isinstance(c, dict) else None),
                      "likes": None, "published": pub or None})
    return items


def feed(channel_id=None):
    """The channel's public feed: last 15 videos with exact view counts and publish time."""

    def fetch():
        cid = channel_id or CHANNEL_ID
        url = f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
        try:
            r = _get(url)
        except Exception:
            return {"ok": False, "why": "الخلاصة مفتحتش (شبكة)"}
        if r.status_code >= 400:
            alt = _page_items(cid)      # الخلاصة اترفضت من شبكة السيرفر: نقرا صفحة القناة
            if alt:
                return {"ok": True, "items": alt, "read_ts": time.time(), "via": "page"}
            return {"ok": False, "why": f"الخلاصة رجّعت {r.status_code} والصفحة مفيهاش فيديوهات"}
        items = []
        for e in (r.text or "").split("<entry>")[1:]:
            vid = re.search(r"<yt:videoId>([^<]+)</yt:videoId>", e)
            if not vid:
                continue
            title = re.search(r"<title>([^<]*)</title>", e)
            views = re.search(r'<media:statistics views="(\d+)"', e)
            likes = re.search(r'<media:starRating count="(\d+)"', e)
            pub = re.search(r"<published>([^<]+)</published>", e)
            items.append({"id": vid.group(1).strip(),
                          "title": (title.group(1) if title else "").strip(),
                          "views": int(views.group(1)) if views else None,
                          "likes": int(likes.group(1)) if likes else None,
                          "published": pub.group(1).strip() if pub else None})
        if not items:
            alt = _page_items(cid)
            if alt:
                return {"ok": True, "items": alt, "read_ts": time.time(), "via": "page"}
            return {"ok": False, "why": "الخلاصة رجعت فاضية"}
        return {"ok": True, "items": items, "read_ts": time.time()}

    return _fresh(("feed", (channel_id or CHANNEL_ID).lower()), fetch)


# ------------------------------------------------------------------ one video
def video_id(target):
    s = (target or "").strip()
    m = re.search(r"(?:youtube\.com/watch\?(?:[^#\s]*&)?v=|youtu\.be/|youtube\.com/shorts/"
                  r"|youtube\.com/embed/|youtube\.com/live/)([\w-]{11})", s, re.I)
    if m:
        return m.group(1)
    if re.fullmatch(r"[\w-]{11}", s):
        return s
    return None


def video(target):
    """Numbers for one video: exact views from the public feed, else the watch page, else the title alone."""
    vid = video_id(target)
    if not vid:
        return {"ok": False, "why": "مش لاقي رقم فيديو في اللينك ده"}
    f = feed()
    if f.get("ok"):
        for it in f["items"]:
            if it["id"] == vid:
                return {"ok": True, "id": vid, "title": it["title"], "views": it["views"],
                        "published": it["published"], "source": "feed",
                        "read_ts": f.get("read_ts") or time.time()}
    # مش في آخر ١٥: صفحة الفيديو العامة لو فتحت
    try:
        r = _get(f"https://www.youtube.com/watch?v={vid}&hl=en")
        if r.status_code == 200:
            page = r.text or ""
            vc = re.search(r'"viewCount":"(\d+)"', page)
            ti = re.search(r'<meta property="og:title" content="([^"]*)"', page)
            pd = re.search(r'"publishDate":"([^"]*)"', page)
            if vc or ti:
                return {"ok": True, "id": vid, "title": ti.group(1) if ti else None,
                        "views": int(vc.group(1)) if vc else None,
                        "published": pd.group(1) if pd else None, "source": "watch", "read_ts": time.time()}
    except Exception:
        pass
    # آخر حل: oEmbed بيدي العنوان بس
    try:
        r = _get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json")
        if r.status_code == 200:
            d = r.json()
            return {"ok": True, "id": vid, "title": d.get("title"), "views": None, "published": None,
                    "source": "oembed", "read_ts": time.time()}
    except Exception:
        pass
    return {"ok": False, "why": "مش لاقي الفيديو ده من غير حساب (مش في آخر ١٥ فيديو على القناة، أو اللينك مش صح)"}


# ------------------------------------------------------------------ اليوم مقابل آخر يوم محفوظ
SNAP = "ytstats/daily.json"      # ملف صغير في الستور الخاص: تاريخ + مشتركين + مشاهدات + عدد فيديوهات
KEEP_DAYS = 70      # شهرين كفاية لمقارنة الشهر بالشهر


def _day_key(ts=None):
    d = _dt(ts)
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"


def _snap_get(store):
    if store is None or not getattr(store, "ON", False):
        return None
    try:
        return store.get(SNAP)
    except Exception:
        return None


def _snap_put(store, data):
    if store is None or not getattr(store, "ON", False):
        return False
    try:
        return bool(store.put(SNAP, data))
    except Exception:
        return False


def daily(ch, store):
    """الفرق عن آخر يوم محفوظ. أول مرة => {'first': True}. من غير ستور => None (القسم يتشال)."""
    if not ch.get("ok") or store is None or not getattr(store, "ON", False):
        return None
    def n(k):
        v = ch.get(k)
        return v.get("num") if isinstance(v, dict) else None
    today = _day_key()
    cur = {"date": today, "ts": int(time.time()), "subs": n("subs"), "views": n("views"), "videos": n("videos"),
           "subs_abbr": bool((ch.get("subs") or {}).get("abbr"))}
    if None in (cur["subs"], cur["views"], cur["videos"]):
        return None
    data = _snap_get(store) or {}
    days = data.get("days") if isinstance(data, dict) else None
    days = [d for d in (days or []) if isinstance(d, dict) and isinstance(d.get("date"), str)]
    prev = None
    for d in sorted(days, key=lambda x: x["date"]):
        if d["date"] < today and isinstance(d.get("views"), int):
            prev = d
    keep = sorted([d for d in days if d["date"] != today] + [cur], key=lambda x: x["date"])[-KEEP_DAYS:]
    _snap_put(store, {"days": keep})
    if not prev:
        return {"first": True}
    return {"first": False,
            "subs": cur["subs"] - prev.get("subs", cur["subs"]),
            "views": cur["views"] - prev.get("views", cur["views"]),
            "videos": cur["videos"] - prev.get("videos", cur["videos"]),
            "since": prev["date"],
            "subs_approx": bool((ch.get("subs") or {}).get("abbr"))}


def _signed(n, approx=False):
    if n is None:
        return NA
    sign = "+" if n > 0 else ("" if n < 0 else "")
    return ("≈ " if approx else "") + sign + _num(n)


# ------------------------------------------------------------------ replies
def _e(x):
    return html.escape(str(x), quote=False)


def channel_reply(res=None, f=None, day=None):
    r = res if res is not None else channel()
    if not r.get("ok"):
        return (f"📊 <b>قناتك على يوتيوب</b>\n{SEP}\n⚠️ {NA} — {_e(r.get('why') or 'مقدرتش أقرا صفحة القناة')}\n"
                f"{SEP}\n🕒 {_time_hm()} — {_date_dm()}")
    who = _e(r.get("name") or "قناتك")
    handle = _e(r.get("handle") or CHANNEL)
    out = ["📊 <b>قناتك على يوتيوب</b>", f"👤 {who} — {handle}", SEP]
    sub = r.get("subs")
    if isinstance(sub, dict):
        out.append(f"👥 المشتركون · {sub['full']} ({sub['shown']} عند يوتيوب)" if sub.get("abbr")
                   else f"👥 المشتركون · {sub['full']}")
    elif sub:
        out.append(f"👥 المشتركون · {sub}")
    for label, key, emo in (("المشاهدات", "views", "👁"), ("الفيديوهات", "videos", "🎬")):
        v = r.get(key)
        if isinstance(v, dict):
            out.append(f"{emo} {label} · {v['shown'] if v.get('abbr') else v['full']}")
        elif v:
            out.append(f"{emo} {label} · {v}")

    # النهاردة: من ملف صغير، الفرق عن آخر يوم محفوظ
    if day is not None:
        out.append(SEP)
        out.append("📈 <b>النهاردة</b>")
        if day.get("first"):
            out.append("أول قراءة — سجّلت قراية النهاردة · الفرق يظهر من بكرة")
        else:
            out.append(f"➕ مشتركين · {_signed(day.get('subs'), day.get('subs_approx'))}")
            out.append(f"👁 مشاهدات · {_signed(day.get('views'))}")
            out.append(f"🎬 فيديوهات · {_signed(day.get('videos'))}")

    items = [i for i in ((f or {}).get("items") or []) if isinstance(i, dict)]
    # أعلى ٣ بالمشاهدات
    top = [i for i in items if isinstance(i.get("views"), int)]
    if top:
        top = sorted(top, key=lambda x: -x["views"])[:3]
        out += [SEP, "🔥 <b>أعلى ٣ فيديوهات</b> <i>(من آخر ١٥ فيديو)</i>"]
        for k, i in enumerate(top, 1):
            out.append(f"{k}. {_e(i.get('title') or 'فيديو')} — {_num(i['views'])} مشاهدة")
    # أكتر تفاعل (إعجابات من نفس الخلاصة)
    eng = [i for i in items if isinstance(i.get("likes"), int)]
    if len(eng) >= 3:
        eng = sorted(eng, key=lambda x: -x["likes"])[:3]
        out += [SEP, "❤️ <b>أكتر تفاعل</b> <i>(من آخر ١٥ فيديو)</i>"]
        for k, i in enumerate(eng, 1):
            out.append(f"{k}. {_e(i.get('title') or 'فيديو')} — {_num(i['likes'])} إعجاب")

    out += [SEP, f"🕒 {_time_hm(r.get('read_ts'))} — {_date_dm(r.get('read_ts'))}"]
    return "\n".join(out)


def video_reply(res):
    if not res.get("ok"):
        return (f"🎬 <b>مشاهدات الفيديو</b>\n{SEP}\n⚠️ {NA} — {_e(res.get('why') or 'مقدرتش أقرا الفيديو')}\n"
                f"{SEP}\n🕒 {_time_hm()}")
    out = ["🎬 <b>مشاهدات الفيديو</b>"]
    if res.get("title"):
        out.append(f"📌 {_e(res['title'])}")
    out.append(SEP)
    if res.get("views") is not None:
        out.append(f"👁 المشاهدات · {_num(res['views'])}")
    else:
        out.append("👁 المشاهدات · مش متاحة للفيديو ده من غير حساب")
    if res.get("published"):
        d = _short_date(res["published"])
        if d:
            out.append(f"📅 النشر · {d}")
    out += [SEP, f"🕒 {_time_hm(res.get('read_ts'))}"]
    return "\n".join(out)


# ------------------------------------------------------------------ الشهر ده مقابل الشهر اللي فات
def _days(store):
    data = _snap_get(store) or {}
    days = data.get("days") if isinstance(data, dict) else None
    return sorted([d for d in (days or []) if isinstance(d, dict) and isinstance(d.get("date"), str)],
                  key=lambda x: x["date"])


def _last_before(days, iso_date):
    """آخر سنابشوت قبل تاريخ معيّن (أساس الحساب)."""
    out = None
    for d in days:
        if d["date"] < iso_date and isinstance(d.get("views"), int):
            out = d
    return out


def _last_upto(days, iso_date):
    out = None
    for d in days:
        if d["date"] <= iso_date and isinstance(d.get("views"), int):
            out = d
    return out


def monthly(store):
    """الشهر الحالي (من أوله لحد النهاردة) مقابل الشهر اللي فات كامل، من السنابشوت اليومي.

    بيرجّع None لو مفيش بيانات كفاية (محتاج شهرين) — مفيش أرقام مخترعة.
    """
    days = _days(store)
    if not days:
        return None
    today = _dt()
    from datetime import date, timedelta
    d_today = date(today.year, today.month, today.day)
    first_cur = d_today.replace(day=1)
    last_prev = first_cur - timedelta(days=1)
    first_prev = last_prev.replace(day=1)
    iso = lambda d: d.isoformat()
    base_cur = _last_before(days, iso(first_cur))
    end_cur = _last_upto(days, iso(d_today))
    base_prev = _last_before(days, iso(first_prev))
    end_prev = _last_upto(days, iso(last_prev))
    if not (base_cur and end_cur and base_prev and end_prev):
        return None
    cur = {"subs": end_cur["subs"] - base_cur["subs"], "views": end_cur["views"] - base_cur["views"]}
    prev = {"subs": end_prev["subs"] - base_prev["subs"], "views": end_prev["views"] - base_prev["views"]}
    return {"cur": cur, "prev": prev,
            "cur_label": f"1–{d_today.day} {_MONTHS[d_today.month - 1]}",
            "prev_label": _MONTHS[first_prev.month - 1],
            "subs_abbr": bool(end_cur.get("subs_abbr") or base_cur.get("subs_abbr"))}


def _monthly_lines(mon):
    out = ["📅 <b>الشهر ده مقابل اللي فات</b>"]
    if mon is None:
        return out + ["بدأنا نسجّل من النهاردة · الفرق الشهري يظهر بعد شهرين بيانات"]
    a = "≈ " if mon.get("subs_abbr") else ""
    out.append(f"({mon['cur_label']} مقابل {mon['prev_label']} كامل)")
    for label, key, emo, sign in (("مشتركين", "subs", "👥", a), ("مشاهدات", "views", "👁", "")):
        c, p = mon["cur"][key], mon["prev"][key]
        out.append(f"{emo} {label} · {sign}{_signed(c)} (الشهر اللي فات: {sign}{_signed(p)}) · الفرق {sign}{_signed(c - p)}")
    return out


# ------------------------------------------------------------------ الأقسام التلاتة (أزرار تحت الشات)
SECTIONS = {"stats": "📊 الإحصائيات", "videos": "🎬 الفيديوهات", "followers": "👥 المتابعين"}


def _today_lines(day, subs_only=False):
    """قسم «النهاردة» — من السنابشوت اليومي بس، ومفيش أرقام مخترعة."""
    out = ["📈 <b>النهاردة</b>"]
    if day is None:
        return out + ["مش متاح دلوقتي"]
    if day.get("first"):
        return out + ["أول قراءة — سجّلت قراية النهاردة · الفرق يظهر من بكرة"]
    out.append(f"➕ مشتركين · {_signed(day.get('subs'), day.get('subs_approx'))}")
    if not subs_only:
        out.append(f"👁 مشاهدات · {_signed(day.get('views'))}")
        out.append(f"🎬 فيديوهات · {_signed(day.get('videos'))}")
    return out


def _subs_line(ch):
    sub = ch.get("subs")
    if isinstance(sub, dict):
        return (f"👥 المشتركون · {sub['full']} ({sub['shown']} عند يوتيوب)" if sub.get("abbr")
                else f"👥 المشتركون · {sub['full']}")
    return f"👥 المشتركون · {sub}" if sub else "👥 المشتركون · مش متاح"


def _top_views(items, k=3):
    top = [i for i in items if isinstance(i.get("views"), int)]
    return sorted(top, key=lambda x: -x["views"])[:k]


def _top_likes(items, k=3):
    eng = [i for i in items if isinstance(i.get("likes"), int)]
    return sorted(eng, key=lambda x: -x["likes"])[:k] if len(eng) >= k else []


def section_reply(section, ch=None, f=None, day=None, mon=None):
    """قسم واحد بس، بالشكل الموافق عليه: عنوان، خط، المحتوى، خط، وقت."""
    ts = (ch or {}).get("read_ts") or (f or {}).get("read_ts") or time.time()
    out = [SECTIONS.get(section, SECTIONS["stats"]), SEP]

    if section == "stats":
        if not (ch or {}).get("ok"):
            out.append(f"⚠️ {NA} — {(ch or {}).get('why') or 'مقدرتش أقرا صفحة القناة'}")
        else:
            out.append(_subs_line(ch))
            for label, key, emo in (("المشاهدات", "views", "👁"), ("الفيديوهات", "videos", "🎬")):
                v = ch.get(key)
                if isinstance(v, dict):
                    out.append(f"{emo} {label} · {v['shown'] if v.get('abbr') else v['full']}")
                elif v:
                    out.append(f"{emo} {label} · {v}")
            out.append(SEP)
            out += _today_lines(day)
            out.append(SEP)
            out += _monthly_lines(mon)

    elif section == "videos":
        items = [i for i in ((f or {}).get("items") or []) if isinstance(i, dict)]
        if not items:
            out.append(f"⚠️ {NA} — {(f or {}).get('why') or 'مقدرتش أقرا خلاصة القناة'}")
        else:
            readable = [i for i in items if isinstance(i.get("views"), int)]
            over = [i for i in readable if i["views"] >= 10000]
            if readable:
                out.append(f"🎯 فيديوهات فوق ١٠ آلاف · {len(over)} من {len(readable)} (من آخر ١٥ فيديو)")
                out.append(SEP)
            top = _top_views(items)
            if top:
                out.append("🔥 <b>أعلى ٣ فيديوهات</b> (من آخر ١٥ فيديو)")
                for i, it in enumerate(top, 1):
                    shown = ("≈ " + it["shown"]) if it.get("abbr") and it.get("shown") else _num(it["views"])
                    out.append(f"{i}. {_e(it.get('title') or 'فيديو')} — {shown} مشاهدة")
            eng = _top_likes(items)
            if eng:
                out.append(SEP)
                out.append("❤️ <b>أكتر تفاعل</b> (من آخر ١٥ فيديو)")
                for i, it in enumerate(eng, 1):
                    out.append(f"{i}. {_e(it.get('title') or 'فيديو')} — {_num(it['likes'])} إعجاب")

    elif section == "followers":
        if not (ch or {}).get("ok"):
            out.append(f"⚠️ {NA} — {(ch or {}).get('why') or 'مقدرتش أقرا صفحة القناة'}")
        else:
            out.append(_subs_line(ch))
            out.append(SEP)
            out += _today_lines(day, subs_only=True)
            # مشتركين لكل فيديو مش منشورين للعامة — مفيش قسم زيادة، مش بنخترع

    out += [SEP, f"🕒 {_time_hm(ts)} — {_date_dm(ts)}"]
    return "\n".join(out)


def handle_section(cid, section, send, store=None):
    """زرار واحد اتضغط: بنقرا اللي القسم محتاجه بس (مفيش طلبات زيادة)."""
    ch = channel() if section in ("stats", "followers") else None
    f = feed() if section == "videos" else None
    day = daily(ch, store) if (ch or {}).get("ok") else None
    mon = monthly(store) if section == "stats" else None
    send(cid, section_reply(section, ch, f, day, mon))
    return True


# ------------------------------------------------------------------ intents
_CH_WORDS = {"قناتي", "القناة", "قناه", "القناه", "قناتى", "يوتيوب", "اليوتيوب",
             "channel", "youtube", "yt", "subs"}
_NUM_WORDS = {"أرقام", "ارقام", "الأرقام", "الارقام", "أرقامي", "ارقامي", "أرقامى",
              "إحصائيات", "احصائيات", "إحصائياتي", "احصائياتي", "المشتركين", "مشتركين",
              "مشترك", "المتابعين", "متابعين", "متابع", "المشاهدات", "مشاهدات", "مشاهدة",
              "عدد", "كام", "كم", "stats", "numbers", "number", "subscribers", "views"}
_FILLER = {"في", "على", "علي", "بتاع", "ل", "عندي", "عندى", "يا", "هو", "هي", "ال", "ده", "دي", "دا"}
# كلمات بتخلّي الرسالة عن قناة حتى من غير كلمة «قناة»: «كام مشترك عندي»
_CH_NUMS = {"المشتركين", "مشتركين", "مشترك", "المتابعين", "متابعين", "متابع",
            "أرقام", "ارقام", "الأرقام", "الارقام", "أرقامي", "ارقامي",
            "إحصائيات", "احصائيات", "إحصائياتي", "احصائياتي", "stats", "numbers"}
_VIDEO_WORDS = {"فيديو", "الفيديو", "مقطع", "video"}


def _tokens(t):
    return [w for w in re.split(r"[\s،,؛;:!?؟.()\[\]{}«»\"'\-/]+", (t or "").strip().lower()) if w]


def _clean(t):
    return (t or "").strip().strip("؟?!. ")


def intent(text):
    """'channel' | ('video', video_id) | 'video-help' | None.

    Strict on purpose: «عدل الأرقام في يوتيوب» أو «لخص الفيديو ده» مايتخطفوش من مسارهم العادي.
    """
    t = (text or "").strip()
    if not t or len(t) > 300:
        return None
    # أي أمر تليجرام تاني (/stats مثلاً) مش أمر أرقام — مايتحولش لطلب أرقام
    if t.startswith("/") and not re.fullmatch(r"/?numbers", _clean(t), re.I):
        return None

    # 1) لينك فيديو: يخصنا بس لو معاه كلمة «فيديو» أو كلمة أرقام، ومفيش أي كلمة تانية
    #    (لينك لوحده بيروح لمساره العادي: زرار التحميل أو أي خدمة تانية)
    vid = video_id(t)
    if vid:
        if not any(w in _VIDEO_WORDS or w in _NUM_WORDS for w in _tokens(t)):
            return None
        rest = re.sub(r"https?://\S+", " ", t)
        rest = re.sub(r"[A-Za-z0-9_\-]{11}", " ", rest)
        rest = re.sub(r"youtu\.?be|youtube\.?com|watch|shorts|embed", " ", rest, flags=re.I)
        toks = [w for w in _tokens(rest) if w not in _VIDEO_WORDS and w not in _NUM_WORDS and w not in _FILLER]
        return ("video", vid) if not toks else None

    # 2) أرقام القناة
    if re.fullmatch(r"/?numbers", _clean(t), re.I):
        return "channel"        # /stats و/ytstats مش أوامر أرقام: /stats أمر البوت نفسه
    toks = _tokens(t)
    if not toks or len(toks) > 5:
        return None
    # 3) «فيديو» لوحده: نسأله على اللينك
    if all(w in _VIDEO_WORDS or w in _FILLER for w in toks):
        return "video-help"
    if any(w not in _CH_WORDS and w not in _NUM_WORDS and w not in _FILLER for w in toks):
        return None
    nums = [w for w in toks if w in _NUM_WORDS]
    chans = [w for w in toks if w in _CH_WORDS]
    if nums and (chans or any(w in _CH_NUMS for w in nums)):
        return "channel"
    return None


def claims(text):
    return intent(text) is not None


# بوت الأرقام (@tagropa_2026_bot): مالوش غير الأرقام. القصر ده على مستوى البوت نفسه،
# مش على مستوى الكود — نفس الملف بيشغّل بوت تنزيل الفيديوهات وكل الخدمات التانية.
REFUSE = ("📊 أنا بوت أرقام قناة يوتيوب.\n"
          "اختار من الأزرار تحت 👇\n"
          "(مفيش هنا أي خدمة تانية.)")
WELCOME = ("📊 أهلاً — ده بوت أرقام قناة يوتيوب.\n"
           "اختار من الأزرار تحت 👇")


def gate(text, owner_ok=False):
    """'numbers' للرسالة بتاعتنا، 'pass' لأوامر المالك، 'refuse' لأي حاجة تانية."""
    t = (text or "").strip()
    if t and claims(t):
        return "numbers"
    return "pass" if owner_ok else "refuse"


VIDEO_HELP = ("🎬 ابعت لينك الفيديو وأنا أقولك مشاهداته:\n\n"
              "فيديو https://youtu.be/XXXXXXXXXXX\n\n"
              "(بقرا آخر ١٥ فيديو على القناة من الخلاصة العامة بأرقام مشاهدات دقيقة.)")


def handle(cid, text, send, store=None):
    """The whole feature in one call. Returns True when the message was ours."""
    it = intent(text)
    if it is None:
        return False
    if it == "channel":
        ch = channel()
        send(cid, channel_reply(ch, feed() if ch.get("ok") else None, daily(ch, store) if ch.get("ok") else None))
        return True
    if it == "video-help":
        send(cid, VIDEO_HELP)
        return True
    send(cid, video_reply(video(it[1])))
    return True
