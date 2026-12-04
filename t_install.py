"""One-command install, auto-restart service and one-command update: what can be proven without a real server.

The parts that need a live systemd are exercised against a stub systemctl, so the logic (write the unit, enable it,
restart, and prove the bot came back) is checked for real; only the kernel-level start is stubbed.
"""
import os, shutil, stat, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAIL = []


def ok(cond, name, extra=""):
    print(("PASS  " if cond else "FAIL  ") + name + (("  <- " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAIL.append(name)


def run(args, cwd, env=None):
    e = dict(os.environ)
    e.update(env or {})
    p = subprocess.run(args, cwd=cwd, env=e, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def stub(dirpath, name, body):
    p = os.path.join(dirpath, name)
    with open(p, "w") as f:
        f.write("#!/usr/bin/env bash\n" + body + "\n")
    os.chmod(p, 0o755)
    return p


INSTALL = os.path.join(HERE, "install.sh")
UPDATE = os.path.join(HERE, "update.sh")

# 1. both scripts exist and are valid shell
ok(os.access(INSTALL, os.X_OK) and os.access(UPDATE, os.X_OK), "both scripts exist and are executable")
for s in (INSTALL, UPDATE):
    rc, out = run(["bash", "-n", s], HERE)
    ok(rc == 0, "valid shell: " + os.path.basename(s), out)

# 2. without a token file it stops and says what to do, instead of installing a bot that cannot log in
d = tempfile.mkdtemp()
shutil.copy(INSTALL, d)
rc, out = run(["bash", "install.sh"], d, {"DRY_RUN": "1"})
ok(rc != 0 and ".env" in out, "no .env: stops and asks for one", out[-300:])
with open(os.path.join(d, ".env"), "w") as f:
    f.write("OWNER_ID=1\n")
rc, out = run(["bash", "install.sh"], d, {"DRY_RUN": "1"})
ok(rc != 0 and "TELEGRAM_TOKEN" in out, "a .env without the token is refused", out[-300:])

# 3. the dry run writes the service it would install, and it restarts by itself
with open(os.path.join(d, ".env"), "a") as f:
    f.write("TELEGRAM_TOKEN=123:abc\nGEMINI_API_KEY=k\n")
rc, out = run(["bash", "install.sh"], d, {"DRY_RUN": "1"})
ok(rc == 0, "the dry run succeeds", out[-400:])
for needle, why in (("Restart=always", "the service restarts the bot by itself"),
                    ("RestartSec=", "with a pause between restarts"),
                    ("WantedBy=multi-user.target", "it comes back after a server reboot"),
                    ("ExecStart=", "it starts the bot"),
                    ("bot.py", "the entry point is the bot"),
                    ("EnvironmentFile=", "the token comes from .env, never from the script"),
                    ("systemctl enable --now", "the install turns it on"),
                    ("[dry]", "the dry run really runs nothing")):
    ok(needle in out, why)

# 4. the update refuses where it cannot work
d2 = tempfile.mkdtemp()
shutil.copy(UPDATE, d2)
rc, out = run(["bash", "update.sh"], d2, {"DRY_RUN": "1"})
ok(rc != 0 and "git" in out, "update refuses outside a git checkout", out[-200:])

# 5. the update really restarts, and proves the bot came back
def update_scenario(active):
    d3 = tempfile.mkdtemp()
    shutil.copy(UPDATE, d3)
    os.makedirs(os.path.join(d3, ".git"))
    os.makedirs(os.path.join(d3, ".venv", "bin"))
    stub(os.path.join(d3, ".venv", "bin"), "pip", "exit 0")
    binp = os.path.join(d3, "stub")
    os.makedirs(binp)
    stub(binp, "git", 'case "$1" in rev-parse) echo aaa111 ;;\n diff) exit 1 ;;\n *) exit 0 ;;\nesac')
    stub(binp, "systemctl", 'echo "$@" >> "%s/calls.log"\nif [ "$1" = "is-active" ]; then exit %d; fi\nexit 0' % (d3, 0 if active else 1))
    stub(binp, "journalctl", 'echo "log tail"')
    stub(binp, "sudo", '"$@"')   # the container has sudo but cannot use it; here it just passes through to the stub
    rc, out = run(["bash", "update.sh"], d3, {"PATH": binp + ":" + os.environ["PATH"], "WAIT_SECONDS": "2"})
    calls = ""
    try: calls = open(os.path.join(d3, "calls.log")).read()
    except Exception: pass
    return rc, out + "\n--calls--\n" + calls


rc, out = update_scenario(True)
ok(rc == 0 and "رجع" in out, "a good update restarts and confirms the bot is back", out[-300:])
ok("systemctl restart" in out or "restart" in out, "it actually restarts the service", out[-300:])
rc, out = update_scenario(False)
ok(rc != 0 and "ما رجعش" in out, "a bot that does not come back is reported as a failure, loudly", out[-300:])
ok("log tail" in out, "and the log is printed so the cause is visible", out[-300:])

print("\n%s" % ("t_install: PASS" if not FAIL else "t_install: FAIL " + ", ".join(FAIL)))
sys.exit(1 if FAIL else 0)
