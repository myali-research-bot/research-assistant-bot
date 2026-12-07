# -*- coding: utf-8 -*-
"""One identity for every screen the customer sees.

Telegram gives a bot no control over the colours or the font inside a message. What it does have is a photo (the
banner), the shape of the text, emoji, and the order of the inline buttons. So the identity here is built from
exactly those four things: one banner, one emoji per meaning, one fixed header/divider shape, and one template per
kind of message. Nothing in this module promises a rendering Telegram cannot do, and nothing in it sends anything:
bot.py owns the sending.

The two rules the customer asked for and this module enforces:
  * an order shows one of six states and nothing else, and "متعذر" never appears without its reason;
  * a percentage appears only where the work reports real, countable parts. No bar is ever moved by the clock.
"""

import os

BRAND = "منصة الخدمات الطلابية"
TAGLINE = "جودة ودقة واحترافية"
FOOTER = "منصة الخدمات الطلابية • شريكك في النجاح"

# The banner that carries the identity. It is the top strip of the mockup the customer sent, cropped and shipped in
# the repo so the bot never depends on an outside link to look like itself.
BANNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "banner.jpg")

# One emoji per meaning. It is written once here and reused everywhere, so the same thing never gets two icons.
E = {
    "brand": "🎓", "ok": "✅", "fail": "❌", "wait": "⏳", "run": "▶️", "done": "📦", "info": "ℹ️",
    "back": "🔙", "home": "🏠", "money": "💰", "orders": "📦", "help": "ℹ️", "support": "🎧",
    "account": "👤", "more": "🗂", "review": "🔎", "received": "📥", "offers": "🎁", "price": "💲",
}

DIV = "━" * 16


def esc(value):
    """Escape anything a customer typed (a name, a subject, a file name) before it goes into an HTML message."""
    return (str(value if value is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def head(title, sub=None):
    """The one header shape: the screen's name, a rule under it, then an optional line."""
    out = "%s\n%s" % (title, DIV)
    if sub:
        out += "\n" + sub
    return out


def sep():
    return DIV


def _join(headline, detail, nxt):
    parts = [headline]
    if detail:
        parts.append(str(detail))
    if nxt:
        parts.append(str(nxt))
    return "\n\n".join(parts)


# One template per kind of message: icon + what happened / the detail / what happens next. Every screen that reports
# an outcome goes through one of these, so success, failure, waiting and delivery always read the same way.
def ok(headline, detail=None, nxt=None):
    return _join("%s %s" % (E["ok"], headline), detail, nxt)


def fail(headline, detail=None, nxt=None):
    return _join("%s %s" % (E["fail"], headline), detail, nxt)


def wait(headline, detail=None, nxt=None):
    return _join("%s %s" % (E["wait"], headline), detail, nxt)


def run(headline, detail=None, nxt=None):
    return _join("%s %s" % (E["run"], headline), detail, nxt)


def done(headline, detail=None, nxt=None):
    return _join("%s %s" % (E["done"], headline), detail, nxt)


def info(headline, detail=None, nxt=None):
    return _join("%s %s" % (E["info"], headline), detail, nxt)


# ---------------------------------------------------------------- order states
# The six states a customer is allowed to see. Nothing else is shown to them, and no state is invented to fill a gap.
STATES = [
    ("received", "تم الاستلام"),
    ("waiting", "في انتظار المعالجة"),
    ("running", "جاري التنفيذ"),
    ("review", "جاري المراجعة"),
    ("done", "مكتمل"),
    ("failed", "متعذر"),
]
ICON = {"received": "📥", "waiting": "⏳", "running": "▶️", "review": "🔎", "done": "✅", "failed": "❌"}
LABEL = dict(STATES)
ORDER = [k for k, _t in STATES]


def state(key, reason=None):
    """One line for one order state. 'متعذر' is never shown without its reason: a failed order that does not say why
    leaves the customer exactly where the queue number did."""
    k = key if key in ICON else "waiting"
    line = "%s %s" % (ICON[k], LABEL[k])
    if k == "failed":
        why = str(reason or "").strip() or "مش واضح عندي، وهابلغك بيه أول ما أعرفه"
        line += " — السبب: " + why
    return line


def order_card(key, label, reason=None, nxt=None, extra=None):
    """The card every order update uses: which order, where it stands, and what happens next."""
    lines = ["%s %s" % (E["orders"], label), state(key, reason)]
    if extra:
        lines.append(str(extra))
    if nxt:
        lines.append(str(nxt))
    return "\n".join(lines)


def grid(items, per_row=2):
    """Two buttons per row, in the order given: the shape of the mockup, and the shape of every screen here."""
    items = list(items or [])
    out = []
    for i in range(0, len(items), per_row):
        out.append([tuple(x) for x in items[i:i + per_row]])
    return out
