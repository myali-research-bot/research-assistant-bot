# -*- coding: utf-8 -*-
"""حارس الـcrash-loop: يبلّغ مرة واحدة على ٣ موتات ورا بعض، ويسكت بعد كده، ومابيقفش البوت لو هو نفسه اتكسر.

What this suite protects: a bot that dies on start is reported to the owner exactly once per incident (not once per
loop cycle), a run that stayed up clears the count, a rollback never happens unless CRASH_ROLLBACK=1, and no failure
inside the guard can ever stop the bot or the loop.
"""
import os, sys, tempfile, time, subprocess

n = 0
def chk(name, cond, info=""):
    global n; n += 1
    print(("PASS " if cond else "FAIL ") + name, "" if cond else info)
    if not cond: sys.exit(1)

HERE = os.path.dirname(os.path.abspath(__file__))
GUARD = os.path.join(HERE, "crash_guard.sh")
STATE = tempfile.mkdtemp(prefix="guard-")
LOG = os.path.join(STATE, "curl.log")
CURL = os.path.join(STATE, "fake-curl")
with open(CURL, "w") as f:
    f.write('#!/bin/sh\nprintf "%s\\n" "$*" >> ' + LOG + '\nprintf 200\nexit 0\n')
os.chmod(CURL, 0o755)

def env(**kw):
    e = dict(os.environ, CRASH_STATE=os.path.join(STATE, "s"), CRASH_CURL=CURL,
             TELEGRAM_TOKEN="123:abc", OWNER_ID="1")
    e.pop("CRASH_ROLLBACK", None); e.pop("TG_BASE", None)
    e.update(kw)
    return e

def run(*args, **kw):
    cwd = kw.pop("cwd", None)
    r = subprocess.run(["bash", GUARD] + list(args), env=env(**kw), capture_output=True, text=True, cwd=cwd)
    return r

def alerts():
    try:
        return [l for l in open(LOG).read().splitlines() if l.strip()]
    except FileNotFoundError:
        return []

def die(sha="abc1234", age=1):
    """One run that died almost at once."""
    return run("note", "1", str(int(time.time()) - age), sha)

# --- three fast deaths in a row = one alert ---------------------------------------------------------------
chk("the guard runs", run("pull").stdout.strip() == "yes", run("pull").stdout)
die(); die()
chk("two fast deaths: still quiet", len(alerts()) == 0, alerts())
die()
chk("three fast deaths: exactly one alert", len(alerts()) == 1, alerts())
chk("and it names the sha that was running", "abc1234" in alerts()[0], alerts()[0])

die(); die(); die()
chk("six fast deaths: still one alert, not one per cycle", len(alerts()) == 1, alerts())

# --- a run that stayed up clears the count ----------------------------------------------------------------
run("note", "1", str(int(time.time()) - 300), "good999")     # killed after five minutes: that code started fine
die()
chk("a run that stayed up clears the count", len(alerts()) == 1, alerts())
die(); die()
chk("a fresh crash loop after a good run is a new incident: one more alert", len(alerts()) == 2, alerts())
chk("and it says which sha last stayed up", "good999" in alerts()[-1], alerts()[-1])

# --- rollback stays off unless the flag says otherwise -----------------------------------------------------
chk("rollback off: pull still allowed", run("pull").stdout.strip() == "yes")
out = run("reset", "good999").stdout.strip()
chk("rollback off: reset refuses and says so", out == "rollback off", out)
chk("rollback off: the pull is not frozen", run("pull").stdout.strip() == "yes")

# --- with the flag on, a real reset moves the checkout and freezes the pull for the rest of the run --------
REPO = tempfile.mkdtemp(prefix="guard-repo-")
def git(*a):
    return subprocess.run(["git", "-C", REPO, "-c", "user.email=t@t", "-c", "user.name=t"] + list(a),
                          capture_output=True, text=True)
git("init", "-q")
open(os.path.join(REPO, "f.txt"), "w").write("one\n"); git("add", "-A"); git("commit", "-qm", "one")
good = git("rev-parse", "HEAD").stdout.strip()
open(os.path.join(REPO, "f.txt"), "w").write("two\n"); git("commit", "-qam", "two")
bad = git("rev-parse", "HEAD").stdout.strip()
chk("the test repo has a good and a bad commit", good and bad and good != bad, (good, bad))
out = run("reset", good, CRASH_ROLLBACK="1", cwd=REPO).stdout.strip()
chk("rollback on: it says what it did", out == "reset to " + good, out)
chk("rollback on: the checkout really moved back", git("rev-parse", "HEAD").stdout.strip() == good)
chk("rollback on: the pull is frozen afterwards", run("pull", CRASH_ROLLBACK="1").stdout.strip() == "no")
out = run("reset", "not-a-sha", CRASH_ROLLBACK="1", cwd=REPO).stdout.strip()
chk("rollback on: a sha that does not exist says so instead of pretending", out == "reset failed", out)

# --- the guard never becomes the reason the bot stops ------------------------------------------------------
broken = os.path.join(STATE, "broken-curl")
with open(broken, "w") as f:
    f.write("#!/bin/sh\nexit 1\n")
os.chmod(broken, 0o755)
before = len(alerts())
r = run("note", "1", str(int(time.time())), "zzz", CRASH_CURL=broken, CRASH_STATE=os.path.join(STATE, "s2"))
chk("a send that fails does not raise and does not stop anything", r.returncode == 0, (r.returncode, r.stderr))
r = run("note", "not-a-number", "nonsense", CRASH_STATE=os.path.join(STATE, "s3"))
chk("garbage arguments still exit 0", r.returncode == 0, (r.returncode, r.stderr))
bad = os.path.join(STATE, "rejecting-curl")
with open(bad, "w") as f:
    f.write("#!/bin/sh\nprintf 401\n")
os.chmod(bad, 0o755)
for _i in range(3):
    r = run("note", "1", str(int(time.time())), "rej1", CRASH_CURL=bad, CRASH_STATE=os.path.join(STATE, "s4"))
chk("an alert the API refuses is written to the log, not swallowed", "[crash_guard] alert not delivered" in r.stderr, r.stderr)
chk("and that still exits 0", r.returncode == 0, r.returncode)
for _i in range(3):
    r = run("note", "1", str(int(time.time())), "noenv", TELEGRAM_TOKEN="", OWNER_ID="",
            CRASH_STATE=os.path.join(STATE, "s5"))
chk("a missing token says so in the log instead of going quiet", "[crash_guard] cannot alert" in r.stderr, r.stderr)
chk("and a missing token still exits 0", r.returncode == 0, r.returncode)
r = run("note", "1", str(int(time.time())), "x", CRASH_STATE="/proc/definitely-not-writable/x")
chk("a state directory that cannot be written still exits 0", r.returncode == 0, (r.returncode, r.stderr))
r = run("wat")
chk("an unknown subcommand exits 0", r.returncode == 0, (r.returncode, r.stderr))
r = run("note")
chk("note with no arguments exits 0", r.returncode == 0, (r.returncode, r.stderr))

print("ALL PASS", n)
