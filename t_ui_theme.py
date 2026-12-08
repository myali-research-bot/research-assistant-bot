# -*- coding: utf-8 -*-
"""The identity suite: one shape per kind of message, six order states and nothing else, no queue numbers anywhere the
customer can see, and a banner that can fail without taking the screen down.

These are the promises the redesign made. Each check fails when the promise stops being true, not when a word changes.
"""
import os, sys, json, tempfile

os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
os.environ["DEB_WIN"]="0"   # the button debounce has its own suite; these suites drive many buttons in a row
os.environ["NO_SELF_UPDATE"] = "1"; os.environ["STORE_LOCAL_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, (os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if os.path.basename(os.path.dirname(os.path.abspath(__file__))) == 'testdata' else os.path.dirname(os.path.abspath(__file__))))
import bot, ui_theme as UI

bot.RL_MAX = 10 ** 9   # these suites press many buttons as one user; the limiter has its own suite

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

OUT = []
def tg(m, **k):
    OUT.append((m, k)); return {"ok": True, "result": {"message_id": len(OUT)}}
bot.tg = tg
bot._state_save = lambda c: None
bot._state_load = lambda c: None
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
BANNERS = []
bot.send_banner = lambda cid, caption="": (BANNERS.append(cid), False)[1]   # offline: never upload a photo here

def rows_of(cid):
    for m, k in reversed(OUT):
        if str(k.get("chat_id")) == str(cid) and k.get("reply_markup"):
            try: return json.loads(k["reply_markup"])["inline_keyboard"]
            except Exception: return []
    return []

def btns(cid): return [(b["text"], b["callback_data"]) for r in rows_of(cid) for b in r]
def last_text(cid):
    for m, k in reversed(OUT):
        if str(k.get("chat_id")) == str(cid) and m in ("sendMessage", "editMessageText"):
            return k.get("text", ""), k.get("parse_mode")
    return "", None
def cb(cid, d): bot.on_callback({"id": "x", "message": {"chat": {"id": cid}, "message_id": 1}, "data": d})

# 1) the six states, and only the six
chk("exactly the six order states the customer asked for", [t for _k, t in UI.STATES] == [
    "تم الاستلام", "في انتظار المعالجة", "جاري التنفيذ", "جاري المراجعة", "مكتمل", "متعذر"], UI.STATES)
chk("every state has its own icon", len({UI.ICON[k] for k, _t in UI.STATES}) == 6)
chk("an unknown state never invents a new one", UI.state("something-else") == UI.state("waiting"))

# 2) «متعذر» never shows without a reason
chk("failed state carries the given reason", "السبب: الملف مش مقروء" in UI.state("failed", "الملف مش مقروء"))
chk("failed state still says something honest with no reason", "السبب:" in UI.state("failed", None) and UI.state("failed", "  ").count("السبب:") == 1)
chk("other states never carry a reason", "السبب" not in UI.state("running", "x"))

# 3) one template per kind, and they are distinguishable
kinds = {"ok": UI.ok, "fail": UI.fail, "wait": UI.wait, "run": UI.run, "done": UI.done, "info": UI.info}
chk("every kind of message has its own first icon", len({f("عنوان")[0] for f in kinds.values()}) == 6)
chk("a template keeps its three parts in order", UI.ok("عنوان", "تفصيل", "الخطوة الجاية") == "✅ عنوان\n\nتفصيل\n\nالخطوة الجاية")
chk("a template drops the parts it was not given", UI.fail("عنوان") == "❌ عنوان")

# 4) names and subjects are escaped before they go into an HTML message
chk("html is escaped", UI.esc('<b>a&b</b>') == "&lt;b&gt;a&amp;b&lt;/b&gt;")
chk("None is empty, not the word None", UI.esc(None) == "")

# 5) two buttons per row, in the order given
g = UI.grid([("a", "1"), ("b", "2"), ("c", "3")])
chk("grid pairs buttons two per row", g == [[("a", "1"), ("b", "2")], [("c", "3")]], g)

# 6) the main menu: two columns, a services block, an account block, and no queue words
U = 42
OUT.clear(); bot.menu(U)
text0, pm = last_text(U)
chk("the menu is sent as HTML so the brand can be bold", pm == "HTML", pm)
chk("the menu carries the brand", UI.BRAND in text0, text0)
grid = rows_of(U)
chk("the services block is two buttons per row", all(len(r) == 2 for r in grid[:5]), grid[:5])
chk("no queue word on the front page", not any(w in text0 for w in ("طابور", "رقم الطلب")))
front = [d for _t, d in btns(U)]
chk("the account block comes after the services block", front.index("cm:bal") > front.index("t:research"), front)
chk("the block divider is a text line, not a dead button", "m:noop" not in front and "حسابك ومحفظتك" in text0, (front, text0[-90:]))
chk("the account block ends the menu", front[-7:] == ["cm:bal", "o:orders", "cm:prices", "cm:invite", "cm:home", "m:report", "m:help"], front[-7:])
chk("every old destination is one tap from «كل الخدمات»", "m:all" in front)
chk("owner-only stats is not on a customer's menu", "m:stats" not in front)

# 7) «رجوع» from an HTML screen keeps the HTML (no tags shown as text)
OUT.clear(); cb(U, "m:thesis")
chk("a sub-screen opens with a back and a home button", {"m:back", "m:menu"} <= {d for _t, d in btns(U)}, btns(U))
OUT.clear(); cb(U, "m:back")
t_back, pm_back = last_text(U)
chk("back re-renders the previous screen as HTML", pm_back == "HTML" and UI.BRAND in t_back, (pm_back, t_back[:80]))

# 8) the label that separates the blocks does nothing at all
OUT.clear(); cb(U, "m:noop")
chk("the divider label is not an action", not [m for m, _k in OUT if m in ("sendMessage", "editMessageText")], OUT)

# 9) the banner can fail and the screen still arrives
OUT.clear(); bot.send_banner = lambda cid, caption="": False
bot.menu(U)
chk("a banner that cannot be sent never blocks the menu", any(m == "sendMessage" for m, k in OUT if k.get("text")), OUT)

# 10) the banner is sent once per chat, not on every tap
SENT = []
def _banner_ok(cid, caption=""):
    SENT.append(cid); return True
bot.send_banner = _banner_ok
SENT.clear(); bot.menu(7); bot.menu(7)
chk("the banner is a one-time top, not a message on every tap", SENT == [7], SENT)

# 11) a queued order shows a state, never a position number
bot.BUILDERS["fake"] = lambda cid, spec: None
bot.CU.gate = lambda cid, fn, spec, label: False   # the payment gate has its own suites; here the queue is the subject
bot.active[8] = {}
OUT.clear()
bot.start_or_queue(8, "fake", {"tag": "t"}, "تلخيص ملف: محاضرة 3.pdf")
t_q, _pm = last_text(8)
chk("a queued order opens with its state", "تم الاستلام" in t_q, t_q)
chk("a queued order carries no queue number", "رقم" not in t_q and "طابور" not in t_q, t_q)
chk("a queued order can be cancelled and can be found later", any(d.startswith("qcx:") for _t, d in btns(8)) and "o:orders" in {d for _t, d in btns(8)}, btns(8))
OUT.clear(); cb(8, "qlist")
t_l, _pm = last_text(8)
chk("the waiting list is states, not numbers", "في انتظار المعالجة" in t_l and "1." not in t_l and "طابور" not in t_l, t_l)
bot.QUEUE.pop(8, None); bot.active.pop(8, None)

# 12) inside one screen, no two buttons carry the same icon: one icon per meaning, and no bare label anywhere
import unicodedata, collections
def _icon(lab):
    ch = lab.strip()[:1]
    return ch if ch and (unicodedata.category(ch) in ("So", "Sk", "Sm") or ord(ch) > 0x2100) else "(none)"
SCREENS = [("front", lambda: bot.menu(42)), ("all", lambda: cb(42, "m:all")),
           ("thesis", lambda: cb(42, "m:thesis")), ("ocr", lambda: cb(42, "m:ocr"))]
SCREENS += [("sec%d" % i, (lambda i=i: cb(42, "sec:%d" % i))) for i in range(1, 7)]
for name, go in SCREENS:
    OUT.clear(); go()
    ic = [_icon(t) for t, _d in btns(42)]
    dups = [k for k, c in collections.Counter(ic).items() if c > 1]
    chk("no two buttons on one screen share an icon (%s)" % name, not dups, (dups, btns(42)))
    chk("every button carries an icon in its own label (%s)" % name, "(none)" not in ic, btns(42))

print("ALL", n, "PASS")
