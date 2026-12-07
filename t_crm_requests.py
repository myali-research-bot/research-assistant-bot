# -*- coding: utf-8 -*-
"""An open request must close when the job it belongs to ends, whichever name the two sides use.

The request is opened with the function name ("job") and closed with the history kind ("research"). These
tests hold the customer file to closing it on success and on failure, and to never recording one delivery twice.
"""
import os, sys, json, time
os.environ["TELEGRAM_TOKEN"] = "123:abc"; os.environ["OWNER_ID"] = "100000001"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot, crm, llm
llm.ask = lambda *a, **k: ""

FAIL, N = [], [0]
def ok(c, n, x=""):
    N[0] += 1
    print(("PASS  " if c else "FAIL  ") + n + (("  <- " + str(x)[:300]) if x and not c else ""))
    if not c: FAIL.append(n)

class Fake:
    ON = True
    def __init__(s): s.f = {}
    def create(s, p, d):
        if p in s.f: return "exists"
        s.f[p] = json.dumps(d); return True
    def get(s, p, default=None): return json.loads(s.f[p]) if p in s.f else default
    def get_checked(s, p): return (True, json.loads(s.f[p]) if p in s.f else None)
    def get_text(s, p): return s.f.get(p, "")
    def put(s, p, d): s.f[p] = json.dumps(d); return True
    def delete(s, p): s.f.pop(p, None); return True
    def listdir(s, prefix):
        out = []
        for k in sorted(s.f):
            if k.startswith(prefix + "/") and k.count("/") == prefix.count("/") + 1:
                try: out.append(json.loads(s.f[k]))
                except Exception: pass
        return out

F = Fake()
crm.store = F
bot.store = F
TG = 100000777
F.put("users.json", {str(TG): {"name": "طالب", "ts": time.time()}})

rec = crm.ensure(TG)
ok(bool(rec) and rec.get("cid"), "the customer record exists", rec)
CID = rec["cid"] if rec else None

def acts():
    return crm._acts(CID)

def open_requests():
    return [x for x in acts() if x.get("state") == "requested"]

# ---------------------------------------------------------------- the defect, reproduced
crm.requested(TG, "job", "بحث عن التعلم النشط")
ok(len(open_requests()) == 1, "a research job opens one request", acts())
crm.done(TG, "research", "أثر التعلم النشط")
ok(len(open_requests()) == 0, "the history kind closes the request the function name opened", acts())

# ---------------------------------------------------------------- job_end closes on success too
crm.requested(TG, "job", "بحث تاني")
crm.job_end(TG, True)
ok(len(open_requests()) == 0, "a successful job end closes its own request", acts())

crm.requested(TG, "job", "بحث تالت")
crm.job_end(TG, False)
ok(len(open_requests()) == 0, "a failed job end closes it as well", acts())
ok(any(x.get("state") == "failed" for x in acts()), "and it is recorded as failed, not as done", acts()[-2:])

# ---------------------------------------------------------------- one delivery is recorded once
before = len([x for x in acts() if x.get("state") == "done"])
crm.requested(TG, "job", "بحث رابع")
crm.done(TG, "research", "عنوان")
crm.job_end(TG, True)
after = len([x for x in acts() if x.get("state") == "done"])
ok(after - before == 1, "a delivery closed from two places is counted once", (before, after))

# ---------------------------------------------------------------- the real path: hist_commit closes it
crm.requested(TG, "job", "بحث خامس")
saved = bot.hist_commit(TG, "research", "عنوان البحث", "نص النتيجة")
ok(saved is True, "hist_commit saved the delivery", saved)
ok(len(open_requests()) == 0, "the real delivery path closes the open request", acts()[-2:])

# ---------------------------------------------------------------- other kinds are untouched
crm.requested(TG, "translate", "ملف")
ok(len(open_requests()) == 1, "a different kind still opens its own request", acts()[-1:])
crm.done(TG, "research", "عنوان تاني")
ok(len(open_requests()) == 1, "closing a research job does not close an unrelated translation", acts()[-2:])
crm.done(TG, "translate", "الملف")
ok(len(open_requests()) == 0, "the translation closes with its own kind", acts()[-2:])

print()
print("checks: %d, failed: %d" % (N[0], len(FAIL)))
if __name__ == "__main__":
    sys.exit(1 if FAIL else 0)
