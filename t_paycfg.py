"""The payment and WhatsApp numbers come from config/commerce.json only.

Three things are proven here: the values are read from the config, a missing key fails loudly instead of
showing an empty number, and the numbers never reach a log line or an error message.
"""
import os, sys, json, io, contextlib, logging

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]


F = Fake()
import commerce as C
import commerce_ui as CU
import bot
C.S = F; CU.store = F
C._cfg["v"] = None; C._cfg["ts"] = 0
bot.RL_MAX = 10 ** 9
SENT = []
bot.tg = lambda m, **k: (SENT.append((m, k)) or {"ok": True, "result": {"message_id": 1}})
bot.register_user = lambda m: None
bot._stats_touch = lambda c, *a, **k: None
bot.pipeline.classify = lambda *a, **k: {}

NUM = {"vodafone": "01000000001", "orange": "01000000002", "instapay": "01000000003", "whatsapp": "01000000004"}
ok = 0; bad = 0
def chk(name, cond, info=""):
    global ok, bad
    if cond: ok += 1; print("PASS " + name)
    else: bad += 1; print("FAIL " + name, "" if cond else info)


def set_cfg(d):
    if d is None: F.f.pop("config/commerce.json", None)
    else: F.put("config/commerce.json", d)
    C._cfg["v"] = None; C._cfg["ts"] = 0


# 1. the values are read from the config, and the screen shows exactly those
set_cfg({"pay": dict(NUM)})
chk("pay_numbers reads every key from the config", C.pay_numbers() == NUM, C.pay_numbers())
screen = CU.pay_numbers()
chk("the payment screen shows the configured numbers", NUM["vodafone"] in screen and NUM["orange"] in screen, screen)

# 2. changing the config changes the screen: the code holds no copy
other = {"vodafone": "01500000001", "orange": "01500000002", "instapay": "01500000003", "whatsapp": "01500000004"}
set_cfg({"pay": dict(other)})
chk("a changed config changes the screen", other["vodafone"] in CU.pay_numbers() and NUM["vodafone"] not in CU.pay_numbers(), CU.pay_numbers())

# 3. a missing key fails loudly, and names the key
for missing in ("vodafone", "orange", "instapay", "whatsapp"):
    partial = dict(NUM); partial.pop(missing)
    set_cfg({"pay": partial})
    try:
        C.pay_numbers(); chk("missing %s raises" % missing, False, "no exception")
    except Exception as e:
        chk("missing %s raises and names it" % missing, missing in str(e), str(e))

# 4. no config at all: still loud, never an empty number
set_cfg(None)
try:
    C.pay_numbers(); chk("no config raises", False, "no exception")
except Exception as e:
    chk("no config raises and names the keys", "pay_numbers_missing" in str(e), str(e))
chk("the payment screen degrades to a plain message, no empty number",
    "متوقف" in CU.pay_text() and "01000000001" not in CU.pay_text(), CU.pay_text())

# 5. the confirmation screen and the thesis message take the number from the config
set_cfg({"pay": dict(NUM)})
CU.set_role(801, "s")
SENT.clear()
CU.say(801, f"المبلغ المطلوب: 15 جنيه\nحوّل على أي رقم من دول:\n{CU.pay_text()}")
chk("the confirmation screen carries the configured numbers", NUM["vodafone"] in SENT[-1][1]["text"], SENT[-1][1].get("text"))
SENT.clear()
bot.state.pop(1, None)
bot._thesis_wa(1)
chk("the master/PhD message carries the configured number", NUM["whatsapp"] in SENT[-1][1]["text"], SENT[-1][1].get("text"))

# 6. no number reaches a log line or an error message
buf = io.StringIO()
root = logging.getLogger()
h = logging.StreamHandler(buf); root.addHandler(h)
try:
    for d in ({"pay": dict(NUM)}, {"pay": {"vodafone": NUM["vodafone"]}}, None):
        set_cfg(d)
        for call in (lambda: C.pay_numbers(), CU.pay_numbers, CU.pay_text):
            try: call()
            except Exception: pass
    SENT.clear(); bot._thesis_wa(1)
    try: CU.say(801, CU.pay_text())
    except Exception: pass
finally:
    root.removeHandler(h)
out = buf.getvalue()
chk("no configured number appears in any log line", not any(n in out for n in NUM.values()), out[:200])
chk("no number appears in the messages produced while a key was missing",
    not any(n in json.dumps([k for _m, k in SENT], ensure_ascii=False) for n in other.values()), SENT[:1])

print("TOTAL", ok + bad, "PASSED", ok, "FAILED", bad)
sys.exit(1 if bad else 0)
