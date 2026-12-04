"""t_jobtime: the work log must answer "how long does a 40-page job take" without reading any document,
and a job resumed after a restart must count once, not twice."""
import json, os, statistics, sys
os.environ.setdefault("TELEGRAM_TOKEN", "x"); os.environ.setdefault("NO_SELF_UPDATE", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bot
fails = []

class FakeStore:
    def __init__(self): self.entries = []
    def add(self, d): self.entries.append(d); return "id-%d" % len(self.entries)
fs = FakeStore(); bot._jobstore = lambda: fs

try:
    bot._record_job(1, {"type": "research"}, "عنوان", 40, secs=1234.6, wait_s=90.2, waited=True, resumed=0)
except TypeError as ex:
    print("t_jobtime: FAIL\n  - a finished job cannot record how long it took:", ex); sys.exit(1)

e = fs.entries[-1]
if e.get("secs") != 1235: fails.append(f"1: elapsed seconds not stored: {e.get('secs')!r}")
if e.get("wait_s") != 90: fails.append(f"1: wait seconds not stored: {e.get('wait_s')!r}")
if e.get("waited") is not True: fails.append(f"1: the wait flag is not stored: {e.get('waited')!r}")
if e.get("pages") != 40 or e.get("kind") != "research": fails.append(f"1: pages or kind lost: {e}")

for i in range(19):
    bot._record_job(1, {"type": "research"}, "x", 40, secs=1000 + i * 50, wait_s=0)
vals = [x["secs"] for x in fs.entries if x.get("kind") == "research" and x.get("pages") == 40]
if len(vals) != 20: fails.append(f"2: expected 20 entries for 40-page research jobs, found {len(vals)}")
elif not statistics.median(vals) > 0: fails.append("2: no usable duration for a 40-page job")
else: print("  40-page research job, median of 20 real entries: %d s" % statistics.median(vals))

n0 = len(fs.entries)
bot._record_job(2, {"type": "phd"}, "y", 120, secs=500, resumed=2)
if len(fs.entries) - n0 != 1: fails.append(f"3: a resumed job wrote {len(fs.entries) - n0} entries, must be exactly 1")
if fs.entries[-1].get("resumed") != 2: fails.append(f"3: the resume count is not stored: {fs.entries[-1].get('resumed')!r}")

print("t_jobtime:", "PASS" if not fails else "FAIL")
for f in fails: print("  -", f)
sys.exit(0 if not fails else 1)
