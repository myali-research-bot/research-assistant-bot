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
