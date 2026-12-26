# -*- coding: utf-8 -*-
"""أرقام قناة يوتيوب: رقم حقيقي من الصفحة العامة، لايف، أو «مش متاح» — مفيش تخمين ومفيش حساب.

What this suite protects:
  محمد طلب (٢٣ ديسمبر ٢٠٢٦) إن البوت يرجّعله أرقام قناته وقت ما يطلب، بشرط صريح:
  ممنوع أي تسجيل دخول بحساباته أو باسورد أو كوكيز أو توكن، وممنوع رقم مخمّن.
  وبعدين طلب حاجتين على الشكل:
  • لايف مش كاش: كل طلب بيقرا من يوتيوب في نفس اللحظة؛ اللي فاضل بس نافذة ٨ ثواني
    عشان دوسة مكررة ما تضربش الصفحة مرتين — ولو عدّت الثواني بيرجع يقرا من الشبكة.
  • شكل ثابت: عنوان عريض، سطر الاسم والهاندل، خط فاصل، سطر لكل رقم، خط فاصل، ووقت
    وقراءة تحت — وأرقام كاملة (3,690) مش (3.69K).
  • اليومي: سنابشوت صغير في الستور (تاريخ + مشتركين + مشاهدات + عدد فيديوهات) والفرق عن
    آخر يوم محفوظ؛ أول مرة «أول قراءة» مش صفر. وفرق المشتركين عليه ≈ لأن يوتيوب بيقرّبه.
  • أعلى ٣ بالمشاهدات وأكتر تفاعل: من خلاصة القناة (آخر ١٥) ومكتوب جنبهم إنهم آخر ١٥.
    لو الخلاصة مش مقروءة القسم بيتشال — مفيش ترتيب مخترع.
  • الأرباح: «مش متاح» دايماً (بتطلب تسجيل دخول، وممنوع).
  كمان: أي صفحة مش موجودة / بتحوّل لتسجيل دخول / من غير أرقام => «مش متاح دلوقتي»،
  و«عدل الأرقام في يوتيوب» و«لخص الفيديو ده» مايتخطفوش من مسارهم العادي.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import ytstats  # noqa: E402

FAILS = []


def chk(name, cond, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("   << " + str(extra)[:300]) if not cond and extra else ""))
    if not cond:
        FAILS.append(name)


# ---------------------------------------------------------------- fixtures
ABOUT_OK = '''<html><head><meta property="og:title" content="محمد"></head><body>
"channelId":"UCihJQbstt4094FR2kcEpSGg","canonicalBaseUrl":"/@mohamed_1eg",
"subscriberCountText":"3.69K subscribers","viewCountText":"363,167 views","videoCountText":"67 videos"
</body></html>'''

ABOUT_EXACT = '''<html><head><meta property="og:title" content="محمد"></head><body>
"channelId":"UCihJQbstt4094FR2kcEpSGg","canonicalBaseUrl":"/@mohamed_1eg",
"subscriberCountText":"3.95K subscribers","viewCountText":"431,097 views","videoCountText":"67 videos",
"interactionStatistic":[{"@type":"InteractionCounter","interactionType":{"@type":"FollowAction"},"userInteractionCount":"3950"}]
</body></html>'''

FEED_OK = '''<?xml version="1.0" encoding="UTF-8"?><feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
 xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
<entry><id>yt:video:MJG0SQYWl8k</id><yt:videoId>MJG0SQYWl8k</yt:videoId>
<title>كل خطوة لصلاة الجمعة = أجر سنة صيام وقيام</title>
<published>2026-12-23T10:19:07+00:00</published>
<media:statistics views="1223"/><media:starRating count="91" average="5.00" min="1" max="5"/></entry>
<entry><id>yt:video:2zVt5mkEbwo</id><yt:videoId>2zVt5mkEbwo</yt:videoId>
<title>من ربك؟ &amp; ما دينك؟</title><published>2026-12-22T12:48:30+00:00</published>
<media:statistics views="62826"/><media:starRating count="1042" average="5.00" min="1" max="5"/></entry>
</feed>'''

WATCH_OK = '''<html><head><meta property="og:title" content="فيديو قديم"></head><body>
"viewCount":"4321","publishDate":"2026-12-01T09:00:00-08:00"</body></html>'''


class R:
    def __init__(self, status=200, text="", url="https://example.test/", payload=None):
        self.status_code = status
        self.text = text
        self.url = url
        self._payload = payload

    def json(self):
        if self._payload is not None:
            return self._payload
        raise ValueError("no json")


CALLS = []


def fake_get_factory(pages):
    def fake_get(url, headers=None, timeout=None, allow_redirects=True):
        CALLS.append(url)
        for key, resp in pages.items():
            if key in url:
                return resp
        return R(200, "<html>nothing useful</html>")
    return fake_get


# ---------------------------------------------------------------- 1) intents
def t_intents():
    good = ["أرقام", "أرقامي", "ارقام القناة", "القناة كام", "قناتي كام مشترك", "يوتيوب كام",
            "عدد المشتركين في القناة", "/numbers", "مشتركين القناة كام", "كام مشترك عندي", "عدد المشتركين"]
    for text in good:
        chk(f"intent «{text}» => channel", ytstats.intent(text) == "channel", ytstats.intent(text))

    chk("video link + word => that video",
        ytstats.intent("فيديو https://youtu.be/MJG0SQYWl8k") == ("video", "MJG0SQYWl8k"))
    chk("video link + كام => that video",
        ytstats.intent("الفيديو ده كام https://www.youtube.com/watch?v=MJG0SQYWl8k") == ("video", "MJG0SQYWl8k"))
    chk("shorts link + numbers word",
        ytstats.intent("مشاهدات https://www.youtube.com/shorts/2zVt5mkEbwo") == ("video", "2zVt5mkEbwo"))
    chk("«فيديو» alone asks for the link", ytstats.intent("فيديو") == "video-help")

    for text in ("عدل الأرقام في يوتيوب", "ابعتلي أرقام المشتركين في التقرير", "عايز بحث عن يوتيوب كام سنة",
                 "https://youtu.be/MJG0SQYWl8k", "لخص الفيديو ده https://youtu.be/MJG0SQYWl8k",
                 "حمل الفيديو https://youtu.be/MJG0SQYWl8k", "اعمل بحث عن يوتيوب", ""):
        chk(f"«{text}» is not ours", ytstats.intent(text) is None, ytstats.intent(text))


# ---------------------------------------------------------------- 2) the channel page
def t_channel():
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"youtube.com/@mohamed_1eg/about": R(200, ABOUT_OK)})
    r = ytstats.channel()
    chk("channel ok", r.get("ok") is True, r)
    chk("subscribers: full number + what YouTube shows", (r.get("subs") or {}).get("full") == "3,690"
        and (r.get("subs") or {}).get("shown") == "3.69K" and (r.get("subs") or {}).get("abbr") is True, r.get("subs"))
    chk("total views are exact", (r.get("views") or {}).get("full") == "363,167", r.get("views"))
    chk("video count is exact", (r.get("videos") or {}).get("full") == "67", r.get("videos"))
    chk("channel name", r.get("name") == "محمد", r.get("name"))
    chk("handle without a leading slash", r.get("handle") == "@mohamed_1eg", r.get("handle"))
    chk("channel id from the page", r.get("channel_id") == "UCihJQbstt4094FR2kcEpSGg", r.get("channel_id"))

    # الرقم الدقيق من البيانات المهيكلة (FollowAction) — من غير قوسين
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"youtube.com/@mohamed_1eg/about": R(200, ABOUT_EXACT)})
    ex = ytstats.channel()
    chk("exact subscriber count comes from the structured data",
        ex.get("subs") == {"full": "3,950", "num": 3950, "shown": None, "abbr": False, "exact": True}, ex.get("subs"))
    line = ytstats.channel_reply(ex, None, None).split("\n")[3]
    chk("exact count is shown alone, no brackets", line == "👥 المشتركون · 3,950", line)
    chk("exact count does not carry the rounded text", "3.95K" not in line, line)

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"youtube.com/@ghost/about": R(404, "")})
    r = ytstats.channel("@ghost")
    chk("missing channel => not available", r.get("ok") is False and "subs" not in r, r)

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"youtube.com/@mohamed_1eg/about": R(200, "<html>consent</html>")})
    r = ytstats.channel()
    chk("page without numbers => not available, no zeros", r.get("ok") is False and "subs" not in r, r)

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory(
        {"youtube.com/@mohamed_1eg/about": R(200, "", url="https://consent.youtube.com/x")})
    chk("consent redirect => not available", ytstats.channel().get("ok") is False)


_PAGE_DATA = {"contents": {"twoColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {"content": {"richGridRenderer": {"contents": [
    {"richItemRenderer": {"content": {"videoRenderer": {
        "videoId": "MJG0SQYWl8k", "title": {"runs": [{"text": "صلاة الجمعة"}]},
        "viewCountText": {"simpleText": "1,223 views"}, "publishedTimeText": {"simpleText": "قبل ٣ أسابيع"}}}}},
    {"richItemRenderer": {"content": {"videoRenderer": {
        "videoId": "mCi_JKyTZtQ", "title": {"runs": [{"text": "الخشوع في الصلاة"}]},
        "viewCountText": {"simpleText": "431,097 views"}}}}},
]}}}}]}}}
PAGE_VIDEOS = '<html><script>var ytInitialData = ' + json.dumps(_PAGE_DATA, ensure_ascii=False) + ';</script></html>'


# ---------------------------------------------------------------- 3) the feed
def t_feed():
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(200, FEED_OK)})
    f = ytstats.feed()
    chk("feed ok", f.get("ok") is True, f)
    chk("feed has both videos", len(f.get("items") or []) == 2, f.get("items"))
    it = (f.get("items") or [{}])[0]
    chk("feed exact views", it.get("views") == 1223, it)
    chk("feed title", "صلاة الجمعة" in (it.get("title") or ""), it.get("title"))
    chk("feed exact likes", it.get("likes") == 91, it)

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(200, "<feed></feed>")})
    chk("empty feed => not available", ytstats.feed().get("ok") is False)

    # الخلاصة بترجع 503 من شبكات السيرفرات (حصل مع محمد: زرار الفيديوهات قال «الخلاصة رجعت 503»).
    # صفحة القناة نفسها بتفتح من نفس الشبكة، فبنقرا الفيديوهات منها بدل ما الزرار يقع.
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(503, ""), "/videos": R(200, PAGE_VIDEOS)})
    f = ytstats.feed()
    chk("خلاصة 503 => فيديوهات من صفحة القناة", f.get("ok") is True and f.get("via") == "page", f)
    chk("صفحة القناة: عدد الفيديوهات", len(f.get("items") or []) == 2, f.get("items"))
    it = (f.get("items") or [{}])[0]
    chk("صفحة القناة: مشاهدات الفيديو", it.get("views") == 1223, it)
    chk("صفحة القناة: عنوان الفيديو", "صلاة" in (it.get("title") or ""), it.get("title"))

    # الشكل الجديد للصفحة: lockupViewModel بأرقام مختصرة ("1.1 thousand views")
    lock = {"contents": {"a": [{"lockupViewModel": {
        "contentId": "qVSb1-codyU", "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
        "metadata": {"lockupMetadataViewModel": {"title": {"content": "قصة سيدنا موسى"},
            "metadata": {"contentMetadataViewModel": {"metadataRows": [{"metadataParts": [
                {"text": {"content": "1.1"}, "accessibilityLabel": "1.1 thousand views",
                 "leadingIcon": {"name": "PLAY_ARROW_OUTLINED"}},
                {"text": {"content": "3d ago"}, "accessibilityLabel": "3d ago"}]}]}}}}}}]}}
    lock_page = '<html><script>var ytInitialData = ' + json.dumps(lock, ensure_ascii=False) + ';</script></html>'
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(503, ""), "/videos": R(200, lock_page)})
    f = ytstats.feed()
    it = ((f.get("items") or [{}])[0])
    chk("شكل الصفحة الجديد (lockup) => الفيديو اتقرا", f.get("ok") is True and it.get("id") == "qVSb1-codyU", it)
    chk("عدد مختصر «1.1 thousand» => 1100 ومعلّم إنه مقرّب",
        it.get("views") == 1100 and it.get("abbr") is True and it.get("shown") == "1.1K", it)

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(503, "")})
    bad = ytstats.feed()
    chk("خلاصة 503 والصفحة مفيهاش فيديوهات => رسالة واضحة",
        bad.get("ok") is False and "503" in (bad.get("why") or ""), bad)


# ---------------------------------------------------------------- 4) one video
def t_video():
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(200, FEED_OK)})
    r = ytstats.video("https://youtu.be/MJG0SQYWl8k")
    chk("video from the feed", r.get("ok") is True and r.get("views") == 1223, r)
    chk("video source is the feed", r.get("source") == "feed", r.get("source"))

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"feeds/videos.xml": R(200, FEED_OK),
                                            "youtube.com/watch?v=aaaaaaaaaaa": R(200, WATCH_OK)})
    r = ytstats.video("https://www.youtube.com/watch?v=aaaaaaaaaaa")
    chk("video from the watch page when it is not in the feed", r.get("views") == 4321, r)
    chk("watch page source", r.get("source") == "watch", r.get("source"))

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({
        "oembed": R(200, "", payload={"title": "فيديو قديم", "author_name": "محمد"}),
        "feeds/videos.xml": R(200, FEED_OK),
        "youtube.com/watch?v=aaaaaaaaaaa": R(429, ""),
    })
    r = ytstats.video("https://www.youtube.com/watch?v=aaaaaaaaaaa")
    chk("blocked video still gives the title", r.get("ok") is True and r.get("title") == "فيديو قديم", r)
    chk("blocked video has no invented views", r.get("views") is None, r)

    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"oembed": R(404, ""),
                                            "feeds/videos.xml": R(200, FEED_OK),
                                            "youtube.com/watch?v=aaaaaaaaaaa": R(429, "")})
    chk("nothing readable => not available", ytstats.video("https://youtu.be/aaaaaaaaaaa").get("ok") is False)

    chk("junk target => not available", ytstats.video("https://example.com/x").get("ok") is False)


# ---------------------------------------------------------------- 5) live, not cached
def t_live():
    ytstats._recent.clear()
    CALLS.clear()
    ytstats.requests.get = fake_get_factory({"youtube.com/@mohamed_1eg/about": R(200, ABOUT_OK)})
    ytstats.channel()
    n = len(CALLS)
    ytstats.channel()
    chk("a double tap within 8 seconds does not hit the page twice", len(CALLS) == n, (n, len(CALLS)))

    # عدّت الثواني: لازم يقرا من الشبكة تاني (مفيش كاش ١٠ دقايق)
    key = ("channel", "/@mohamed_1eg")
    with ytstats._recent_l:
        ts, res = ytstats._recent[key]
        ytstats._recent[key] = (ts - (ytstats.DEDUPE + 2), res)
    before = len(CALLS)
    ytstats.channel()
    chk("after the dedupe window it reads from YouTube again", len(CALLS) == before + 1, (before, len(CALLS)))
    chk("dedupe window is small (10 seconds or less)", ytstats.DEDUPE <= 10, ytstats.DEDUPE)


# ---------------------------------------------------------------- 6) the shape he approved
def _ch(ts):
    return {"ok": True, "name": "محمد", "handle": "@mohamed_1eg",
            "subs": {"full": "3,690", "num": 3690, "shown": "3.69K", "abbr": True},
            "views": {"full": "363,167", "num": 363167, "shown": "363,167", "abbr": False},
            "videos": {"full": "67", "num": 67, "shown": "67", "abbr": False}, "read_ts": ts}


def _feed():
    return {"ok": True, "items": [
        {"id": "a", "title": "فيديو أ", "views": 131708, "likes": 8137, "published": None},
        {"id": "b", "title": "فيديو ب", "views": 62826, "likes": 4352, "published": None},
        {"id": "c", "title": "فيديو ج", "views": 35148, "likes": 2163, "published": None},
        {"id": "d", "title": "فيديو د", "views": 100, "likes": 5, "published": None},
    ], "read_ts": 1}


def t_reply():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ts = datetime(2026, 12, 23, 15, 1, tzinfo=ZoneInfo("Africa/Cairo")).timestamp()

    ch = ytstats.channel_reply(_ch(ts), _feed(), {"first": True})
    L = ch.split("\n")
    chk("header is bold", L[0] == "📊 <b>قناتك على يوتيوب</b>", L[0])
    chk("name + handle", L[1] == "👤 محمد — @mohamed_1eg", L[1])
    chk("subscribers: full + YouTube's rounded one",
        "👥 المشتركون · 3,690 (3.69K عند يوتيوب)" in ch, ch)
    chk("views line", "👁 المشاهدات · 363,167" in ch, ch)
    chk("videos line", "🎬 الفيديوهات · 67" in ch, ch)
    chk("today section header", "📈 <b>النهاردة</b>" in ch, ch)
    chk("first read says so instead of zero",
        "أول قراءة" in ch and "· 0" not in ch, ch)
    chk("top 3 by views", "🔥 <b>أعلى ٣ فيديوهات</b>" in ch and "1. فيديو أ — 131,708 مشاهدة" in ch, ch)
    chk("top by views is sorted and capped at 3",
        ch.index("فيديو أ") < ch.index("فيديو ب") < ch.index("فيديو ج") and "فيديو د" not in ch, ch)
    chk("engagement section from likes", "❤️ <b>أكتر تفاعل</b>" in ch and "1. فيديو أ — 8,137 إعجاب" in ch, ch)
    chk("feed sections say they are the last 15", ch.count("من آخر ١٥ فيديو") == 2, ch)
    chk("no earnings section at all", "الأرباح" not in ch, ch)
    chk("time then date at the bottom", L[-1] == "🕒 3:01 م — 23 ديسمبر 2026", L[-1])
    chk("no markdown asterisks", "**" not in ch, ch)
    chk("no triple newline", "\n\n\n" not in ch, repr(ch))

    # مفيش خلاصة => الأقسام بتتشال، مش بتتخترع
    nofeed = ytstats.channel_reply(_ch(ts), {"ok": False}, {"first": True})
    chk("no feed => no top videos section", "أعلى ٣" not in nofeed and "أكتر تفاعل" not in nofeed, nofeed)
    chk("no feed => no invented sections", "أعلى ٣" not in nofeed and "الأرباح" not in nofeed, nofeed)



    # إعجابات أقل من ٣ => القسم يتشال
    short = {"ok": True, "items": [{"id": "a", "title": "أ", "views": 5, "likes": 1, "published": None}]}
    s2 = ytstats.channel_reply(_ch(ts), short, None)
    chk("fewer than 3 videos => engagement section dropped", "أكتر تفاعل" not in s2, s2)
    chk("no store => today section dropped", "النهاردة" not in s2, s2)

    v = ytstats.video_reply({"ok": True, "id": "x", "title": "خطبة الجمعة", "views": 1223,
                             "published": "2026-12-23T10:19:07+00:00", "source": "feed", "read_ts": ts})
    chk("video header", v.split("\n")[0] == "🎬 <b>مشاهدات الفيديو</b>", v)
    chk("video views line", "👁 المشاهدات · 1,223" in v, v)
    chk("video publish line", "📅 النشر · 23 ديسمبر 2026، 12:19 م" in v, v)

    nf = ytstats.channel_reply({"ok": False, "why": "الصفحة رجّعت 429"})
    chk("failed channel says not available", "مش متاح دلوقتي" in nf and "429" in nf, nf)

    esc = ytstats.channel_reply(_ch(ts), {"ok": True, "items": [
        {"id": "a", "title": "أجر & <سنة>", "views": 9, "likes": 1, "published": None},
        {"id": "b", "title": "ب", "views": 8, "likes": 1, "published": None},
        {"id": "c", "title": "ج", "views": 7, "likes": 1, "published": None}]}, None)
    chk("html is escaped in titles", "&amp;" in esc and "&lt;سنة&gt;" in esc, esc)


# ---------------------------------------------------------------- 6b) اليوم مقابل آخر يوم محفوظ
class FakeStore:
    ON = True

    def __init__(self, data=None):
        self.d = data or {}

    def get(self, p, default=None):
        return self.d.get(p, default)

    def put(self, p, data):
        self.d[p] = data
        return True


def t_daily():
    ytstats._recent.clear()
    ch = _ch(0)
    st = FakeStore()
    d1 = ytstats.daily(ch, st)
    chk("first read is marked as first", d1 == {"first": True}, d1)
    chk("first read saves today's snapshot",
        st.d.get(ytstats.SNAP, {}).get("days", [{}])[0].get("views") == 363167, st.d)

    # يوم تاني محفوظ قبل النهاردة => الفرق
    st2 = FakeStore({ytstats.SNAP: {"days": [{"date": "2026-12-20", "subs": 3678, "views": 354737, "videos": 66}]}})
    d2 = ytstats.daily(ch, st2)
    chk("deltas vs the last saved day", d2.get("views") == 363167 - 354737 and d2.get("videos") == 1, d2)
    chk("subs delta is marked approximate (YouTube rounds it)", d2.get("subs_approx") is True, d2)
    chk("the earlier day is kept", any(x.get("date") == "2026-12-20" for x in st2.d[ytstats.SNAP]["days"]), st2.d)

    # نفس اليوم مرتين: المقارنة دايمًا مع اليوم السابق مش مع قراءة قبل شوية
    d3 = ytstats.daily(ch, st2)
    chk("a second read today compares with the earlier day again", d3.get("views") == 363167 - 354737, d3)
    chk("today is stored once", sum(1 for x in st2.d[ytstats.SNAP]["days"] if x["date"] == ytstats._day_key()) == 1, st2.d)

    chk("no store => no daily section", ytstats.daily(ch, None) is None)
    class Off:
        ON = False
    chk("store off => no daily section", ytstats.daily(ch, Off()) is None)

    # إشارة الأرقام
    chk("positive delta has a plus", ytstats._signed(12) == "+12", ytstats._signed(12))
    chk("negative delta keeps the minus", ytstats._signed(-3) == "-3", ytstats._signed(-3))
    chk("zero delta is zero", ytstats._signed(0) == "0", ytstats._signed(0))
    chk("approximate delta is marked", ytstats._signed(12, True).startswith("≈"), ytstats._signed(12, True))


# ---------------------------------------------------------------- 6d) الأقسام التلاتة (الأزرار)
def t_sections():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    ts = datetime(2026, 12, 23, 15, 1, tzinfo=ZoneInfo("Africa/Cairo")).timestamp()
    ch, f = _ch(ts), _feed()

    st = ytstats.section_reply("stats", ch, None, {"first": True})
    chk("stats section header", st.split("\n")[0] == "📊 الإحصائيات", st)
    chk("stats section has the three numbers",
        "👥 المشتركون · 3,690 (3.69K عند يوتيوب)" in st and "👁 المشاهدات · 363,167" in st
        and "🎬 الفيديوهات · 67" in st, st)
    chk("stats section has النهاردة", "📈 <b>النهاردة</b>" in st, st)
    chk("stats section has no videos ranking", "أعلى ٣" not in st and "تفاعل" not in st, st)
    chk("stats section says when the monthly diff will show (not a failure)",
        "الفرق الشهري يظهر بعد شهرين بيانات" in st and "محتاج بيانات" not in st, st)

    v = ytstats.section_reply("videos", None, f, None)
    chk("videos section header", v.split("\n")[0] == "🎬 الفيديوهات", v)
    chk("videos section has the top 3 by views",
        "1. فيديو أ — 131,708 مشاهدة" in v and "فيديو د" not in v, v)
    chk("videos section has the engagement top 3", "1. فيديو أ — 8,137 إعجاب" in v, v)
    chk("videos section has no subscriber numbers", "المشتركون" not in v, v)
    chk("videos section counts the videos over 10k from what it can read",
        "فيديوهات فوق ١٠ آلاف · 3 من 4 (من آخر ١٥ فيديو)" in v, v)

    fo = ytstats.section_reply("followers", ch, None, {"first": False, "subs": 12, "views": 8430,
                                                       "videos": 1, "subs_approx": True})
    chk("followers section header", fo.split("\n")[0] == "👥 المتابعين", fo)
    chk("followers section shows subscribers", "👥 المشتركون · 3,690" in fo, fo)
    chk("followers section shows only the subscriber change",
        "➕ مشتركين · ≈ +12" in fo and "👁 مشاهدات ·" not in fo and "🎬 فيديوهات ·" not in fo, fo)

    # مقارنة الشهر بالشهر
    mon = {"cur": {"subs": 300, "views": 33167}, "prev": {"subs": 500, "views": 30000},
           "cur_label": "1–23 ديسمبر", "prev_label": "نوفمبر", "subs_abbr": True}
    sm = ytstats.section_reply("stats", ch, None, None, mon)
    chk("monthly section header", "📅 <b>الشهر ده مقابل اللي فات</b>" in sm, sm)
    chk("monthly section states the periods", "(1–23 ديسمبر مقابل نوفمبر كامل)" in sm, sm)
    chk("monthly subscribers this vs last vs difference",
        "👥 مشتركين · ≈ +300 (الشهر اللي فات: ≈ +500) · الفرق ≈ -200" in sm, sm)
    chk("monthly views this vs last vs difference",
        "👁 مشاهدات · +33,167 (الشهر اللي فات: +30,000) · الفرق +3,167" in sm, sm)

    bad = ytstats.section_reply("videos", None, {"ok": False, "why": "429"}, None)
    chk("a failed feed says not available in the videos section", "مش متاح دلوقتي" in bad and "429" in bad, bad)
    badch = ytstats.section_reply("stats", {"ok": False, "why": "429"}, None, None)
    chk("a failed channel says not available in the stats section", "مش متاح دلوقتي" in badch, badch)

    for name, txt in (("stats", st), ("videos", v), ("followers", fo)):
        chk(f"{name} section has no earnings line", "الأرباح" not in txt, txt)
        chk(f"{name} section ends with the time", txt.rstrip().split("\n")[-1].startswith("🕒"), txt)


# ---------------------------------------------------------------- 6e) الشهر مقابل الشهر
def t_monthly():
    st = FakeStore({"ytstats/daily.json": {"days": [
        {"date": "2026-10-31", "subs": 2900, "views": 300000, "videos": 60, "subs_abbr": True},
        {"date": "2026-11-01", "subs": 3000, "views": 305000, "videos": 61, "subs_abbr": True},
        {"date": "2026-11-30", "subs": 3400, "views": 330000, "videos": 65, "subs_abbr": True},
        {"date": "2026-12-01", "subs": 3450, "views": 334000, "videos": 65, "subs_abbr": True},
        {"date": "2026-12-23", "subs": 3700, "views": 363167, "videos": 67, "subs_abbr": True},
    ]}})
    m = ytstats.monthly(st)
    # أساس الشهر الحالي = آخر قراءة قبل أول الشهر (30 نوفمبر)، مش قراءة داخل الشهر
    chk("monthly compares the running month with the full previous one",
        m["cur"]["views"] == 363167 - 330000 and m["prev"]["views"] == 330000 - 300000, m)
    chk("monthly subscribers use the same windows",
        m["cur"]["subs"] == 3700 - 3400 and m["prev"]["subs"] == 3400 - 2900, m)
    chk("monthly labels the two periods", m["cur_label"].startswith("1–") and m["prev_label"] == "نوفمبر", m)
    chk("monthly marks rounded subscribers", m["subs_abbr"] is True, m)

    chk("no history => needs two months", ytstats.monthly(FakeStore()) is None)
    one = FakeStore({"ytstats/daily.json": {"days": [
        {"date": "2026-12-01", "subs": 3450, "views": 334000, "videos": 65},
        {"date": "2026-12-23", "subs": 3700, "views": 363167, "videos": 67}]}})
    chk("only this month => needs two months", ytstats.monthly(one) is None)


# ---------------------------------------------------------------- 7) the message flow
def t_flow():
    sent = []
    ytstats._recent.clear()
    ytstats.requests.get = fake_get_factory({"youtube.com/@mohamed_1eg/about": R(200, ABOUT_OK),
                                            "feeds/videos.xml": R(200, FEED_OK)})
    st = FakeStore()
    chk("«أرقام» is handled", ytstats.handle(7, "أرقام", lambda c, t: sent.append(t), st) is True)
    chk("«أرقام» saves today's snapshot", ytstats.SNAP in st.d, st.d)
    chk("«أرقام» sends the channel numbers", "👥 المشتركون · 3,690 (3.69K عند يوتيوب)" in sent[-1], sent[-1])
    chk("«فيديو <لينك>» is handled",
        ytstats.handle(7, "فيديو https://youtu.be/MJG0SQYWl8k", lambda c, t: sent.append(t)) is True)
    chk("«فيديو <لينك>» sends the video numbers", "👁 المشاهدات · 1,223" in sent[-1], sent[-1])
    chk("«فيديو» alone asks for the link",
        ytstats.handle(7, "فيديو", lambda c, t: sent.append(t)) is True and "لينك" in sent[-1], sent[-1])
    chk("a normal request is not claimed",
        ytstats.handle(7, "عدل الأرقام في يوتيوب", lambda c, t: sent.append(t)) is False)


def main():
    for fn in (t_intents, t_channel, t_feed, t_video, t_live, t_reply, t_daily, t_monthly, t_sections, t_flow):
        print("\n--- " + fn.__name__)
        fn()
    print("\n%d failure(s)" % len(FAILS))
    if FAILS:
        print("FAILED: " + ", ".join(FAILS))
        sys.exit(1)
    print("ALL PASS")


if __name__ == "__main__":
    main()
