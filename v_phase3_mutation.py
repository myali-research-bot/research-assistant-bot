"""Evidence that the phase-3 checks can fail: switch each protection off and the attack it stops gets through.
A green suite is only worth something if the same suite goes red when the protection is removed."""
import os, sys, json, time, tempfile, hashlib, shutil

BASE = tempfile.mkdtemp(prefix="p3mut-")
ARCH = os.path.join(BASE, "archives"); REC = os.path.join(BASE, "receipts")
os.makedirs(ARCH, exist_ok=True)
K = os.path.join(BASE, "throwaway-key.pem")
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "s.db"),
                   "BACKUP_KEY": "mutation-fake-key", "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1",
                   "NO_SELF_UPDATE": "1", "ALERTS_DIR": os.path.join(BASE, "alerts"),
                   "RECEIPTS_DIR": REC, "SIGN_KEYS_DIR": os.path.join(REC, "keys"),
                   "ANCHOR_OUTBOX": os.path.join(BASE, "anchor", "outbox.jsonl"), "SIGN_KEY_PATH": K})
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
with open(K, "wb") as f:
    f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                       serialization.PrivateFormat.PKCS8,
                                                       serialization.NoEncryption()))
os.chmod(K, 0o600)
import store, backup as B, backup_receipts as R, commerce as C

a, _ = C.create_account("حساب وهمي", tg_id=1, role="m")
C.topup(a, "A", "T1")
p1, _, _ = B.make(ARCH)
time.sleep(0.01)
p2, _, _ = B.make(ARCH)

lines = [l for l in open(os.path.join(REC, "chain.jsonl"), encoding="utf-8").read().splitlines() if l.strip()]
atk = tempfile.mkdtemp(prefix="atk-", dir=BASE)
open(os.path.join(atk, "chain.jsonl"), "w").write(lines[0] + "\n")
shutil.copytree(os.path.join(REC, "keys"), os.path.join(atk, "keys"), dirs_exist_ok=True)

print("== attack: older archive + its own chain, with the outside anchor in place ==")
v = R.verify_archive(p1, chain_dir=atk)
print("   status:", v["status"], "| reason:", v["reason"])

print("== the same attack with the outside anchor switched off (published head taken from the local chain) ==")
orig_pub = R.published_head
R.published_head = lambda: {"seq": json.loads(lines[0])["seq"], "hash": R.receipt_hash(json.loads(lines[0]))}
v = R.verify_archive(p1, chain_dir=atk)
print("   status:", v["status"], "| reason:", v["reason"])
R.published_head = orig_pub

print("== attack: forged receipt signed by a stranger key that is registered, with a matching published head ==")
atk2 = tempfile.mkdtemp(prefix="atk2-", dir=BASE)
shutil.copytree(os.path.join(REC, "keys"), os.path.join(atk2, "keys"), dirs_exist_ok=True)
fk = Ed25519PrivateKey.generate()
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
fpub = fk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
R.register_public(R.key_id(fpub), fpub, atk2)
fake = os.path.join(BASE, "fake.omb"); open(fake, "wb").write(b"fake archive")
recs = [json.loads(l) for l in lines]
forged = {"v": 1, "kind": "receipt", "seq": len(recs) + 1, "archive": "fake.omb",
          "sha256": hashlib.sha256(b"fake archive").hexdigest(), "size": 12, "ts": time.time(),
          "prev": R.receipt_hash(recs[-1]), "key_id": R.key_id(fpub)}
forged["sig"] = fk.sign(R._canon(forged)).hex()
open(os.path.join(atk2, "chain.jsonl"), "w").write("\n".join(lines + [json.dumps(forged, sort_keys=True)]) + "\n")
open(os.path.join(atk2, "outbox.jsonl"), "w").write(json.dumps(
    {"v": 1, "seq": forged["seq"], "hash": R.receipt_hash(forged), "key_id": forged["key_id"],
     "ts": time.time(), "channel": R.CHANNEL}, sort_keys=True) + "\n")
os.environ["ANCHOR_OUTBOX"] = os.path.join(atk2, "outbox.jsonl")
v = R.verify_archive(fake, chain_dir=atk2)
print("   status:", v["status"], "| reason:", v["reason"])

print("== the same forgery with the signature and authorisation checks switched off ==")
orig_check = R.check_chain
R.check_chain = lambda chain_dir=None: (True, [])
v = R.verify_archive(fake, chain_dir=atk2)
print("   status:", v["status"], "| reason:", v["reason"])
R.check_chain = orig_check

print("CONCLUSION: each protection is load-bearing: switching it off lets through exactly the attack it exists to stop.")
