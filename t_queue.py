# -*- coding: utf-8 -*-
"""Mocked test of the per-chat job queue: ordering, position notices, cancel, persistence, cap, pump-on-finish."""
import os, sys, json, types, time, threading

os.environ.setdefault("TELEGRAM_TOKEN", "123:abc")
os.environ.setdefault("OWNER_ID", "5550669288")

SENT = []
def tg(method, **kw):
    if method in ("sendMessage", "editMessageText"):
        SENT.append((method, kw.get("text", ""), kw.get("reply_markup")))
    return {"ok": True, "result": {"message_id": len(SENT)}}

STORED = {}
store_mod = types.ModuleType("store")
store_mod.ON = True
store_mod.put = lambda p, d: STORED.__setitem__(p, d) or True
store_mod.delete = lambda p: STORED.pop(p, None)
store_mod.listdir = lambda prefix: [v for k, v in STORED.items() if k.startswith(prefix + "/")]
store_mod.list_jobs = lambda: []
store_mod.Cache = dict
sys.modules["store"] = store_mod

import bot
bot.tg = tg
bot.send_banner = lambda cid, caption="": False   # offline suite: never upload a photo here

CID = 5550669288
FAILS = []
def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok: FAILS.append(msg)

def texts():
    return [t for _m, t, _k in SENT]

def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred(): return True
        time.sleep(0.02)
    return pred()

GATE = threading.Event()
RAN = []
def fake(cid, spec):
    RAN.append((cid, spec.get("tag")))
    GATE.wait(10)
    bot.active.pop(cid, None)
    bot._pump_queue(cid)
bot.BUILDERS["fake"] = fake

def release_and_idle():
    GATE.set()
    ok = wait_for(lambda: CID not in bot.active and not bot.QUEUE.get(CID))
    GATE.clear()
    return ok

# 1) idle -> runs immediately, no queue notice
bot.start_or_queue(CID, "fake", {"tag": "first"}, "طلب أول")
check(wait_for(lambda: RAN == [(CID, "first")]), "idle request starts immediately")
check(CID in bot.active, "active reserved while running")
check(not any("تم الاستلام" in t for t in texts()), "no queue notice when idle")

# 2) second request while busy -> queued with position + cancel button, persisted
bot.start_or_queue(CID, "fake", {"tag": "second"}, "طلب تاني")
check(any("تم الاستلام" in t and "طلب تاني" in t for t in texts()), "a queued request opens with its state, not a position")
qmsg = [k for m, t, k in SENT if "تم الاستلام" in t][-1]
check("qcx:" in json.dumps(qmsg, ensure_ascii=False), "cancel button with qcx callback present")
check(f"queue/{CID}.json" in STORED and len(STORED[f"queue/{CID}.json"]["items"]) == 1, "queue persisted to store")

# 3) third request -> position 2
bot.start_or_queue(CID, "fake", {"tag": "third"}, "طلب تالت")
check(any("تم الاستلام" in t and "طلب تالت" in t for t in texts()), "the second queued request gets its own state card")
check(not any(("طابور" in t) or ("رقم" in t) for t in texts()), "no queue number reaches the customer")
check(len(STORED[f"queue/{CID}.json"]["items"]) == 2, "both queued items persisted")

# 4) cancel the second request via callback
qid2 = STORED[f"queue/{CID}.json"]["items"][0]["qid"]
bot.on_callback({"message": {"chat": {"id": CID}, "message_id": 1}, "from": {"id": CID}, "data": f"qcx:{qid2}", "id": "x"})
check(any("اتلغى الطلب" in t and "طلب تاني" in t for t in texts()), "cancel confirmation sent")
check(len(bot.QUEUE.get(CID) or []) == 1 and bot.QUEUE[CID][0]["spec"]["tag"] == "third", "right item removed from queue")
check(len(STORED[f"queue/{CID}.json"]["items"]) == 1, "cancel persisted")

# 5) finish the running job -> next queued starts with a notice
SENT.clear()
GATE.set()
check(wait_for(lambda: RAN[-1:] == [(CID, "third")]), "queued request started after finish")
check(any("جاري التنفيذ" in t and "طلب تالت" in t for t in texts()), "the order's own card moves to «جاري التنفيذ» when it starts, no second message")
check(release_and_idle(), "chat idle after last queued job")
check(f"queue/{CID}.json" not in STORED, "empty queue removed from store")

# 6) persistence across restart: preload store, resume_queues pumps it
STORED[f"queue/{CID}.json"] = {"cid": CID, "items": [{"qid": "q9", "fn": "fake", "spec": {"tag": "resumed"}, "label": "طلب محفوظ", "ts": 1}]}
SENT.clear()
bot.resume_queues()
check(wait_for(lambda: RAN[-1:] == [(CID, "resumed")]), "persisted queue pumped after restart")
check(any("اتعاد تشغيله" in t and "1 طلب محفوظ" in t for t in texts()), "restart queue notice sent")
check(release_and_idle(), "chat idle after resumed job")

# 7) no cap: a chat that keeps sending never loses a request, and the order it sent them in is the order they run
bot.active[CID] = {}
for i in range(bot.QMAX + 5):
    bot.start_or_queue(CID, "fake", {"tag": f"f{i}"}, f"طلب {i}")
SENT.clear()
bot.start_or_queue(CID, "fake", {"tag": "overflow"}, "طلب زيادة")
check(not any("مش قادر أستقبل طلب جديد" in t for t in texts()), "a busy chat never refuses a request (no cap)")
check(len(bot.QUEUE[CID]) == bot.QMAX + 6, "every request the chat sent is kept")
check((bot.QUEUE[CID][-1]["spec"] or {}).get("tag") == "overflow", "the newest request waits behind the older ones")
check(len(STORED.get(f"queue/{CID}.json", {}).get("items") or []) == bot.QMAX + 6, "the whole backlog is persisted")
bot.QUEUE.pop(CID, None); bot._queue_save(CID); bot.active.pop(CID, None)

# 8) builder crash releases the chat and pumps the next item
def boom(cid, spec):
    raise RuntimeError("x")
bot.BUILDERS["boom"] = boom
bot.active[CID] = {}
bot.start_or_queue(CID, "boom", {}, "طلب هيعمل مشكلة")
bot.start_or_queue(CID, "fake", {"tag": "after-boom"}, "طلب بعد المشكلة")
bot.active.pop(CID, None)
SENT.clear()
bot._pump_queue(CID)   # starts boom -> raises -> releases -> pumps fake
check(wait_for(lambda: RAN[-1:] == [(CID, "after-boom")]), "next queued item started after a crashed start")
check(any("لو كان فيه ملف مرفوع، ابعته تاني من فضلك." in t for t in texts()), "honest start-failure message (the bot says the request failed and what to do)")
check(release_and_idle(), "chat idle after crash recovery")

print("FAILURES:", len(FAILS))
print("ALL QUEUE CHECKS PASSED" if not FAILS else "SOME CHECKS FAILED")
sys.exit(1 if FAILS else 0)
