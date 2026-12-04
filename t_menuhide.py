import os, sys, json
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, commerce as C, commerce_ui as CU

FAIL = []
def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond: FAIL.append(name)

class Fake:
    ON = True
    def __init__(s): s.f = {}; s.raise_for = set()
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None):
        if p in s.raise_for: raise RuntimeError("store read failed")
        return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]
F = Fake(); C.S = F; CU.store = F; C._cfg["v"] = None
bot.store = F
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.register_user = lambda m: None
CU.set_role(5001, "s")
CUSTOMER, OWNER = 5001, bot.OWNER

def set_prices(d):
    """The live price table is read from the store; the test sets it to whatever state it needs."""
    F.put("config/commerce.json", {"prices": d}); C._cfg["v"] = None

def buttons(cid, section):
    rows = bot.section_rows(cid, section)
    return [d for r in rows for _lab, d in r]

# 1. a customer is not offered a paid service that has no price: it would only end in a refusal
set_prices({"defq": [], "defdeck": []})   # the state before he sets a price row
s4 = buttons(CUSTOMER, 4)
ok("o:defq" not in s4 and "o:defdeck" not in s4, "the two unpriced defence buttons are hidden from a customer", s4)
ok("o:pptx" in s4 and "o:quiz" in s4 and "o:cv" in s4, "the priced buttons beside them stay", s4)

# 2. the owner still sees them, so he can test
s4o = buttons(OWNER, 4)
ok("o:defq" in s4o and "o:defdeck" in s4o, "the owner still sees both", s4o)

# 3. once a price row exists the button appears for the customer, and only that one
set_prices({"defq": [[1, 25]], "defdeck": []})
s4b = buttons(CUSTOMER, 4)
ok("o:defq" in s4b and "o:defdeck" not in s4b, "a priced service shows, an unpriced one stays hidden", s4b)
ok(CU.service_of("defq", {}) == "defq", "the price gate can now reach a price for it")

# 4. nothing that works today disappears
for sec, must in ((2, ["o:trans", "o:rewrite", "o:sum", "o:grammar"]), (3, ["o:convert", "o:format", "o:cite", "o:sim"]),
                  (5, ["o:transcribe", "o:history"]), (6, ["cm:home", "cm:prices", "m:help", "m:report"])):
    got = buttons(CUSTOMER, sec)
    ok(all(m in got for m in must), "section %d keeps its buttons" % sec, got)

# 5. an unreadable price table falls back to the built-in prices: the working services keep their buttons,
#    and an unpriced one stays hidden (the conservative direction: nobody is offered a service that would refuse)
set_prices({"defq": [], "defdeck": []})
F.raise_for.add("config/commerce.json"); C._cfg["v"] = None
s4c = buttons(CUSTOMER, 4)
ok("o:pptx" in s4c and "o:quiz" in s4c and "o:cv" in s4c, "a price table that cannot be read keeps the priced services", s4c)
ok("o:defq" in s4c and "o:defdeck" in s4c, "and the defence buttons stay too, because the built-in table prices them", s4c)
F.raise_for.clear(); C._cfg["v"] = None

print("\n%s" % ("t_menuhide: PASS" if not FAIL else "t_menuhide: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
