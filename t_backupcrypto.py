"""Phase 5: the archive is sealed by a real library, behind a versioned header, with a key id — and no old archive is lost.

What this suite has to prove, because a mistake here costs every archive ever made:
- a new archive is sealed by the library, and the payload really is that library's own format (checked by decrypting it
  with the library directly, not through our wrapper);
- the header says which version, which algorithm and which key; an unknown version is refused by name, not guessed;
- the old hand-built format still opens, for ever, through its own read-only path, and the new path refuses it (so the
  two can never be confused);
- a key is never invented and never written down: no key in the environment means no archive;
- a key registry outside the store holds ids and public halves only, and refuses to retire a key an archive still needs;
- rotation: a new archive under a new key, the old archive still opens with the old key, and re-encryption produces a new
  file without touching the old one.

Fake data and throwaway keys only. The two fixtures under testdata/ are a v1-format archive and a v2-format archive made
here, so a future change that breaks either one fails this suite.
"""
import os, sys, json, time, zlib, hmac, hashlib, shutil, tempfile, subprocess

BASE = tempfile.mkdtemp(prefix="p5crypto-")
KEYS = os.path.join(BASE, "enc-keys")
REC = os.path.join(BASE, "receipts")
ARCH = os.path.join(BASE, "archives")
ALERTS = os.path.join(BASE, "alerts")
for d in (KEYS, REC, ARCH):
    os.makedirs(d, exist_ok=True)
KEY_A = "phase5-fake-key-a-not-production"
KEY_B = "phase5-fake-key-b-not-production"
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "s.db"),
                   "BACKUP_KEY": KEY_A, "BACKUP_KEYS_DIR": KEYS, "RECEIPTS_DIR": REC,
                   "ALERTS_DIR": ALERTS, "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1", "NO_SELF_UPDATE": "1",
                   "OMB_CRYPTO": "aes"})

# a throwaway signing key, so archives made here carry receipts like a real one (re-encryption only accepts those)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
_SK = os.path.join(BASE, "sign.pem")
with open(_SK, "wb") as _f:
    _f.write(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
                                                         serialization.PrivateFormat.PKCS8,
                                                         serialization.NoEncryption()))
os.environ.update({"SIGN_KEY_PATH": _SK, "ANCHOR_OUTBOX": os.path.join(BASE, "anchor.json")})

import store, backup as B, backup_crypto as BC, commerce as C

N = [0]; FAILS = []
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(name)

def alerts():
    p = os.path.join(ALERTS, "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

# ---- 1. what the host can do, and which backend it writes with ----
st = B.crypto_status()
chk("the host reports which encryption libraries it actually has", set(st) == {"age", "aes", "write_with"} and st["aes"], st)
chk("with OMB_CRYPTO=aes the writer is AES-256-GCM", st["write_with"] == BC.ALG_AES, st)

# ---- 2. a new archive is sealed by the library, with a header ----
data = b"the archive payload" * 10
blob = BC.seal(data, KEY_A)
h = BC.header(blob)
chk("a sealed archive starts with the new version marker", blob[:4] == BC.MAGIC, blob[:4])
chk("its header names the version, the algorithm and the key id",
    h.get("v") == 2 and h.get("alg") == BC.ALG_AES and h.get("key_id") == BC.key_id(KEY_A, BC.ALG_AES), h)
chk("it carries the KDF and nonce parameters it needs",
    (h.get("kdf") or {}).get("name") == "hkdf-sha256" and len(h.get("nonce") or "") == 24, h)
chk("it opens again", BC.open_any(blob, [KEY_A])[0] == data)

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
n = int.from_bytes(blob[4:8], "big")
hdr_raw, payload = blob[8:8 + n], blob[8 + n:]
direct = AESGCM(BC._hkdf(KEY_A, bytes.fromhex(h["kdf"]["salt"]))).decrypt(
    bytes.fromhex(h["nonce"]), payload, hdr_raw)
chk("the payload decrypts with the library directly (it is a standard AES-256-GCM message)", direct == data)

# ---- 3. what must be refused ----
chk("a wrong key opens nothing", BC.open_any(blob, [KEY_B])[0] is None)
flip = bytearray(blob); flip[-1] ^= 0x01
chk("one flipped byte is refused", BC.open_any(bytes(flip), [KEY_A])[0] is None)
chk("a truncated archive is refused", BC.open_any(blob[:-5], [KEY_A])[0] is None)
chk("an empty file is refused", BC.open_any(b"", [KEY_A])[0] is None)
tampered = bytearray(blob)
tampered[10] = ord("9") if tampered[10] != ord("9") else ord("8")
chk("a changed header is refused (it is authenticated with the ciphertext)", BC.open_any(bytes(tampered), [KEY_A])[0] is None)

_uh = json.dumps({"v": 3, "alg": BC.ALG_AES, "key_id": "x"}).encode()
unknown = BC.MAGIC + len(_uh).to_bytes(4, "big") + _uh + b"payload"
chk("an unknown version is refused with a reason that names it", "unknown archive version" in BC.describe(unknown), BC.describe(unknown))
chk("and it opens nothing", BC.open_any(unknown, [KEY_A])[0] is None)

# ---- 4. the old format still opens, and only through its own path ----
v1 = open("testdata/v1-archive.omb", "rb").read()
V1KEY = "fixture-v1-key-not-production"
os.environ["OLD_BACKUP_KEY"] = V1KEY
os.environ["BACKUP_KEY"] = KEY_A
chk("the old v1 archive is recognised as v1", BC.header(v1).get("v") == 1, BC.header(v1))
chk("the new read path refuses the v1 format outright", BC.open_any(v1, [V1KEY])[0] is None)
chk("the v1 archive still opens through the legacy read path", B._legacy_unseal(v1, V1KEY) is not None)
d1 = B.read_full(v1)
chk("and it is read end to end, with its files", isinstance(d1, dict) and len(d1["files"]) == 2, d1 and list(d1.get("files", {})))
chk("the v1 archive still rebuilds its balances", B.balances(d1["files"])["points"] == 100, B.balances(d1["files"]))
os.environ.pop("OLD_BACKUP_KEY")

v2 = open("testdata/v2-archive.omb", "rb").read()
V2KEY = "fixture-v2-key-not-production"
os.environ["BACKUP_KEY"] = V2KEY
chk("the v2 fixture opens with its own key", B.read(v2) is not None)
chk("and not with a different key", BC.open_any(v2, [KEY_A])[0] is None)

# ---- 5. no key, no archive; and no key is ever written down ----
os.environ.pop("BACKUP_KEY")
try:
    B.make(ARCH); refused = False
except Exception as ex:
    refused = "BACKUP_KEY" in str(ex) or "no archive key" in str(ex)
chk("with no key in the environment the backup is refused", refused)
chk("and nothing was written", not [f for f in os.listdir(ARCH) if f.endswith(".omb")], os.listdir(ARCH))
chk("no key file was created in the store", not any("key" in p for p in store.walk()), store.walk()[:5])
os.environ["BACKUP_KEY"] = KEY_A

# ---- 6. the key registry: ids and public halves only ----
rec = BC.register(KEY_A)
chk("the key registry records the key id and the algorithm",
    rec["key_id"] == BC.key_id(KEY_A, BC.ALG_AES) and rec["alg"] == BC.ALG_AES, rec)
kf = os.path.join(KEYS, rec["key_id"] + ".json")
chk("the registry file is 600 and its folder 700",
    oct(os.stat(kf).st_mode & 0o777) == "0o600" and oct(os.stat(KEYS).st_mode & 0o777) == "0o700",
    (oct(os.stat(kf).st_mode & 0o777), oct(os.stat(KEYS).st_mode & 0o777)))
body = open(kf, encoding="utf-8").read()
chk("the registry holds no part of the key", KEY_A not in body and BC._hkdf(KEY_A, b"omb-key-id", 32).hex() not in body, body)

# ---- 7. rotation without losing anything ----
C.create_account("تاجر التجربة", tg_id=970001, role="m")
a, _ = C.create_account("ورشة النور", tg_id=970002, role="m")
C.topup(a, "A", "T2")
first, n1, src1 = B.make(ARCH)
os.environ["BACKUP_KEY"] = KEY_B
second, n2, src2 = B.make(ARCH)
h1, h2 = BC.header(open(first, "rb").read()), BC.header(open(second, "rb").read())
chk("a rotated key produces a different key id in the header", h1["key_id"] != h2["key_id"], (h1["key_id"], h2["key_id"]))
chk("the archive made with the old key does not open with the new one alone",
    BC.open_any(open(first, "rb").read(), [KEY_B])[0] is None)
os.environ["OLD_BACKUP_KEY"] = KEY_A
chk("but it opens when the old key is still offered", B.read_full(open(first, "rb").read()) is not None)
os.environ.pop("OLD_BACKUP_KEY")
try:
    BC.retire(h1["key_id"], ARCH); refused_retire = False
except BC.CryptoError as ex:
    refused_retire = "still used" in str(ex)
chk("retiring the old key is refused while an archive still needs it", refused_retire)
chk("the registry knows both keys", {e["key_id"] for e in BC.entries()} >= {h1["key_id"], h2["key_id"]}, BC.entries())

# ---- 8. re-encryption: a new file, the old one untouched ----
# only the trusted latest archive can be re-encrypted, so this one is made with the old key, after the rotation
os.environ["BACKUP_KEY"] = KEY_A
third, n3, src3 = B.make(ARCH)
os.environ["BACKUP_KEY"] = KEY_B
os.environ["OLD_BACKUP_KEY"] = KEY_A
chk("the archive to re-encrypt is the trusted latest",
    B.verify_archive(third)["status"] == "verified_latest", B.verify_archive(third))
before = hashlib.sha256(open(third, "rb").read()).hexdigest()
bal_before = B.balances(B.read_full(open(third, "rb").read())["files"])["points"]
newp = B.reencrypt(third, new_secret=KEY_B, out_dir=ARCH)
os.environ.pop("OLD_BACKUP_KEY")
after = hashlib.sha256(open(third, "rb").read()).hexdigest()
chk("re-encryption writes a new archive", os.path.exists(newp) and newp != third, newp)
chk("and leaves the old file exactly as it was", before == after)
chk("the new archive opens with the new key only",
    BC.open_any(open(newp, "rb").read(), [KEY_B])[0] is not None
    and BC.open_any(open(newp, "rb").read(), [KEY_A])[0] is None)
chk("it carries the same files and the same balances",
    B.balances(B.read_full(open(newp, "rb").read())["files"])["points"] == bal_before, bal_before)
os.remove(first); os.remove(third)
retired = BC.retire(h1["key_id"], ARCH)
chk("once no archive needs the old key any more it can be retired", retired["retired"] is True, retired)

# ---- 9. the age backend, on a host that has it ----
AGE_LIB = "/tmp/pyragelib"
if os.path.isdir(AGE_LIB):
    prog = r'''
import os, sys, json
sys.path.insert(0, os.environ["CODE"])
import backup_crypto as BC
import pyrage
ident = pyrage.x25519.Identity.generate()          # a throwaway age identity, made here and thrown away
secret = str(ident)
blob = BC.seal(b"age payload", secret, alg=BC.ALG_AGE)
h = BC.header(blob)
n = int.from_bytes(blob[4:8], "big")
direct = pyrage.decrypt(blob[8+n:], [ident])
print(json.dumps({"alg": h["alg"], "kid": h["key_id"], "roundtrip": BC.open_any(blob, [secret])[0] == b"age payload",
                  "direct": direct == b"age payload", "backend": BC.backend()}))
'''
    env = dict(os.environ, PYTHONPATH=AGE_LIB, CODE=os.path.dirname(os.path.abspath(__file__)), OMB_CRYPTO="age")
    r = subprocess.run([sys.executable, "-c", prog], env=env, capture_output=True, text=True, timeout=120)
    out = json.loads(r.stdout.strip() or "{}") if r.returncode == 0 else {"error": (r.stderr or "")[-400:]}
    chk("the age backend seals and opens", out.get("roundtrip") is True, out)
    chk("the payload is a standard age file (decrypted by pyrage directly)", out.get("direct") is True, out)
    chk("and it reports age as the chosen backend", out.get("alg") == BC.ALG_AGE and out.get("backend") == BC.ALG_AGE, out)
else:
    chk("the age backend is not installed here, so only its absence is checked", True)

env = dict(os.environ, OMB_CRYPTO="age")
env.pop("PYTHONPATH", None)
r = subprocess.run([sys.executable, "-c", "import sys;sys.path.insert(0,%r);import backup_crypto as b;print(b.backend())"
                    % os.path.dirname(os.path.abspath(__file__))], env=env, capture_output=True, text=True)
chk("asking for age when it is not installed refuses with a clear message",
    r.returncode != 0 and "pyrage is not installed" in (r.stderr or ""), (r.returncode, (r.stderr or "")[-200:]))

# ---- 10. a clean environment can still seal and open ----
clean = {"PATH": "/usr/bin:/bin", "HOME": BASE, "TMPDIR": BASE, "OMB_CRYPTO": "aes",
         "CODE": os.path.dirname(os.path.abspath(__file__))}
r = subprocess.run([sys.executable, "-c",
                    "import sys;sys.path.insert(0,%r);import backup_crypto as b;"
                    "k='clean-env-key';z=b.seal(b'x',k);print(b.open_any(z,[k])[0]==b'x')"
                    % clean["CODE"]], env=clean, capture_output=True, text=True)
chk("in an empty environment the library still seals and opens", (r.stdout or "").strip() == "True", (r.returncode, r.stderr[-200:]))

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
print("ALL CHECKS PASSED" if not FAILS else "FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
