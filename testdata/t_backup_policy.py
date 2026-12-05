"""What goes into an archive, what is left out on purpose, and that an undecided path still stops the backup.

The policy is one list. This test proves three things about it: every decided path gets the verdict the owner chose; a real
archive carries the data (including kb/ and prefs.json) and none of the excluded paths; and the exclusions are named in
snapshot["skipped_paths"] instead of vanishing. It also proves the safety net still bites: a path nobody decided about
stops the backup instead of being dropped.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
BASE = tempfile.mkdtemp(prefix="t_backup_policy-")
STORE = os.path.join(BASE, "store")
for d in ("enc-keys", "receipts", "archives", "alerts", STORE):
    os.makedirs(os.path.join(BASE, d), exist_ok=True)
os.environ.update({"STORE_BACKEND": "local", "STORE_LOCAL_DIR": STORE, "BACKUP_KEY": "policy-test-fake-key",
                   "BACKUP_KEYS_DIR": os.path.join(BASE, "enc-keys"), "RECEIPTS_DIR": os.path.join(BASE, "receipts"),
                   "ALERTS_DIR": os.path.join(BASE, "alerts"), "TELEGRAM_TOKEN": "123:abc", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "OMB_CRYPTO": "aes"})
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
SIGN = os.path.join(BASE, "sign.pem")
with open(SIGN, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.environ.update({"SIGN_KEY_PATH": SIGN, "ANCHOR_OUTBOX": os.path.join(BASE, "anchor.json")})
import backup as B  # noqa: E402
import commerce as C  # noqa: E402
import store  # noqa: E402

N = 0


def chk(name, ok, info=""):
    global N
    N += 1
    print(("PASS " if ok else "FAIL ") + name, "" if ok else info)
    if not ok:
        sys.exit(1)


EXPECTED = {
    # included: the data the bot needs after a disaster
    "accounts/1.json": "in", "ledger/1/e-topup-A.json": "in", "names/x.json": "in", "config/limits.json": "in",
    "pay/1.json": "in", "roles/9.json": "in", "hist/1.json": "in", "pending/1.json": "in", "reg/1.json": "in",
    "jobs.json": "in", "users.json": "in", "reports.json": "in", "ratings.json": "in",
    "stats.json": "in",
    # the two the owner added on purpose
    "kb/1.json": "in", "prefs.json": "in",
    # excluded on purpose, each for a stated reason
    "jobs/1.json": "out", "state/1.json": "out", "queue/1.json": "out", "ask/1.json": "out", "tr/1.json": "out", "bcast/1.json": "out",
    "bcast/active.json": "out", "bcast_bak/1.json": "out", "alerts/1-x.json": "out", "backup_key.json": "out",
    "backup_state.json": "out", "report_state.json": "out", "menu_mids.json": "out", "handover_cids.json": "out",
    "unmet.json": "out", "build.json": "out", "boot.txt": "out", "handover.txt": "out",
    "stats_seed_v2.txt": "out", "users_fix2.txt": "out",
}
for p, want in sorted(EXPECTED.items()):
    chk("policy(%s) is %s" % (p, want), B.policy(p) == want, B.policy(p))

no, _pin = C.create_account("متجر وهمي", tg_id=990001, role="m")
a, _ = C.create_account("ورشة وهمية", tg_id=990002, role="m")
C.topup(a, "A", "T5")
store.put("roles/990002.json", {"role": "m"})
for p, body in (("kb/990002.json", {"v": 3}), ("prefs.json", {"990002": {"trans_lang": "English"}}),
                ("state/990002.json", {"cid": 990002, "ts": 1, "await": "x"}), ("queue/990002.json", {"items": [1]}),
                ("ask/990002.json", {"q": "x"}), ("tr/990002.json", {"items": ["نص"]}),
                ("bcast/1.json", {"id": 1}), ("bcast_bak/1.json", {"id": 1}), ("alerts/1-x.json", {"kind": "x"}),
                ("backup_state.json", {"last": "2026-12-05"}), ("boot.txt", "1"), ("users_fix2.txt", "1")):
    store.put(p, body)

files, snap = B.collect()
chk("the archive carries kb/", "kb/990002.json" in files, sorted(files))
chk("the archive carries prefs.json", "prefs.json" in files, sorted(files))
chk("the archive carries the accounts and the ledger", any(p.startswith("accounts/") for p in files)
    and any(p.startswith("ledger/") for p in files), sorted(files))
for p in ("state/990002.json", "queue/990002.json", "ask/990002.json", "tr/990002.json", "bcast/1.json",
          "bcast_bak/1.json", "backup_state.json", "boot.txt", "users_fix2.txt"):
    chk("the archive leaves out " + p, p not in files, sorted(files))
chk("snapshot counts the exclusions", snap["skipped"] >= 10, snap)
chk("snapshot names the exclusions", "state/990002.json" in snap["skipped_paths"], snap)
chk("snapshot names a root file exclusion too", "backup_state.json" in snap["skipped_paths"], snap)
chk("snapshot names the alert files", any(p.startswith("alerts/") for p in snap["skipped_paths"]), snap)

src, n, _src2 = B.make(os.path.join(BASE, "archives"))
d = B.read_full(open(src, "rb").read())
chk("the archive on disk carries kb/ too", "kb/990002.json" in d["files"], sorted(d["files"]))
chk("the archive on disk carries prefs.json too", "prefs.json" in d["files"], sorted(d["files"]))
chk("the archive on disk leaves out state/", "state/990002.json" not in d["files"], sorted(d["files"]))
chk("the archive records what it left out", d["snapshot"].get("skipped_paths"), d["snapshot"])

store.put("newthing/1.json", {"x": 1})     # a folder nobody decided about
try:
    B.collect()
    chk("an undecided path still stops the backup", False, "collect() accepted newthing/")
except B.BackupError as ex:
    chk("an undecided path still stops the backup", "newthing" in str(ex), str(ex))
store.delete("newthing/1.json")
print("ALL", N, "PASS")
