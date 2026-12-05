"""Re-encryption under a new key: the gate, the binding to the source, and no file left behind.

What this suite has to prove, because re-encryption is the one operation that can turn an archive nobody vouched for
into an archive that looks vouched for:
- an archive that is not the trusted latest is REFUSED, and nothing is written;
- an unverified archive stays unverified even when the owner opens the gate, so re-encryption never upgrades a source;
- a verified archive re-encrypts into a new archive that carries the sha256, the size and the receipt sequence of the file
  it came from, in the payload AND signed inside the new receipt;
- a failure leaves no new archive and no temporary file, and the source archive is byte-for-byte what it was.

Fake data, throwaway keys, throwaway signing key. The source archive's sha256 and mtime are compared before and after
every case.
"""
import os, sys, json, time, zlib, hashlib, shutil, tempfile

CODE = os.environ.get("OMB_CODE") or os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, CODE)
BASE = tempfile.mkdtemp(prefix="p5rekey-")
KEYS, REC, ARCH, ALERTS = (os.path.join(BASE, x) for x in ("enc-keys", "receipts", "archives", "alerts"))
for d in (KEYS, REC, ARCH, ALERTS):
    os.makedirs(d, exist_ok=True)
KEY_A = "rekey-fake-a-not-production"
KEY_B = "rekey-fake-b-not-production"
os.environ.update({"STORE_BACKEND": "sqlite", "STORE_SQLITE": os.path.join(BASE, "s.db"),
                   "BACKUP_KEY": KEY_A, "BACKUP_KEYS_DIR": KEYS, "RECEIPTS_DIR": REC, "ALERTS_DIR": ALERTS,
                   "TELEGRAM_TOKEN": "1:x", "OWNER_ID": "1", "NO_SELF_UPDATE": "1", "OMB_CRYPTO": "aes"})
os.environ.pop("OLD_BACKUP_KEY", None)
os.environ.pop("ALLOW_UNTRUSTED_REKEY", None)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
SIGN = os.path.join(BASE, "sign.pem")
_k = Ed25519PrivateKey.generate()
with open(SIGN, "wb") as f:
    f.write(_k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()))
os.environ.update({"SIGN_KEY_PATH": SIGN, "ANCHOR_OUTBOX": os.path.join(BASE, "anchor.json")})

import store, backup as B, backup_crypto as BC, commerce as C, backup_receipts as R

N = [0]; FAILS = []
def chk(name, cond, extra=""):
    N[0] += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: FAILS.append(name)

def alerts():
    p = os.path.join(ALERTS, "alerts.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

def snap(p):
    b = open(p, "rb").read()
    st = os.stat(p)
    return hashlib.sha256(b).hexdigest(), len(b), st.st_mtime_ns

def ombs(d=None):
    d = d or ARCH
    return sorted(f for f in os.listdir(d) if f.endswith(".omb"))

# ---- a verified archive to work from ----
C.create_account("متجر وهمي", tg_id=950001, role="m")
a, _ = C.create_account("ورشة وهمية", tg_id=950002, role="m")
C.topup(a, "A", "T5")
first, n1, src1 = B.make(ARCH)
v0 = B.verify_archive(first)
chk("the source archive is the trusted latest", v0["status"] == "verified_latest", v0)
before = snap(first)
bal_before = B.balances(B.read_full(open(first, "rb").read())["files"])["points"]
n_ombs = len(ombs())

# ---- 1. a verified archive re-encrypts under a new key, and the source is untouched ----
os.environ["BACKUP_KEY"] = KEY_B                 # the new key is the environment's key ...
os.environ["OLD_BACKUP_KEY"] = KEY_A             # ... and the old one is still offered to open the source
newp = B.reencrypt(first, new_secret=KEY_B, out_dir=ARCH)
chk("re-encryption writes a new archive", os.path.exists(newp) and newp != first, newp)
chk("the source archive is byte-for-byte what it was", snap(first) == before, (snap(first), before))
chk("the new archive is the trusted latest", B.verify_archive(newp)["status"] == "verified_latest",
    B.verify_archive(newp))
chk("it opens with the new key only",
    BC.open_any(open(newp, "rb").read(), [KEY_B])[0] is not None
    and BC.open_any(open(newp, "rb").read(), [KEY_A])[0] is None)
chk("it carries the same balances", B.balances(B.read_full(open(newp, "rb").read())["files"])["points"] == bal_before)
os.environ.pop("OLD_BACKUP_KEY")

# ---- 2. the binding to the source, in the payload and in the signed receipt ----
src_sha, src_size, _ = before
nf = B.read_full(open(newp, "rb").read())
chk("the payload names the source archive", (nf.get("source") or {}).get("archive") == os.path.basename(first), nf.get("source"))
chk("the payload carries the source sha256 and size",
    (nf.get("source") or {}).get("sha256") == src_sha and (nf.get("source") or {}).get("size") == src_size, nf.get("source"))
chk("the payload carries the source receipt sequence",
    (nf.get("source") or {}).get("seq") == v0["seq"] and (nf.get("source") or {}).get("verified") is True, nf.get("source"))
chain = R.load_chain(REC)
rec = [r for r in chain if r.get("archive") == os.path.basename(newp)][-1]
chk("the new receipt carries source_sha256, source_size and source_seq",
    rec.get("source_sha256") == src_sha and rec.get("source_size") == src_size and rec.get("source_seq") == v0["seq"], rec)
chk("and says the source was verified", rec.get("source_verified") is True, rec.get("source_verified"))
chk("the receipt's own sha256 is the new archive's", rec.get("sha256") == hashlib.sha256(open(newp, "rb").read()).hexdigest())

# the binding is signed: change it in a COPY of the chain and the chain stops verifying
cp = os.path.join(BASE, "receipts-tampered")
shutil.copytree(REC, cp)
pth = os.path.join(cp, "chain.jsonl")
lines = [json.loads(x) for x in open(pth, encoding="utf-8").read().splitlines() if x.strip()]
lines[-1]["source_sha256"] = "0" * 64
with open(pth, "w", encoding="utf-8") as f:
    for r in lines: f.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
okc, problems = R.check_chain(cp)
chk("changing source_sha256 in the receipt breaks the chain", not okc, problems[:2])

# ---- 3. an archive nobody vouched for is refused, and nothing is written ----
os.environ["BACKUP_KEY"] = KEY_A                 # the source is opened with its own key
os.environ.pop("OLD_BACKUP_KEY", None)
d = B.read_full(open(first, "rb").read())
d["files"]["accounts/950002.json"] = json.dumps({"tg": 950002, "points": 999999}, ensure_ascii=False)
d["manifest"] = B.manifest(d["files"])
raw = zlib.compress(json.dumps({k: d[k] for k in ("v", "ts", "name", "files", "manifest", "snapshot") if k in d},
                              ensure_ascii=False).encode(), 9)
forged = os.path.join(ARCH, "forged.omb")
with open(forged, "wb") as f:
    f.write(BC.seal(raw, KEY_A))
chk("the forged archive is not trusted", B.verify_archive(forged)["status"] == "unverified")
before_forged = snap(forged)
count_before = len(ombs())
os.environ["BACKUP_KEY"] = KEY_A
try:
    B.reencrypt(forged, new_secret=KEY_B, out_dir=ARCH); raised = False
except Exception as ex:
    raised = "not trusted" in str(ex)
chk("re-encrypting an unverified archive is refused", raised)
chk("and it is alerted by name", "reencrypt_refused" in alerts(), alerts()[-200:])
chk("and no archive was written", len(ombs()) == count_before, (len(ombs()), count_before))
chk("and the forged file itself is untouched", snap(forged) == before_forged)

# ---- 4. the owner opens the gate explicitly: it goes through, and it stays unverified for ever ----
os.environ["ALLOW_UNTRUSTED_REKEY"] = "1"
os.environ["BACKUP_KEY"] = KEY_B
os.environ["OLD_BACKUP_KEY"] = KEY_A
up = B.reencrypt(forged, new_secret=KEY_B, out_dir=ARCH)
os.environ.pop("ALLOW_UNTRUSTED_REKEY")
os.environ.pop("OLD_BACKUP_KEY")
vu = B.verify_archive(up)
chk("the gate can be opened explicitly, and it is alerted", "reencrypt_untrusted_allowed" in alerts())
chk("but the result is NOT the trusted latest", vu["status"] == "unverified", vu)
chk("and the reason says why", "not verified" in vu["reason"], vu["reason"])
recu = [r for r in R.load_chain(REC) if r.get("archive") == os.path.basename(up)][-1]
chk("and its receipt records source_verified false", recu.get("source_verified") is False, recu.get("source_verified"))
chk("and the payload records it too", (B.read_full(open(up, "rb").read()).get("source") or {}).get("verified") is False)

# ---- 5. a receipted archive whose bytes no longer match its receipt is refused ----
d2 = os.path.join(BASE, "other"); os.makedirs(d2, exist_ok=True)
tampered = os.path.join(d2, os.path.basename(first))
shutil.copy2(first, tampered)
b = bytearray(open(tampered, "rb").read()); b[-1] ^= 0xFF
open(tampered, "wb").write(bytes(b))
chk("a changed archive does not match its receipt", B.verify_archive(tampered)["status"] == "unverified",
    B.verify_archive(tampered)["reason"])
os.environ["BACKUP_KEY"] = KEY_A
try:
    B.reencrypt(tampered, new_secret=KEY_B, out_dir=d2); raised2 = False
except Exception as ex:
    raised2 = "not trusted" in str(ex)
chk("re-encrypting it is refused", raised2)
chk("and nothing was written next to it", [f for f in os.listdir(d2) if f != os.path.basename(first)] == [])

# ---- 6. a failure after writing leaves no archive and no temporary file ----
os.environ["BACKUP_KEY"] = KEY_A                 # a fresh archive, so the gate lets it through and the write really starts
fresh6, _, _ = B.make(ARCH)
os.environ["BACKUP_KEY"] = KEY_B
os.environ["OLD_BACKUP_KEY"] = KEY_A
before_src = snap(fresh6)
count_before = len(ombs())
real_verify = B._verify_written
B._verify_written = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("injected: the write could not be verified"))
try:
    B.reencrypt(fresh6, new_secret=KEY_B, out_dir=ARCH); raised3 = "no error"
except Exception as ex:
    raised3 = str(ex)
B._verify_written = real_verify
left = ombs()
tmps = [f for f in os.listdir(ARCH) if f.startswith(".rekey-") or f.startswith(".tmp-")]
chk("the failure really happened after the write started", "injected" in raised3, raised3)
chk("and leaves no new archive behind", len(left) == count_before, (len(left), count_before))
chk("and no temporary file behind", tmps == [], tmps)
chk("and the source is still untouched", snap(fresh6) == before_src)

# ---- 7. the source changing under the operation is caught ----
os.environ["BACKUP_KEY"] = KEY_A                 # a fresh archive, so it is the latest in the chain again
fresh, _, _ = B.make(ARCH)
os.environ["BACKUP_KEY"] = KEY_B
os.environ["OLD_BACKUP_KEY"] = KEY_A
chk("the fresh archive is the trusted latest", B.verify_archive(fresh)["status"] == "verified_latest")

def _change_then_verify(path, n, keys=None):
    with open(fresh, "ab") as f: f.write(b"x")     # the source moves between the read and the signature
    return real_verify(path, n, keys=keys)
B._verify_written = _change_then_verify
count_before = len(ombs())
try:
    B.reencrypt(fresh, new_secret=KEY_B, out_dir=ARCH); raised4 = False
except Exception as ex:
    raised4 = "changed" in str(ex)
B._verify_written = real_verify
chk("a source that changes during the operation is refused", raised4)
chk("and nothing new is left behind", len(ombs()) == count_before, (len(ombs()), count_before))
chk("and it is alerted", "reencrypt_source_changed" in alerts())
os.environ.pop("OLD_BACKUP_KEY")

# ---- 8. an archive that is byte-authentic but fails its own rules is refused, not re-sealed as if fine ----
os.environ["BACKUP_KEY"] = KEY_A
os.environ.pop("OLD_BACKUP_KEY", None)
base_ok, _, _ = B.make(ARCH)
d = B.read_full(open(base_ok, "rb").read())
led = [p for p in d["files"] if p.startswith("ledger/")][0]
acct = "accounts/%s.json" % led.split("/")[1]     # the account that actually has a ledger to contradict
rec_acct = json.loads(d["files"][acct])
rec_acct["balance"] = 999999                     # a stored balance that the ledger does not derive: byte-authentic, wrong
d["files"][acct] = json.dumps(rec_acct, ensure_ascii=False)
d["manifest"] = B.manifest(d["files"])
raw = zlib.compress(json.dumps({k: d[k] for k in ("v", "ts", "name", "files", "manifest", "snapshot") if k in d},
                              ensure_ascii=False).encode(), 9)
sick = os.path.join(ARCH, "sick.omb")
with open(sick, "wb") as f:
    f.write(BC.seal(raw, KEY_A))
rr = R.record(sick)                              # the owner's key signs it: its bytes really are ours
chk("the sick archive is signed and trusted", rr is not None and B.verify_archive(sick)["status"] == "verified_latest",
    B.verify_archive(sick))
okm, probs = B.verify(d["files"], d["manifest"])
inte = B.integrity(d["files"])
chk("its checksums pass but its own rules do not", okm and not inte["ok"], inte["problems"][:2])
before_sick = snap(sick)
try:
    B.reencrypt(sick, new_secret=KEY_B, out_dir=ARCH); raised6 = "no error"
except Exception as ex:
    raised6 = str(ex)
chk("re-encrypting it is refused before anything is written", "source archive fails its integrity rules" in raised6, raised6)
chk("and it is alerted by name", "reencrypt_source_invalid" in alerts())
chk("and it is left exactly as it was", snap(sick) == before_sick)

# ---- 9. a signed archive whose manifest disagrees with its contents is refused ----
os.environ["BACKUP_KEY"] = KEY_A
base_ok2, _, _ = B.make(ARCH)
d = B.read_full(open(base_ok2, "rb").read())
victim = sorted(d["manifest"]["files"])[0]
d["manifest"]["files"][victim]["sha256"] = "0" * 64   # the checksums no longer describe the files they claim to
raw = zlib.compress(json.dumps({k: d[k] for k in ("v", "ts", "name", "files", "manifest", "snapshot") if k in d},
                              ensure_ascii=False).encode(), 9)
liar = os.path.join(ARCH, "liar.omb")
with open(liar, "wb") as f:
    f.write(BC.seal(raw, KEY_A))
rr2 = R.record(liar)
chk("the archive with a lying manifest is signed and trusted",
    rr2 is not None and B.verify_archive(liar)["status"] == "verified_latest", B.verify_archive(liar))
okm2, probs2 = B.verify(d["files"], d["manifest"])
chk("its checksums do not match its contents", not okm2, probs2[:2])
chk("but its own integrity rules still pass", B.integrity(d["files"])["ok"])
before_liar = snap(liar)
try:
    B.reencrypt(liar, new_secret=KEY_B, out_dir=ARCH); raised7 = "no error"
except Exception as ex:
    raised7 = str(ex)
chk("re-encrypting it is refused before anything is written, on its checksums",
    "source archive fails its own checksums" in raised7, raised7)
chk("and it is left exactly as it was", snap(liar) == before_liar)

# ---- 10. an OMB1 archive has no receipt, so it is refused rather than silently upgraded ----
os.environ["BACKUP_KEY"] = "fixture-v1-key-not-production"
v1 = os.path.join(ARCH, "old-archive.omb")
shutil.copy2(os.path.join(CODE, "testdata", "v1-archive.omb"), v1)
chk("the OMB1 archive opens", B.read(open(v1, "rb").read()) is not None)
chk("but it is unverified", B.verify_archive(v1)["status"] == "unverified")
try:
    B.reencrypt(v1, new_secret=KEY_B, out_dir=ARCH); raised5 = False
except Exception as ex:
    raised5 = "not trusted" in str(ex)
chk("so re-encrypting it is refused, not silently upgraded", raised5)

# ---- 11. a receipt that cannot be written leaves the new archive in place, unverified, and never the source ----
real_token = B.secrets.token_hex
def _names(*seq):
    left = list(seq)
    B.secrets.token_hex = lambda n=32: (left.pop(0) if (n == 3 and left) else real_token(n))
def _unnames():
    B.secrets.token_hex = real_token
def _latest():
    os.environ["BACKUP_KEY"] = KEY_A
    os.environ.pop("OLD_BACKUP_KEY", None)
    f, _, _ = B.make(ARCH)
    os.environ["BACKUP_KEY"] = KEY_B
    os.environ["OLD_BACKUP_KEY"] = KEY_A
    return f

chain_file = os.path.join(REC, "chain.jsonl")
fresh11 = _latest()
chk("the archive for the receipt test is the trusted latest", B.verify_archive(fresh11)["status"] == "verified_latest",
    B.verify_archive(fresh11))
before11 = snap(fresh11)
chain_lines = len(R.load_chain(REC))
before_files = set(ombs())
os.chmod(chain_file, 0o400)                      # a real write failure: the append cannot open the chain
try:
    B.reencrypt(fresh11, new_secret=KEY_B, out_dir=ARCH); raised11 = "no error"
except Exception as ex:
    raised11 = str(ex)
os.chmod(chain_file, 0o600)
new11 = [f for f in ombs() if f not in before_files]
left11 = os.path.join(ARCH, new11[0]) if new11 else None
chk("a receipt that cannot be written is a real failure, and it says the archive was left",
    "left without a verification receipt" in raised11, raised11)
chk("the new archive is LEFT in place, not deleted", len(new11) == 1, (new11, ombs()))
chk("and it is not the trusted latest", bool(left11) and B.verify_archive(left11)["status"] == "unverified",
    left11 and B.verify_archive(left11))
chk("and the reason is that no receipt names it",
    bool(left11) and "no receipt names this archive" in B.verify_archive(left11)["reason"],
    left11 and B.verify_archive(left11)["reason"])
chk("and it is alerted by name, with the path", "reencrypt_leftover_file" in alerts() and (left11 or "x") in alerts(),
    alerts()[-300:])
chk("and no temporary file is left after a receipt failure",
    [f for f in os.listdir(ARCH) if f.startswith(".rekey-")] == [], os.listdir(ARCH))
chk("the source archive is byte-for-byte what it was after a receipt failure", snap(fresh11) == before11,
    (snap(fresh11), before11))
chk("and no receipt was added to the chain", len(R.load_chain(REC)) == chain_lines,
    (len(R.load_chain(REC)), chain_lines))
later11 = _latest()
chk("a later backup does not turn the leftover into a verified archive",
    bool(left11) and B.verify_archive(left11)["status"] == "unverified", left11 and B.verify_archive(left11))
if left11:                                       # the leftover was proven above; test cleanup only
    os.unlink(left11)

# the same with no signing key at all: the archive is still left, unverified
os.environ.pop("SIGN_KEY_PATH", None)
os.environ.pop("SIGN_KEY", None)
before_files = set(ombs())
before11b = snap(later11)
try:
    B.reencrypt(later11, new_secret=KEY_B, out_dir=ARCH); raised12 = "no error"
except Exception as ex:
    raised12 = str(ex)
os.environ["SIGN_KEY_PATH"] = SIGN
new11b = [f for f in ombs() if f not in before_files]
chk("with no signing key the new archive is left too, not deleted",
    len(new11b) == 1 and "left without a verification receipt" in raised12, (raised12, new11b))
chk("and it is unverified as well", new11b and B.verify_archive(os.path.join(ARCH, new11b[0]))["status"] == "unverified",
    new11b)
chk("and the source is untouched after that failure", snap(later11) == before11b)
chk("and no temporary file is left behind", [f for f in os.listdir(ARCH) if f.startswith(".rekey-")] == [])
for f in new11b:
    os.unlink(os.path.join(ARCH, f))

# a file that was already at the output name is never replaced and never deleted
fresh11c = _latest()
before11c = snap(fresh11c)
taken = os.path.join(ARCH, os.path.basename(fresh11c).replace(".omb", "") + "-rekey-c0ffee.omb")
with open(taken, "wb") as f:
    f.write(b"a file that was already here before the operation\n")
before_same = snap(taken)
before_files = set(ombs())
_names("c0ffee", "c0ffef")
os.chmod(chain_file, 0o400)
try:
    B.reencrypt(fresh11c, new_secret=KEY_B, out_dir=ARCH); raised13 = "no error"
except Exception as ex:
    raised13 = str(ex)
os.chmod(chain_file, 0o600)
_unnames()
new11c = [f for f in ombs() if f not in before_files]
chk("the operation failed on the receipt again", "left without a verification receipt" in raised13, raised13)
chk("a file that already had the output name is NOT deleted", os.path.exists(taken))
chk("and its content, size and mtime are unchanged", snap(taken) == before_same, (before_same, snap(taken)))
chk("and the source archive is still untouched", snap(fresh11c) == before11c)
chk("and no temporary file is left behind", [f for f in os.listdir(ARCH) if f.startswith(".rekey-")] == [])
chk("and only the free name got a new archive, left unverified",
    len(new11c) == 1 and os.path.basename(new11c[0]).endswith("-rekey-c0ffef.omb")
    and B.verify_archive(os.path.join(ARCH, new11c[0]))["status"] == "unverified", new11c)
for f in new11c:
    os.unlink(os.path.join(ARCH, f))
# ---- 12. the name is claimed atomically, the O_EXCL fallback is gone, and no other process's file is touched ----
fresh12 = _latest()
before12 = snap(fresh12)
taken2 = os.path.join(ARCH, os.path.basename(fresh12).replace(".omb", "") + "-rekey-d00d00.omb")
with open(taken2, "wb") as f:
    f.write(b"distinctive fake content: this file must survive\n")
before_taken2 = snap(taken2)
_names("d00d00", "d00d01")
ok12 = B.reencrypt(fresh12, new_secret=KEY_B, out_dir=ARCH)
_unnames()
chk("a taken output name is skipped, and the archive is written under a free one",
    os.path.basename(ok12).endswith("-rekey-d00d01.omb") and B.verify_archive(ok12)["status"] == "verified_latest",
    (ok12, B.verify_archive(ok12)))
chk("the file that had the first name keeps its content, size and mtime", snap(taken2) == before_taken2,
    (before_taken2, snap(taken2)))
chk("and the source archive is untouched", snap(fresh12) == before12)

# a file that appears BETWEEN the name check and the publish is not replaced: the publish itself refuses
fresh13 = _latest()
before13 = snap(fresh13)
real_link = os.link
def _appear(srcp, dstp):
    with open(dstp, "wb") as f:                 # another process takes the name at the last moment
        f.write(b"another process wrote this name first\n")
    return real_link(srcp, dstp)
os.link = _appear
before_files = set(ombs())
try:
    B.reencrypt(fresh13, new_secret=KEY_B, out_dir=ARCH); raised14 = "no error"
except Exception as ex:
    raised14 = str(ex)
os.link = real_link
new13 = [f for f in ombs() if f not in before_files]
intruder = [f for f in new13 if open(os.path.join(ARCH, f), "rb").read() == b"another process wrote this name first\n"]
chk("a file that appears at the output name stops the operation", "taken during re-encryption" in raised14, raised14)
chk("and it is alerted by name", "reencrypt_name_taken" in alerts())
chk("and that file is NOT replaced", len(intruder) == 1 and len(new13) == 1, (new13, ombs()))
chk("and no temporary file is left behind", [f for f in os.listdir(ARCH) if f.startswith(".rekey-")] == [])
chk("and the source archive is untouched", snap(fresh13) == before13)
for f in intruder:
    os.unlink(os.path.join(ARCH, f))

# a file another process puts at the output name, byte-identical, is never deleted either
fresh14 = _latest()
before14 = snap(fresh14)
real_rec = B._record_receipt
def _swap_identical(path, name, extra=None):
    blob = open(path, "rb").read()
    os.unlink(path)                              # another process replaces the name with the same bytes
    with open(path, "wb") as f:
        f.write(blob)
B._record_receipt = _swap_identical
before_files = set(ombs())
try:
    B.reencrypt(fresh14, new_secret=KEY_B, out_dir=ARCH); raised15 = "no error"
except Exception as ex:
    raised15 = str(ex)
B._record_receipt = real_rec
new14 = [f for f in ombs() if f not in before_files]
chk("a receipt that never landed still fails the operation", "left without a verification receipt" in raised15, raised15)
chk("a byte-identical file another process put at the name is NOT deleted", len(new14) == 1, (new14, ombs()))
chk("and it is not a verified archive", bool(new14) and B.verify_archive(os.path.join(ARCH, new14[0]))["status"] == "unverified")
chk("and the source archive is untouched", snap(fresh14) == before14)
for f in new14:
    os.unlink(os.path.join(ARCH, f))

# a temporary file that cannot be removed is alerted, and no archive is published
fresh15 = _latest()
before15 = snap(fresh15)
before_files = set(ombs())
real_verify = B._verify_written
real_unlink = os.unlink
def _no_tmp_unlink(path, *a, **k):
    if str(path).endswith(".tmp"):
        raise PermissionError("injected: this temporary file cannot be removed")
    return real_unlink(path, *a, **k)
B._verify_written = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("injected: the write could not be verified"))
os.unlink = _no_tmp_unlink
try:
    B.reencrypt(fresh15, new_secret=KEY_B, out_dir=ARCH); raised16 = "no error"
except Exception as ex:
    raised16 = str(ex)
os.unlink = real_unlink
B._verify_written = real_verify
new15 = [f for f in ombs() if f not in before_files]
tmps15 = [f for f in os.listdir(ARCH) if f.startswith(".rekey-")]
chk("a temporary file that cannot be removed is alerted, not swallowed", "reencrypt_cleanup_failed" in alerts(),
    alerts()[-300:])
chk("and no archive was published when the write check failed", new15 == [], (new15, ombs()))
chk("and the temporary file that could not be removed is still the one this call made", len(tmps15) == 1, tmps15)
chk("and the source archive is untouched", snap(fresh15) == before15)
for f in tmps15:
    real_unlink(os.path.join(ARCH, f))

# no atomic publish available: stop, and write nothing at the final name
fresh16 = _latest()
before16 = snap(fresh16)
before_files = set(ombs())
import errno as _errno
def _no_link(a, b):
    raise OSError(_errno.EOPNOTSUPP, "injected: this filesystem has no hard links")
os.link = _no_link
try:
    B.reencrypt(fresh16, new_secret=KEY_B, out_dir=ARCH); raised17 = "no error"
except Exception as ex:
    raised17 = str(ex)
os.link = real_link
new16 = [f for f in ombs() if f not in before_files]
chk("without an atomic publish the operation stops with a clear error",
    "cannot publish the archive atomically" in raised17, raised17)
chk("and it is alerted by name", "reencrypt_publish_failed" in alerts())
chk("and nothing is written at the final name", new16 == [], (new16, ombs()))
chk("and no temporary file is left behind", [f for f in os.listdir(ARCH) if f.startswith(".rekey-")] == [])
chk("and the source archive is untouched", snap(fresh16) == before16)

print("TOTAL %d/%d" % (N[0] - len(FAILS), N[0]))
if FAILS:
    print("FAILED: " + "; ".join(FAILS))
    sys.exit(1)
print("ALL CHECKS PASSED")
