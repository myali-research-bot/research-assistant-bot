# -*- coding: utf-8 -*-
"""What the bot tells a customer whose recording is longer than the free tier covers (no network, no keys).

The bug this covers: the cap was announced as `TR_MAX_PARTS * TR_CHUNK_SECONDS // 3600` hours, which is 4 hours, but
the parts are cut at silences and are therefore 6.5 to 9.5 minutes each, not 8. On a real lecture the customer was told
"the first 4 hours" and got 3 hours and 15 minutes, and the leftover time was never named, so the instruction "send the
rest and I will continue" had no starting point. Here the kept time comes from the last part that is actually kept, and
the same second is the one the customer is told to cut the file at.
"""
import io, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("TELEGRAM_TOKEN", "1:x")
import tq

HERE = os.path.dirname(os.path.abspath(__file__))
FAILS = []
CHECKS = [0]
def check(ok, msg, info=""):
    CHECKS[0] += 1
    print(("PASS " if ok else "FAIL ") + msg + (("  <- " + str(info)[:300]) if info and not ok else ""))
    if not ok: FAILS.append(msg)


def parts_of(lengths):
    """Parts as make_parts builds them: each one carries the start and end of its slice of the recording."""
    out, t = [], 0.0
    for L in lengths:
        out.append({"file": None, "bytes": None, "mime": "audio/mpeg", "start": t, "end": t + L})
        t += L
    return out


# 1) a timestamp a person can cut at
check(tq.mmss(14400) == "4:00:00", "four hours prints as 4:00:00", tq.mmss(14400))
check(tq.mmss(11700) == "3:15:00", "3h15 prints as 3:15:00", tq.mmss(11700))
check(tq.mmss(65) == "1:05", "under an hour has no hour field", tq.mmss(65))
check(tq.mmss(3599) == "59:59", "just under an hour", tq.mmss(3599))
check(tq.mmss(0) == "0:00" and tq.mmss(-5) == "0:00" and tq.mmss(None) == "0:00",
      "zero, negative and missing all print as 0:00", (tq.mmss(0), tq.mmss(-5), tq.mmss(None)))

# 2) the defect itself: parts are 6.5 minutes each, so 30 parts are 3:15:00, not 4 hours
ps = parts_of([390.0] * 40)
kept, resume, dropped = tq.cap_parts(ps, 30)
check(len(kept) == 30, "thirty parts are kept", len(kept))
check(resume == 11700.0, "the kept time comes from the last kept part, not from cap * target", resume)
check(dropped == 3900.0, "the dropped time is the rest of the recording", dropped)
notice = tq.cap_notice(ps[-1]["end"], resume, dropped)
check("3:15:00" in notice, "the notice names the real time that is kept", notice)
check("4:00:00" not in notice and "٤ ساعات" not in notice,
      "the notice no longer claims a flat four hours", notice)
check(notice.count("3:15:00") == 2, "the same second is named as the kept end and as the cut point", notice)
check("65 دقيقة" in notice, "the leftover time is named in minutes", notice)

# 3) uneven parts: whatever the cut produced, the numbers follow the parts
ps = parts_of([455.0, 512.0, 390.5, 601.0, 470.0, 528.0, 495.0] * 6)
kept, resume, dropped = tq.cap_parts(ps, 30)
check(resume == ps[29]["end"], "the kept time is exactly the end of part 30", (resume, ps[29]["end"]))
check(abs((resume + dropped) - ps[-1]["end"]) < 1e-6, "kept plus dropped is the whole recording", (resume, dropped))
check(len(kept) == 30 and kept[-1] is ps[29], "the kept parts are the first thirty, in order", len(kept))

# 4) no cap when the recording fits: nothing is dropped, no message is owed
ps = parts_of([480.0] * 30)
kept, resume, dropped = tq.cap_parts(ps, 30)
check(len(kept) == 30 and resume is None and dropped == 0.0, "exactly the cap is not capped", (len(kept), resume, dropped))
ps = parts_of([480.0] * 4)
kept, resume, dropped = tq.cap_parts(ps, 30)
check(len(kept) == 4 and resume is None and dropped == 0.0, "a short recording is untouched", (len(kept), resume, dropped))

# 5) degenerate input never raises
check(tq.cap_parts([], 30) == ([], None, 0.0), "no parts at all", tq.cap_parts([], 30))
check(tq.cap_parts(None, 30) == ([], None, 0.0), "a missing part list", tq.cap_parts(None, 30))
odd = [{"end": None}] * 31
kept, resume, dropped = tq.cap_parts(odd, 30)
check(resume == 0.0 and dropped == 0.0 and len(kept) == 30, "a part with no end does not raise", (resume, dropped))

# 6) the bot actually uses this, and the wrong arithmetic is gone from the source
src = io.open(os.path.join(HERE, "bot.py"), encoding="utf-8").read()
check("tq.cap_parts(" in src, "the cap path takes its numbers from tq.cap_parts")
check("tq.cap_notice(" in src, "the cap message comes from tq.cap_notice")
check("TR_MAX_PARTS * TR_CHUNK_SECONDS" not in src, "the flat hours arithmetic is gone from bot.py")
check("parts[:TR_MAX_PARTS]" not in src, "the cap no longer slices the parts on its own")

print()
print("checks: %d, failed: %d" % (CHECKS[0], len(FAILS)))
sys.exit(1 if FAILS else 0)
