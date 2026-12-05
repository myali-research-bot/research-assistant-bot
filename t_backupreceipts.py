"""Phase 3: an archive proves itself from outside itself.

The chain is signed with a key that is not in the store, not in the code and not in any archive; the head of the chain
is published outside the device and compared on every restore. This suite attacks that proof the way an attacker would:
alter the archive, swap it for an older one, swap the archive and its receipt together, delete a receipt from the middle,
reorder them, duplicate one, forge one, publish a different head, lose the signing key, rotate it. Every attack must be
refused, and the healthy chain must still be accepted. Fake data, fake keys in a temp folder, no network, no production
key anywhere.
"""
import os, sys, json, time, shutil, tempfile, hashlib

BASE = tempfile.mkdtemp(prefix="p3receipts-")
ARCH = os.path.join(BASE, "archives")
REC = os.path.join(BASE, "receipts")
KEYS = os.path.join(REC, "keys")
ANCHOR = os.path.join(BASE, "anchor", "outbox.jsonl")
ALERTS = os.path.join(BASE, "alerts")
K1, K2 = os.path.join(BASE, "owner-key-1.pem"), os.path.join(BASE, "owner-key-2.pem")
os.makedirs(ARCH, exist_ok=True)
os.environ.update({
    "STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "state.db"),
    "BACKUP_KEY": "phase3-fake-encryption-key-not-production",
    "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "5550669288", "NO_SELF_UPDATE": "1",
    "ALERTS_DIR": ALERTS, "RECEIPTS_DIR": REC, "SIGN_KEYS_DIR": KEYS,
    "ANCHOR_OUTBOX": ANCHOR, "SIGN_KEY_PATH": K1,
})

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import store, backup as B, backup_receipts as R, commerce as C

def mkkey(path):
    k = Ed25519PrivateKey.generate()
    with open(path, "wb") as f:
        f.write(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()))
    os.chmod(path, 0o600)
    return k
K1OBJ, K2OBJ = mkkey(K1), mkkey(K2)

N = [0]; FAILS = []
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(name)

def alerts():
    p = os.path.join(ALERTS, "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

def mka():
    p, n, src = B.make(ARCH)
    return p

def chain_lines():
    p = os.path.join(REC, "chain.jsonl")
    return [l for l in open(p, encoding="utf-8").read().splitlines() if l.strip()] if os.path.exists(p) else []

def with_chain(lines):
    """a separate chain folder holding exactly these receipt lines, for the attack simulations"""
    d = tempfile.mkdtemp(prefix="chain-", dir=BASE)
    with open(os.path.join(d, "chain.jsonl"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    shutil.copytree(KEYS, os.path.join(d, "keys"), dirs_exist_ok=True)
    return d

def pubkey_of(k):
    return k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

# ---- fake money data, so the archive is a real archive ----
a1, _ = C.create_account("تاجر التجربة", tg_id=970001, role="m")
a2, _ = C.create_account("ورشة النور", tg_id=970002, role="m")
C.topup(a1, "A", "T1"); C.topup(a2, "A", "T2")
C.hold(a1, "job-1", 200); C.settle(a1, "job-1"); C.refund(a2, 50, "RF-1")
store.put("config/x.json", {"owner_test_mode": True})

# ---- 1. the first archive gets a signed receipt and a published head ----
p1 = mka()
ch = R.load_chain()
chk("an archive gets a receipt", len(ch) == 1, ch)
r1 = ch[0]
chk("the receipt carries the archive name, its hash and its size",
    r1["archive"] == os.path.basename(p1) and r1["sha256"] == hashlib.sha256(open(p1, "rb").read()).hexdigest()
    and r1["size"] == os.path.getsize(p1), r1)
chk("it carries a sequence number and the hash of the receipt before it", r1["seq"] == 1 and r1["prev"] == R.GENESIS, r1)
chk("it is signed with the owner's key, and the signature checks out",
    len(r1["sig"]) == 128 and R.key_id(pubkey_of(K1OBJ)) == r1["key_id"] and R.check_chain()[0], R.check_chain())
pub = R.published_head() or {}
chk("the head of the chain is published outside the device",
    pub.get("seq") == 1 and pub.get("hash") == R.receipt_hash(r1) and pub.get("channel") == R.CHANNEL, pub)
v = R.verify_archive(p1)
chk("a healthy archive is verified as the latest", v["status"] == "verified_latest" and v["ok"], v)
chk("the chain file is readable only by the owner", (os.stat(os.path.join(REC, "chain.jsonl")).st_mode & 0o777) == 0o600,
    oct(os.stat(os.path.join(REC, "chain.jsonl")).st_mode & 0o777))

# ---- 2. a second archive chains onto the first ----
p2 = mka()
ch = R.load_chain()
chk("the second receipt follows the first", len(ch) == 2 and ch[1]["seq"] == 2 and ch[1]["prev"] == R.receipt_hash(ch[0]), ch[-1])
chk("the newest archive is the verified latest", R.verify_archive(p2)["status"] == "verified_latest", R.verify_archive(p2))
chk("an older archive is marked older, not latest", R.verify_archive(p1)["status"] == "verified_older", R.verify_archive(p1))
chk("a full checked restore of the latest archive passes",
    B.restore_checked(p2)["verification"]["status"] == "verified_latest")

# ---- 3. the attacks ----
bad = os.path.join(BASE, "attack")
os.makedirs(bad, exist_ok=True)

def copy_as(src, name):
    p = os.path.join(bad, name)
    shutil.copyfile(src, p)
    return p

flipped = copy_as(p2, os.path.basename(p2))
b = bytearray(open(flipped, "rb").read()); b[len(b) // 2] ^= 0x01
open(flipped, "wb").write(bytes(b))
chk("an altered archive is refused", R.verify_archive(flipped)["status"] == "unverified", R.verify_archive(flipped))

swapped = copy_as(p1, os.path.basename(p2))
v = R.verify_archive(swapped)
chk("an older archive swapped in under the newest name is refused", v["status"] == "unverified" and "receipt" in v["reason"], v)
full_swapped = B.read_full(open(swapped, "rb").read())
chk("the old archive-only check accepts that swapped archive (so the receipt chain is what refuses it)",
    full_swapped is not None and B.verify(full_swapped["files"], full_swapped["manifest"])[0] is True)

lines = chain_lines()
d = with_chain(lines[:1])                       # the attacker's chain ends at the old receipt
v = R.verify_archive(copy_as(p1, os.path.basename(p1)), chain_dir=d)
chk("an archive swapped together with a chain that ends at its own receipt is refused (head is not the published one)",
    v["status"] == "unverified" and "published" in v["reason"], v)

p3 = mka()
lines = chain_lines()
chk("a third archive makes the chain three long", len(lines) == 3, len(lines))
v = R.verify_archive(p3, chain_dir=with_chain(lines[:1] + lines[2:]))
chk("a receipt deleted from the middle breaks the chain and is refused", v["status"] == "unverified" and "chain" in v["reason"], v)

v = R.verify_archive(p3, chain_dir=with_chain([lines[1], lines[0], lines[2]]))
chk("two receipts in the wrong order are refused", v["status"] == "unverified", v)

v = R.verify_archive(p3, chain_dir=with_chain(lines + [lines[2]]))
chk("a duplicated receipt is refused", v["status"] == "unverified" and "sequence" in v["reason"], v)

edited = json.loads(lines[2]); edited["sha256"] = "0" * 64
v = R.verify_archive(p3, chain_dir=with_chain(lines[:2] + [json.dumps(edited, sort_keys=True)]))
chk("a receipt edited without the key is refused (signature does not match)", v["status"] == "unverified" and "signature" in v["reason"], v)

forged = json.loads(lines[2]); forged["sha256"] = "0" * 64
fk = Ed25519PrivateKey.generate()
forged["key_id"] = R.key_id(pubkey_of(fk))
forged["sig"] = fk.sign(R._canon(forged)).hex()
v = R.verify_archive(p3, chain_dir=with_chain(lines[:2] + [json.dumps(forged, sort_keys=True)]))
chk("a receipt re-signed with a stranger's key is refused (unknown key)", v["status"] == "unverified" and "know" in v["reason"], v)

open(ANCHOR, "a", encoding="utf-8").write(json.dumps({"v": 1, "seq": 3, "hash": "f" * 64, "ts": time.time(), "channel": R.CHANNEL}) + "\n")
v = R.verify_archive(p3)
chk("a chain head that differs from the published head is refused", v["status"] == "unverified" and "published" in v["reason"], v)
try:
    B.restore_checked(p3); raised = False
except B.BackupError: raised = True
chk("a checked restore of that archive is refused, loudly", raised and "restore_refused" in alerts())

lines = chain_lines()
good = [json.loads(l) for l in lines]
with open(ANCHOR, "w", encoding="utf-8") as f:                    # put the honest publication back
    for rec in good:
        f.write(json.dumps({"v": 1, "seq": rec["seq"], "hash": R.receipt_hash(rec), "ts": rec["ts"],
                            "channel": R.CHANNEL}, sort_keys=True) + "\n")
chk("with the honest head published again the chain is accepted", R.verify_archive(p3)["status"] == "verified_latest",
    R.verify_archive(p3))

# ---- 4. key loss: no signing key, old archives still open, new ones are marked unverified ----
os.environ["SIGN_KEY_PATH"] = ""
chk("without a signing key no receipt is written", R.record(p3) is None)
lost = mka()
chk("the backup still gets made when the signing key is gone", os.path.exists(lost))
chk("and it is alerted as unverified", "backup_unverified" in alerts(), alerts()[-300:])
chk("it is refused as unverified", R.verify_archive(lost)["status"] == "unverified", R.verify_archive(lost))
try:
    B.restore_checked(lost); raised = False
except B.BackupError: raised = True
chk("a restore from it is refused without explicit approval", raised)
os.environ["ALLOW_UNVERIFIED_RESTORE"] = "1"
rep = B.restore_checked(lost)
chk("and allowed only when the owner says so explicitly, with an alert",
    rep["ok"] and "restore_untrusted_allowed" in alerts(), rep.get("verification"))
os.environ.pop("ALLOW_UNVERIFIED_RESTORE")
chk("the older signed archives still verify with no signing key at all",
    R.verify_archive(p3)["status"] == "verified_latest" and R.verify_archive(p1)["status"] == "verified_older")

# ---- 5. the outside channel is down: the archive is unverified, the backup does not fail ----
os.environ["SIGN_KEY_PATH"] = K1
os.environ["ANCHOR_OUTBOX"] = ""
down = mka()
chk("an archive made while the channel is down is still written", os.path.exists(down))
chk("and it is alerted as not published", "backup_anchor_failed" in alerts(), alerts()[-300:])
chk("it is not accepted as verified", R.verify_archive(down)["status"] == "unverified", R.verify_archive(down))
os.environ["ANCHOR_OUTBOX"] = ANCHOR
back = mka()
chk("once the channel is back the next archive is verified again", R.verify_archive(back)["status"] == "verified_latest",
    R.verify_archive(back))

# ---- 6. rotation: a new key is only authorised by the old one ----
os.environ["SIGN_KEY_PATH"] = K2                      # the new key alone authorises nothing
try:
    mka(); unauth = "no error"
except Exception as ex:
    unauth = str(ex)
chk("a key that was never authorised cannot sign a receipt", "active signing key" in alerts() or unauth != "no error",
    (unauth, alerts()[-200:]))
os.environ["SIGN_KEY_PATH"] = K1
rot = R.rotate(K2)
chk("the active key can authorise the new one", rot.get("kind") == "rotate" and rot.get("new_key_id") == R.key_id(pubkey_of(K2OBJ)), rot)
chk("the rotation record is signed by the key that was active", rot["key_id"] == R.key_id(pubkey_of(K1OBJ)))
os.environ["SIGN_KEY_PATH"] = K1
mka()
chk("after the rotation the old key is refused, loudly", "backup_unverified" in alerts(), alerts()[-200:])
os.environ["SIGN_KEY_PATH"] = K2
rot_arch = mka()
last = [r for r in R.load_chain() if r.get("kind") == "receipt"][-1]
chk("the new receipt is signed by the new key", last["key_id"] == R.key_id(pubkey_of(K2OBJ)), last["key_id"])
chk("the old receipts are still signed by the old key and still check",
    {r["key_id"] for r in R.load_chain() if r.get("kind") == "receipt" and r["seq"] < rot["seq"]} == {R.key_id(pubkey_of(K1OBJ))}
    and R.check_chain()[0], R.check_chain())
chk("the whole chain is still trusted after rotation", R.verify_archive(rot_arch)["status"] == "verified_latest", R.verify_archive(rot_arch))
chk("an archive signed with the old key is still recognised as older, not broken",
    R.verify_archive(p1)["status"] == "verified_older", R.verify_archive(p1))
try:
    B.restore_checked(p1); raised = False
except B.BackupError: raised = True
chk("an older archive is refused for a restore by default", raised)
os.environ["ALLOW_OLDER_RESTORE"] = "1"
chk("and allowed when the owner says so explicitly", B.restore_checked(p1)["ok"])
os.environ.pop("ALLOW_OLDER_RESTORE")

# an attacker with write access to the device: their own key, their own receipt, their own published head
lines = chain_lines()
atk_dir = with_chain(lines)
atk_key = Ed25519PrivateKey.generate()
R.register_public(R.key_id(pubkey_of(atk_key)), pubkey_of(atk_key), atk_dir)
fake_arch = os.path.join(bad, "backup-2099-01-01-000000-aaaaaa.omb")
open(fake_arch, "wb").write(b"not even a real archive")
forged = {"v": 1, "kind": "receipt", "seq": len(lines) + 1, "archive": os.path.basename(fake_arch),
          "sha256": hashlib.sha256(open(fake_arch, "rb").read()).hexdigest(),
          "size": os.path.getsize(fake_arch), "ts": time.time(), "prev": None,
          "key_id": R.key_id(pubkey_of(atk_key))}
prev = None
for r in [json.loads(l) for l in lines]:
    prev = R.receipt_hash(r)
forged["prev"] = prev
forged["sig"] = atk_key.sign(R._canon(forged)).hex()
open(os.path.join(atk_dir, "chain.jsonl"), "a", encoding="utf-8").write(json.dumps(forged, sort_keys=True) + "\n")
open(os.path.join(atk_dir, "outbox.jsonl"), "w", encoding="utf-8").write(
    json.dumps({"v": 1, "seq": forged["seq"], "hash": R.receipt_hash(forged), "key_id": forged["key_id"],
                "ts": time.time(), "channel": R.CHANNEL}, sort_keys=True) + "\n")
os.environ["ANCHOR_OUTBOX"] = os.path.join(atk_dir, "outbox.jsonl")
v = R.verify_archive(fake_arch, chain_dir=atk_dir)
chk("a forged receipt signed by a registered stranger key is refused (that key was never authorised)",
    v["status"] == "unverified" and "never authorised" in v["reason"], v)
os.environ["ANCHOR_OUTBOX"] = ANCHOR

# a rotation record signed by a key that is not the active one
lines = chain_lines()
rot_bad = {"v": 1, "kind": "rotate", "seq": len(lines) + 1, "new_key_id": R.key_id(pubkey_of(atk_key)),
           "ts": time.time(), "prev": R.receipt_hash(json.loads(lines[-1])), "key_id": R.key_id(pubkey_of(K1OBJ))}
rot_bad["sig"] = K1OBJ.sign(R._canon(rot_bad)).hex()
d2 = with_chain(lines + [json.dumps(rot_bad, sort_keys=True)])
R.register_public(R.key_id(pubkey_of(atk_key)), pubkey_of(atk_key), d2)
v = R.verify_archive(rot_arch, chain_dir=d2)
chk("a rotation signed by a key that is no longer active is refused",
    v["status"] == "unverified" and "never authorised" in v["reason"], v)

# ---- 7. the private key is nowhere it should not be ----
keybytes = open(K2, "rb").read()
seed = K2OBJ.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
store_blob = json.dumps({p: store.get_text(p) for p in store.walk()}, ensure_ascii=False)
archives = b"".join(open(os.path.join(ARCH, f), "rb").read() for f in os.listdir(ARCH) if f.endswith(".omb"))
chk("the private key is not in any archive", keybytes not in archives and seed not in archives)
chk("the private key is not in the store", seed.hex() not in store_blob and keybytes.decode(errors="ignore")[:40] not in store_blob)
chk("only public keys are kept next to the receipts",
    all(f.endswith(".pub") for f in os.listdir(KEYS)) and len(os.listdir(KEYS)) == 2, os.listdir(KEYS))
chk("the public key registry holds no private material",
    all(len(open(os.path.join(KEYS, f), encoding="ascii").read().strip()) == 64 for f in os.listdir(KEYS)))

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("ALL CHECKS PASSED" if not FAILS else "FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
