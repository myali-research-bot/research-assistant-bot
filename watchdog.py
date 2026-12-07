# -*- coding: utf-8 -*-
"""No-hang guard: instant acknowledgement, per-feature time limits with an honest 'still working' then a clean failure that releases any
held payment, and a runner that keeps slow housekeeping off the polling loop. Pure helpers; bot.py wires them in."""
import threading, time

ACK_SECS = 2.0
LIMITS = {"job": 5400, "translate": 2400, "cv_build": 600, "cv_en": 300, "transcribe": 1800, "convert": 600, "pptx": 600, "similarity": 600, "default": 480}
WARN_FRAC = 0.6
RUNNING = {}          # cid -> entry for the job the chat is running now
_L = threading.Lock()
_OUT = {}             # cid -> time of the last message the bot sent there
_BG = {}              # name -> thread of a housekeeping task still running

# A module with its own deadline must give up first: the guard only steps in after it. Keyed by the feature name bot.py
# hands to watchdog.begin; the value is (module, the attribute holding that module's own deadline in seconds).
MODULE_DEADLINES = {"summarize": ("modB_convert", "DEADLINE_SECONDS"),
                    "cite": ("modD_cite_history_grammar", "DEADLINE_SECONDS"),
                    "grammar": ("modD_cite_history_grammar", "DEADLINE_SECONDS")}
MARGIN = 120          # after its own deadline the module still has to write the file and send it

def limit_for(fn):
    """The guard's limit: never shorter than the deadline of the module doing the work, plus a margin."""
    lim = LIMITS.get(fn, LIMITS["default"])
    mod = MODULE_DEADLINES.get(fn)
    if mod:
        try:
            import importlib
            lim = max(lim, int(getattr(importlib.import_module(mod[0]), mod[1])) + MARGIN)
        except Exception:
            pass
    return lim
def note_out(cid):
    if cid is not None: _OUT[cid] = time.time()

def ack(tg, cid, cb_id=None, secs=None, send=None, text="⏳ استلمت طلبك، شغال عليه…"):
    """Typing + callback answer right now; if the handler still has said nothing after ACK_SECS, a short working message. Returns a done() function."""
    t0 = time.time(); done = threading.Event()
    try:
        if cb_id: tg("answerCallbackQuery", callback_query_id=cb_id)
        tg("sendChatAction", chat_id=cid, action="typing")
    except Exception: pass
    def late():
        if not done.is_set() and _OUT.get(cid, 0) < t0:
            try: (send or (lambda c, t: tg("sendMessage", chat_id=c, text=t)))(cid, text)
            except Exception: pass
    tm = threading.Timer(ACK_SECS if secs is None else secs, late); tm.daemon = True; tm.start()
    def finish(): done.set(); tm.cancel()
    return finish

def begin(cid, fn, paid=None, now=None):
    e = {"t0": now or time.time(), "fn": fn, "paid": paid, "warned": False, "dead": False}
    with _L: RUNNING[cid] = e
    return e
def end(cid, e):
    with _L:
        if RUNNING.get(cid) is e: RUNNING.pop(cid, None)

def release_holds(C, paid):
    """Give back every open hold of a paid request (single hold or one per batch part). Never settles."""
    if not paid: return
    kind, acct, pts, hid = paid[:4]
    parts = paid[4] if len(paid) > 4 else None
    keys = [hid] + [f"{hid}-{i}" for i in range(len(parts or []))]
    have = {x.get("id") for x in C.entries(acct) if x.get("type") == "hold"}
    for k in keys:
        if "e-" + C._safe("hold-" + k) in have:
            try: C.release(acct, k, why="stuck job timed out")
            except Exception: pass

def tick(send, C, release_chat, now=None):
    """One watchdog pass: warn once at WARN_FRAC of the limit, fail cleanly at the limit (hold released, chat freed)."""
    now = now or time.time()
    with _L: items = list(RUNNING.items())
    for cid, e in items:
        if e["dead"]: continue
        lim = limit_for(e["fn"]); age = now - e["t0"]
        if age > lim:
            e["dead"] = True
            try: release_holds(C, e["paid"])
            except Exception: pass
            try: release_chat(cid)
            except Exception: pass
            try: send(cid, "⏳ الطلب ده اتأخر أكتر من الحد الطبيعي فوقفته. مفيش حاجة اتخصمت منك. ابعته تاني بعد شوية.")
            except Exception: pass
            with _L:
                if RUNNING.get(cid) is e: RUNNING.pop(cid, None)
        elif age > lim * WARN_FRAC and not e["warned"]:
            e["warned"] = True
            try: send(cid, "⏳ لسه شغال على طلبك وخد وقت أطول من المعتاد. هكمّل شوية، ولو ماخلصش هقولك وماتتخصمش.")
            except Exception: pass

def bg(name, fn):
    """Run slow housekeeping off the polling loop; skip if the previous run of the same task is still going."""
    t = _BG.get(name)
    if t and t.is_alive(): return False
    def run():
        try: fn()
        except Exception: pass
    _BG[name] = threading.Thread(target=run, daemon=True); _BG[name].start(); return True

def loop(send, C, release_chat, every=5):
    while True:
        try: tick(send, C, release_chat)
        except Exception: pass
        time.sleep(every)
