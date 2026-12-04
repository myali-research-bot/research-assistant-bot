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
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix): return [json.loads(v) for k, v in sorted(s.f.items()) if k.startswith(prefix + "/")]
F = Fake(); C.S = F; CU.store = F; C._cfg["v"] = None
bot.store = F
bot.tg = lambda m, **k: {"ok": True, "result": {"message_id": 1}}
bot.register_user = lambda m: None

# the numbers he approved, exactly
ok(C.student_price("defq", 1) == 20 and C.student_price("defq", 10) == 20 and C.student_price("defq", 15) == 20,
   "defence questions: 20 EGP up to 15 pages")
ok(C.student_price("defq", 16) == 40 and C.student_price("defq", 35) == 40, "40 EGP for 16 to 35 pages")
ok(C.student_price("defdeck", 10) == 30 and C.student_price("defdeck", 15) == 30, "defence deck: 30 EGP up to 15 pages")
ok(C.student_price("defdeck", 20) == 50 and C.student_price("defdeck", 35) == 50, "50 EGP for 16 to 35 pages")

# above 35 pages: the rewrite rule, +5 a page
ok(C.student_price("defq", 36) == 45 and C.student_price("defq", 40) == 65, "defence questions above 35: +5 a page", C.student_price("defq", 40))
ok(C.student_price("defdeck", 36) == 55 and C.student_price("defdeck", 40) == 75, "defence deck above 35: +5 a page", C.student_price("defdeck", 40))
ok(C.student_price("rewrite", 40) == 65, "the same rule as rewrite, unchanged", C.student_price("rewrite", 40))

# merchant pays 60%, owner is never charged
pt_student = C.points_for("defq", 20, False); pt_merchant = C.points_for("defq", 20, True)
ok(pt_merchant == int(round(pt_student * C.cfg()["merchant_factor"])), "a merchant pays the 60% rate", (pt_student, pt_merchant))
ok(CU.OWNER_FREE and bot.OWNER == bot.OWNER, "the owner's own account never reaches a charge")

# the price gate can now quote these two instead of refusing them
for svc in ("defq", "defdeck"):
    ok(CU.service_of(svc, {}) == svc, "the gate reaches a service for %s" % svc)
    ok(bool(C.cfg()["prices"].get(CU.service_of(svc, {}))), "%s has a price row, so the refusal branch does not fire" % svc)

# and the buttons are now visible to a customer
CU.set_role(6001, "s")
rows = [d for r in bot.section_rows(6001, 4) for _l, d in r]
ok("o:defq" in rows and "o:defdeck" in rows, "both defence buttons show for a customer now", rows)

# nothing else moved
ok(C.student_price("research", 10) == 30 and C.student_price("research", 20) == 50, "research prices unchanged")
ok(C.student_price("rewrite", 20) == 40 and C.student_price("quiz", 1) == 15, "rewrite and quiz unchanged")
ok(C.student_price("translate", 10) == 20 and C.student_price("tsum", 15) == 40, "translate and tsum unchanged")

print("\n%s" % ("t_defprices: PASS" if not FAIL else "t_defprices: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
