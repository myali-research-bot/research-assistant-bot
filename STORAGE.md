# Storage layer: the database backend, and the backup

The bot's durable state used to live only in a private GitHub repo. This branch adds a second backend behind the same
functions, so the rest of the code does not change and either backend can be used.

## Choosing the backend
- `STORE_BACKEND` unset or `github`: today's behaviour, unchanged (private repo over the contents API; the test bot's
  `STORE_LOCAL_DIR` folder still works the same way).
- `STORE_BACKEND=sqlite`: the same six functions against a real database file, path from `STORE_SQLITE`
  (default `/var/lib/omb/state.db`).

The names and meanings are identical: `get`, `get_checked`, `put`, `delete`, `listdir(prefix, strict)`, `create`
(plus `walk` and `get_text` for the backup). One table: `files(path, body, version, updated_at)`.
`create` is `INSERT ... ON CONFLICT DO NOTHING` and returns `True` / `"exists"` / `False`, so it can never make a second
account or a second ledger entry. `put` bumps `version` in place of the GitHub sha. `listdir(strict=True)` raises on a
read failure instead of returning an empty list, so a failed read can never be taken for "no data".

Every write is one transaction with `synchronous=FULL`: a dropped connection, a killed process or a full disk rolls the
write back and the previous value stays whole. The per-file lock and the global lock are kept.

## Backup and restore
`backup.py` seals the archive with a key from `BACKUP_KEY` (the owner's own key, kept outside the store), stdlib scrypt
plus encrypt-then-MAC. New in this branch: a sha256 manifest for every file inside the archive, a `restore_test` that
rebuilds every balance from the ledger and compares counts and sums, and an alert (`alerts/` in the store, printed, and
`ALERTS_DIR/alerts.log` when set) whenever a restore cannot be trusted. Archives written before this branch (v1) still
open; their manifest is rebuilt from what they carry.

## Phase 1: a backup is never empty, never silent
`collect()` now uses a strict listing (`walk_strict`, added to both backends) so a failed listing raises instead of
looking like an empty store, and refuses a backup with no account or no ledger entry. There is no override: no
environment variable and no flag can make an empty archive. `make()` writes the archive to a temporary file, flushes it, renames it into
place, then reads it back and checks it opens with every file and every checksum. Any failure alerts and raises, and no
half or empty file is left behind. The alert goes to its own folder first (`BACKUP_ALERTS_DIR`, else `ALERTS_DIR`, else
`/var/lib/omb/alerts`) plus stderr; the copy inside the data store is a convenience whose failure is printed, not
swallowed.

## Rollback
Unset `STORE_BACKEND` (or set it to `github`) and the bot is back on the repo backend: no data was moved, nothing was
rewritten, and the two backends are separate stores. The GitHub store remains the source of truth until a migration is
run on purpose, with a backup taken first and a checksum comparison afterwards.

## Phase 2: one instant, and an explicit file policy
`store.snapshot()` reads the whole store as one instant: on the database backend one `BEGIN DEFERRED`, one `SELECT`,
one `COMMIT`. The folder and GitHub backends cannot promise that, so they say so (`atomic: False`) and the archive
records it instead of pretending. `backup.collect()` returns the files and that description, and refuses an empty,
partial or unknown-path result.

`backup.policy()` is the one definition of what goes into an archive: an explicit allow-list of folders and single
files, an explicit exclusion list (`backup_key.json`, `alerts/`), and everything else is `unknown`, which stops the
backup and raises an alert naming the path. A new folder never enters an archive, and never disappears from one,
without someone deciding it. `backup.wanted()` now just asks the policy, so there is only one answer.

`make()` puts the snapshot description into the archive and alerts `backup_not_snapshot` when the backend could not give
one. Restoring from such an archive is possible but never silent.

## Phase 3: the archive proves itself from outside itself
An archive and a receipt next to it travel together: whoever can replace one can replace the other. So the proof lives
outside the archive:

- `backup_receipts.py` writes one receipt per archive, outside the archive and outside the data store: the archive's
  name, its sha256 and size, the time, a sequence number, the hash of the receipt before it, the id of the signing key,
  and an Ed25519 signature over all of that. `chain.jsonl` is append-only, `0600`, one line per record.
- The head of the chain (sequence + hash + key id) is published outside the device on every backup and compared on every
  restore. An archive is `verified_latest` only when its bytes match a signed receipt in an unbroken chain whose head is
  the published head; `verified_older` when the chain has moved on; `unverified` otherwise.
- `backup.restore_checked(path)` refuses anything but `verified_latest`. An older archive needs `ALLOW_OLDER_RESTORE=1`,
  an unverified one needs `ALLOW_UNVERIFIED_RESTORE=1`, and both alert when used.
- If the signing key is missing or the publication fails, the backup is still written but stays **unverified**, with an
  alert (`backup_unverified`, `backup_anchor_failed`). A backup is never failed by a missing proof, and a proof is never
  invented.

### The signing key: creation, storage, recovery
The private key is **not** in the repository, not in the database, not in the store and not in any archive. It is read at
run time from `SIGN_KEY_PATH` (or `SIGN_KEY`, hex or base64), used for one signature, and never written by this code.
Only public keys are kept, in `SIGN_KEYS_DIR` (default `<receipts>/keys`), so old receipts stay checkable.

Create it once, on a machine that is not the server, and keep it outside the device:

    python3 backup_receipts.py newkey /media/usb/omb-signing-key.pem      # refuses paths inside the repo
    # or, with your own tooling:
    openssl genpkey -algorithm ed25519 -out /media/usb/omb-signing-key.pem && chmod 600 /media/usb/omb-signing-key.pem

Store it where a stolen server does not reach it: a password manager entry plus one printed copy in a safe, or a USB key
kept off-site. `newkey` writes `0600` and prints only the key id. Never put it in `.env` on the server, never in a
backup, never in a chat.

Recovery: put the same file back, set `SIGN_KEY_PATH`, and the next backup continues the same chain under the same key
id. If the key is lost, old archives still open (they are encrypted with `BACKUP_KEY`, a different key) and old receipts
still verify (their public keys are in the registry), but nothing new can be signed until a new key is created. That is
the documented cost of losing it; the chain says so by refusing to continue.

Rotation: authorise the new key with the old one, then switch.

    SIGN_KEY_PATH=/media/usb/omb-signing-key.pem python3 -c \
      "import backup_receipts as r; print(r.rotate('/media/usb/omb-signing-key-2.pem'))"
    # then set SIGN_KEY_PATH to the new file

A rotation is a record in the same chain, signed by the key that was active, naming the new key id. A key that was never
authorised this way is refused even if its public half is registered: registering a public key authorises nothing.

### What is still a placeholder
The outside channel is `ANCHOR_OUTBOX`: one line per publication, appended to a file. The comparison is real; the
transport is not wired yet (no token, no account, nothing purchased). Until it is a real channel off the device, a local
attacker who can rewrite both the chain and that file can still present an older archive as current. Phase 6 replaces it
with the real external alert channel.

## Phase 4: a real restore, into a second database, that can fail
`restore_test()` used to restore into a dictionary and then compare the archive with itself. It proved nothing. Now:

- `backup.integrity(files)` checks the archive on its own before anything is written: every ledger entry readable and
  shaped like an entry (an unreadable one names its file and stops the restore), entry ids unique, movement keys unique
  inside an account, every entry belonging to an account that is in the archive, every settle/release pointing at a hold
  that exists, every top-up amount and EGP matching its pack in the archive's own config, every refund matching the fee
  rule, and any stored balance matching the balance the ledger derives. Accounts carry no stored balance today; if one
  ever appears it is compared, not trusted.
- `backup.restore_into(archive_path)` fills a **second real database** in a temporary folder (`0700`, database `0600`)
  through the same six store functions, in a **separate process**, then reads that database back and compares every file
  with the archive, re-derives every balance from the second database's own ledger, and fingerprints the live store
  before and after to prove it was not touched. The temporary folder is removed unless `keep`.
- `backup.restore(files)` keeps its counters apart: created, present_same, present_different, overwritten,
  skipped_immutable, failed, unreadable. A file that cannot be read is never counted as created: it stops the restore.
  Every write is read back and compared, and a failed write or a read-back mismatch alerts and raises.
- `restore_test(blob)` now writes the archive to a temporary file under its own name and runs the real restore, so every
  existing caller gets the real thing. `restore_checked(path)` proves the receipt chain first, then restores for real.

A restore on a separate environment is covered by `t_restoreoffsite.py`: two folders stand in for two machines, device B
gets only the archives, the receipt chain, the public keys, the encryption key and the published head (read from the
outside channel), never the private signing key, and runs with an empty environment. Device A is then deleted and B
still verifies and restores. An unsigned backup on B is written, alerted, refused for a restore, and does not move the
chain head or replace the last verified archive.

Not done yet, and not claimed: the outside channel is still the local outbox placeholder, so refusing an older archive
is only as strong as that file until phase 6. Restoring to a different machine with a different operating system and a
different Python is not tested here; the second environment shares the same interpreter and libraries.

## Phase 5: the archive is sealed by a library, and no old archive is lost
The hand-written scheme (scrypt + an HMAC keystream) is gone from the write path. `backup_crypto.py` seals new archives
with a real library and keeps the old format readable for ever.

- Preferred: **age** (X25519) through `pyrage`. Fallback: **AES-256-GCM** through `cryptography`, key from HKDF-SHA256,
  and the header itself is the additional authenticated data, so a changed header fails decryption.
- `OMB_CRYPTO=age|aes-256-gcm` forces a backend; the default prefers age and falls back to AES-GCM. Asking for a backend
  that is not installed is a clear refusal, never a silent switch.
- Header: `OMB2` + a 4-byte length + JSON with the version, the algorithm, the key id, and the KDF/nonce parameters. An
  unknown version or algorithm is refused by name (`describe()` says which).
- `requirements.txt` pins `cryptography==50.0.2` and `pyrage==1.4.0`. On a host without `pyrage` the AES path is used
  and `backup_crypto_fallback` is alerted once per backup, so nobody has to guess which one wrote an archive.
- The key comes from `BACKUP_KEY` and nowhere else. No key means no archive: the code never invents one and never writes
  one into the store. `OLD_BACKUP_KEY` is how the owner offers the previous key while archives made with it still exist.
- The key registry (`BACKUP_KEYS_DIR`, else `<receipts>/enc-keys`) holds key ids, algorithms and public halves only,
  folder `0700`, files `0600`. `retire()` refuses while an archive in the folder still needs that key.
- `reencrypt(path)` seals a **verified** archive again under a new key as a new file with its own receipt; the old file is
  left untouched. That is how a key that has to be replaced stops being needed without rewriting history.
  - **The gate.** An archive that is not the trusted latest is refused: sealing it again would turn content nobody
    vouched for into a receipt that says it is ours. `ALLOW_UNTRUSTED_REKEY=1` (or `allow_untrusted=True`) opens the gate
    only when the owner says so, and even then the new receipt carries `source_verified: false`, so the archive it
    produces stays **unverified** for ever. Re-encryption never upgrades a source.
  - **The binding.** The new payload carries `source: {archive, sha256, size, seq, key_id, verified}`, and the new receipt
    carries `source_archive`, `source_sha256`, `source_size`, `source_seq`, `source_key_id` and `source_verified`, signed
    with the rest of the receipt, so anyone can tell which file this archive came from and whether that file was trusted.
  - **Before writing anything** the source's own checksums and integrity rules are checked, and the source's sha256 is
    checked again before the receipt is signed: a source that changes mid-operation is refused.
  - **Nothing is left behind.** The new archive is written to a temporary file, verified with the key it was sealed under
    (not with whatever the environment holds), then renamed into place. Any failure removes it, so a failed re-encryption
    cannot leave a file that looks like an archive.
- The old format (`OMB1`) is opened only by `_legacy_unseal`, a read-only path that stays for ever. The new path refuses
  it outright, so the two can never be confused. `testdata/v1-archive.omb` and `testdata/v2-archive.omb` are fixtures
  that must keep opening.

Any key that ever lived in the old git repository is **exposed** and must be treated as such: keep it only to read old
archives, make a new one, re-encrypt the archives you still need, then retire it.
