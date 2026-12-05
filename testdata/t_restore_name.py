"""The archive decides its own file name, so that name must never decide where the file lands.

restore_test() writes the archive to a temporary file before restoring it into a second database. The name it uses comes
from INSIDE the archive, so an archive can ask for '../x.omb' or '/tmp/x.omb' or 300 bytes of name. Every case here is
written against the behaviour the code must have: the name is reduced to a bare .omb file name, the file is created
with O_EXCL in a private folder, and nothing is ever written outside that folder. On the old code the stray file really
does appear, which is what makes these checks able to fail.
"""
import json
import os
import sys
import tempfile
import time
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="t_restore_name-")
KEY = "t-restore-name-fake-key"
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
                   "BACKUP_KEY": KEY, "TELEGRAM_TOKEN": "123:abc", "OWNER_ID": "1", "NO_SELF_UPDATE": "1",
                   "ALERTS_DIR": os.path.join(BASE, "alerts"), "RECEIPTS_DIR": os.path.join(BASE, "receipts"),
                   "ANCHOR_OUTBOX": os.path.join(BASE, "anchor", "outbox.jsonl")})
import backup  # noqa: E402
import backup_crypto  # noqa: E402

FAILED = []
N = 0


def chk(name, ok, info=""):
    global N
    N += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
    if not ok:
        FAILED.append(name)


def sealed(files, name):
    """A well-formed, correctly keyed archive that carries the name we want to test. No receipt, so a restore must
    refuse it anyway: what we are watching is where it writes its temporary file before it refuses."""
    payload = {"v": 2, "ts": time.time(), "name": name, "key_id": backup_crypto.key_id(KEY),
               "files": files, "manifest": backup.manifest(files)}
    return backup.seal(zlib.compress(json.dumps(payload, ensure_ascii=False).encode(), 9), KEY)


def temps():
    return {d for d in os.listdir(tempfile.gettempdir()) if d.startswith("omb-blob-")}


print("1) the name is reduced to a bare .omb file name")
HOSTILE = ["", None, "..", "../evil.omb", "/tmp/evil.omb", "a/b.omb", "x.omb/../../y.omb", "x.txt",
           ".hidden.omb", "a" * 300 + ".omb", "na me.omb", "evil.omb\x00.json", "..\\evil.omb"]
safename = getattr(backup, "safe_archive_name", None)
chk("the module can reduce a name at all", safename is not None, "backup has no safe_archive_name")
if safename:
    bad = {}
    for h in HOSTILE:
        got = safename(h)
        safe = (isinstance(got, str) and got.endswith(".omb") and len(got) <= 124
                and "/" not in got and "\\" not in got and ".." not in got
                and not got.startswith(".") and os.path.basename(got) == got and all(ord(c) >= 32 for c in got))
        if not safe:
            bad[h] = got
    chk("every hostile name comes back as a bare, safe .omb file name", not bad, bad)
    chk("an unreadable name falls back to archive.omb",
        safename("a" * 300 + ".omb") == "archive.omb" and safename("") == "archive.omb",
        (safename("a" * 300 + ".omb"), safename("")))
    chk("a real archive name is kept as it is",
        safename("backup-2026-12-05-101010-abc123.omb") == "backup-2026-12-05-101010-abc123.omb")

print()
print("2) restore_test writes nothing outside its own folder, whatever the archive calls itself")
stray = os.path.join(tempfile.gettempdir(), "omb-stray-%d.omb" % os.getpid())
absname = os.path.join(tempfile.gettempdir(), "omb-abs-%d.omb" % os.getpid())
cases = [
    ("../" + os.path.basename(stray), stray),
    (absname, absname),
    ("sub/dir/x.omb", None),
    ("a" * 250 + ".omb", None),
]
ok_out, ok_err = True, True
for name, outside in cases:
    before = temps()
    try:
        backup.restore_test(sealed({"users.json": "{}"}, name))
        ok_err = False
        print("   %r: no error at all" % (name[:40],))
    except backup.BackupError:
        pass
    except Exception as ex:
        ok_err = False
        print("   %r: %s: %s" % (name[:40], type(ex).__name__, ex))
    if outside and os.path.exists(outside):
        ok_out = False
        print("   %r wrote %s" % (name[:40], outside))
        try:
            os.remove(outside)
        except Exception:
            pass
    if temps() - before:
        ok_out = False
        print("   %r left a temp folder behind: %s" % (name[:40], temps() - before))
chk("no file is created outside the temporary folder", ok_out)
chk("a hostile name is refused as a bad archive, not as a crash", ok_err)

print()
print("3) the temporary folder is always removed")
before = temps()
try:
    backup.restore_test(sealed({"users.json": "{}"}, "backup-2026-12-05-101010-abc123.omb"))
except backup.BackupError:
    pass
chk("nothing is left in the temp dir", not (temps() - before), temps() - before)

print()
if FAILED:
    print("FAILED %d of %d:" % (len(FAILED), N))
    for f in FAILED:
        print("  - " + f)
    sys.exit(1)
print("ALL", N, "PASS")
