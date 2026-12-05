"""Each protection in reencrypt() is load-bearing: switch it off, and exactly the test that exists for it fails.

This is the phase-3 mutation idea applied to the re-encryption fix. For every protection we build a copy of the code in a
temporary folder, remove that one protection, and run the real suite (t_reencrypt.py) against the copy. A protection that
can be removed while the suite stays green is a protection nobody is testing.

Fake data and throwaway keys only. Nothing in the working tree is modified: the copies live under a temporary folder.
"""
import os, sys, shutil, tempfile, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = tempfile.mkdtemp(prefix="p5rekey-mut-")

MUTATIONS = [
    ("the trust gate in reencrypt", "backup.py",
     "    if not trusted:\n", "    if False:\n",
     ["re-encrypting an unverified archive is refused", "re-encrypting it is refused"]),
    ("the source-integrity check", "backup.py",
     '    if not ok:\n        alert("reencrypt_source_invalid"', '    if False:\n        alert("reencrypt_source_invalid"',
     ["re-encrypting it is refused before anything is written, on its checksums"]),
    ("the source-integrity rules", "backup.py",
     '    if not integ["ok"]:\n        alert("reencrypt_source_invalid"',
     '    if False:\n        alert("reencrypt_source_invalid"',
     ["re-encrypting it is refused before anything is written"]),
    ("the temporary-file cleanup after a failure", "backup.py",
     "                    os.unlink(tmp)         # never leave a temporary file behind that could be mistaken for an archive",
     "                    pass",
     ["and no temporary file behind"]),
    ("the source-changed recheck", "backup.py",
     "            if hashlib.sha256(f.read()).hexdigest() != src_sha:",
     "            if False:",
     ["a source that changes during the operation is refused"]),
    ("the signed binding in the receipt", "backup_receipts.py",
     "    for f, val in (extra or {}).items():", "    for f, val in {}.items():",
     ["the new receipt carries source_sha256, source_size and source_seq"]),
    ("the inherited doubt on an untrusted source", "backup_receipts.py",
     '    if rec.get("source_verified") is False:', "    if False:",
     ["but the result is NOT the trusted latest"]),
    ("the atomic publish that never replaces", "backup.py",
     "            os.link(tmp, p)", '            open(p, "wb").write(open(tmp, "rb").read())',
     ["a file that appears at the output name stops the operation"]),
    ("the leftover reported as a failure", "backup.py",
     '            raise BackupError("the new archive was left without a verification receipt: " + p)',
     "            return p",
     ["a receipt that cannot be written is a real failure, and it says the archive was left"]),
    ("the leftover alert", "backup.py",
     '            alert("reencrypt_leftover_file",\n                  "the receipt for the new archive could not be written:',
     '            alert("reencrypt_leftover_noop",\n                  "the receipt for the new archive could not be written:',
     ["and it is alerted by name, with the path"]),
    ("the refusal when no atomic publish exists", "backup.py",
     '            raise BackupError("cannot publish the archive atomically, so nothing was written: %s" % ex)',
     "            pass",
     ["without an atomic publish the operation stops with a clear error"]),
    ("the receipt check after the write", "backup.py",
     '        if not any(r.get("archive") == name and r.get("sha256") == written_sha for r in chain):',
     '        if False:',
     ["a receipt that cannot be written is a real failure, and it says the archive was left",
      "with no signing key the new archive is left too, not deleted"]),
]

def run_suite(code_dir):
    env = dict(os.environ, OMB_CODE=code_dir, PYTHONDONTWRITEBYTECODE="1")
    for k in ("ALLOW_UNTRUSTED_REKEY", "OLD_BACKUP_KEY"):
        env.pop(k, None)
    r = subprocess.run([sys.executable, os.path.join(HERE, "t_reencrypt.py")],
                       env=env, capture_output=True, text=True, timeout=300)
    fails = [l[len("FAIL "):].split(" ::")[0] for l in (r.stdout or "").splitlines() if l.startswith("FAIL ")]
    return r.returncode, fails, (r.stdout or "")[-400:] + (r.stderr or "")[-400:]

print("=== 0. the unmodified code passes the suite ===")
rc, fails, tail = run_suite(HERE)
print("rc=%d, failures=%d" % (rc, len(fails)))
if rc != 0:
    print(tail)
    print("MUTATION CHECK FAILED: the suite does not pass on the real code")
    sys.exit(1)

bad = 0
for idx, (name, fname, old, new, expect) in enumerate(MUTATIONS):
    d = os.path.join(BASE, "m%d" % idx)
    shutil.copytree(HERE, d, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc"))
    p = os.path.join(d, fname)
    s = open(p, encoding="utf-8").read()
    if s.count(old) != 1:
        print("SKIP %s: anchor found %d times in %s" % (name, s.count(old), fname))
        bad += 1
        continue
    open(p, "w", encoding="utf-8").write(s.replace(old, new))
    rc, fails, tail = run_suite(d)
    caught = [e for e in expect if any(e in f for f in fails)]
    ok = rc != 0 and caught
    print("%s %-42s rc=%d, tests that failed: %s" % ("PASS" if ok else "FAIL", name, rc, fails[:3] or "none"))
    if not ok:
        bad += 1
        print(tail[-500:])

print()
if bad:
    print("MUTATION CHECK FAILED: %d protection(s) can be removed while the suite stays green" % bad)
    sys.exit(1)
print("MUTATION CHECK PASSED: every protection has a test that fails when it is removed")
