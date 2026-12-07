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

## Rollback
Unset `STORE_BACKEND` (or set it to `github`) and the bot is back on the repo backend: no data was moved, nothing was
rewritten, and the two backends are separate stores. The GitHub store remains the source of truth until a migration is
run on purpose, with a backup taken first and a checksum comparison afterwards.

## Phase 1 — a backup that cannot be trusted is never written

- **The listing is strict.** `store_sql.walk_strict()` (exposed as `store.walk_strict()` behind `STORE_BACKEND=sqlite`)
  raises when the listing cannot be read. The backup uses it, so a damaged store can never be written out as an
  archive with zero files that passes every check.
- **A minimum, not an empty success.** An archive with no `accounts/` file, or no `ledger/` entry, is refused: the
  store is not in a state where a backup means anything. A brand-new store therefore refuses until it has data.
- **The write is atomic.** The archive is built in a temp file in the same folder, `fsync`ed, then moved into place
  with one `os.replace`, so a killed process leaves either the old state or a complete file, never a torn one that
  looks valid. The name is `backup-<Cairo time>-<4 hex>.omb`: real Cairo wall-clock time (summer and winter), and
  unique per second, so two backups in the same minute never collide.
- **The alarm does not depend on the thing that failed.** `alert()` writes to stderr and to `ALERTS_DIR/alerts.log`
  (default `/var/lib/omb/alerts`), and never into the store: a damaged store must not be the place its own failure is
  recorded. `make()` alerts once and raises, so the exit code says the backup did not happen.
- **Private by default.** The archive is `600`, the folder holding it `700`, the alarm folder `700` and the log `600`.
- Tests: `t_backupguard.py` (18 checks: refusal on a damaged store and on a store with no accounts, one alarm per
  failure, no alarm in the store, atomic write under a killed writer, Cairo time in both seasons, 600/700), plus new
  `walk_strict` checks in `t_storesql.py`.
