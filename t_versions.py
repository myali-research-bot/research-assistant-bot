import os, sys, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "test-token")
os.environ.setdefault("OWNER_ID", "1")
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


import bot
MEM = {}
bot.store = types.SimpleNamespace(ON=True, get=lambda p, d=None: MEM.get(p, d),
                                  put=lambda p, d: (MEM.__setitem__(p, d) or True),
                                  get_checked=lambda p: (True, MEM.get(p)))
bot._HOUT = {}
SENT, ASKED, DOCS = [], [], []
bot.send = lambda cid, txt="", **k: SENT.append(txt)
bot.ask = lambda cid, txt, rows=None, **k: ASKED.append((txt, rows))
bot.tg = lambda m, **k: (DOCS.append((m, k)) or {"ok": True})
CID = 42


def commit(kind, title, fid):
    bot._HOUT[CID] = [{"fid": fid, "cap": ""}]
    return bot.hist_commit(CID, kind, title, "نص النتيجة")


def items():
    return bot._hist_items(CID)


# 1. a re-run of the same document becomes version 2 of the same document, not a new job
commit("research", "أثر الذكاء الاصطناعي على التعليم", "F1")
commit("research", "أثر الذكاء الاصطناعي على التعليم", "F2")
it = items()
ok(len(it) == 2 and it[0]["doc"] == it[1]["doc"] and it[0]["ver"] == 1 and it[1]["ver"] == 2,
   "a re-run is version 2 of the same document", [(x["ver"], x["doc"][:20]) for x in it])

# 2. a different subject is a different document
commit("research", "موضوع آخر تماما", "F3")
ok(len({x["doc"] for x in items()}) == 2, "a different subject is a different document")

# 3. an explicit version in the title still lands on the same document
commit("research", "أثر الذكاء الاصطناعي على التعليم (إصدار 2)", "F4")
same = [x for x in items() if x["doc"] == items()[0]["doc"]]
ok([x["ver"] for x in same] == [2, 3], "a title carrying its own version number still lands on the same document", [x["ver"] for x in same])

# 4. unrelated work never pushes out the newest version of a document
MEM.clear()
commit("research", "الوثيقة المهمة", "K1")
commit("research", "الوثيقة المهمة", "K2")
for i in range(8):
    commit("research", "عمل آخر رقم %d" % i, "X%d" % i)
kept = items()
mine = [x for x in kept if x["doc"] == "research|الوثيقة المهمة"]
ok([x["files"][0]["fid"] for x in mine] == ["K1", "K2"], "both versions of a document stay reachable under later work", mine)
ok(len(kept) == 10 and len({x["doc"] for x in kept}) == 9, "the archive stays bounded by document", len(kept))
for i in range(8, 12):
    commit("research", "عمل آخر رقم %d" % i, "X%d" % i)
kept = items()
ok(len({x["doc"] for x in kept}) == bot.HIST_N, "only the newest 10 documents are kept", len({x["doc"] for x in kept}))
ok(not any(x["doc"] == "research|الوثيقة المهمة" for x in kept), "the oldest document is the one that goes when the cap is reached")

# 5. versions of one document are capped, the newest ones win
MEM.clear()
for i in range(5):
    commit("research", "وثيقة بعدة إصدارات", "V%d" % i)
kept = items()
ok([x["ver"] for x in kept] == [4, 5], "only the current version and the one before it are kept", [x["ver"] for x in kept])

# 6. the versions screen lists them newest first and each row resends that exact file
MEM.clear()
commit("research", "وثيقة", "A1")
commit("research", "وثيقة", "A2")
ASKED.clear()
bot.hist_versions(CID, items()[0]["doc"])
ok(bool(ASKED), "the versions screen opens")
rows = ASKED[-1][1] if ASKED else []
ok(len(rows) == 3 and "الإصدار ٢" in rows[0][0][0] and "الإصدار ١" in rows[1][0][0], "newest version first", rows)
old_id = rows[1][0][1].split(":", 1)[1]
DOCS.clear()
bot.hist_resend(CID, old_id)
fids = [k.get("document") for m, k in DOCS if m == "sendDocument"]
ok(fids == ["A1"], "resending the old version sends the old file, not the new one", fids)

print("\n%s" % ("t_versions: PASS" if not FAIL else "t_versions: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
