# -*- coding: utf-8 -*-
"""Test: a payment can be credited once, a receipt cannot carry two payments, and a hold cannot overdraw.

No network, no real users, no real transfers: a fake store stands in for the private GitHub store, exactly as the
existing QA tests do.
"""
import io, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
os.environ.setdefault("OWNER_ID", "1")
import commerce as C
import commerce_ui as CU

FAILS = []
CHECKS = [0]
def check(ok, msg):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)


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


class Bot:
    OWNER = 1
    def __init__(s, files=None):
        s.files = files or {}
        s.state = {}; s.said = []
    def download(s, fid): return s.files.get(fid, b"")
    def send(s, cid, text): s.said.append((cid, text)); return True


missing = [n for n in ("_shot_guard", "_receipt_amount", "_claim_started") if not hasattr(CU, n)]
check(not missing, "the payment hardening helpers exist%s" % ((" (missing: %s)" % ", ".join(missing)) if missing else ""))
if missing:
    print()
    print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
    sys.exit(1)

F = Fake()
C.S = F
CU.store = F
C._cfg["v"] = None
CU.B = Bot()

# ---------------------------------------------------------------- a hold cannot overdraw, even with two writers at once
def overdraw():
    acct = "acc-over"
    C.append(acct, "topup", 100, key="seed1", pack="B", exp=None, ref="seed1", egp=100)
    C.append(acct, "hold", 80, key="hold-other", job="other")     # the other writer's hold, already in the ledger
    real_balance = C.balance
    calls = {"n": 0}
    def stale(a, now=None):
        calls["n"] += 1
        if calls["n"] == 1: return 100        # the stale read both writers saw before either wrote
        return real_balance(a, now)
    C.balance = stale
    try:
        try:
            C.hold(acct, "j2", 80)            # does not fit: must be refused, not silently taken
            refused = False
        except C.Refused:
            refused = True
        avail = C.compute(C.entries(acct))["available"]
    finally:
        C.balance = real_balance
    ents = C.entries(acct)
    open_holds = C.compute(ents)["open_holds"]
    given_back = any(x["type"] == "release" for x in ents)
    return (refused and given_back and ("e-hold-other" in open_holds or any(h.get("job") == "other" for h in open_holds.values())),
            "refused=%r given_back=%r other_hold_kept=%r available=%r" % (refused, given_back, ("e-hold-other" in open_holds or any(h.get("job") == "other" for h in open_holds.values())), avail))

ok, why = overdraw()
check(ok, "two writers at once: the second hold is refused and nothing goes negative (%s)" % why)

# ---------------------------------------------------------------- the same receipt cannot pay twice
PNG = None
def receipt_png(text):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (900, 260), "white"); d = ImageDraw.Draw(im)
    f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 40) if os.path.exists("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf") else ImageFont.load_default()
    d.text((40, 60), text, fill="black", font=f)
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()

IMG = receipt_png("Vodafone Cash transfer 150 EGP 2026-12-05")
CU.B = Bot({"f1": IMG, "f2": IMG, "f3": receipt_png("InstaPay transfer 40 EGP")})
g1, i1 = CU._shot_guard({"photo": [{"file_id": "f1"}]}, "p1-100", 500)
check(g1 == "ok" and i1.get("hash"), "first receipt accepted and fingerprinted")
g2, i2 = CU._shot_guard({"photo": [{"file_id": "f2"}]}, "p2-200", 501)
check(g2 == "dup" and i2.get("P") == "p1-100", "the same image sent again is caught as a duplicate")
g3, _ = CU._shot_guard({"photo": [{"file_id": "f3"}]}, "p3-300", 502)
check(g3 == "ok", "a different receipt is accepted")
g4, _ = CU._shot_guard({"photo": [{"file_id": "nope"}]}, "p4-400", 503)
check(g4 == "unknown", "an image that cannot be read is not claimed as verified")

# ---------------------------------------------------------------- the amount printed on the receipt is read, never guessed
amt = CU._receipt_amount(IMG)
check(amt == 150, "receipt amount read by the OCR engine (%r)" % (amt,))
check(CU._receipt_amount(b"") is None, "no image: no amount invented")

# ---------------------------------------------------------------- a paid job starts once, across a restart
check(CU._claim_started("p9-900", 700) is True, "first approval claims the start")
check(CU._claim_started("p9-900", 700) is False, "second approval cannot start the same paid job again")
check(not hasattr(CU, "_PAID_STARTED"), "no in-memory claim state: the claim lives in the store only")
check(CU._claim_started("p9-900", 700) is False, "a third approval still cannot start the same paid job again")

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
