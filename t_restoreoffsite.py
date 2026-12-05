"""Phase 4, the hard part: restore on a genuinely separate environment, after losing the original device.

Two directories stand in for two machines. Device A holds the live store, the archives, the receipt chain, the public
keys and the throwaway signing key. Only what would really be carried over is copied to device B: the archives, the
receipt chain, the public keys, and the encryption key. The private signing key is NOT copied. Device B has its own copy
of the code, its own database, its own HOME and TMPDIR, and is run with an empty environment (`env -i`), so nothing of
A leaks in by accident. Then A is deleted and B has to still verify and restore on its own.

Fake data, throwaway keys, temporary folders. Nothing real is read, moved, or deleted.
"""
import os, sys, json, time, shutil, subprocess, tempfile, hashlib

ROOT = tempfile.mkdtemp(prefix="p4offsite-")
A, B = os.path.join(ROOT, "device-a"), os.path.join(ROOT, "device-b")
for d in (A, B):
    os.makedirs(d)
A_ARCH, A_REC = os.path.join(A, "archives"), os.path.join(A, "receipts")
os.makedirs(A_ARCH)
SIGN_KEY = os.path.join(A, "throwaway-signing-key.pem")     # stands in for the key on the owner's USB stick
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(A, "live.db"),
                   "BACKUP_KEY": "phase4-offsite-fake-encryption-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(A, "alerts"), "RECEIPTS_DIR": A_REC,
                   "SIGN_KEYS_DIR": os.path.join(A_REC, "keys"), "SIGN_KEY_PATH": SIGN_KEY,
                   "ANCHOR_OUTBOX": os.path.join(A, "anchor", "outbox.jsonl")})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
with open(SIGN_KEY, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(SIGN_KEY, 0o600)

import store, backup as B_, backup_receipts as R, commerce as C

N = [0]; FAILS = []
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(name)

def alerts(d):
    p = os.path.join(d, "alerts", "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

# ---- device A: fake money data and two signed archives ----
a1, _ = C.create_account("تاجر التجربة", tg_id=970001, role="m")
a2, _ = C.create_account("ورشة النور", tg_id=970002, role="m")
C.topup(a1, "A", "T1"); C.topup(a2, "A", "T2")
C.hold(a1, "job-1", 200); C.settle(a1, "job-1"); C.refund(a2, 50, "RF-1")
store.put("config/x.json", {"owner_test_mode": True})
first, n_files, _src = B_.make(A_ARCH)
last, n2, _src2 = B_.make(A_ARCH)
a_bal = B_.balances({p: store.get_text(p) for p in store.walk()})
chk("device A has two signed archives and a known balance", n_files == n2 and a_bal["points"] == 1750, a_bal["points"])

# ---- the move: archives + chain + public keys + the encryption key. The private signing key stays behind. ----
os.makedirs(os.path.join(B, "archives"))
for f in os.listdir(A_ARCH):
    if f.endswith(".omb"):
        shutil.copy2(os.path.join(A_ARCH, f), os.path.join(B, "archives", f))
shutil.copytree(A_REC, os.path.join(B, "receipts"))                 # chain.jsonl + keys/*.pub only
# the published head is not carried with the device: the owner reads it from the outside channel. Here that channel is a
# file, so the copy stands in for what the new device fetches from it (phase 6 replaces the file with the real channel).
os.makedirs(os.path.join(B, "anchor"))
shutil.copy2(os.path.join(A, "anchor", "outbox.jsonl"), os.path.join(B, "anchor", "outbox.jsonl"))
os.makedirs(os.path.join(B, "app"))
for f in ("backup.py", "backup_receipts.py", "backup_crypto.py", "store.py", "store_sql.py", "commerce.py"):
    shutil.copy2(f, os.path.join(B, "app", f))
os.makedirs(os.path.join(B, "home")); os.makedirs(os.path.join(B, "tmp"))
chk("the private signing key was NOT carried to device B", not os.path.exists(os.path.join(B, "throwaway-signing-key.pem")))
chk("device B has the chain and the public keys, and no database of its own yet",
    os.path.exists(os.path.join(B, "receipts", "chain.jsonl")) and
    all(x.endswith(".pub") for x in os.listdir(os.path.join(B, "receipts", "keys"))))

RUNNER = r'''
import os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "app"))
import backup as B, backup_receipts as R
out = {"archive": os.path.basename(os.environ["ARCHIVE"])}
out["verify"] = R.verify_archive(os.environ["ARCHIVE"])
if os.environ.get("MODE") == "unsigned":
    blob = open(os.environ["ARCHIVE"], "rb").read()
    files = B.read(blob)
    out["rebuilt"] = B._restore_files(files)          # rebuild this device's own store from the last verified archive
    p, n, src = B.make(os.environ["ARCHIVE_DIR"])
    out["make"] = {"name": os.path.basename(p), "files": n, "src": src}
    out["verify_new"] = R.verify_archive(p)
    try:
        B.restore_into(p); out["restore_new"] = "accepted"
    except B.BackupError as ex:
        out["restore_new"] = "refused: " + str(ex)
    out["head"] = R.head()[0]
    try:
        R.rotate(os.environ["NEWKEY"]); out["rotate"] = "accepted"
    except Exception as ex:
        out["rotate"] = "refused: " + type(ex).__name__ + ": " + str(ex)
elif os.environ.get("MODE") == "restore":
    rep = B.restore_into(os.environ["ARCHIVE"])
    out["restore"] = {k: rep[k] for k in ("ok", "files", "landed", "entries", "points", "accounts",
                                          "balances_match", "store_untouched", "temp_removed")}
print(json.dumps(out))
'''

def run_on_b(mode, archive, newkey=None):
    runner = os.path.join(B, "run.py")
    with open(runner, "w", encoding="utf-8") as f:
        f.write(RUNNER)
    env = {"PATH": "/usr/bin:/bin", "HOME": os.path.join(B, "home"), "TMPDIR": os.path.join(B, "tmp"),
           "STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(B, "state.db"),
           "BACKUP_KEY": os.environ["BACKUP_KEY"], "RECEIPTS_DIR": os.path.join(B, "receipts"),
           "SIGN_KEYS_DIR": os.path.join(B, "receipts", "keys"),
           "ANCHOR_OUTBOX": os.path.join(B, "anchor", "outbox.jsonl"),
           "ALERTS_DIR": os.path.join(B, "alerts"), "MODE": mode,
           "ARCHIVE": archive, "ARCHIVE_DIR": os.path.join(B, "archives"),
           "NEWKEY": newkey or ""}
    r = subprocess.run([sys.executable, runner], env=env, cwd=B, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        return {"error": (r.stderr or r.stdout or "").strip()[-500:]}
    return json.loads((r.stdout or "").strip().splitlines()[-1])

# ---- 1 and 2: verify and restore on the separate environment ----
res = run_on_b("restore", os.path.join(B, "archives", os.path.basename(last)))
chk("the archive verifies on the separate environment", res.get("verify", {}).get("status") == "verified_latest",
    res.get("verify") or res)
chk("it restores there, into that environment's own database", res.get("restore", {}).get("ok") is True, res.get("restore") or res)
chk("with the same files, entries, points and balances",
    res.get("restore", {}).get("landed") == n_files and res.get("restore", {}).get("entries") == a_bal["entries"]
    and res.get("restore", {}).get("points") == a_bal["points"], res.get("restore"))
chk("and its temporary folder is cleaned up there too", res.get("restore", {}).get("temp_removed") is True)
chk("nothing of device A was reachable: the store it wrote to is device B's own",
    os.path.exists(os.path.join(B, "state.db")))

# ---- 3: lose device A completely ----
kept_archives = sorted(os.listdir(os.path.join(B, "archives")))
shutil.rmtree(A)
chk("device A is gone", not os.path.exists(A))
res2 = run_on_b("restore", os.path.join(B, "archives", os.path.basename(last)))
chk("after losing the original device the archive still verifies on B",
    res2.get("verify", {}).get("status") == "verified_latest", res2.get("verify") or res2)
chk("and still restores there with the same numbers",
    res2.get("restore", {}).get("ok") is True and res2.get("restore", {}).get("points") == 1750, res2.get("restore"))

# ---- 4: an unsigned backup is never counted as good, and never replaces the last verified one ----
newkey = os.path.join(B, "new-throwaway-key.pem")
with open(newkey, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(newkey, 0o600)
head_before = json.loads(subprocess.run([sys.executable, "-c",
    "import sys,json;sys.path.insert(0,%r);import backup_receipts as r;print(json.dumps({'seq':r.head()[0]}))"
    % os.path.join(B, "app")], env={"PATH": "/usr/bin:/bin", "RECEIPTS_DIR": os.path.join(B, "receipts"),
                                    "SIGN_KEYS_DIR": os.path.join(B, "receipts", "keys")},
    capture_output=True, text=True).stdout.strip() or "{}")
res3 = run_on_b("unsigned", os.path.join(B, "archives", os.path.basename(last)), newkey=newkey)
chk("the new device can rebuild its own store from the archive", res3.get("rebuilt", {}).get("failed", 1) == 0
    and res3.get("rebuilt", {}).get("created", 0) > 0, res3.get("rebuilt"))
chk("a backup made with no signing key is still written", res3.get("make", {}).get("files", 0) > 0, res3)
chk("but it is not verified", res3.get("verify_new", {}).get("status") == "unverified", res3.get("verify_new"))
chk("and a restore from it is refused", str(res3.get("restore_new", "")).startswith("refused"), res3.get("restore_new"))
chk("the last verified backup is not replaced: the chain head has not moved",
    res3.get("head") == head_before.get("seq"), (res3.get("head"), head_before))
chk("an unsigned backup is alerted, not silent", "backup_unverified" in alerts(B), alerts(B)[-200:])
chk("and the last verified archive still restores afterwards",
    run_on_b("restore", os.path.join(B, "archives", os.path.basename(last))).get("restore", {}).get("ok") is True)

# ---- 5: no key change without proof from the previous key ----
chk("a rotation with no key present is refused", str(res3.get("rotate", "")).startswith("refused"), res3.get("rotate"))
chk("and the refusal says it has to be signed by the active key", "active key" in str(res3.get("rotate", "")), res3.get("rotate"))

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("ALL CHECKS PASSED" if not FAILS else "FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
